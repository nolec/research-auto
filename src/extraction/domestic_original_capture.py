"""Read supported public Korean originals and retain the provenance of V2 excerpts."""

from dataclasses import dataclass, field
from datetime import date, datetime
from hashlib import sha256
from html import escape
from html.parser import HTMLParser
import re
import ssl
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from zoneinfo import ZoneInfo

from src.source_spike.fresh_integrated_discovery import app_store_identity, canonical
from src.source_spike.stackexchange_html import html_body_to_text

try:
    import certifi
except ImportError:
    certifi = None


_STORE_PATH = "/ms/msb/SCR_MSB_0011"
_STORE_HELP = "https://www.daiso.co.kr/cs/qna"
_MAX_RESPONSE = 2 * 1024 * 1024
_MAX_BODY = 3500
_DATE = re.compile(r"(?<!\d)(\d{4})[.-]\s*(\d{1,2})[.-]\s*(\d{1,2})(?!\d)")


@dataclass
class _Section:
    tag: str
    names: set[str]
    attributes: dict[str, str] = field(default_factory=dict)
    depth: int = 1
    parts: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    @property
    def text(self):
        return html_body_to_text("".join(self.parts))


class _Page(HTMLParser):
    def __init__(self, html, selectors=(), *, class_prefix=None, select_card=None):
        super().__init__(convert_charrefs=True)
        self.selectors = set(selectors)
        self.class_prefix = class_prefix
        self.select_card = select_card
        self.sections = []
        self.metadata = {}
        self._capture = None
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "meta":
            key = attributes.get("property") or attributes.get("itemprop")
            if key and attributes.get("content"):
                self.metadata.setdefault(key, attributes["content"])
        current = self._capture
        if current is None:
            names = set((attributes.get("class") or "").split())
            names.update(attributes[key] for key in ("data-g-id", "data-testid", "id") if attributes.get(key))
            if (names & self.selectors or (self.class_prefix and any(
                    name.startswith(self.class_prefix) for name in names))
                    or (self.select_card and self.select_card(attributes))):
                self._capture = _Section(tag, names, attributes)
            return
        if tag == current.tag:
            current.depth += 1
        if tag == "a" and attributes.get("href"):
            current.links.append(attributes["href"])
        current.parts.append(self.get_starttag_text())

    def handle_startendtag(self, tag, attrs):
        if self._capture is not None:
            self._capture.parts.append(self.get_starttag_text())
        elif tag == "meta":
            self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        current = self._capture
        if current is None:
            return
        if tag == current.tag:
            current.depth -= 1
            if current.depth == 0:
                self.sections.append(current)
                self._capture = None
                return
        current.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self._capture is not None:
            self._capture.parts.append(escape(data, quote=False))

    def text(self, *selectors):
        return "\n".join(section.text for section in self.sections if section.names.intersection(selectors)).strip()


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        original, target = app_store_identity(req.full_url), app_store_identity(newurl)
        if original and target and original[0] == "apps.apple.com" and original[:2] == target[:2]:
            return super().redirect_request(req, fp, code, msg, headers, newurl)
        return None


