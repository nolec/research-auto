"""Define topic-free Korean search requests and prepare verified source packets."""

import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

from src.extraction.domestic_discovery import market_status
from src.extraction.domestic_original_capture import _route
from src.source_spike.fresh_integrated_discovery import app_store_identity, canonical, digest


_SEARCHES = (
    ("web-need", "WEB", '"있으면 좋겠어요" "필요" 커뮤니티', "필요한 기능과 서비스"),
    ("web-how", "WEB", '"어떻게 해결" "직접" 커뮤니티 질문', "해결 방법과 직접 시도"),
    ("web-workaround", "WEB", '"대신 쓰고" "매번" 사용자 후기', "우회 방법과 남은 일"),
    ("naver-cafe", "NAVER_CAFE", '매번 불편 어떻게 관리하세요', "구체적인 질문과 불편"),
    ("naver-kin", "NAVER_KIN", '어떻게 하는 방법 필요한 기능', "하고 싶은 일과 해결 질문"),
    ("app-review", "APP_REVIEW", '한국 앱 리뷰 불편 있으면 좋겠어요 (site:apps.apple.com/kr/app OR site:play.google.com/store/apps/details)', "앱 사용자 요구"),
    ("contract", "CONTRACT", '외주 의뢰 구현 기능 자동화 프로젝트', "유료 발주 요청"),
)
_FALLBACK_QUERIES = {
    "WEB": '"이런 기능" "계속 불편" 생활 사용자 게시판',
    "NAVER_CAFE": '"불편해서" "다른 방법" 생활',
    "NAVER_KIN": '"따로 해야" "방법 없나요" 생활',
    "APP_REVIEW": 'site:play.google.com/store/apps/details 한국 일상 사용자 리뷰 있었으면',
}
_NAVER_SURFACES = {"NAVER_CAFE": ("tab.cafe.", "article"), "NAVER_KIN": ("tab.kin.", "kin")}


_EVERYDAY_QUERIES = {
    "web-need": ('"있으면 좋겠다" OR "있었으면 좋겠어요" 커뮤니티', "생활에서 바라는 기능과 결과"),
    "web-how": ('"방법 없나요" OR "어떻게 하세요" 일상 커뮤니티', "아직 방법을 못 찾은 생활 질문"),
    "web-workaround": ('"매번 직접" OR "하나씩 옮겨" 일상 후기', "생활에서 반복하는 수작업과 우회 방법"),
    "naver-cafe": ('있으면 좋겠다 일상', "카페에서 바라는 기능과 생활 경험"),
    "naver-kin": ('있었으면 좋겠어요 방법', "지식iN에서 찾는 기능과 해결 방법"),
    "app-review": ('"있으면 좋겠어요" OR "있었으면" (site:apps.apple.com/kr/app OR site:play.google.com/store/apps/details)', "앱에서 바라는 기능"),
}


_RECURRING_QUERIES = {
    "web-need": ('("매일" OR "매번") (기록 OR 확인) (site:82cook.com OR site:yugacrew.com)', "불편 표현이 없는 반복 습관"),
    "web-how": ('("매주" OR "매달") 정리 (site:clien.net OR site:82cook.com)', "주기적으로 처리하는 일"),
    "web-workaround": ('("매번" OR "매일") (수동 OR 직접 입력) (site:community.samsung.com/kr OR site:okky.kr)', "반복 입력과 우회 작업"),
    "naver-cafe": ("매일 기록하고 있어요", "매일 실행하는 행동"),
    "naver-kin": ("매번 직접 입력해야", "반복하면서 생기는 질문"),
    "app-review": ('"매일" "기록" (site:apps.apple.com/kr/app OR site:play.google.com/store/apps/details)', "앱에서 반복하는 행동"),
    "contract": ('"매월" "수작업" 자동화 의뢰', "정기 업무 발주"),
}

_FREQUENCY = re.compile(
    r"매일|매번|매주|매달|매월|매년|매시간|날마다|때마다|수시로|(?:아침|점심|저녁|밤|주말)마다|"
    r"(?:하루|한\s*달|일주일)에\s*[0-9한두세네몇]+\s*(?:번|회)|\d+\s*(?:일|주|개월|시간|분)마다"
)
_ACTION = re.compile(
    r"기록|입력|작성|확인|체크|조회|정리|복사|붙여넣|옮기|옮겨|등록|저장|다운로드|업로드|"
    r"전송|발송|제출|계산|정산|비교|검색|예약|신청|관리|수정|갱신|업데이트|수집|취합|"
    r"촬영|측정|인증|출력|분류|변환|백업|접속|로그인|보내|받아적|적어|찾아보|올리|올려|걷고|걸어요|지우기|앱을?\s*보[며고는]|다시\s*연결|끄기|켜기"
)


