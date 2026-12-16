import json

import pytest

from src.extraction import domestic_web_search_cli, economic_signals_v7


def test_domestic_pilot_compares_the_same_surfaces(tmp_path):
    plans = {}
    for profile in ("baseline", "everyday"):
        path = tmp_path / profile
        assert domestic_web_search_cli.main([
            "plan", "--as-of", "2026-12-16", "--profile", profile,
            "--request-limit", "6", "--out-dir", str(path),
        ]) == 0
        plans[profile] = json.loads((path / "search-plan.json").read_text())
    baseline, everyday = plans.values()
    assert baseline["window"] == everyday["window"] == ["2026-09-18", "2026-12-16"]
    assert len(baseline["requests"]) == len(everyday["requests"]) == 6
    assert [(row["id"], row["surface"]) for row in baseline["requests"]] == [
        (row["id"], row["surface"]) for row in everyday["requests"]
    ]
    for surface in ("WEB", "NAVER_CAFE", "NAVER_KIN", "APP_REVIEW"):
        queries = [row["query"] for row in everyday["requests"] if row["surface"] == surface]
        assert any("있으면 좋" in query or "있었으면" in query for query in queries)


def _saved_packet():
    rows = [
        ("first", "101", "2026-09-18", "mira"),
        ("reply", "101/2", "2026-09-19", "jo"),
        ("same-author", "102", "2026-10-01", "MiRa"),
        ("repost", "104", "2026-10-15", "lee"),
        ("independent", "103", "2026-12-16", "park"),
        ("unknown-author", "207", "2026-11-01", None),
        ("old", "201", "2026-09-17", "a"),
        ("future", "202", "2026-12-17", "b"),
        ("undated", "203", None, "c"),
        ("alias", "101/1", "2026-09-18", "mira"),
    ]
    phrase = "I want to export selected Studio objects in a single list."
    records = [
        {"id": key, "url": f"https://devforum.roblox.com/t/example/{post}", "role": "user",
         "published_date": day, "summary": f"{phrase} Scenario {key}.",
         "reviewed_problem_quote": f"{phrase} Scenario {key}.", "author_id": author}
        for key, post, day, author in rows
    ]
    records[0]["event_key"] = records[3]["event_key"] = "original-report"
    records += [
        {"id": "outside", "url": "https://cafe.naver.com/example", "role": "user",
         "published_date": "2026-12-16", "summary": phrase},
        {"id": "official", "url": "https://create.roblox.com/docs/studio",
         "role": "alternative", "published_date": "2026-08-01", "summary": "Studio includes editing tools."},
    ]
    return {"as_of": "2026-12-16", "market": "roblox", "reviewer": "fixture source review", "records": records}


def _saved_same_task_model(stage, items, _prompt, _schema):
    if stage == "tasks":
        return {"document_id": stage, "records": [
            {"source_id": row["id"], "tasks": [
                {"description": row["summary"], "field": "summary", "evidence": row["summary"]}
            ]} for row in items
        ]}
    if stage == "grouping-scope":
        return {"document_id": stage, "rows": [
            {"id": row["id"], "operation": "Export selected objects", "deliverable": "Object list",
             "requirements": [], "case_conditions": []} for row in items
        ]}
    if stage == "groups":
        return {"document_id": stage, "groups": [
            {"name": "Studio object list", "members": [row["id"] for row in items],
             "delivery_mode": "ONLINE_POSSIBLE", "delivery_reason": "Studio plugin"}
        ]}
    if stage == "economics":
        return {"document_id": stage, "rows": [
            {"document_id": row["id"], **dict.fromkeys(
                economic_signals_v7.DIMENSIONS, {"state": "unknown", "quote": None, "reference": None}
            )} for row in items
        ]}
    if stage == "gaps":
        return {"document_id": stage, "rows": [
            {"id": row["id"], "state": "UNKNOWN", "problem_quote": None, "followup_quote": None}
            for row in items
        ]}
    if stage == "families":
        return {"document_id": stage, "families": [
            {"name": row["name"], "members": [row["id"]], "reason": "Single task"} for row in items
        ]}
    if stage == "alternatives":
        return {"document_id": stage, "rows": [
            {"alternative_task_id": row["id"], "matches": [], "reason": "Different workflow"}
            for row in items["alternatives"]
        ]}
    raise AssertionError(stage)


def test_roblox_saved_records_reach_existing_v2_with_reviewed_independence(tmp_path):
    from src.extraction import roblox_discovery

    saved = tmp_path / "sources.json"
    saved.write_text(json.dumps(_saved_packet()))
    root = tmp_path / "roblox"
    receipt = roblox_discovery.run(json.loads(saved.read_text()), root, call=_saved_same_task_model)
    assert receipt["status"] == "REVIEW_COMPLETE", receipt
    coverage = json.loads((root / "roblox-coverage.json").read_text())
    assert coverage["window"] == ["2026-09-18", "2026-12-16"]
    assert coverage["excluded"] == {
        "old": "OUT_OF_WINDOW", "future": "OUT_OF_WINDOW", "undated": "DATE_UNKNOWN",
        "alias": "DUPLICATE_POST", "outside": "OUTSIDE_ROBLOX_MARKET",
    }
    intake = json.loads((root / "v2-run" / "intake.json").read_text())
    assert {row["id"] for row in intake["records"]} == {
        "first", "reply", "same-author", "repost", "independent", "unknown-author", "official",
    }
    assessment = json.loads((root / "v2-run" / "assessment.json").read_text())
    [candidate] = assessment["candidates"]
    assert candidate["recurrence"]["verified_independent_author_count"] == 4
    assert candidate["recurrence"]["verified_independent_group_count"] == 2
    assert candidate["recurrence"]["reviewed_recent_case_count"] == 5
    assert candidate["decision"] == "HOLD"


def test_roblox_rejects_a_review_quote_absent_from_the_saved_original():
    from src.extraction import roblox_discovery

    packet = _saved_packet()
    packet["records"][0]["reviewed_problem_quote"] = "A quote that is absent."
    with pytest.raises(ValueError, match="quote"):
        roblox_discovery.prepare(packet)
