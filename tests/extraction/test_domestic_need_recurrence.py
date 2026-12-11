import copy
from hashlib import sha256
import json
from pathlib import Path
from subprocess import TimeoutExpired

import pytest

from src.extraction import domestic_followup
from src.source_spike.fresh_integrated_discovery import digest


FIXTURES = json.loads(
    (Path(__file__).with_name("fixtures") / "domestic_repeated_need.json").read_text()
)


def _run_input(case):
    records = copy.deepcopy(case["records"])
    seed = next(row for row in records if row["id"] == case["seed_id"])
    plan = {"window": case["window"], "seed_records": [seed],
            "seen_source_urls": [seed["url"]], "selected": {"need": seed["summary"]}}
    packet = {"market": "domestic", "records": records,
              "evidence": copy.deepcopy(case["reviewed_evidence"])}
    return plan, packet


def _answer(same_ids):
    def call(stage, inputs, prompt, schema):
        [seed] = inputs["seeds"]
        return {"document_id": stage, "relations": [
            {"source_id": row["id"], "seed_id": seed["id"],
             "relation": "SAME_NEED" if row["id"] in same_ids else "RELATED",
             "seed_quote": seed["summary"], "source_quote": row["summary"],
             "reason": "대상과 발생 계기, 남은 결과를 원문으로 비교함."}
            for row in reversed(inputs["sources"])
        ]}
    return call


def _review(plan, packet, same=(), related=(), *, call):
    from src.extraction.domestic_need_recurrence import review_repeated_need

    return review_repeated_need(plan, packet, same, related, call=call)


@pytest.mark.parametrize("name", FIXTURES)
def test_repeated_need_keeps_original_task_groups_distinct(name):
    case = FIXTURES[name]
    plan, packet = _run_input(case)
    before = copy.deepcopy(packet)
    original_task_ids = []
    call = _answer(case["expected_same_need_ids"])
    related = case["expected_same_need_ids"] + case["negative_ids"][:1]
    result = _review(plan, packet, original_task_ids, related, call=call)
    assert result["status"] == "COMPLETE"
    assert result["same_need_source_ids"] == case["expected_same_need_ids"]
    assert result["independent_same_need_source_ids"] == case["expected_independent_ids"]
    packet["records"].reverse()
    assert result == _review(plan, packet, original_task_ids, list(reversed(related)), call=call)
    assert packet == {**before, "records": list(reversed(before["records"]))}
    assert original_task_ids == []


@pytest.mark.parametrize("marker", ["author_hash", "evidence_group_id", "event_key", "thread_key", "quote"])
def test_repeated_need_excludes_same_author_or_event(marker):
    case = FIXTURES["testing"]
    plan, packet = _run_input(case)
    [seed] = plan["seed_records"]
    [matched] = case["expected_same_need_ids"]
    seed_evidence = next(row for row in packet["evidence"] if row["document_id"] == seed["id"])
    new_evidence = next(row for row in packet["evidence"] if row["document_id"] == matched)
    new_record = next(row for row in packet["records"] if row["id"] == matched)
    if marker in {"event_key", "thread_key"}:
        seed[marker] = new_record[marker] = "same-original-context"
    else:
        new_evidence[marker] = seed_evidence[marker]
        if marker == "quote":
            new_record["summary"] = seed_evidence["quote"]
    result = _review(plan, packet, call=_answer([matched]))
    assert result["same_need_source_ids"] == [matched]
    assert result["independent_same_need_source_ids"] == []


@pytest.mark.parametrize("invalid", ["seed_quote", "source_quote", "duplicate", "missing", "source_id", "seed_id"])
def test_repeated_need_requires_quotes_from_both_originals(invalid):
    case = FIXTURES["transit"]
    plan, packet = _run_input(case)

    def invalid_answer(*args):
        output = _answer(case["expected_same_need_ids"])(*args)
        rows = output["relations"]
        if invalid == "duplicate":
            rows[-1] = rows[0]
        elif invalid == "missing":
            rows.pop()
        else:
            rows[0][invalid] = "내용에 없는 값"
        return output

    result = _review(plan, packet, call=invalid_answer)
    assert result["status"] == "UNAVAILABLE"
    assert result["same_need_source_ids"] == result["independent_same_need_source_ids"] == []


def test_repeated_need_reports_unreviewed_sources_at_limit():
    plan, packet = _run_input(FIXTURES["holdout"])
    [seed] = plan["seed_records"]
    packet["records"] = [seed, *[
        {**seed, "id": f"case-{i:02}", "url": f"https://kan.example/article/{i}"}
        for i in reversed(range(15))
    ]]

    def call(stage, inputs, prompt, schema):
        assert [row["id"] for row in inputs["sources"]] == [
            "case-14", "case-12", "case-13", *(f"case-{i:02}" for i in range(9))
        ]
        return _answer([])(stage, inputs, prompt, schema)

    result = _review(plan, packet, ["case-14"], ["case-13", "case-12"], call=call)
    assert result["status"] == "PARTIAL"
    assert result["unreviewed_source_ids"] == ["case-09", "case-10", "case-11"]