def recurring_signal(text):
    """Keep a literal local cue, not a claim of measured frequency or demand."""
    for sentence in re.split(r"[.!?。\n]+", text):
        for match in _FREQUENCY.finditer(sentence):
            quote = sentence[max(0, match.start() - 55):match.end() + 70].strip()
            action = min(_ACTION.finditer(quote), key=lambda m: abs(m.start() - quote.index(match.group())), default=None)
            if action:
                return {"frequency": match.group().strip(), "action": action.group(), "quote": quote}
    return None


def build_search_plan(as_of: date, lookback_days: int = 90, *,
                      profile: str = "baseline", request_limit: int | None = None) -> dict:
    if type(lookback_days) is not int or lookback_days < 1:
        raise ValueError("lookback_days must be a positive integer")
    if profile not in ("baseline", "everyday", "recurring"):
        raise ValueError("Unknown domestic search profile")
    if request_limit is not None and (type(request_limit) is not int or request_limit < 1):
        raise ValueError("request_limit must be a positive integer")
    start = as_of - timedelta(days=lookback_days - 1)
    overrides = {"everyday": _EVERYDAY_QUERIES, "recurring": _RECURRING_QUERIES}.get(profile, {})
    requests = []
    for key, surface, query, purpose in _SEARCHES[:request_limit]:
        query, purpose = overrides.get(key, (query, purpose))
        requests.append({"id": key, "surface": surface, "query": query, "purpose": purpose})
    plan = {"as_of": as_of.isoformat(), "window": [start.isoformat(), as_of.isoformat()],
            "requests": requests}
    if profile != "baseline" or request_limit is not None:
        plan["profile"] = profile
    return plan


def _direct_surface(surface, method, url):
    if method not in ("DIRECT_BROWSER", "NAVER_SEARCH") or url is None:
        return False
    if surface not in _NAVER_SURFACES:
        return True
    parsed = urlsplit(url)
    if parsed.hostname != "search.naver.com" or parsed.path != "/search.naver":
        return False
    query = parse_qs(parsed.query)
    prefix, tab = _NAVER_SURFACES[surface]
    return (query.get("ssc", [""])[0].startswith(prefix)
            or query.get("where", [""])[0] == tab)


def seen_original(url, seen_urls):
    if canonical(url) not in seen_urls:
        return False
    app = app_store_identity(url)
    return app is None or app[2] is not None


def _record(hit, direct, complete, start, end, refresh, seen_urls, *, everyday=False):
    key = hit.get("id")
    url = hit.get("url")
    access = hit.get("access")
    identifier = canonical(url)
    if (not isinstance(key, str) or not key.strip() or identifier is None
            or access not in ("ORIGINAL", "EXCERPT", "BLOCKED")):
        raise ValueError("Search hit requires a stable ID, HTTPS URL, and access status")
    report = {"id": key, "url": url, "access": access, "reason": None}
    if seen_original(url, seen_urls):
        report["reason"] = "SEEN_IN_PREVIOUS_RUN"
    elif access == "BLOCKED":
        report["reason"] = "ACCESS_BLOCKED"
    elif not complete or not direct or access != "ORIGINAL":
        report["access"] = "EXCERPT"
        report["reason"] = "ORIGINAL_UNVERIFIED"
    elif (everyday and hit.get("role") == "user" and identifier[0] in {"play.google.com", "apps.apple.com"}
          and not (app_store_identity(url) or (None, None, None))[2]):
        report["reason"] = "APP_LISTING_ONLY"
    else:
        market = market_status(identifier[0], hit.get("market"))
        if market != "DOMESTIC":
            report["reason"] = "OUTSIDE_DOMESTIC_MARKET" if market == "OVERSEAS" else "MARKET_NOT_CONFIRMED"
            return report, identifier, None
        role = hit.get("role")
        if refresh is not None and role in ("buyer", "user", "alternative"):
            hit = refresh(hit)
        summary = hit.get("summary")
        if (everyday and role == "user" and identifier[0] == "play.google.com"
                and isinstance(summary, str) and not re.search(r"[가-힣]", summary)):
            report["reason"] = "NO_KOREAN_REVIEW_TEXT"
            return report, identifier, None
        published = hit.get("published_date")
        if role not in ("buyer", "user", "alternative") or not isinstance(summary, str) or not summary.strip():
            raise ValueError("Verified original requires a supported role and source text")
        if published is None and role != "alternative":
            report["reason"] = "DATE_UNKNOWN"
        elif published is not None and not start <= date.fromisoformat(published) <= end:
            report["reason"] = "OUT_OF_WINDOW"
        else:
            record = {"id": key, "url": url, "role": role, "summary": summary,
                      "published_date": published, "market": "domestic"}
            for field in ("posted_budget", "context", "followup"):
                if field in hit:
                    record[field] = hit[field]
            for field in ("thread_key", "event_key", "time_window_key"):
                if isinstance(hit.get(field), str) and hit[field].strip():
                    record[field] = hit[field]
            return report, identifier, record
    return report, identifier, None


