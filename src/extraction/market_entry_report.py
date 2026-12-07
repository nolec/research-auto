"""Build a domestic market and entry report from reviewed evidence without changing V2."""

import argparse
from datetime import date, datetime
from hashlib import sha256
from html import escape
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from src.extraction import candidate_assessment, cross_source_discovery, market_gap_research
from src.extraction.codex_cli_diagnostic import _private_create
from src.source_spike.fresh_integrated_discovery import canonical, digest


_EVENTS = {"OFFERED", "APPLIED", "USED", "PAID", "DELIVERED"}
_MARKET_ROUTES = {"BUILD_PRODUCT", "OFFER_SERVICE"}
_REVIEW_TEXT = ("target_customer", "delivery_scope", "next_action", "why")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _nonempty(row, names):
    return all(isinstance(row.get(key), str) and row[key].strip() for key in names)


def _market_card(market):
    review = market.get("entry_review") or {}
    route = "VERIFY_FIRST"
    if market["status"] == "GAP_CANDIDATE" and review.get("route") in _MARKET_ROUTES:
        if not _nonempty(review, _REVIEW_TEXT):
            raise ValueError("Market entry review requires a customer, scope, rationale, and next action")
        route = review["route"]
    urls = list(dict.fromkeys([*market.get("demand_urls", []), *(
        source["url"] for source in market["supply_sources"] if source["scope_match"] == "SAME"
    )]))
    if market["status"] == "COVERED":
        action = "기존 공급이 충족한 업무와 다른 세부 수요가 있는지 확인한다."
    else:
        action = "같은 업무에 대한 독립 수요와 기존 공급에서 남은 일을 원문으로 확인한다."
    return {
        "market_id": market["market_id"], "target_customer": review.get("target_customer"),
        "requested_outcome": market["target_outcome"], "gap_status": market["status"],
        "unserved_outcome": market.get("unserved_outcome"), "evidence_urls": urls,
        "delivery_scope": review["delivery_scope"] if route in _MARKET_ROUTES else None,
        "route": route, "next_action": review["next_action"] if route in _MARKET_ROUTES else action,
        "why": (review["why"] if route in _MARKET_ROUTES else
                ", ".join(market.get("missing_evidence", [])) or market["status"]),
    }


def _contract_card(lead, paid, as_of):
    status = lead.get("recruitment_status")
    if canonical(lead.get("original_url")) is None or status not in ("OPEN", "CLOSED", "UNKNOWN"):
        raise ValueError("Contract lead requires a source URL and a recruitment status")
    checked = date.fromisoformat(lead["checked_at"])
    deadline = date.fromisoformat(lead["deadline"]) if lead.get("deadline") else None
    if deadline is not None and max(checked, as_of or checked) > deadline:
        reason = "DEADLINE_PASSED"
    elif status != "OPEN" or as_of is not None and checked > as_of:
        reason = "RECRUITMENT_UNCONFIRMED"
    elif lead.get("execution_fit") == "FAIL":
        reason = "EXECUTION_NOT_A_FIT"
    elif deadline is None or not _nonempty(lead, ("posted_budget", "delivery_scope", "next_action")):
        reason = "SCOPE_OR_BUDGET_UNCONFIRMED"
    else:
        reason = None
    eligible = reason is None
    fields = ("original_url", "checked_at", "recruitment_status", "posted_budget", "delivery_scope", "deadline")
    return {
        **{key: lead.get(key) for key in fields},
        "route": "APPLY_CONTRACT" if eligible else "VERIFY_FIRST",
        "next_action": lead["next_action"] if eligible else
        "모집 상태, 마감일, 예산과 납품 범위를 다시 확인한다.",
        "payment_status": "REPORTED" if paid else "UNVERIFIED",
        "eligibility_reason": reason,
    }


def build_entry_report(markets: list[dict], leads: list[dict], outcomes: list[dict] | None = None,
                       *, as_of: date | None = None) -> dict:
    market_ids = {row["market_id"] for row in markets}
    lead_urls = {row["original_url"] for row in leads}
    events = [] if outcomes is None else outcomes
    paid = set()
    for row in events:
        market_id, lead_url = row.get("market_id"), row.get("original_url")
        if ((market_id is None) == (lead_url is None) or (market_id is not None and market_id not in market_ids)
                or (lead_url is not None and lead_url not in lead_urls) or row.get("event") not in _EVENTS
                or not _nonempty(row, ("recorded_at", "reference"))):
            raise ValueError("Outcome requires one known target, an event, a date, and a reference")
        date.fromisoformat(row["recorded_at"])
        if row["event"] == "PAID":
            paid.add(lead_url)
    return {"markets": [_market_card(row) for row in markets],
            "contract_leads": [_contract_card(row, row["original_url"] in paid, as_of) for row in leads],
            "outcomes": events}


def _bound_run(root, reviewed_run):
    intake, analysis, report = cross_source_discovery.completed_run_inputs(root)
    if reviewed_run is not None:
        checked = _read(reviewed_run / "assessment.json")
        reproduced = candidate_assessment.assess_run(intake, analysis, review_path=reviewed_run / "review.json")
        if reproduced != checked:
            raise ValueError("Reviewed assessment does not bind to the original V2 analysis")
        report = checked
    original = root / "v2" / "result.json"
    linked = _read(analysis) if analysis != original else None
    if linked is not None and linked.get("source_v2_sha256") != sha256(original.read_bytes()).hexdigest():
        raise ValueError("Linked assessment does not bind to the original V2 families")
    return _read(intake)["records"], _read(original), linked, report


