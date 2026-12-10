from datetime import date
import json

from src.extraction import cross_source_discovery, domestic_web_search_cli as cli
from src.extraction.domestic_web_discovery import build_search_plan, digest


AS_OF = date(2026, 12, 9)
STORE = "https://prdm.daisomall.co.kr/ms/msb/SCR_MSB_0011?tab=tab2"
HELP = "https://www.daiso.co.kr/cs/qna"
APP = "https://play.google.com/store/apps/details?id=sample.inventory"
POST = "https://okky.kr/articles/100"
KIN = "https://kin.naver.com/qna/detail.naver?dirId=511&docId=100"
STOCK = "품번을 선택하면 매장별 상품 재고를 확인할 수 있습니다."
FEATURE = "장보기 목록에 적은 여러 상품의 재고를 선택한 매장에서 한 번에 확인합니다."


def test_assess_enriches_originals_before_v2_without_promoting_index_hits(tmp_path, monkeypatch):
    run = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run)])
    plan = build_search_plan(AS_OF)
    hits = [
        {"id": "official", "url": STORE, "access": "ORIGINAL", "role": "alternative", "summary": "매장재고"},
        {"id": "app", "url": APP, "access": "ORIGINAL", "role": "alternative", "summary": "장보기 메모"},
        {"id": "post", "url": POST, "access": "ORIGINAL", "role": "user", "summary": "재고를 매번 검색해요."},
        {"id": "question", "url": KIN, "access": "ORIGINAL", "role": "user", "summary": "다른 제품도 알고 싶어요."},
        {"id": "snippet", "url": "https://okky.kr/articles/999", "access": "EXCERPT"},
    ]
    capture = tmp_path / "observations.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [{
        "request_id": "web-need", "method": "DIRECT_BROWSER", "search_url": POST,
        "status": "COMPLETE", "hits": [{**row, "market": "domestic"} for row in hits],
    }]}))
    pages = {
        STORE: "<title>다이소몰</title>",
        HELP: f'<div class="quick-link-item"><a href="{STORE}">바로가기</a><p class="link-desc">{STOCK}</p></div>',
        APP: (f'<div class="bARER">{FEATURE}</div>'
              '<div class="TKjAsc"><div>업데이트 날짜</div><div>2026. 11. 23.</div></div>'),
        KIN: ('<span class="infoItem"><span class="blind">작성일</span>2026.11.12</span>'
              '<div class="questionDetail">다른 제품도 알고 싶어요.</div>'),
        POST: ('<meta property="article:published_time" content="2026-11-19T12:30:35+09:00">'
               '<div class="okky-readable-body"><p>재고를 매번 검색해요.</p><p>상품마다 지점 조회를 반복합니다.</p></div>'),
    }
    urls = []
    received = {}

    def fetch_html(url):
        urls.append(url)
        return pages[url]

    def run_v2(as_of, target, packet, *, lookback_days):
        received.update({row["id"]: row for row in cross_source_discovery.prepare(json.loads(packet.read_text()))[1]})
        return {"status": "REVIEW_COMPLETE"}

    monkeypatch.setattr(cli, "capture_original_html", fetch_html, raising=False)
    monkeypatch.setattr(cli.domestic_discovery, "run", run_v2)
    assert cli.main(["assess", "--run-dir", str(run), "--observations", str(capture)]) == 0
    assert set(received) == {"official", "app", "post", "question"}
    assert set(urls) == {STORE, HELP, APP, POST, KIN}
    assert STOCK in received["official"]["followup"]
    assert FEATURE in received["app"]["followup"]
    assert all(received[key]["kind"] == "public_excerpt" for key in received)
    assert received["app"]["published_date"] is None
    assert received["post"]["published_date"] == "2026-11-19"
    assert received["question"]["published_date"] == "2026-11-12"
    assert "상품마다 지점 조회를 반복합니다." in received["post"]["followup"]
    receipt = json.loads((run / "source-originals.json").read_text())
    sources = {r["source_id"]: r for r in receipt["sources"]}
    assert sources["official"]["body_url"] == HELP
    assert sources["app"]["updated_date"] == "2026-11-23"
    assert sources["post"]["published_date"] == "2026-11-19"


def test_capture_keeps_a_saved_original_when_linked_prose_cannot_be_verified(tmp_path, monkeypatch):
    run = tmp_path / "run"
    cli.main(["plan", "--as-of", AS_OF.isoformat(), "--out-dir", str(run)])
    plan = build_search_plan(AS_OF)
    capture = tmp_path / "observations.json"
    capture.write_text(json.dumps({"plan_sha256": digest(plan), "observations": [{
        "request_id": "web-need", "method": "DIRECT_BROWSER", "search_url": STORE,
        "status": "COMPLETE", "hits": [{"id":"official","url":STORE,"role":"alternative",
            "access":"ORIGINAL","market":"domestic","summary":"매장재고"}],
    }]}))
    monkeypatch.setattr(cli, "capture_original_html", lambda url: '<div class="quick-link-item">'
                        f'<a href="https://example.org/other">링크</a><p class="link-desc">{STOCK}</p></div>',
                        raising=False)
    monkeypatch.setattr(cli.domestic_discovery, "run", lambda *args, **kwargs: {"status":"REVIEW_COMPLETE"})
    assert cli.main(["assess", "--run-dir", str(run), "--observations", str(capture)]) == 0
    packet = json.loads((run / "reviewed-packet.json").read_text())
    [saved] = packet["records"]
    assert saved["summary"] == "매장재고" and "followup" not in saved
    [receipt] = json.loads((run / "source-originals.json").read_text())["sources"]
    assert receipt["status"] == "NO_SOURCE_BODY"


def test_confirm_dcinside_post_uses_its_own_body_and_publication_date():
    url = "https://gall.dcinside.com/mgallery/board/view/?id=life&no=100&page=2"
    body = "공유기 앱을 써도 집에서 인터넷이 끊긴 시간을 따로 적어야 합니다."
    html = (
        '<div class="gall_writer"><span class="gall_date" title="2026-11-09 00:43:03">11.09</span></div>'
        f'<div class="writing_view_box"><div class="write_div">{body}</div></div>'
        '<span class="gall_date" title="2026-12-01 00:00:00">12.01</span>'
        '<div class="write_div">다른 글의 미리보기</div>'
    )
    capture = cli.OriginalCapture(fetch=lambda _url: html)

    verified, reason = capture.verify_index_hit({"id": "lead", "url": url})
    assert reason is None
    assert verified["summary"] == body
    assert verified["published_date"] == "2026-11-09"