def _route(url, role):
    parsed = urlsplit(url)
    if parsed.scheme != "https" or parsed.netloc.lower() not in (parsed.hostname, f"{parsed.hostname}:443"):
        return None
    query = parse_qs(parsed.query)
    host, path = parsed.hostname, parsed.path
    if role == "alternative":
        if host == "play.google.com" and path == "/store/apps/details" and len(query.get("id", [])) == 1:
            return "APP"
        if host == "prdm.daisomall.co.kr" and path == _STORE_PATH and query.get("tab") == ["tab2"]:
            return "STORE"
    if role == "user":
        if host == "cafe.naver.com" and re.fullmatch(r"/[a-zA-Z0-9_-]+/[0-9]+/?", path):
            return "CAFE"
        if host in ("www.clien.net", "clien.net") and re.fullmatch(r"/service/board/[a-zA-Z0-9_-]+/[0-9]+/?", path):
            return "CLIEN"
        if host in ("www.yugacrew.com", "yugacrew.com") and re.fullmatch(r"/crewtalk/[0-9]+/?", path):
            return "YUGA"
        if (host in ("www.82cook.com", "82cook.com") and path == "/entiz/read.php"
                and query.get("bn") == ["15"] and len(query.get("num", [])) == 1
                and query["num"][0].isdigit()):
            return "82COOK"
        if host in {"okky.kr", "cdn.okky.kr"} and re.fullmatch(r"/(?:articles|questions)/[0-9]+/?", path):
            return "OKKY"
        if host == "kin.naver.com" and path == "/qna/detail.naver" and len(query.get("docId", [])) == 1:
            return "KIN"
        if host == "community.samsung.com" and re.fullmatch(
                r"/kr/conversations/[^/]+/[^/]+/(?:[0-9a-f]{24}|r1_[0-9]+)/?", path):
            return "SAMSUNG"
        if host == "gall.dcinside.com" and re.fullmatch(r"/(?:(?:mgallery|mini)/)?board/view/?", path):
            boards = query.get("id", [])
            numbers = query.get("no", [])
            if (len(boards) == len(numbers) == 1 and re.fullmatch(r"[a-zA-Z0-9_]+", boards[0])
                    and re.fullmatch(r"[0-9]+", numbers[0])):
                return "DCINSIDE"
    return None


class CafeRenderError(ValueError):
    pass


def _open_cafe_result(page, search_url, url):
    parsed = urlsplit(search_url)
    query = parse_qs(parsed.query)
    if (parsed.scheme != "https" or parsed.netloc != "search.naver.com"
            or parsed.path != "/search.naver" or query.get("ssc") != ["tab.cafe.all"]
            or _route(url, "user") != "CAFE"):
        raise CafeRenderError("UNVERIFIED_CAFE_SEARCH")
    page.goto(search_url, wait_until="domcontentloaded")
    if urlsplit(page.url).netloc != "search.naver.com":
        raise CafeRenderError("UNVERIFIED_CAFE_SEARCH")
    links = page.locator("a.title_link")
    for i, href in enumerate(links.evaluate_all("els => els.map(el => el.href)")):
        if _route(href, "user") == "CAFE" and canonical(href) == canonical(url):
            with page.expect_popup() as popup:
                links.nth(i).click()
            article = popup.value
            article.wait_for_url(lambda current: canonical(current) == canonical(url),
                                 wait_until="domcontentloaded", timeout=10000)
            if _route(article.url, "user") == "CAFE" and canonical(article.url) == canonical(url):
                return article
            raise CafeRenderError("UNVERIFIED_CAFE_TARGET")
    raise CafeRenderError("CAFE_LINK_NOT_FOUND")


def _render_cafe(url, *, search_url=None):
    # Public desktop articles load inside an iframe. Never reuse a signed-in profile.
    try:
        from playwright.sync_api import Error, sync_playwright
    except ImportError as exc:
        raise CafeRenderError("PLAYWRIGHT_MISSING") from exc

    number = urlsplit(url).path.rstrip("/").split("/")[-1]
    try:
        with sync_playwright() as runtime:
            browser = runtime.chromium.launch(channel="chrome", headless=False)
            try:
                page = browser.new_page()
                page.set_default_timeout(10000)
                if search_url:
                    page = _open_cafe_result(page, search_url, url)
                    page.set_default_timeout(10000)
                else:
                    page.goto(url, wait_until="domcontentloaded")
                frame = page.frame_locator("#cafe_main")
                frame.locator(".se-main-container").first.wait_for()
                article = page.frame(name="cafe_main")
                if not article or not re.fullmatch(
                        rf"https://cafe[.]naver[.]com/ca-fe/cafes/[0-9]+/articles/{number}/?",
                        article.url.split("?")[0]):
                    raise CafeRenderError("UNVERIFIED_CAFE_FRAME")
                return (article.locator(".article_info .date").evaluate(
                    "el => '<div class=ArticleWriterInfo>' + el.outerHTML + '</div>'")
                    + article.locator(".se-main-container").evaluate("el => el.outerHTML"))
            finally:
                browser.close()
    except Error as exc:
        raise CafeRenderError("CAFE_RENDER_FAILED") from exc


