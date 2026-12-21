from datetime import date

import pytest

from src.extraction import domestic_web_search_cli as cli
from src.extraction.domestic_original_capture import OriginalCapture
from src.extraction.domestic_web_discovery import build_search_plan, prepare_observations
from src.source_spike.fresh_integrated_discovery import canonical


@pytest.mark.parametrize("url,body", [
    ("https://www.82cook.com/entiz/read.php?bn=15&num=42",
     '<div class="readRight">작성일 : 2026-11-01</div><div id="articleBody">필요해요</div>'),
    ("https://www.clien.net/service/board/cm_app/123", '<div class="content">필요해요</div>'),
    ("https://www.yugacrew.com/crewtalk/22", '<p class="PostContent_content__a">필요해요</p>'),
])
def test_public_body_excludes_comments(url, body):
    html = '<meta property="article:published_time" content="2026-10-31T19:10:00Z">' + body + "<p>댓글</p>"
    row, reason = OriginalCapture(fetch=lambda url: html).verify_index_hit({"url": url, "id": "post"})
    assert reason is None
    assert row["published_date"] == "2026-11-01"
    assert row["summary"] == "필요해요"


def test_board_pagination_does_not_merge_different_posts():
    base = "https://www.82cook.com/entiz/read.php?bn=15&num="
    assert canonical(base + "1") == canonical(base + "1&page=3")
    assert canonical(base + "1") != canonical(base + "2")


def test_naver_results_reach_packet_only_after_article_check(monkeypatch):
    plan = build_search_plan(date(2026, 12, 16), profile="everyday")
    cafe = "https://cafe.naver.com/club/123"
    kin = "https://kin.naver.com/qna/detail.naver?dirId=1&docId=22"

    def search(url):
        if "tab.cafe" in url:
            return f'<a href="{cafe}?art=private">요약</a><a href="{cafe}">중복</a>'
        return f'<a href="{kin}&amp;answerNo=1">답변</a><a href="{cafe}">다른 채널</a>'

    def article(url):
        if url == cafe:
            return '<div class="ArticleWriterInfo"><span class="date">2026.11.02.</span></div><div class="se-main-container">카페 본문</div>'
        assert url == kin
        return '<span class="infoItem">작성일 2026.11.04</span><div class="questionDetail">질문 본문</div>'

    monkeypatch.setattr(cli, "run_index_search", lambda *args, **kwargs: [])
    rows = cli.search_web(plan, fetch_search=search)
    packet, coverage = prepare_observations(plan, rows, verify_index_records=OriginalCapture(article).verify_index_records)
    assert [row["summary"] for row in packet["records"]] == ["카페 본문", "질문 본문"]
    assert all(row["status"] == "COMPLETE" for row in coverage["requests"].values())
    assert "private" not in str(rows)
    empty, _ = prepare_observations(plan, rows, verify_index_records=OriginalCapture(lambda url: "").verify_index_records)
    assert not empty["records"]


def test_naver_search_rejects_cross_tab_result():
    plan = build_search_plan(date(2026, 12, 16), profile="everyday")
    row = {"request_id": "naver-cafe", "method": "NAVER_SEARCH", "status": "COMPLETE",
           "search_url": "https://search.naver.com/search.naver?ssc=tab.cafe.all",
           "hits": [{"id": "bad", "access": "EXCERPT", "url": "https://kin.naver.com/qna/detail.naver?docId=1"}]}
    with pytest.raises(ValueError, match="original verification"):
        prepare_observations(plan, [row])


def test_kin_recent_answer_does_not_revive_old_question():
    plan = build_search_plan(date(2026, 12, 16), profile="everyday")
    rows = list(cli.search_naver(plan, fetch_search=lambda url:
                '<a href="https://kin.naver.com/qna/detail.naver?docId=1">최근 답변</a>'))
    capture = OriginalCapture(lambda url: '<span class="infoItem">작성일 2005.10.07</span>'
                              '<div class="questionDetail">질문</div><span class="infoItem">작성일 2026.12.01</span>')
    packet, _ = prepare_observations(plan, rows, verify_index_records=capture.verify_index_records)
    assert not packet["records"]
    assert next(iter(capture.sources.values()))["published_date"] == "2005-10-07"


def _focus_plan():
    return {"mode": "FOLLOWUP", "selected": {"need": "단어와 뜻 반복 재생", "naver_query": "단어 뜻"},
            "window": ["2026-09-18", "2026-12-16"],
            "requests": [{"id": "c", "query": "단어 뜻", "surface": "NAVER_CAFE"},
                         {"id": "k", "query": "단어 뜻", "surface": "NAVER_KIN"}]}