def test_repeated_need_requires_evidence_for_independence():
    case = FIXTURES["transit"]
    plan, packet = _run_input(case)
    [verified] = case["expected_independent_ids"]
    selected = next(row for row in packet["records"] if row["id"] == verified)
    selected["followup"] = "공식 서비스에 문의했어요."
    packet["evidence"][1]["quote"] = selected["followup"]
    result = _review(plan, packet, call=_answer(case["expected_same_need_ids"]))
    assert result["same_need_source_ids"] == case["expected_same_need_ids"]
    assert result["independent_same_need_source_ids"] == []


def test_repeated_need_skips_unverified_stale_repeated_and_non_demand_sources():
    plan, packet = _run_input(FIXTURES["holdout"])
    [seed] = plan["seed_records"]
    plan["seen_source_urls"].append("https://example.org/previous")
    packet["records"] = [seed, *[
        {**seed, "id": name, "url": f"https://example.org/{name}", **fields} for name, fields in [
            ("old", {"published_date": "2026-09-09"}),
            ("offer", {"role": "alternative"}),
            ("unknown", {"published_date": None}),
            ("future", {"published_date": "2026-12-09"}),
            ("foreign", {"market": "overseas"}),
            ("excerpt", {"access": "EXCERPT"}),
            ("previous", {"url": "https://example.org/previous/?utm_content=again"}),
            ("duplicate", {"url": seed["url"]}),
        ]
    ]]
    result = _review(plan, packet, call=lambda *args: pytest.fail("No eligible new demand"))
    assert result["status"] == "NO_NEW_DEMAND"


def _saved_run(tmp_path, case, *, covered=False):
    plan, packet = _run_input(case)
    cross = tmp_path / "v2-run/v2"
    (cross / "v2").mkdir(parents=True)

    def write(path, value):
        path.write_text(json.dumps(value, ensure_ascii=False))
        return sha256(path.read_bytes()).hexdigest()

    new = [row["id"] for row in packet["records"] if row["id"] != case["seed_id"]]
    accepted = {
        "demand-web": {"purpose": "DEMAND", "hits": [], "accepted_source_ids": new},
    }
    supply = []
    if covered:
        offer = {**plan["seed_records"][0], "id": "supplier", "role": "alternative",
                 "url": "https://example.org/provider", "summary": "비공개 테스트 유지 서비스를 제공합니다."}
        packet["records"].append(offer)
        accepted["product"] = {"purpose": "PRODUCT", "hits": [], "accepted_source_ids": ["supplier"]}
        supply.append({"source_id": "supplier", "purpose": "PRODUCT", "evidence_kind": "OFFER",
                       "scope_match": "SAME", "outcome": "FULL_COVERAGE", "quote": offer["summary"]})
    write(tmp_path / "coverage.json", {"plan_sha256": digest(plan), "requests": accepted, "new_source_ids": new})
    write(tmp_path / "supply-review.json", {"plan_sha256": digest(plan), "observations": supply})
    write(cross.parent / "packet.json", packet)
    intake_hash = write(cross / "intake.json", {"source_packet_sha256": digest(packet)})
    candidates = [
        {"id": f"g{i}", "name": row["summary"], "decision": "HOLD",
         "references": [{"source_id": row["id"], "role": row["role"]}],
         "reviewed_evidence": [e for e in packet["evidence"] if e["document_id"] == row["id"]]}
        for i, row in enumerate(plan["seed_records"] + [r for r in packet["records"] if r["id"] in new])
    ]
    analysis_hash = write(cross / "v2/result.json", {"candidates": candidates})
    write(cross / "result.json", {"status": "REVIEW_COMPLETE"})
    write(cross / "assessment.json", {"status": "REVIEW_QUEUE", "candidates": candidates,
                                       "input_sha256": {"intake": intake_hash, "analysis": analysis_hash}})
    return plan, packet, analysis_hash


@pytest.mark.parametrize("name", ["transit", "testing"])
@pytest.mark.parametrize("error", [TimeoutExpired("review", 1), FileNotFoundError("model launcher")])
def test_market_reports_same_need_without_changing_same_task_counts(tmp_path, name, error):
    case = FIXTURES[name]
    plan, packet, analysis_hash = _saved_run(tmp_path, case, covered=name == "testing")
    result = domestic_followup.market_from_run(tmp_path, plan, tmp_path / "supply-review.json",
                                              need_call=_answer(case["expected_same_need_ids"]))
    baseline = case["baseline"]
    assert result["v2_decision"] == baseline["v2_decision"]
    assert result["matched_new_demand_ids"] == baseline["matched_new_demand_ids"]
    assert result["market"]["status"] == baseline["market_status"]
    assert domestic_followup.rotation_reason(result) == "NO_SAME_TASK_CASES"
    recurrence = result["need_recurrence"]
    assert recurrence["same_need_source_ids"] == case["expected_same_need_ids"]
    assert recurrence["independent_same_need_source_ids"] == case["expected_independent_ids"]
    assert recurrence["input_sha256"] == {
        "plan": digest(plan), "packet": digest(packet), "analysis": analysis_hash,
    }

    def unavailable(*args):
        raise error

    failed = domestic_followup.market_from_run(
        tmp_path, plan, tmp_path / "supply-review.json", need_call=unavailable,
    )
    assert failed["need_recurrence"]["status"] == "UNAVAILABLE"
    assert {key: value for key, value in failed.items() if key != "need_recurrence"} == {
        key: value for key, value in result.items() if key != "need_recurrence"
    }


