import json
from datetime import date

import pytest

from src.extraction import domestic_batch as batch
from src.extraction import domestic_web_search_cli as cli
from src.source_spike.fresh_integrated_discovery import canonical, digest


def test_batch_isolates_search_failures_and_excludes_used_anchors(tmp_path, monkeypatch):
    root = tmp_path / "batch"
    day = date(2026, 12, 16)
    urls = [f"https://cafe.naver.com/example/{i}" for i in range(5)]

    def plan(seed, as_of, *, batch_history):
        i = len(batch_history["attempts"])
        assert batch_history["reviewed_source_urls"] == urls[:i]
        assert as_of == day
        return {"selected": {"candidate_id": str(i), "need": f"need {i}"},
                "seed_records": [{"url": urls[i]}], "seen_source_urls": urls}

    def search(plan, *, seen_urls):
        assert seen_urls == set(map(canonical, urls))
        if plan["selected"]["candidate_id"] == "1":
            raise OSError("search failed")
        return []

    def assess(directory, plan, files, *args):
        assert json.loads(files[0].read_text())["plan_sha256"] == digest(plan)
        (directory / "coverage.json").write_text('{"new_source_ids":[]}')
        target = directory / "v2-run/v2"
        target.mkdir(parents=True)
        (target / "assessment.json").write_text('{"candidates":[]}')
        return {"coverage_status": "COMPLETE", "status": "REVIEW_COMPLETE"}

    def market(directory, plan, path):
        assert json.loads(path.read_text()) == {"plan_sha256": digest(plan), "observations": []}
        return {"status": "AMBIGUOUS_SEED_SCOPE", "matched_new_demand_ids": [],
                "independent_new_demand_ids": [], "seed_source_ids": ["seed"],
                "need_recurrence": {"status": "UNAVAILABLE", "same_need_source_ids": [],
                                    "independent_same_need_source_ids": []},
                "market": None}

    monkeypatch.setattr(batch.follow, "plan_from_run", plan)
    monkeypatch.setattr(batch.follow, "market_from_run", market)
    monkeypatch.setattr(cli, "search_web", search)
    monkeypatch.setattr(cli, "_assess", assess)
    args = ["batch", "--seed-run", str(tmp_path), "--out-dir", str(root), "--as-of", day.isoformat()]
    assert cli.main(args) == 1
    report = json.loads((root / "batch.json").read_text())
    assert report["status"] == "PARTIAL"
    assert [row["candidate"] for row in report["candidates"]] == list("01234")
    assert report["candidates"][1]["stage"] == "search"
    assert report["candidates"][4]["market"] == "UNKNOWN"
    assert report["candidates"][4]["independent"] == []
    with pytest.raises(SystemExit):
        cli.main(args)


def test_batch_exhaustion_does_not_repeat_a_candidate(tmp_path, monkeypatch):
    def exhausted(*args, **kwargs):
        raise batch.follow.CandidatePoolExhausted()
    monkeypatch.setattr(batch.follow, "plan_from_run", exhausted)
    result = batch.run_batch(tmp_path, tmp_path / "out", date.today(), 10, search=None, assess=None)
    assert result["status"] == "PARTIAL"
    assert result["stop_reason"] == "EXHAUSTED"
    assert not result["candidates"]


@pytest.mark.parametrize("count", [4, 11])
def test_batch_limit(tmp_path, count):
    with pytest.raises(ValueError):
        batch.run_batch(tmp_path, tmp_path / "out", date.today(), count, search=None, assess=None)


def test_comparison_does_not_treat_related_failure_as_independent_gap(tmp_path):
    path = tmp_path / "v2-run/v2"
    path.mkdir(parents=True)
    group = {"id": "one", "name": "요청", "decision": "HOLD", "recurrence": {},
             "solution": {"verified_gap_count": 0},
             "references": [{"source_id": "seed", "gap": "UNKNOWN"},
                            {"source_id": "second", "gap": "PERSISTING"}]}
    other = {**group, "id": "two", "references": [{"source_id": "third", "gap": "PERSISTING"}]}
    (path / "assessment.json").write_text(json.dumps({"candidates": [group, other]}))
    row = batch.comparison(tmp_path, {"seed_source_ids": ["seed"], "need_recurrence": {
        "same_need_source_ids": ["second"], "independent_same_need_source_ids": []}})
    assert row["same_need"] == ["second"]
    assert not row["independent_same_need"]
    [selected] = row["seed_groups"]
    assert selected["persisting_source_ids"] == ["second"]
    assert selected["solution"]["verified_gap_count"] == 0
    assert row["supply_review"] == "NOT_REVIEWED"


