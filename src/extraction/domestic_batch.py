"""Run independent follow-up assessments against one immutable seed."""
from concurrent.futures import ThreadPoolExecutor
import json

from jsonschema import ValidationError

from src.extraction import domestic_followup as follow
from src.extraction.codex_cli_diagnostic import CliContractError, _private_create
from src.source_spike.fresh_integrated_discovery import canonical, digest

_ERRORS = (CliContractError, OSError, ValueError, KeyError, TypeError, ValidationError)


def scoped_recurrence(seed, root, plan):
    """Compare only the selected seed quote. Do not promote this to a V2 match."""
    _, _, report = follow.cross_source_discovery.completed_run_inputs(seed / "v2-run/v2")
    if report["input_sha256"]["analysis"] != plan["seed_analysis_sha256"]:
        raise ValueError("Seed analysis mismatch")
    target = next((c for c in report["candidates"] if c["id"] == plan["selected"]["candidate_id"]), None)
    if not target or target["name"] != plan["selected"]["need"]:
        raise ValueError("Unknown seed scope")
    packet = json.loads((root / "v2-run/packet.json").read_text())
    seeds = {r["id"]: r for r in plan["seed_records"]}
    records = []
    for r in packet["records"]:
        if r["id"] not in seeds:
            records.append(r)
            continue
        quotes = {ref["evidence"] for ref in target["references"] if ref["source_id"] == r["id"]}
        if len(quotes) != 1:
            return follow.unavailable_need_review("AMBIGUOUS_SEED_QUOTE")
        quote = quotes.pop()
        if not quote.strip() or not any(quote in (r.get(k) or "") for k in ("summary", "followup")):
            return follow.unavailable_need_review("UNVERIFIED_SEED_QUOTE")
        records.append({**r, "summary": quote, "followup": "", "context": ""})
    result = follow.review_repeated_need(plan, {**packet, "records": records}, [], [],
                                         call=follow.cross_source_discovery.v2._call)
    return {**result, "plan_sha256": digest(plan), "packet_sha256": digest(packet)}


def comparison(root, outcome):
    """Keep extraction signals separate from reviewed independence and supply."""
    report = json.loads((root / "v2-run/v2/assessment.json").read_text())
    seeds = set(outcome["seed_source_ids"])
    groups = []
    for candidate in report["candidates"]:
        refs = candidate["references"]
        if not any(ref["source_id"] in seeds for ref in refs):
            continue
        groups.append({"id": candidate["id"], "name": candidate["name"],
                       "decision": candidate["decision"], "recurrence": candidate["recurrence"],
                       "solution": candidate["solution"],
                       "persisting_source_ids": sorted({ref["source_id"] for ref in refs
                           if ref.get("gap") in {"PERSISTING", "PAID_PERSISTING"}})})
    recurrence = outcome["need_recurrence"]
    return {"seed_groups": groups, "same_need": recurrence["same_need_source_ids"],
            "independent_same_need": recurrence["independent_same_need_source_ids"],
            "supply_review": "NOT_REVIEWED"}


def _investigate(root, plan, search, assess, seed):
    row = {"directory": root.name, "candidate": plan["selected"]["candidate_id"],
           "need": plan["selected"]["need"], "plan_sha256": digest(plan), "status": "INCOMPLETE"}
    stage = "search"
    try:
        seen = {canonical(url) for url in plan["seen_source_urls"]}
        observations = search(plan, seen_urls=seen)
        path = root / "web-observations.json"
        _private_create(path, {"plan_sha256": digest(plan), "observations": observations})
        stage = "assessment"
        result = assess(root, plan, [path], None, seen, ())
        row.update(coverage=result["coverage_status"], v2=result["status"])
        if result["status"] != "REVIEW_COMPLETE":
            return {**row, "stage": stage, "reason": result.get("reason", "V2 incomplete")}
        stage = "market"
        # Search links alone cannot certify a product feature or a remaining gap.
        review = root / "unreviewed-supply.json"
        _private_create(review, {"plan_sha256": digest(plan), "observations": []})
        outcome = follow.market_from_run(root, plan, review)
        _private_create(root / "batch-market.json", outcome)
        if outcome["status"] == "AMBIGUOUS_SEED_SCOPE" and "seed_analysis_sha256" in plan:
            stage = "scoped-recurrence"
            scoped = scoped_recurrence(seed, root, plan)
            _private_create(root / "scoped-recurrence.json", scoped)
            row.update(scoped_status=scoped["status"], scoped_same_need=scoped["same_need_source_ids"])
        coverage = json.loads((root / "coverage.json").read_text())
        reviewed = outcome["need_recurrence"]["status"] in ("COMPLETE", "NO_NEW_DEMAND")
        complete = row["coverage"] == "COMPLETE" and reviewed and outcome["status"] == "ASSESSED"
        return {**row, **comparison(root, outcome), "status": "COMPLETE" if complete else "PARTIAL",
                "new_source_ids": coverage["new_source_ids"], "scope": outcome["status"],
                "same_task": outcome["matched_new_demand_ids"],
                "independent": outcome["independent_new_demand_ids"],
                "recurrence": outcome["need_recurrence"]["status"],
                "market": (outcome["market"] or {}).get("status", "UNKNOWN")}
    except _ERRORS as exc:
        return {**row, "stage": stage, "reason": str(exc)}


def run_batch(seed, output, as_of, count, *, search, assess):
    if not 5 <= count <= 10:
        raise ValueError("Expected 5 to 10 candidates")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    jobs, attempts, anchors = [], [], []
    stop = None
    with ThreadPoolExecutor(max_workers=3) as pool:
        for i in range(count):
            history = {"attempts": list(attempts), "reviewed_source_urls": list(anchors)}
            try:
                plan = follow.plan_from_run(seed, as_of, batch_history=history)
            except follow.CandidatePoolExhausted:
                stop = "EXHAUSTED"
                break
            except _ERRORS as exc:
                stop = str(exc)
                break
            root = output / f"candidate-{i+1:02d}"
            root.mkdir(mode=0o700)
            _private_create(root / "search-plan.json", plan)
            selected = plan["selected"]
            attempts.append({k: selected[k] for k in ("candidate_id", "need")})
            anchors.extend(r["url"] for r in plan["seed_records"])
            print(root.name, selected["need"], flush=True)
            jobs.append(pool.submit(_investigate, root, plan, search, assess, seed))
        rows = [job.result() for job in jobs]
    complete = len(rows) == count and all(row["status"] == "COMPLETE" for row in rows)
    summary = {"status": "COMPLETE" if complete else "PARTIAL", "requested": count,
               "stop_reason": stop, "candidates": rows}
    _private_create(output / "batch.json", summary)
    return summary
