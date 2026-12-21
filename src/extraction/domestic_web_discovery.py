"""Define topic-free Korean search requests and prepare verified source packets."""

from collections import defaultdict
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
_NAVER_SURFACES = {"NAVER_CAFE": ("tab.cafe.", "article"), "NAVER_KIN": ("tab.kin.", "kin")}


_EVERYDAY_QUERIES = {
    "web-need": ('"있으면 좋겠다" OR "있었으면 좋겠어요" 커뮤니티', "생활에서 바라는 기능과 결과"),
    "web-how": ('"방법 없나요" OR "어떻게 하세요" 일상 커뮤니티', "아직 방법을 못 찾은 생활 질문"),
    "web-workaround": ('"매번 직접" OR "하나씩 옮겨" 일상 후기', "생활에서 반복하는 수작업과 우회 방법"),
    "naver-cafe": ('있으면 좋겠다 일상', "카페에서 바라는 기능과 생활 경험"),
    "naver-kin": ('있었으면 좋겠어요 방법', "지식iN에서 찾는 기능과 해결 방법"),
    "app-review": ('"있으면 좋겠어요" OR "있었으면" (site:apps.apple.com/kr/app OR site:play.google.com/store/apps/details)', "앱에서 바라는 기능"),
}


def build_search_plan(as_of: date, lookback_days: int = 90, *,
                      profile: str = "baseline", request_limit: int | None = None) -> dict:
    if type(lookback_days) is not int or lookback_days < 1:
        raise ValueError("lookback_days must be a positive integer")
    if profile not in ("baseline", "everyday"):
        raise ValueError("Unknown domestic search profile")
    if request_limit is not None and (type(request_limit) is not int or request_limit < 1):
        raise ValueError("request_limit must be a positive integer")
    start = as_of - timedelta(days=lookback_days - 1)
    overrides = _EVERYDAY_QUERIES if profile == "everyday" else {}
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


def _record(hit, direct, complete, start, end, refresh, seen_urls):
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
    else:
        market = market_status(identifier[0], hit.get("market"))
        if market != "DOMESTIC":
            report["reason"] = "OUTSIDE_DOMESTIC_MARKET" if market == "OVERSEAS" else "MARKET_NOT_CONFIRMED"
            return report, identifier, None
        role = hit.get("role")
        if refresh is not None and role in ("buyer", "user", "alternative"):
            hit = refresh(hit)
        summary = hit.get("summary")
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


def prepare_observations(plan: dict, observations: list[dict], *, refresh=None,
                         verify_index_records=None, seen_urls=frozenset()) -> tuple[dict, dict]:
    if not isinstance(observations, list):
        raise ValueError("Expected a list of search observations")
    start, end = map(date.fromisoformat, plan["window"])
    requests = {row["id"]: row for row in plan["requests"]}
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
            item, url_identity, record = _record(hit, direct or reopened, status == "COMPLETE", start, end, refresh, seen_urls)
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
            checked, original_identity, record = _record(original, True, True, start, end, None, seen_urls)
            checked["verification"] = "PUBLIC_HTTP"
            destination = item
            if expanded:
                destination = {"discovered_url": hit["url"]}
                report["hits"].append(destination)
            destination.update(checked)
            if record is not None:
                _accept(report, destination, original_identity, record, records, by_url)
    return (
        {"as_of": plan["as_of"], "records": list(records.values())},
        {"plan_sha256": digest(plan), "window": plan["window"], "requests": reports,
         "unexecuted_request_ids": sorted(requests.keys() - reports.keys())},
    )