def _accept(report, item, identity, record, records, by_url):
    if record["id"] in records and canonical(records[record["id"]]["url"]) != identity:
        raise ValueError(f"Search hit ID refers to different originals: {record['id']}")
    if identity in by_url:
        item.update(reason="DUPLICATE", accepted_source_id=by_url[identity])
        return
    records[record["id"]] = record
    by_url[identity] = record["id"]
    report["accepted_source_ids"].append(record["id"])


def channel_counts(reports, observations, seen_urls):
    channels = {}
    for row in reports.values():
        channel = channels.setdefault(row["surface"], {
            "indexed_urls": set(), "originals": 0, "browser_originals": 0,
            "http_originals": 0, "excluded": Counter(),
        })
        for hit in row["hits"]:
            if hit["reason"]:
                channel["excluded"][hit["reason"]] += 1
            else:
                channel["originals"] += 1
                channel["http_originals" if hit.get("verification") == "PUBLIC_HTTP" else "browser_originals"] += 1
    for row in observations:
        if row["method"] not in ("WEB_INDEX", "NAVER_SEARCH"):
            continue
        channel = channels[reports[row["request_id"]]["surface"]]
        channel["indexed_urls"].update(canonical(hit["url"]) for hit in row["hits"])
        for hit in row.get("excluded_hits", []):
            if not seen_original(hit["url"], seen_urls):
                raise ValueError("Excluded index hit is absent from the run history")
            channel["indexed_urls"].add(canonical(hit["url"]))
            channel["excluded"]["SEEN_IN_PREVIOUS_RUN"] += 1
    for channel in channels.values():
        channel["indexed_urls"] = len(channel["indexed_urls"])
    return channels


