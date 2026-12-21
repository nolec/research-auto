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


def test_repeat_run_skips_seen_original_before_refresh_and_selects_next_candidate(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    old = archive / "domestic-old"
    old.mkdir(parents=True)
    (old / "reviewed-packet.json").write_text(json.dumps({"records": [
        {"id": "older", "url": "https://kin.naver.com/qna/detail.naver?docId=11"},
    ]}))
    (old / "assessment.json").write_text(json.dumps({"status": "REVIEW_QUEUE", "candidates": [
        {"id": "old-case", "name": "계약서 PDF 빈 서명 필드 검출"},
        {"id": "old-exact", "name": "인쇄물 해상도 검사"},
    ]}, ensure_ascii=False))
    run_dir = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir), "--history-dir", str(archive)])
    plan = json.loads((run_dir / "search-plan.json").read_text())
    hits = [
        {"id": key, "url": f"https://kin.naver.com/qna/detail.naver?dirId=1&docId={doc}",
         "access": "ORIGINAL", "published_date": "2026-11-11", "summary": "서명 칸 확인을 요청합니다.",
         "role": "user"}
        for key, doc in [("repeat-url", 11), ("new-url", 12)]
    ]
    capture = tmp_path / "browser.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [
        {"request_id": "naver-kin", "method": "DIRECT_BROWSER", "status": "COMPLETE",
         "search_url": "https://search.naver.com/search.naver?where=kin", "hits": hits},
    ]}))

    def refresh(self, hit):
        assert hit["id"] == "new-url"
        return hit

    def run(as_of, target, packet, *, lookback_days):
        assert [row["id"] for row in json.loads(packet.read_text())["records"]] == ["new-url"]
        assessment = target / "v2" / "assessment.json"
        assessment.parent.mkdir(parents=True)
        assessment.write_text(json.dumps({"candidates": [
            {"id": "repeat-scope", "name": "PDF 계약 문서의 비어 있는 서명란 찾기", "decision": "HOLD"},
            {"id": "repeat-name", "name": "인쇄물 해상도 검사", "decision": "HOLD"},
            {"id": "next", "name": "계약서 서명란을 전자서명 필드로 변환", "decision": "HOLD"},
        ]}))
        return {"status": "REVIEW_COMPLETE"}

    def compare(stage, items, prompt, schema):
        assert stage == "domestic-seen-candidates"
        assert [row["id"] for row in items["current"]] == ["repeat-scope", "next"]
        prior = next(row for row in items["previous"] if row["name"] == "계약서 PDF 빈 서명 필드 검출")
        return {"document_id": stage, "matches": [
            {"current_id": "repeat-scope", "previous_id": prior["id"], "reason": "같은 빈 서명란을 찾습니다."},
        ]}

    monkeypatch.setattr(cli.OriginalCapture, "refresh", refresh)
    monkeypatch.setattr(cli.domestic_discovery, "run", run)
    monkeypatch.setattr(cli, "_compare_candidates", compare)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(capture)]) == 0
    coverage = json.loads((run_dir / "coverage.json").read_text())
    assert coverage["requests"]["naver-kin"]["hits"][0]["reason"] == "SEEN_IN_PREVIOUS_RUN"
    selection = json.loads((run_dir / "candidate-selection.json").read_text())
    assert selection["next_candidate"]["id"] == "next"
    assert {row["id"]: row["method"] for row in selection["excluded"]} == {
        "repeat-scope": "SAME_WORK", "repeat-name": "SAME_NAME",
    }
    assert not (old / "candidate-selection.json").exists()


def test_index_search_retries_when_only_seen_originals_are_returned(monkeypatch):
    plan = build_search_plan(AS_OF)
    plan["requests"] = plan["requests"][:1]
    old = "https://okky.kr/articles/11"
    new = "https://okky.kr/articles/12"
    calls = []

    def searched(command, **kwargs):
        payload = json.loads(command[-1].split("\n")[-1])
        calls.append(payload)
        url = old if len(calls) == 1 else new
        events = [
            {"type": "item.completed", "item": {"type": "web_search",
              "action": {"type": "search", "query": f"작업 불편 {len(calls)}"}}},
            {"type": "item.completed", "item": {"type": "agent_message",
              "text": json.dumps({"results": [{"url": url}]})}},
        ]
        return CompletedProcess(command, 0, stdout="\n".join(map(json.dumps, events)), stderr="")

    monkeypatch.setattr(cli.subprocess, "run", searched)
    [row] = cli.run_index_search(plan, seen_urls={("okky.kr", "/articles/11")})
    assert calls[1]["excluded_urls"] == [old]
    assert [hit["url"] for hit in row["hits"]] == [new]
    assert [hit["url"] for hit in row["excluded_hits"]] == [old]
    assert row["search_queries"] == ["작업 불편 1", "작업 불편 2"]