def _plan(src, reviewed, root):
    records, analysis, linked, assessment = _bound_run(src, reviewed)
    requests = market_gap_research.plan_supply_search(analysis, assessment, linked_analysis=linked)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    sources = [{key: row[key] for key in ("id", "url", "role", "posted_budget") if key in row}
               for row in records]
    plan = {"analysis_sha256": assessment["input_sha256"]["analysis"],
            "assessment_sha256": digest(assessment), "source_snapshot_sha256": digest(sources),
            "as_of": assessment["as_of"], "requests": requests}
    _private_create(root / "supply-search-plan.json", plan)
    _private_create(root / "reviewed-sources.json", {"plan_sha256": digest(plan), "records": sources})


def _attach_reviews(markets, entry, originals):
    by_id = {row["market_id"]: row for row in markets}
    for review in entry["markets"]:
        key = review["market_id"]
        if key not in by_id or "entry_review" in by_id[key]:
            raise ValueError("Entry review names an unknown or duplicate market")
        market = by_id[key]
        ids = review.get("evidence_source_ids")
        if not isinstance(ids, list) or not ids or set(ids) - set(market["demand_source_ids"]):
            raise ValueError("Entry review must cite known demand sources for its market")
        market["entry_review"] = review
    for market in markets:
        market["demand_urls"] = [originals[key]["url"] for key in market["demand_source_ids"]]

    leads = []
    seen = set()
    for entry_lead in entry["leads"]:
        key = entry_lead["source_id"]
        source = originals.get(key, {})
        if (key in seen or source.get("role") != "buyer"
                or source.get("url") != entry_lead.get("original_url")
                or source.get("posted_budget") != entry_lead.get("posted_budget")):
            raise ValueError("Contract lead must match the reviewed buyer URL and posted budget")
        seen.add(key)
        leads.append(entry_lead)
    return leads


def _write_report(root, observations, reviews, outcomes, as_of):
    for name in ("market-gaps.json", "entry-opportunities.json", "entry-opportunities.md"):
        if (root / name).exists():
            raise ValueError("Use a new output directory for another market report")
    plan = _read(root / "supply-search-plan.json")
    observed, entry, sources = map(_read, (observations, reviews, root / "reviewed-sources.json"))
    if any(value.get("plan_sha256") != digest(plan) for value in (observed, entry, sources)):
        raise ValueError("Supply observations and entry reviews must bind to the current supply search plan")
    if digest(sources["records"]) != plan["source_snapshot_sha256"]:
        raise ValueError("Reviewed source snapshot does not match the original supply search plan")
    markets = market_gap_research.evaluate_market_gaps(plan["requests"], observed["observations"])
    originals = {row["id"]: row for row in sources["records"]}
    leads = _attach_reviews(markets, entry, originals)
    report = build_entry_report(markets, leads, _read(outcomes) if outcomes else None, as_of=as_of)
    _private_create(root / "market-gaps.json", {"plan_sha256": digest(plan), "markets": markets})
    _private_create(root / "entry-opportunities.json",
                    {**report, "plan_sha256": digest(plan), "as_of": plan["as_of"], "report_date": as_of.isoformat()})
    (root / "entry-opportunities.md").write_text(_render(report, plan["as_of"]), encoding="utf-8")


def _render(report, as_of):
    lines = ["# 국내 시장 진입 기회", "", f"수요 분석 기준일 {as_of}", "", "## 시장 후보", ""]
    for card in report["markets"]:
        lines.extend([f"### {escape(card['requested_outcome'])}", "",
                      f"- 시장 공백 {card['gap_status']} · 진입 경로 {card['route']}",
                      f"- 대상 고객 {escape(card['target_customer'] or '미확인')}",
                      f"- 제안할 결과 {escape(card['delivery_scope'] or '미확인')}",
                      f"- 다음 행동 {escape(card['next_action'])}", ""])
        lines.extend(f"- 근거 <{escape(url)}>" for url in card["evidence_urls"])
        lines.append("")
    lines.extend(["## 직접 수주 후보", ""])
    for lead in report["contract_leads"]:
        lines.extend([f"- <{escape(lead['original_url'])}> · {lead['route']} · "
                      f"게시 예산 {escape(lead['posted_budget'] or '미확인')} · 확인일 {lead['checked_at']}",
                      f"  - {escape(lead['next_action'])}"])
    lines.extend(["", f"기록된 실행 결과 {len(report['outcomes'])}건", ""])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan")
    plan.add_argument("--v2-run", type=Path, required=True)
    plan.add_argument("--reviewed-run", type=Path)
    plan.add_argument("--out-dir", type=Path, required=True)
    report = commands.add_parser("report")
    report.add_argument("--run-dir", type=Path, required=True)
    report.add_argument("--observations", type=Path, required=True)
    report.add_argument("--entry-reviews", type=Path, required=True)
    report.add_argument("--outcomes", type=Path)
    report.add_argument("--as-of", type=date.fromisoformat, default=datetime.now(ZoneInfo("Asia/Seoul")).date())
    args = parser.parse_args(argv)
    try:
        if args.command == "plan":
            _plan(args.v2_run, args.reviewed_run, args.out_dir)
        else:
            _write_report(args.run_dir, args.observations, args.entry_reviews, args.outcomes, args.as_of)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
