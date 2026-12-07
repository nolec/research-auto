import json

import pytest

from src.extraction import market_entry_report as entry
from test_cross_source_discovery import _completed_review_fixture


def market(key, status, route=None):
    return {
        "market_id": key, "target_outcome": "주문별 정산 차이 확인", "status": status,
        "unserved_outcome": "오류별 분류", "demand_urls": ["https://example.org/demand"],
        "supply_sources": [{"url": "https://example.org/offer", "scope_match": "SAME"}],
        "entry_review": {"route": route, "target_customer": "월말 정산 담당자",
                         "delivery_scope": "오류 원인을 담은 정산표",
                         "next_action": "정산 파일 한 건으로 납품 검증", "why": "기존 도구는 표시까지만 제공"}
        if route else None,
    }


def lead(status, *, checked="2026-12-07", deadline="2026-12-10", suffix=None):
    return {"original_url": f"https://www.wishket.com/project/{suffix or status}/",
            "checked_at": checked, "recruitment_status": status, "posted_budget": "2,000,000원",
            "delivery_scope": "엑셀 정산표 검수", "deadline": deadline,
            "next_action": "기존 예시를 붙여 지원 범위를 정리한다."}


def test_reports_development_and_service_with_grounded_next_action():
    report = entry.build_entry_report([market("m1", "GAP_CANDIDATE", "BUILD_PRODUCT"),
                                       market("m2", "GAP_CANDIDATE", "OFFER_SERVICE"),
                                       market("m3", "UNKNOWN", "BUILD_PRODUCT")], [])
    assert [row["route"] for row in report["markets"]] == [
        "BUILD_PRODUCT", "OFFER_SERVICE", "VERIFY_FIRST",
    ]
    assert report["markets"][0]["target_customer"] == "월말 정산 담당자"
    assert report["markets"][0]["next_action"] == "정산 파일 한 건으로 납품 검증"
    assert set(report["markets"][0]["evidence_urls"]) == {
        "https://example.org/demand", "https://example.org/offer",
    }


def test_only_confirmed_open_contract_has_apply_action():
    open_lead = lead("OPEN")
    report = entry.build_entry_report([], [open_lead, lead("CLOSED"), lead("UNKNOWN"),
                                           lead("OPEN", deadline="2026-12-01", suffix="expired")], [
        {"original_url": open_lead["original_url"], "event": "DELIVERED",
         "recorded_at": "2026-12-07", "reference": "검수표 수령 기록"},
    ])
    first, *rest = report["contract_leads"]
    assert first["route"] == "APPLY_CONTRACT"
    assert first["posted_budget"] == "2,000,000원"
    assert first["payment_status"] == "UNVERIFIED"
    assert all(row["route"] != "APPLY_CONTRACT" for row in rest)
    assert report["outcomes"][0]["event"] == "DELIVERED"


def test_cli_preserves_decisions_and_rejects_unbound_observations(tmp_path):
    prior = tmp_path / "v2"
    _completed_review_fixture(prior)
    before = (prior / "assessment.json").read_bytes()
    out = tmp_path / "report"
    assert entry.main(["plan", "--v2-run", str(prior), "--out-dir", str(out)]) == 0
    plan = json.loads((out / "supply-search-plan.json").read_text())
    key = plan["requests"][0]["market_id"]
    observations = tmp_path / "observations.json"
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps({"plan_sha256": entry.digest(plan), "markets": [], "leads": []}))
    args = ["report", "--run-dir", str(out), "--observations", str(observations),
            "--entry-reviews", str(reviews)]
    facts = [{"market_id": key, "purpose": "PRODUCT", "state": "BLOCKED"}]
    observations.write_text(json.dumps({"plan_sha256": "wrong", "observations": facts}))
    with pytest.raises(SystemExit) as err:
        entry.main(args)
    assert err.value.code == 2
    assert not (out / "market-gaps.json").exists()

    observations.write_text(json.dumps({"plan_sha256": entry.digest(plan), "observations": facts}))
    assert entry.main(args) == 0
    assert all((out / name).is_file() for name in (
        "market-gaps.json", "entry-opportunities.json", "entry-opportunities.md",
    ))
    report = json.loads((out / "entry-opportunities.json").read_text())
    assert report["markets"][0]["route"] == "VERIFY_FIRST"
    assert (prior / "assessment.json").read_bytes() == before


def test_stale_open_listing_is_not_actionable_on_report_date():
    stale = lead("OPEN", checked="2026-11-20", deadline="2026-11-22")
    [card] = entry.build_entry_report([], [stale], as_of=entry.date(2026, 12, 7))["contract_leads"]
    assert card["route"] == "VERIFY_FIRST"
    assert card["recruitment_status"] == "OPEN"
    assert card["eligibility_reason"] == "DEADLINE_PASSED"


def test_report_rejects_source_snapshot_with_substituted_buyer_url(tmp_path):
    prior = tmp_path / "v2"
    _completed_review_fixture(prior)
    out = tmp_path / "report"
    assert entry.main(["plan", "--v2-run", str(prior), "--out-dir", str(out)]) == 0
    plan = json.loads((out / "supply-search-plan.json").read_text())
    sources = out / "reviewed-sources.json"
    payload = json.loads(sources.read_text())
    payload["records"][0]["url"] = "https://example.org/substituted"
    sources.write_text(json.dumps(payload))
    obs = tmp_path / "obs.json"
    obs.write_text(json.dumps({"plan_sha256": entry.digest(plan), "observations": []}))
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps({"plan_sha256": entry.digest(plan), "markets": [], "leads": []}))
    with pytest.raises(SystemExit) as err:
        entry.main(["report", "--run-dir", str(out), "--observations", str(obs),
                    "--entry-reviews", str(reviews)])
    assert err.value.code == 2
    assert not (out / "market-gaps.json").exists()