def test_legacy_history_and_previous_run_snapshot_are_reused(tmp_path):
    from src.extraction.domestic_discovery_history import snapshot

    old = tmp_path / "domestic-older"
    old.mkdir()
    (old / "exclusion-history.json").write_text(json.dumps({
        "history": {"reviewed_source_urls": ["https://okky.kr/articles/12?from=search"],
                    "attempts": [{"need": "서명란 검수"}]},
        "original_url_receipts": {"https://okky.kr/articles/13": ["run"]},
    }))
    (old / "broad").mkdir()
    (old / "broad/exclusion-history.json").write_text(json.dumps({
        "prior_source_urls": ["https://okky.kr/articles/14?from=search"],
        "previous_need_names": ["서명 날짜 정렬"],
    }))
    (old / "web-observations.json").write_text(json.dumps({"observations": [
        {"hits": [{"url": "https://okky.kr/articles/15"}]},
    ]}))
    previous = snapshot(tmp_path)
    assert not previous["unreadable"]
    assert {tuple(row["identity"]) for row in previous["normalized_urls"]} == {
        ("okky.kr", f"/articles/{idx}") for idx in range(12, 16)
    }
    assert {row["name"] for row in previous["candidate_names"]} == {"서명란 검수", "서명 날짜 정렬"}
    output = tmp_path / "other-run-name"
    output.mkdir()
    (output / "discovery-history.json").write_text(json.dumps(previous))
    (output / "reviewed-packet.json").write_text(json.dumps({"records": [
        {"url": "https://okky.kr/articles/16"},
    ]}))
    following = snapshot(tmp_path)
    assert ["okky.kr", "/articles/16"] in [row["identity"] for row in following["normalized_urls"]]


def test_assessment_finishes_without_v2_if_all_reviewed_originals_are_seen(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    old = archive / "domestic-old"
    old.mkdir(parents=True)
    url = "https://cafe.naver.com/market/12"
    (old / "reviewed-packet.json").write_text(json.dumps({"records": [{"url": url}]}))
    run_dir = archive / "second-run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir), "--history-dir", str(archive)])
    plan = json.loads((run_dir / "search-plan.json").read_text())
    capture = tmp_path / "browser.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [
        {"request_id": "naver-cafe", "method": "DIRECT_BROWSER", "status": "COMPLETE",
         "search_url": "https://search.naver.com/search.naver?where=article",
         "hits": [{"id": "old", "url": url, "access": "ORIGINAL"}]},
    ]}))
    review = tmp_path / "source-review.json"
    review.write_text(json.dumps({
        "plan_sha256": digest(plan), "reviewer": "source review",
        "evidence": [{"document_id": "old", "kind": "problem", "quote": "Known evidence"}],
    }))

    def unexpected(*args, **kwargs):
        raise AssertionError("V2 received a previously seen original")

    monkeypatch.setattr(cli.domestic_discovery, "run", unexpected)
    assert cli.main(["assess", "--run-dir", str(run_dir), "--observations", str(capture),
                     "--source-review", str(review)]) == 1
    assert json.loads((run_dir / "result.json").read_text())["status"] == "NO_SEED_SOURCES"


def test_failed_candidate_comparison_retries_without_restarting_v2(tmp_path, monkeypatch):
    from src.extraction.domestic_discovery_history import _SCHEMA

    assert _SCHEMA["properties"]["document_id"]["type"] == "string"
    archive = tmp_path / "archive"
    old = archive / "domestic-old"
    old.mkdir(parents=True)
    (old / "assessment.json").write_text(json.dumps({"status": "REVIEW_QUEUE", "candidates": [
        {"name": "캡처 직후 선택한 폴더에 스크린샷 저장"},
    ]}))
    run_dir = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run_dir), "--history-dir", str(archive)])
    old_result = b'{"status":"REVIEW_COMPLETE","selection_status":"INCOMPLETE"}'
    (run_dir / "result.json").write_bytes(old_result)
    review = {"candidates": [
        {"id": "previous", "name": "캡처 직후 선택한 폴더에 스크린샷 저장", "decision": "HOLD"},
        {"id": "new", "name": "퀵패널 밝기 조절 범위 설정", "decision": "HOLD"},
    ]}
    monkeypatch.setattr(cli.cross_source_discovery, "completed_run_inputs",
                        lambda root: (None, None, review))

    def compare(stage, items, prompt, schema):
        assert [row["id"] for row in items["current"]] == ["new"]
        return {"document_id": stage, "matches": []}

    def no_v2(*args, **kwargs):
        raise AssertionError("V2 should not restart during candidate selection")

    monkeypatch.setattr(cli.domestic_discovery, "run", no_v2)
    monkeypatch.setattr(cli, "_compare_candidates", compare)
    assert cli.main(["select", "--run-dir", str(run_dir)]) == 0
    assert json.loads((run_dir / "candidate-selection.json").read_text())["next_candidate"]["id"] == "new"
    assert (run_dir / "result.json").read_bytes() == old_result


def test_preview_proposes_one_retry_per_empty_channel_without_v2(tmp_path, capsys):
    root = tmp_path / "preview"
    root.mkdir()
    plan = build_search_plan(AS_OF, profile="everyday")
    (root / "search-plan.json").write_text(json.dumps(plan))
    url = "https://play.google.com/store/apps/details?id=sample.inventory"
    row = {"request_id": "app-review", "method": "DIRECT_BROWSER", "search_url": url,
           "status": "COMPLETE", "hits": [{"id": "listing", "url": url, "access": "ORIGINAL",
           "role": "user", "market": "domestic", "summary": "앱 안내", "published_date": AS_OF.isoformat()}]}
    path = tmp_path / "input.json"

    def preview(rows):
        path.write_text(json.dumps({"plan_sha256": digest(plan), "observations": rows}))
        assert cli.main(["preview", "--run-dir", str(root), "--observations", str(path)]) == 0
        return json.loads(capsys.readouterr().out)

    report = preview([row])
    assert report["channels"]["APP_REVIEW"]["excluded"] == {"APP_LISTING_ONLY": 1}
    assert report["channels"]["APP_REVIEW"]["originals"] == 0
    assert [r["id"] for r in report["fallback_requests"]] == ["app-review"]
    assert preview([row, dict(row, fallback=True)])["fallback_requests"] == []
    assert list(root.iterdir()) == [root / "search-plan.json"]