def fetch_html(url):
    app = app_store_identity(url)
    if not app and url != _STORE_HELP and not any(_route(url, role) for role in ("alternative", "user")):
        raise ValueError("UNSUPPORTED_ORIGINAL_URL")
    parsed = urlsplit(url)
    if parsed.hostname == "play.google.com":
        # Use the public Korean listing for the same app identifier.
        query = {"id": parse_qs(parsed.query)["id"][0], "hl": "ko", "gl": "KR"}
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
    if app and app[0] == "apps.apple.com":
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "platform=iphone&see-all=reviews", ""))
    if parsed.hostname == "gall.dcinside.com":
        fields = parse_qs(parsed.query)
        query = urlencode({key: fields[key][0] for key in ("id", "no")})
        url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, query, ""))
    if parsed.hostname == "cafe.naver.com":
        return _render_cafe(parsed._replace(query="", fragment="").geturl())
    return _read_html(url)


def _read_html(url):
    request = Request(url, headers={"User-Agent": "research-auto/1.0", "Accept-Language": "ko-KR,ko;q=0.9"})
    tls = ssl.create_default_context(cafile=certifi.where() if certifi else None)
    opener = build_opener(HTTPSHandler(context=tls), _NoRedirect())
    with opener.open(request, timeout=10) as response:
        if response.headers.get_content_type() not in {"text/html", "application/xhtml+xml"}:
            raise ValueError("NON_HTML_RESPONSE")
        raw = response.read(_MAX_RESPONSE + 1)
        encoding = response.headers.get_content_charset() or "utf-8"
    if len(raw) > _MAX_RESPONSE:
        raise ValueError("ORIGINAL_RESPONSE_TOO_LARGE")
    return raw.decode(encoding)


def _day(text):
    match = _DATE.search(text or "")
    if match:
        try:
            return date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return None


def _korean_publication_day(value):
    try:
        published = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
    except ValueError:
        return None
    if published.tzinfo is None:
        return None
    return published.astimezone(ZoneInfo("Asia/Seoul")).date().isoformat()


def _apple_review_id(attributes):
    match = re.fullmatch(r"review-([0-9]+)-title", attributes.get("aria-labelledby", ""))
    return match[1] if match else None


def _google_review_id(attributes):
    value = attributes.get("data-review-id", "")
    return value if re.fullmatch(r"[A-Za-z0-9_-]{1,100}", value) else None