def prepare_observations(plan: dict, observations: list[dict], *, refresh=None,
                         verify_index_records=None, seen_urls=frozenset()) -> tuple[dict, dict]:
    if not isinstance(observations, list):
        raise ValueError("Expected a list of search observations")
    start, end = map(date.fromisoformat, plan["window"])
    requests = {row["id"]: row for row in plan["requests"]}
    everyday = plan.get("profile") == "everyday"
    reports = {}
    records, by_url = {}, {}
    indexed = defaultdict(set)
    index_queue = []
    for observation in observations:
        if observation.get("method") == "WEB_INDEX" and observation.get("status") == "COMPLETE":
            indexed[observation["request_id"]].update(canonical(hit.get("url")) for hit in observation["hits"])
    for observation in observations:
        key = observation["request_id"]
        if key not in requests:
            raise ValueError(f"Unknown search request: {key}")
        request = requests[key]
        method, status, url = (observation[name] for name in ("method", "status", "search_url"))
        hits = observation["hits"]
        if (method not in ("WEB_INDEX", "DIRECT_BROWSER", "NAVER_SEARCH") or status not in ("COMPLETE", "BLOCKED", "FAILED")
                or url is not None and canonical(url) is None
                or not isinstance(hits, list)):
            raise ValueError("Invalid search observation")
        direct = _direct_surface(request["surface"], method, url)
        if method == "NAVER_SEARCH":
            if request["surface"] not in _NAVER_SURFACES or not direct:
                raise ValueError("Expected a matching Naver search surface")
            route = "CAFE" if request["surface"] == "NAVER_CAFE" else "KIN"
            if any(hit.get("access") != "EXCERPT" or _route(hit.get("url", ""), "user") != route
                   for hit in hits):
                raise ValueError("Naver search results require original verification")
        open_from_index = (method == "DIRECT_BROWSER" and url is None
                           and request["surface"] not in _NAVER_SURFACES)
        attempt_status = status
        if status == "COMPLETE" and not direct and (
                request["surface"] in _NAVER_SURFACES or open_from_index):
            attempt_status = "INCOMPLETE"
        report = reports.setdefault(key, {**request, "method": method, "status": attempt_status,
                                          "attempts": [], "hits": [], "accepted_source_ids": []})
        receipt = {"method": method, "status": attempt_status, "search_url": url}
        for field in ("search_queries", "reason", "excluded_hits", "replacement_status"):
            if field in observation:
                receipt[field] = observation[field]
        report["attempts"].append(receipt)
        if attempt_status == "COMPLETE":
            report.update(method=method, status=attempt_status)
        for hit in hits:
            reopened = open_from_index and canonical(hit.get("url")) in indexed[key]
            item, url_identity, record = _record(
                hit, direct or reopened, status == "COMPLETE", start, end, refresh, seen_urls, everyday=everyday)
            report["hits"].append(item)
            if record is not None:
                _accept(report, item, url_identity, record, records, by_url)
            elif (verify_index_records is not None and method in ("WEB_INDEX", "NAVER_SEARCH")
                  and request["purpose"] not in {"PRODUCT", "PROVIDER"}
                  and attempt_status == "COMPLETE" and hit["access"] == "EXCERPT"
                  and item["reason"] != "SEEN_IN_PREVIOUS_RUN"):
                if method == "NAVER_SEARCH" and request["surface"] == "NAVER_CAFE":
                    hit = {**hit, "cafe_search_url": url}
                index_queue.append((report, item, url_identity, hit))

    # Prefer reviewed originals and their source IDs when both paths find the same URL.
    for report, item, identity, hit in index_queue:
        if identity in by_url:
            item.update(reason="DUPLICATE", accepted_source_id=by_url[identity])
            continue
        verified, reason = verify_index_records(hit)
        if not verified:
            item["reason"] = reason
            continue
        expanded = verified[0]["id"] != hit["id"]
        if expanded:
            item.update(reason="REVIEW_COLLECTION", verification="PUBLIC_HTTP")
        for original in verified:
            checked, original_identity, record = _record(
                original, True, True, start, end, None, seen_urls, everyday=everyday)
            checked["verification"] = "PUBLIC_HTTP"
            destination = item
            if expanded:
                destination = {"discovered_url": hit["url"]}
                report["hits"].append(destination)
            destination.update(checked)
            if record is not None:
                _accept(report, destination, original_identity, record, records, by_url)
    extra = {}
    if everyday:
        channels = channel_counts(reports, observations, seen_urls)
        retried = {requests[row["request_id"]]["surface"] for row in observations if row.get("fallback") is True}
        fallback = {}
        for row in reports.values():
            surface = row["surface"]
            if surface in _FALLBACK_QUERIES and not channels[surface]["originals"] and surface not in retried:
                fallback.setdefault(surface, {"id": row["id"], "surface": surface,
                                              "query": _FALLBACK_QUERIES[surface]})
        extra.update(channels=channels, fallback_requests=list(fallback.values()))
    if plan.get("profile") == "recurring":
        signals = {}
        for key, row in list(records.items()):
            signal = next((m for field in ("summary", "followup")
                           if (m := recurring_signal(row.get(field) or ""))), None)
            if signal and row["role"] != "alternative":
                signals[key] = signal
            else:
                del records[key]
        for report in reports.values():
            report["accepted_source_ids"] = [k for k in report["accepted_source_ids"] if k in signals]
            for hit in report["hits"]:
                if hit["reason"] is None and hit["id"] not in signals:
                    hit["reason"] = "NO_RECURRING_ACTION"
        extra["recurring_signals"] = signals
    return (
        {"as_of": plan["as_of"], "records": list(records.values())},
        {**extra, "plan_sha256": digest(plan), "window": plan["window"], "requests": reports,
         "unexecuted_request_ids": sorted(requests.keys() - reports.keys())},
    )
