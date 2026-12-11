from datetime import date
import json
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


def test_reviewed_browser_sources_reach_market_gap(tmp_path, monkeypatch):
    from src.extraction import cross_source_discovery, market_gap_research
    from test_candidate_assessment import candidate, evidence

    run_dir = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir)])
    plan = json.loads((run_dir / "search-plan.json").read_text())
    hits = [{"id": f"user-{idx}", "url": f"https://cafe.naver.com/market/{idx}", "role": "user",
             "published_date": "2026-11-24", "summary": f"기존 도구에서 정산 오류를 분류할 수 없습니다. 사례 {idx}",
             "access": "ORIGINAL"} for idx in (1, 2)]
    observed = tmp_path / "browser.json"
    observed.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [
        {"request_id": "naver-cafe", "method": "DIRECT_BROWSER", "status": "COMPLETE",
         "search_url": "https://search.naver.com/search.naver?ssc=tab.cafe.all", "hits": hits},
    ]}))
    review = tmp_path / "review.json"
    review.write_text(json.dumps({
        "plan_sha256": digest(plan), "reviewer": "원문 검토",
        "evidence": [evidence(row, "problem", row["summary"]) for row in hits],
    }))

    def execute(root, records, receipt, *args, **kwargs):
        card = candidate(records)
        analysis = {**receipt, "status": "REPLAY_COMPLETE", "documents": len(records), "candidates": [card]}
        root.mkdir()
        (root / "result.json").write_text(json.dumps(analysis))
        return analysis

    monkeypatch.setattr(cross_source_discovery.v2, "execute", execute)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(observed),
                     "--source-review", str(review)]) == 0
    cross = run_dir / "v2-run/v2"
    report = json.loads((cross / "assessment.json").read_text())
    analysis = json.loads((cross / "v2/result.json").read_text())
    requests = market_gap_research.plan_supply_search(analysis, report)
    assert requests[0]["verified_independent_demand"] is True
    assert report["candidates"][0]["decision"] == "HOLD"
    base = {"market_id": requests[0]["market_id"], "state": "VERIFIED", "scope_match": "SAME",
            "alternative_key": "spreadsheet"}
    observations = [
        {**base, "purpose": "PRODUCT", "url": "https://example.org/offer", "outcome": "PARTIAL_COVERAGE",
         "evidence_kind": "OFFER", "quote": "정산 차이를 표시합니다."},
        {**base, "purpose": "WORKAROUND", "url": "https://example.org/usage", "outcome": "RESIDUAL_NEED",
         "evidence_kind": "USAGE_REPORT", "quote": "사용해 보니 오류 사유를 분류할 수 없었습니다.",
         "remaining_outcome": "정산 오류 분류"},
    ]
    [market] = market_gap_research.evaluate_market_gaps(requests, observations)
    assert market["status"] == "GAP_CANDIDATE"


def test_assess_confirms_indexed_public_posts_before_v2(tmp_path, monkeypatch):
    run_dir = tmp_path / "run"
    assert cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir)]) == 0
    plan = json.loads((run_dir / "search-plan.json").read_text())
    samsung = "https://community.samsung.com/kr/conversations/good-lock/thread/6b05b600178d88c35451798a"
    missing_date = "https://okky.kr/articles/101"
    failed = "https://okky.kr/articles/102"
    old = "https://okky.kr/articles/103"
    reviewed = "https://kin.naver.com/qna/detail.naver?dirId=511&docId=100"
    unknown = "https://example.org/post"
    urls = {"samsung": samsung, "missing-date": missing_date, "failed": failed,
            "old": old, "indexed-question": reviewed, "unsupported": unknown}
    capture = tmp_path / "observed.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [
        {"request_id": "web-need", "method": "WEB_INDEX", "search_url": None,
         "status": "COMPLETE", "hits": [
             {"id": key, "url": url, "access": "EXCERPT", "published_date": "2026-11-30",
              "summary": "검색 결과의 발췌"} for key, url in urls.items()]},
        {"request_id": "naver-kin", "method": "DIRECT_BROWSER",
         "search_url": "https://search.naver.com/search.naver?where=kin",
         "status": "COMPLETE", "hits": [
             {"id": "reviewed-question", "url": reviewed, "access": "ORIGINAL",
              "published_date": "2026-11-12", "role": "user", "summary": "검토한 질문"}]},
    ]}))
    body = "다른 사람에게 사진을 보여줄 때 갤러리 한 장만 공유하고 싶습니다."
    pages = {
        samsung: '<meta property="article:published_time" content="2026-11-24T16:06:24.402Z">'
                 f'<div class="contentBodyContainer_ab12"><div class="text content_ab12">{body}</div></div>'
                 '<div class="content_ab12">댓글은 원문이 아닙니다.</div>',
        missing_date: '<div class="okky-readable-body">작성일이 없는 게시글</div>',
        old: '<meta property="article:published_time" content="2026-08-11T10:00:00+09:00">'
             '<div class="okky-readable-body">기간이 지난 게시글</div>',
        reviewed: '<div class="questionDetail">검토한 질문</div>'
                  '<span class="infoItem">작성일 2026.11.12</span>',
    }

    def fetch(url):
        if url == failed:
            raise TimeoutError()
        return pages[url]

    received = {}

    def v2(_as_of, _target, packet, *, lookback_days):
        received.update({row["id"]: row for row in json.loads(packet.read_text())["records"]})
        return {"status": "REVIEW_COMPLETE"}

    monkeypatch.setattr(cli, "capture_original_html", fetch)
    monkeypatch.setattr(cli.domestic_discovery, "run", v2)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(capture)]) == 0
    assert set(received) == {"samsung", "reviewed-question"}
    assert received["samsung"]["summary"] == body
    assert received["samsung"]["published_date"] == "2026-11-25"
    assert received["samsung"]["role"] == "user"
    coverage = json.loads((run_dir / "coverage.json").read_text())["requests"]["web-need"]
    assert {hit["id"]: hit["reason"] for hit in coverage["hits"]} == {
        "samsung": None, "missing-date": "DATE_UNKNOWN", "failed": "FETCH_FAILED",
        "old": "OUT_OF_WINDOW", "indexed-question": "DUPLICATE",
        "unsupported": "UNSUPPORTED_ORIGINAL_URL",
    }