def test_market_leaves_ambiguous_seed_scope_unavailable(tmp_path):
    plan, _, _ = _saved_run(tmp_path, FIXTURES["testing"])
    report_path = tmp_path / "v2-run/v2/assessment.json"
    report = json.loads(report_path.read_text())
    anchor = report["candidates"][0]["references"]
    report["candidates"][1]["references"].extend(anchor)
    report_path.write_text(json.dumps(report))
    result = domestic_followup.market_from_run(tmp_path, plan, tmp_path / "supply-review.json",
                                              need_call=lambda *args: pytest.fail("Ambiguous seed"))
    assert result["status"] == "AMBIGUOUS_SEED_SCOPE"
    assert result["need_recurrence"]["status"] == "UNAVAILABLE"
    assert domestic_followup.rotation_reason(result) == "NEEDS_SCOPE_REVIEW"


def test_model_schema_declares_types_for_native_structured_output():
    plan, packet = _run_input(FIXTURES["testing"])

    def check_schema(stage, inputs, prompt, schema):
        pending = [schema]
        while pending:
            node = pending.pop()
            assert "type" in node
            pending.extend(node.get("properties", {}).values())
            if "items" in node:
                pending.append(node["items"])
        return _answer([])(stage, inputs, prompt, schema)

    assert _review(plan, packet, call=check_schema)["status"] == "COMPLETE"


def test_later_evidence_can_merge_apparently_independent_cases():
    case = FIXTURES["testing"]
    plan, packet = _run_input(case)
    [same] = case["expected_same_need_ids"]
    seed_evidence = next(row for row in packet["evidence"] if row["document_id"] == case["seed_id"])
    new_evidence = next(row for row in packet["evidence"] if row["document_id"] == same)
    bridge = "통화를 못 받은 테스터가 나가면서 비공개 테스트를 처음부터 다시 진행했어요."
    packet["records"].append({
        **plan["seed_records"][0], "id": "zz-bridge", "summary": bridge,
        "url": "https://example.org/bridge",
    })
    packet["evidence"].append({
        **new_evidence, "document_id": "zz-bridge", "author_hash": seed_evidence["author_hash"],
        "quote": bridge,
    })
    result = _review(plan, packet, call=_answer([same, "zz-bridge"]))
    assert result["same_need_source_ids"] == [same, "zz-bridge"]
    assert result["independent_same_need_source_ids"] == []


def test_verified_intake_retains_recorded_thread_and_event_keys():
    from datetime import date

    plan = domestic_followup.build_search_plan(date(2026, 12, 8))
    hit = {
        **FIXTURES["transit"]["records"][0], "access": "ORIGINAL", "event_key": "wallet-incident",
        "thread_key": "forum-post-1",
    }
    data = {"request_id": "web-need", "method": "DIRECT_BROWSER", "status": "COMPLETE",
            "search_url": "https://example.org/search", "hits": [hit]}
    packet, _ = domestic_followup.prepare_observations(plan, [data])
    [verified] = packet["records"]
    assert verified["thread_key"] == "forum-post-1"
    assert verified["event_key"] == "wallet-incident"


def test_followup_counts_two_reviews_of_one_app_as_one_source():
    case = FIXTURES["testing"]
    plan, packet = _run_input(case)
    [seed] = plan["seed_records"]
    [matched] = case["expected_same_need_ids"]
    new = next(row for row in packet["records"] if row["id"] == matched)
    seed["url"] = "https://apps.apple.com/kr/app/notes/id6464237904?reviewId=101"
    new["url"] = "https://apps.apple.com/kr/app/id6464237904?reviewId=102"
    assert all(row["role"] == "user" for row in (seed, new))
    plan["seen_source_urls"] = [seed["url"]]
    for row in packet["evidence"]:
        if row["document_id"] in {seed["id"], matched}:
            row["source_url"] = seed["url"] if row["document_id"] == seed["id"] else new["url"]
    result = _review(plan, packet, call=_answer([matched]))
    assert result["same_need_source_ids"] == [matched]
    assert result["independent_same_need_source_ids"] == []

    new["url"] = "https://okky.kr/articles/1234"
    for row in packet["evidence"]:
        if row["document_id"] == matched:
            row["source_url"] = new["url"]
    result = _review(plan, packet, call=_answer([matched]))
    assert result["independent_same_need_source_ids"] == [matched]
