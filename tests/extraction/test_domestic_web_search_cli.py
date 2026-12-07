from datetime import date
import json
from pathlib import Path
from subprocess import CompletedProcess

from src.extraction import domestic_web_search_cli as cli
from src.extraction.domestic_web_discovery import build_search_plan, digest


AS_OF = date(2026, 12, 7)


def test_cli_passes_only_verified_sources_once(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    assert cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir)]) == 0
    plan = json.loads((run_dir / "search-plan.json").read_text())
    rows = [
        {"id": "original", "url": "https://cafe.naver.com/market/12", "role": "user",
         "published_date": "2026-11-11", "summary": "매번 파일을 합쳐 주문을 확인합니다.", "access": "ORIGINAL"},
        {"id": "snippet", "url": "https://cafe.naver.com/market/13", "access": "EXCERPT"},
    ]
    observations = [{"request_id": "naver-cafe", "method": "DIRECT_BROWSER", "status": "COMPLETE",
                     "search_url": "https://search.naver.com/search.naver?ssc=tab.cafe.all", "hits": rows}]
    capture = tmp_path / "observed.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": observations}))
    calls = []

    def run(as_of, target, packet, *, lookback_days):
        calls.append(json.loads(packet.read_text()))
        return {"status": "REVIEW_COMPLETE"}

    monkeypatch.setattr(cli.domestic_discovery, "run", run)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(capture)]) == 0
    assert len(calls) == 1
    assert [row["id"] for row in calls[0]["records"]] == ["original"]
    assert json.loads((run_dir / "result.json").read_text())["coverage_status"] == "PARTIAL"


def test_missing_live_search_evidence_does_not_mark_complete(monkeypatch):
    plan = build_search_plan(AS_OF)
    one_url = "https://example.org/post"
    final = json.dumps({"results": [{"url": one_url}]})
    event = {"type": "item.completed", "item": {"type": "agent_message", "text": final}}

    def no_search(command, **kwargs):
        return CompletedProcess(command, 0, stdout=json.dumps(event), stderr="")

    monkeypatch.setattr(cli.subprocess, "run", no_search)
    observations = cli.run_index_search(plan)
    assert observations
    assert all(row["status"] == "FAILED" and not row["hits"] for row in observations)
    assert "naver-cafe" not in {row["request_id"] for row in observations}


def test_domestic_collection_window_can_expand_without_changing_v2_rules(tmp_path, monkeypatch):
    from src.extraction import candidate_assessment, domestic_discovery

    old = {"id": "old", "url": "https://sellermoim.com/post/21", "role": "user",
           "published_date": "2026-09-08", "summary": "정산 확인을 매일 따로 합니다."}
    path = tmp_path / "packet.json"
    path.write_text(json.dumps({"as_of": AS_OF.isoformat(), "records": [old]}))

    def v2(spec, target):
        assert target == tmp_path / "out" / "v2"
        assert spec["records"] == [old]
        assert not candidate_assessment._recent(old, AS_OF)
        return {"status": "REVIEW_COMPLETE"}

    monkeypatch.setattr(domestic_discovery.cross, "run", v2)
    result = domestic_discovery.run(AS_OF, tmp_path / "out", path, lookback_days=120)
    assert result["seed_sources"] == 1
    assert result["window"] == ["2026-08-10", "2026-12-07"]


def test_assess_with_only_indexed_hits_does_not_call_v2(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir)])
    plan = json.loads((run_dir / "search-plan.json").read_text())
    capture = tmp_path / "observed.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [
        {"request_id": "web-need", "method": "WEB_INDEX", "search_url": "https://example.org/search",
         "status": "COMPLETE", "hits": [
             {"id": "lead", "url": "https://example.org/post", "access": "EXCERPT"}]},
    ]}))

    def unexpected(*args, **kwargs):
        raise AssertionError("V2 received an unverified original")

    monkeypatch.setattr(cli.domestic_discovery, "run", unexpected)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(capture)]) == 1
    result = json.loads((run_dir / "result.json").read_text())
    assert result["coverage_status"] == "NO_VERIFIED_ORIGINALS"
    assert result["status"] == "NO_SEED_SOURCES"


def test_completed_native_search_records_queries_and_keeps_urls_as_leads(monkeypatch):
    plan = build_search_plan(AS_OF)
    events = [
        {"type": "item.started", "item": {"type": "web_search", "action": {"type": "other"}}},
        {"type": "item.completed", "item": {"type": "web_search", "query": "업무 처리 불편",
                                           "action": {"type": "search", "query": "업무 처리 불편"}}},
        {"type": "item.completed", "item": {"type": "agent_message",
                                           "text": '{"results":[{"url":"https://example.org/post"}]}'}},
    ]

    def searched(command, **kwargs):
        return CompletedProcess(command, 0, stdout="\n".join(map(json.dumps, events)), stderr="")

    monkeypatch.setattr(cli.subprocess, "run", searched)
    rows = cli.run_index_search(plan)
    assert all(row["status"] == "COMPLETE" and row["search_queries"] == ["업무 처리 불편"] for row in rows)
    assert all(row["hits"][0]["access"] == "EXCERPT" for row in rows)
    assert all(row["search_url"] is None for row in rows)