def test_followup_previews_exclude_replies_seen_links_and_duplicate_urls():
    def search(url):
        assert "from20260918to20261216" in url
        if "tab.cafe" in url:
            return ('<a class="bx_inner" href="https://cafe.naver.com/a/3">관련 댓글</a>'
                    '<a class="title_link" href="https://cafe.naver.com/a/2">지난 원문</a>'
                    '<a class="title_link" href="https://cafe.naver.com/a/1?art=secret">단어 <b>듣기</b></a>'
                    '<a class="dsc_link" href="https://cafe.naver.com/a/1">뜻도 반복</a>')
        return ('<a data-heatmap-target=".answer" href="https://kin.naver.com/qna/detail.naver?docId=3">정답</a>'
                '<a data-heatmap-target=".question" href="https://kin.naver.com/qna/detail.naver?docId=1">예문 찾기</a>')

    def call(stage, data, *args):
        assert stage == "naver-select"
        assert data["previews"] in ({"0": "단어 듣기 뜻도 반복"}, {"0": "예문 찾기"})
        return {"document_id": stage, "choices": ["0"] if "반복" in data["previews"]["0"] else []}

    cafe, kin = cli.search_naver(_focus_plan(), fetch_search=search, call=call,
                                 seen_urls={canonical("https://cafe.naver.com/a/2")})
    assert cafe["preview_count"] == 1
    assert len(cafe["hits"]) == 1 and cafe["hits"][0]["access"] == "EXCERPT"
    assert "secret" not in str(cafe)
    assert kin["status"] == "COMPLETE" and not kin["hits"]


def test_followup_never_promotes_unknown_id_or_broken_page():
    def call(stage, *args):
        return {"document_id": stage, "choices": ["99"]}

    def search(url):
        if "tab.kin" in url:
            return "<html>blocked</html>"
        return '<a class="title_link" href="https://cafe.naver.com/a/7">제목</a>'

    rows = list(cli.search_naver(_focus_plan(), fetch_search=search, call=call))
    assert all(not row["hits"] and row["status"] == "FAILED" for row in rows)
    assert rows[0]["reason"] == "ValidationError"
    assert rows[1]["reason"] == "NO_RECOGNIZED_PREVIEWS"


def test_search_temporarily_limited_retries_once_without_bypassing_denial(monkeypatch):
    from urllib.error import HTTPError
    from src.extraction import domestic_naver_search as search
    calls = []

    def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            raise HTTPError(url, 429, "limited", {"Retry-After": "5"}, None)
        if url == "blocked":
            raise HTTPError(url, 403, "denied", {}, None)
        return "page"

    waits = []
    monkeypatch.setattr(search, "_read_html", fetch)
    monkeypatch.setattr(search, "sleep", waits.append)
    monkeypatch.setattr(search, "monotonic", lambda: 1)
    monkeypatch.setattr(search, "_next_search", 0)
    assert search._paced_fetch("limited") == "page"
    assert waits == [0, 5]
    with pytest.raises(HTTPError):
        search._paced_fetch("blocked")
    assert calls == ["limited", "limited", "blocked"]


@pytest.mark.parametrize("day,accepted", [("2026.11.03", True), ("2026.09.17", False)])
def test_cafe_search_click_keeps_original_date_and_excludes_snippet(monkeypatch, day, accepted):
    from src.extraction import domestic_original_capture as capture
    url = "https://cafe.naver.com/example/42"
    search_url = "https://search.naver.com/search.naver?ssc=tab.cafe.all&query=test"
    calls = []

    def render(post, *, search_url=None):
        calls.append((post, search_url))
        if not search_url:
            raise capture.CafeRenderError("CAFE_RENDER_FAILED")
        return (f'<div class="ArticleWriterInfo"><span class="date">{day}</span></div>'
                '<div class="se-main-container">확인한 원문</div>')

    monkeypatch.setattr(capture, "_render_cafe", render)
    original = OriginalCapture()
    plan = build_search_plan(date(2026, 12, 16), profile="everyday")
    observation = {"method": "NAVER_SEARCH", "request_id": "naver-cafe", "status": "COMPLETE",
                   "search_url": search_url,
                   "hits": [{"id": "x", "access": "EXCERPT", "url": url, "summary": "검색 요약"}]}
    packet, _ = prepare_observations(plan, [observation], verify_index_records=original.verify_index_records)
    assert calls == [(url, None), (url, search_url)]
    assert original.sources["x"]["capture_method"] == "PUBLIC_SEARCH_CLICK"
    assert [row["summary"] for row in packet["records"]] == (["확인한 원문"] if accepted else [])


def test_click_only_uses_exact_cafe_article_and_checks_popup():
    from unittest.mock import MagicMock
    from src.extraction import domestic_original_capture as capture

    url = "https://cafe.naver.com/club/42"
    query = "https://search.naver.com/search.naver?ssc=tab.cafe.all&query=test"
    page = MagicMock()
    page.url = query
    links = page.locator.return_value
    links.evaluate_all.return_value = [url + "0", "https://cafe.naver.com/other/42"]
    with pytest.raises(capture.CafeRenderError, match="UNVERIFIED_CAFE_SEARCH"):
        capture._open_cafe_result(page, query.replace("search.naver.com", "example.org"), url)
    page.goto.assert_not_called()
    with pytest.raises(capture.CafeRenderError, match="CAFE_LINK_NOT_FOUND"):
        capture._open_cafe_result(page, query, url)
    links.nth.assert_not_called()
    links.evaluate_all.return_value.append(url + "?art=temporary")
    article = page.expect_popup.return_value.__enter__.return_value.value
    article.url = url + "0"
    with pytest.raises(capture.CafeRenderError, match="UNVERIFIED_CAFE_TARGET"):
        capture._open_cafe_result(page, query, url)
    article.url = url + "?art=temporary"
    assert capture._open_cafe_result(page, query, url) is article
    assert links.nth.call_args.args == (2,)
    predicate = article.wait_for_url.call_args.args[0]
    assert not predicate("about:blank") and predicate(article.url)
