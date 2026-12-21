"""Collect public Studio feature requests from Roblox DevForum."""
from datetime import date, timedelta
from html.parser import HTMLParser
from itertools import zip_longest
import json
import ssl
from urllib.parse import urlencode
from urllib.request import urlopen

try:
    import certifi
except ImportError:
    certifi = None


class _Body(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.ignored = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("aside", "blockquote", "script", "style"):
            self.ignored += 1

    def handle_endtag(self, tag):
        if tag in ("aside", "blockquote", "script", "style"):
            self.ignored = max(0, self.ignored - 1)

    def handle_data(self, data):
        if not self.ignored and data.strip():
            self.parts.append(data.strip())


def _fetch(path):
    context = ssl.create_default_context(cafile=certifi.where() if certifi else None)
    with urlopen("https://devforum.roblox.com" + path, timeout=15, context=context) as response:
        return json.load(response)


def _original(data, topic):
    post = next((p for p in data["post_stream"]["posts"]
                 if p["post_number"] == 1 and p["topic_id"] == topic), None)
    if not post or post.get("deleted_at") or post.get("hidden"):
        raise ValueError("Missing public first post")
    day = date.fromisoformat(post["created_at"][:10])
    parser = _Body()
    parser.feed(post["cooked"])
    body = " ".join(parser.parts)
    if not body:
        raise ValueError("Missing body")
    return dict(id=f"roblox-{topic}", url=f"https://devforum.roblox.com/t/{topic}",
                role="user", summary=body, followup=body, context=data.get("title") or "",
                author_id=str(post.get("user_id") or ""), published_date=day.isoformat())


def collect_public(as_of, *, limit=8, fetch=_fetch):
    """Interleave workflow and UI requests. Never auto-approve review evidence."""
    if not 1 <= limit <= 25:
        raise ValueError("Use a limit between 1 and 25")
    start = as_of - timedelta(days=89)
    log = {"status": "COMPLETE", "searches": [], "attempts": []}
    lists = []
    for term in ("manually", "UI"):
        query = f"category:studio-features in:first after:{start - timedelta(days=1)} order:latest {term}"
        search = {"query": query}
        log["searches"].append(search)
        try:
            result = fetch("/search.json?" + urlencode({"q": query}))
            ids = [t["id"] for t in result["topics"] if type(t["id"]) is int and t["id"] > 0]
            lists.append(ids)
            search["topics"] = ids
            if result.get("grouped_search_result", {}).get("more_topics"):
                search["more_available"] = True
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            search["error"] = type(error).__name__
            log["status"] = "PARTIAL"
    topics = dict.fromkeys(t for pair in zip_longest(*lists) for t in pair if t)
    records = []
    for topic in list(topics)[:limit]:
        attempt = {"topic": topic}
        log["attempts"].append(attempt)
        try:
            row = _original(fetch(f"/t/{topic}.json"), topic)
            attempt["date"] = row["published_date"]
            if not start.isoformat() <= row["published_date"] <= as_of.isoformat():
                attempt["excluded"] = "OUT_OF_WINDOW"
                continue
            records.append(row)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            attempt["error"] = type(error).__name__
            log["status"] = "PARTIAL"
    if not records and log["status"] == "PARTIAL":
        log["status"] = "FAILED"
    return {"as_of": as_of.isoformat(), "market": "roblox", "records": records}, log
