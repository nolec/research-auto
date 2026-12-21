from datetime import date

import pytest

from src.extraction import domestic_web_discovery as discovery


AS_OF = date(2026, 12, 7)
CAFE = "https://search.naver.com/search.naver?ssc=tab.cafe.all&query=필요"
KIN = "https://search.naver.com/search.naver?where=kin&query=필요"


def observation(request_id, url, hits, *, method="DIRECT_BROWSER", status="COMPLETE"):
    return {"request_id": request_id, "method": method, "search_url": url,
            "status": status, "hits": hits}


def hit(key, *, access="ORIGINAL", published="2026-11-24", url=None):
    return {"id": key, "url": url or f"https://cafe.naver.com/example/{key}", "role": "user",
            "published_date": published, "summary": "업무 기록을 한 곳에 모으고 싶어요.", "access": access}


def test_topic_free_plan_spans_surfaces_and_need_signals():
    plan = discovery.build_search_plan(AS_OF)
    assert {request["surface"] for request in plan["requests"]} == {
        "WEB", "NAVER_CAFE", "NAVER_KIN", "APP_REVIEW", "CONTRACT",
    }
    assert plan["window"] == ["2026-09-09", "2026-12-07"]
    assert len({request["id"] for request in plan["requests"]}) == len(plan["requests"])
    for signal in ("불편", "필요", "어떻게", "대신", "외주"):
        assert any(signal in request["query"] for request in plan["requests"])
    assert discovery.build_search_plan(AS_OF, 120)["window"] == ["2026-08-10", "2026-12-07"]


def test_observations_do_not_upgrade_indexes_or_unknown_dates():
    plan = discovery.build_search_plan(AS_OF)
    original = hit("verified-original")
    packet, coverage = discovery.prepare_observations(plan, [
        observation("naver-cafe", "https://example.org/search", [hit("indexed")], method="WEB_INDEX"),
        observation("naver-kin", KIN, [original, hit("undated", published=None),
                    hit("old", published="2026-09-08"), hit("blocked", access="BLOCKED")]),
        observation("web-need", "https://example.org/search", [{**original, "id": "alias"}]),
    ])
    assert [row["id"] for row in packet["records"]] == ["verified-original"]
    assert packet["records"][0]["market"] == "domestic"
    assert coverage["requests"]["naver-cafe"]["method"] == "WEB_INDEX"
    assert coverage["requests"]["naver-cafe"]["status"] == "INCOMPLETE"
    assert coverage["requests"]["web-need"]["hits"][0]["reason"] == "DUPLICATE"
    assert [row["reason"] for row in coverage["requests"]["naver-kin"]["hits"]] == [
        None, "DATE_UNKNOWN", "OUT_OF_WINDOW", "ACCESS_BLOCKED",
    ]
    with pytest.raises(ValueError, match="Unknown search request"):
        discovery.prepare_observations(plan, [observation("not-planned", CAFE, [])])


def test_foreign_and_unclassified_market_sources_are_not_relabelled():
    plan = discovery.build_search_plan(AS_OF)
    hits = [
        {**hit("uk", url="https://www.reddit.com/r/AskUK/comments/123/"), "market": "overseas"},
        hit("unknown", url="https://example.org/post"),
        {**hit("kr", url="https://play.google.com/store/apps/details?id=kr.example"), "market": "domestic"},
    ]
    packet, coverage = discovery.prepare_observations(plan, [
        observation("web-need", "https://example.org/search", hits),
    ])
    assert [row["id"] for row in packet["records"]] == ["kr"]
    assert [row["reason"] for row in coverage["requests"]["web-need"]["hits"]] == [
        "OUTSIDE_DOMESTIC_MARKET", "MARKET_NOT_CONFIRMED", None,
    ]


def test_domain_original_opened_from_index_requires_same_request_hit():
    plan = discovery.build_search_plan(AS_OF)
    confirmed = hit("opened", url="https://www.fmkorea.com/22")
    packet, coverage = discovery.prepare_observations(plan, [
        observation("web-how", None, [{**confirmed, "access": "EXCERPT"}], method="WEB_INDEX"),
        observation("web-how", None, [confirmed, hit("unseen", url="https://www.fmkorea.com/23")]),
    ])
    assert [row["id"] for row in packet["records"]] == ["opened"]
    assert coverage["requests"]["web-how"]["hits"][-1]["reason"] == "ORIGINAL_UNVERIFIED"


def test_seen_app_listing_can_still_supply_an_unseen_review():
    plan = discovery.build_search_plan(AS_OF)
    listing = "https://apps.apple.com/kr/app/notes/id123"
    old = listing + "?reviewId=101"
    fresh = listing + "?reviewId=102"
    seen = {("apps.apple.com", "/kr/app/id123"),
            ("apps.apple.com", "/kr/app/id123?reviewId=101")}

    def verify(_hit):
        return [
            {"id": key, "url": url, "access": "ORIGINAL", "role": "user", "market": "domestic",
             "published_date": "2026-11-10", "summary": "기호 입력이 어렵습니다."}
            for key, url in (("old", old), ("new", fresh))
        ], None

    packet, coverage = discovery.prepare_observations(plan, [
        {"request_id": "app-review", "method": "WEB_INDEX", "status": "COMPLETE", "search_url": None,
         "hits": [{"id": "app", "url": listing, "access": "EXCERPT"}]},
    ], verify_index_records=verify, seen_urls=seen)
    assert [row["id"] for row in packet["records"]] == ["new"]
    assert [row["reason"] for row in coverage["requests"]["app-review"]["hits"]] == [
        "REVIEW_COLLECTION", "SEEN_IN_PREVIOUS_RUN", None,
    ]


def test_everyday_counts_verified_reviews_and_excludes_foreign_play_cards():
    plan = discovery.build_search_plan(AS_OF, profile="everyday")
    listing = "https://play.google.com/store/apps/details?id=example.notes"
    rows = [observation("app-review", None, [hit("app", url=listing, access="EXCERPT")], method="WEB_INDEX")]

    def verify(_hit):
        return [dict(id=key, url=listing + "&reviewId=" + key, access="ORIGINAL",
                     role="user", market="domestic", published_date=AS_OF.isoformat(), summary=text)
                for key, text in [("kr", "필기 검색이 어려워요"), ("other", "Need better search")]], None

    packet, coverage = discovery.prepare_observations(plan, rows, verify_index_records=verify)
    assert [r["id"] for r in packet["records"]] == ["kr"]
    channel = coverage["channels"]["APP_REVIEW"]
    assert channel["indexed_urls"] == channel["originals"] == channel["http_originals"] == 1
    assert channel["excluded"]["NO_KOREAN_REVIEW_TEXT"] == 1
    assert coverage["fallback_requests"] == []