def test_app_listing_supplies_dated_review_documents_without_inflating_sources(tmp_path, monkeypatch):
    from src.extraction import candidate_assessment, cross_source_discovery
    from test_candidate_assessment import candidate, evidence

    run = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run)])
    plan = json.loads((run / "search-plan.json").read_text())
    apple = "https://apps.apple.com/kr/app/notes/id6464237904?see-all=reviews"
    google = "https://play.google.com/store/apps/details?id=kr.example.notes&hl=ko&gl=KR"
    capture = tmp_path / "observations.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [{
        "request_id": "app-review", "method": "WEB_INDEX", "search_url": None, "status": "COMPLETE",
        "hits": [{"id": str(i), "url": url, "access": "EXCERPT"} for i, url in enumerate((apple, google))],
    }]}))

    def apple_card(review_id, timestamp, body):
        return (f'<div class="container" aria-labelledby="review-{review_id}-title">'
                f'<time class="date" datetime="{timestamp}"></time>'
                f'<p data-testid="truncate-text">{body}</p></div>')

    first = apple_card("111", "2026-11-12T17:00:00Z", "필기에서 특수문자를 잘못 인식합니다.")
    pages = {apple: first + first
             + apple_card("222", "2026-11-13T02:00:00Z", "필기에서 화살표를 잘못 인식합니다.")
             + apple_card("333", "", "작성일을 알 수 없는 리뷰")
             + apple_card("444", "2026-04-01T10:00:00Z", "기간이 지난 리뷰"),
             google: '<div class="EGFGHd"><header class="c1bOId"'
                     ' data-review-id="03c45b1f-aaab-4fa9-9a09-7e07c8ba67e4">'
                     '<span class="bp9Aid">2026년 11월 14일</span></header>'
                     '<div class="h3YV2d">기호를 다른 글자로 바꿉니다.</div></div>'}

    def assess(as_of, _target, packet, *, lookback_days):
        _, records, _, _ = cross_source_discovery.prepare(json.loads(packet.read_text()))
        assert len(records) == 3
        assert sorted(row["published_date"] for row in records) == ["2026-11-13", "2026-11-13", "2026-11-14"]
        assert len({row["url"] for row in records}) == 3
        assert {row["summary"] for row in records} == {
            "필기에서 특수문자를 잘못 인식합니다.", "필기에서 화살표를 잘못 인식합니다.", "기호를 다른 글자로 바꿉니다.",
        }
        reviewed = [evidence(row, "problem", row["summary"]) for row in records]
        result = candidate_assessment.assess_candidate(
            candidate(records), {row["id"]: row for row in records}, as_of, {"evidence": reviewed})
        assert result["recurrence"]["recent_source_count"] == 2
        assert result["recurrence"]["reviewed_recent_case_count"] == 2
        assert result["recurrence"]["verified_independent_group_count"] == 2
        return {"status": "REVIEW_COMPLETE"}

    monkeypatch.setattr(cli, "capture_original_html", pages.__getitem__)
    monkeypatch.setattr(cli.domestic_discovery, "run", assess)
    assert cli.main(["assess", "--run-dir", str(run), "--observations", str(capture)]) == 0