def test_completed_batch_keeps_verified_and_unverified_signals_separate(monkeypatch, tmp_path):
    def plan(seed, as_of, *, batch_history):
        i = len(batch_history["attempts"])
        url = f"https://cafe.naver.com/test/{i}"
        return {"selected": {"candidate_id": str(i), "need": f"need {i}"},
                "seed_records": [{"url": url}], "seen_source_urls": [url]}

    def assess(root, *args):
        (root / "coverage.json").write_text('{"new_source_ids":["new"]}')
        path = root / "v2-run/v2"
        path.mkdir(parents=True)
        group = {"id": "one", "name": "요청", "decision": "HOLD", "recurrence": {},
                 "solution": {"verified_gap_count": 0},
                 "references": [{"source_id": "seed"}, {"source_id": "new", "gap": "PERSISTING"}]}
        (path / "assessment.json").write_text(json.dumps({"candidates": [group]}))
        return {"coverage_status": "COMPLETE", "status": "REVIEW_COMPLETE"}

    def market(*args):
        return {"status": "ASSESSED", "seed_source_ids": ["seed"],
                "matched_new_demand_ids": ["new"], "independent_new_demand_ids": [],
                "need_recurrence": {"status": "COMPLETE", "same_need_source_ids": ["new"],
                                    "independent_same_need_source_ids": []},
                "market": {"status": "UNKNOWN"}}

    monkeypatch.setattr(batch.follow, "plan_from_run", plan)
    monkeypatch.setattr(batch.follow, "market_from_run", market)
    root = tmp_path / "out"
    report = batch.run_batch(tmp_path, root, date.today(), 5, search=lambda *a, **kw: [], assess=assess)
    assert report["status"] == "COMPLETE"
    assert len(report["candidates"]) == 5
    for row in report["candidates"]:
        assert row["same_task"] == row["same_need"] == ["new"]
        assert not row["independent"] and row["market"] == "UNKNOWN"
        assert (root / row["directory"] / "batch-market.json").exists()
        assert not (root / row["directory"] / "market-followup.json").exists()


def test_scoped_comparison_uses_only_verbatim_selected_task(tmp_path, monkeypatch):
    root = tmp_path / "v2-run"
    root.mkdir()
    quote = "단어와 뜻을 번갈아 듣기"
    original = {"id": "s", "summary": "단어 가리기와 " + quote, "context": "단어 가리기",
                "followup": "목록 위치 유지"}
    packet = {"records": [original, {"id": "n", "summary": "다른 사례"}]}
    (root / "packet.json").write_text(json.dumps(packet))
    plan = {"seed_analysis_sha256": "abc", "selected": {"candidate_id": "a", "need": "듣기"},
            "seed_records": [original]}
    ref = {"source_id": "s", "evidence": quote}
    report = {"input_sha256": {"analysis": "abc"}, "candidates": [
        {"id": "a", "name": "듣기", "references": [ref]}]}
    monkeypatch.setattr(batch.follow.cross_source_discovery, "completed_run_inputs", lambda p: (None, None, report))

    def compare(plan, focused, same, related, **kwargs):
        assert focused["records"][0] == {"id": "s", "summary": quote, "context": "", "followup": ""}
        assert focused["records"][1] == packet["records"][1]
        return {"status": "COMPLETE", "same_need_source_ids": []}

    monkeypatch.setattr(batch.follow, "review_repeated_need", compare)
    assert batch.scoped_recurrence(tmp_path, tmp_path, plan)["status"] == "COMPLETE"
    assert json.loads((root / "packet.json").read_text()) == packet
    ref["evidence"] = "원문에 없는 요구"
    assert batch.scoped_recurrence(tmp_path, tmp_path, plan)["status"] == "UNAVAILABLE"
    plan["seed_analysis_sha256"] = "xyz"
    with pytest.raises(ValueError, match="mismatch"):
        batch.scoped_recurrence(tmp_path, tmp_path, plan)