def _google_review_day(value):
    match = re.fullmatch(r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", value)
    return _day("-".join(match.groups())) if match else None


def _bounded_body(text):
    normalized = " ".join(text.split())
    if len(normalized) <= _MAX_BODY:
        return normalized
    return normalized[:_MAX_BODY].rsplit(" ", 1)[0]


def _apple_reviews(html):
    for card in _Page(html, select_card=_apple_review_id).sections:
        details = _Page("".join(card.parts), {"truncate-text", "date"})
        dates = [part for part in details.sections if part.tag == "time" and "date" in part.names]
        timestamp = dates[0].attributes.get("datetime") if len(dates) == 1 else None
        yield _apple_review_id(card.attributes), _korean_publication_day(timestamp), details.text("truncate-text")


def _google_reviews(html):
    for card in _Page(html, {"EGFGHd"}).sections:
        details = _Page("".join(card.parts), {"h3YV2d"}, select_card=_google_review_id)
        headers = [part for part in details.sections if part.tag == "header" and _google_review_id(part.attributes)]
        if len(headers) == 1:
            header = headers[0]
            published = _google_review_day(_Page("".join(header.parts), {"bp9Aid"}).text("bp9Aid"))
            yield _google_review_id(header.attributes), published, details.text("h3YV2d")


class OriginalCapture:
    def __init__(self, fetch=fetch_html):
        self.fetch = fetch
        self.sources = {}
        self._pages = {}

    def _read(self, url):
        if url not in self._pages:
            try:
                self._pages[url] = self.fetch(url)
            except (OSError, ValueError, LookupError) as error:
                self._pages[url] = error
        response = self._pages[url]
        if isinstance(response, Exception):
            raise response
        return response

    def _extract(self, url, route):
        html = self._read(url)
        if route == "STORE":
            # The inventory UI is client-rendered. Use first-party prose whose
            # adjacent link points to this exact result, never a site-wide SEO description.
            page = _Page(self._read(_STORE_HELP), {"quick-link-item"})
            body = next((_Page("".join(section.parts), {"link-desc"}).text("link-desc")
                         for section in page.sections
                         if any(canonical(link) == canonical(url) for link in section.links)), "")
            return _STORE_HELP, body, None, None
        if route == "APP":
            page = _Page(html, {"description", "bARER", "TKjAsc"})
            updated = page.text("TKjAsc")
            return url, page.text("description", "bARER"), None, _day(updated) if "업데이트 날짜" in updated else None
        if route == "CAFE":
            article = _Page(html, {"se-main-container", "ArticleWriterInfo"})
            writers = [s for s in article.sections if "ArticleWriterInfo" in s.names]
            day = _day(_Page("".join(writers[0].parts), {"date"}).text("date")) if len(writers) == 1 else None
            return url, article.text("se-main-container"), day, None
        if route == "82COOK":
            page = _Page(html, {"articleBody", "readRight"})
            return url, page.text("articleBody"), _day(page.text("readRight")), None
        if route in ("CLIEN", "YUGA"):
            page = _Page(html, {"content"}) if route == "CLIEN" else _Page(html, class_prefix="PostContent_content__")
            body = page.sections[0].text if len(page.sections) == 1 else ""
            published = _korean_publication_day(page.metadata.get("article:published_time"))
            return url, body, published, None
        if route == "KIN":
            page = _Page(html, {"questionDetail", "infoItem"})
            published = next((_day(section.text) for section in page.sections
                              if "infoItem" in section.names and "작성일" in section.text), None)
            return url, page.text("questionDetail"), published, None
        if route == "DCINSIDE":
            page = _Page(html, {"writing_view_box", "gall_writer"})
            body = ""
            published = None
            for section in page.sections:
                markup = "".join(section.parts)
                if "writing_view_box" in section.names and not body:
                    body = _Page(markup, {"write_div"}).text("write_div")
                if "gall_writer" in section.names and published is None:
                    dates = _Page(markup, {"gall_date"})
                    if len(dates.sections) == 1:
                        published = _day(dates.sections[0].attributes.get("title"))
            return url, body, published, None
        if route == "SAMSUNG":
            page = _Page(html, class_prefix="contentBodyContainer_")
            body = ""
            if len(page.sections) == 1:
                content = _Page("".join(page.sections[0].parts), class_prefix="content_")
                if len(content.sections) == 1:
                    body = content.sections[0].text
            published = _korean_publication_day(page.metadata.get("article:published_time"))
            return url, body, published, None
        page = _Page(html, {"okky-readable-body"})
        published = _day(page.metadata.get("article:published_time") or page.metadata.get("datePublished"))
        return url, page.text("okky-readable-body"), published, None

    def verify_index_records(self, hit):
        app = app_store_identity(hit["url"])
        if app:
            return self._app_reviews(hit["url"], app)
        original, reason = self.verify_index_hit(hit)
        return ([original] if original else []), reason

    def _app_reviews(self, url, app):
        parsed = urlsplit(url)
        query = [(key, value) for key, values in parse_qs(parsed.query).items()
                 if key != "reviewId" for value in values]
        page_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
        try:
            html = self._read(page_url)
        except (OSError, ValueError, LookupError):
            return [], "FETCH_FAILED"
        host, app_id, target_review = app
        reviews = _apple_reviews(html) if host == "apps.apple.com" else _google_reviews(html)
        records = {}
        for review_id, published, text in reviews:
            if review_id in records or (target_review and target_review != review_id):
                continue
            body = _bounded_body(text)
            if not published or not body:
                continue
            record_id = "review-" + sha256(f"{host}/{app_id}/{review_id}".encode()).hexdigest()[:20]
            review_url = page_url + ("&" if "?" in page_url else "?") + urlencode({"reviewId": review_id})
            self.sources[record_id] = {
                "source_id": record_id, "url": review_url, "body_url": page_url, "body": body,
                "published_date": published, "status": "CAPTURED", "app_id": app_id, "review_id": review_id,
            }
            records[review_id] = {
                "id": record_id, "url": review_url, "role": "user", "market": "domestic", "access": "ORIGINAL",
                "published_date": published, "summary": body, "followup": body,
            }
        return list(records.values()), None if records else "NO_DATED_REVIEWS"

    def verify_index_hit(self, hit):
        # A search result supplies the URL only. Classify known Korean forum routes
        # as user posts and derive their text and date from the fetched page.
        record = {"id": hit["id"], "url": hit["url"], "role": "user", "market": "domestic"}
        if _route(record["url"], record["role"]) is None:
            return None, "UNSUPPORTED_ORIGINAL_URL"
        record = self.refresh(record)
        receipt = self.sources[hit["id"]]
        if (receipt.get("reason") == "CAFE_RENDER_FAILED" and hit.get("cafe_search_url")
                and _route(record["url"], "user") == "CAFE"):
            try:
                html = _render_cafe(record["url"], search_url=hit["cafe_search_url"])
            except CafeRenderError as error:
                receipt["search_click_error"] = str(error)
            else:
                self._pages[record["url"]] = html
                record = self.refresh(record)
                receipt = self.sources[hit["id"]]
                receipt["capture_method"] = "PUBLIC_SEARCH_CLICK"
        if receipt["status"] != "CAPTURED":
            return None, receipt["status"]
        if record["published_date"] is None:
            return None, "DATE_UNKNOWN"
        return {**record, "access": "ORIGINAL"}, None

    def refresh(self, record):
        url = record["url"]
        route = _route(url, record["role"])
        if route is None:
            return record
        receipt = {"source_id": record["id"], "url": url}
        self.sources[record["id"]] = receipt
        try:
            body_url, text, published, updated = self._extract(url, route)
        except (OSError, ValueError, LookupError) as error:
            reason = f"HTTP_{error.code}" if isinstance(error, HTTPError) else type(error).__name__
            receipt.update(status="FETCH_FAILED", reason=str(error) if isinstance(error, CafeRenderError) else reason)
            return record
        body = _bounded_body(text)
        receipt.update(body_url=body_url, body=body, published_date=published, updated_date=updated)
        if not body:
            receipt["status"] = "NO_SOURCE_BODY"
            return record
        prior_date = record.get("published_date")
        if prior_date and published and prior_date != published:
            receipt.update(status="DATE_CONFLICT", previous_published_date=prior_date)
            return record

        context = record.get("context", "")
        source_context = f"공개 원문 본문 ({body_url}): {body}"
        if updated:
            source_context += f" 앱 업데이트일 {updated}."
        old_followup = record.get("followup")
        # Keep existing reviewed quotes. Add directly quotable body for supply and
        # records without a reviewed follow-up; context still carries the other bodies.
        if not old_followup:
            followup = body
        elif record["role"] == "alternative" and body not in old_followup:
            followup = f"{old_followup}\n{body}"
        else:
            followup = old_followup
        receipt["status"] = "CAPTURED"
        return {**record, "summary": record.get("summary") or body,
                "published_date": published or prior_date, "followup": followup,
                "context": "\n".join(filter(None, (context, source_context)))}
