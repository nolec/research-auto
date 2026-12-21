"""Collect or validate public Roblox Studio sources and send them to existing V2."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from jsonschema import ValidationError

from src.extraction import cross_source_discovery
from src.extraction.roblox_public import collect_public
from src.extraction.codex_cli_diagnostic import _private_create
from src.source_spike.fresh_integrated_discovery import canonical, digest


def _post_identity(identity):
    host, path = identity
    parts = path.split("/")[2:] if host == "devforum.roblox.com" and path.startswith("/t/") else []
    if parts and not (parts[0].isascii() and parts[0].isdigit()):
        parts = parts[1:]
    if not 1 <= len(parts) <= 2 or not all(part.isascii() and part.isdigit() for part in parts):
        return None
    return int(parts[0]), int(parts[1]) if len(parts) == 2 else 1


def _review_evidence(row, thread):
    quote = row.get("reviewed_problem_quote")
    author = row.get("author_id")
    if quote is None:
        return None
    if not isinstance(quote, str) or not quote.strip() or not any(
        isinstance(row.get(field), str) and quote in row[field] for field in ("summary", "followup")
    ):
        raise ValueError(f"Reviewed quote is absent from Roblox source {row['id']}")
    if not isinstance(author, str) or not author.strip():
        return None
    return {
        "evidence_id": f"{row['id']}:problem", "document_id": row["id"],
        "source_url": row["url"], "published_at": row["published_date"] + "T00:00:00Z",
        "author_hash": digest(["roblox-devforum", author.strip().casefold()]),
        "community": "Roblox DevForum", "evidence_group_id": f"devforum:{thread}",
        "kind": "problem", "quote": quote,
        "interpretation": "Problem or desired outcome reviewed against the saved source.",
        "confidence": 1,
    }


def prepare(spec):
    if not isinstance(spec, dict) or spec.get("market") != "roblox" or not isinstance(spec.get("records"), list):
        raise ValueError("Expected a saved Roblox market packet")
    end = date.fromisoformat(spec["as_of"])
    start = end - timedelta(days=89)
    selected, excluded = {}, {}
    seen_ids = set()
    for raw in spec["records"]:
        source_id = raw["id"]
        if not isinstance(source_id, str) or not source_id.strip() or source_id in seen_ids:
            raise ValueError("Roblox sources require unique IDs")
        seen_ids.add(source_id)
        url = canonical(raw.get("url"))
        role = raw.get("role")
        if url is None or role not in ("user", "buyer", "alternative"):
            raise ValueError(f"Roblox source {source_id} needs an HTTPS URL and a supported role")
        post = _post_identity(url)
        demand = role != "alternative"
        if (demand and post is None) or (not demand and url[0] not in ("devforum.roblox.com", "create.roblox.com")):
            excluded[source_id] = "OUTSIDE_ROBLOX_MARKET"
            continue
        row = dict(raw)
        published = row.get("published_date")
        day = date.fromisoformat(published) if published is not None else None
        if demand and day is None:
            excluded[source_id] = "DATE_UNKNOWN"
            continue
        if demand and not start <= day <= end:
            excluded[source_id] = "OUT_OF_WINDOW"
            continue
        record_key = ("post", *post) if post is not None else url
        row["published_date"] = day.isoformat() if day is not None else None
        review = _review_evidence(row, post[0]) if demand else None
        if record_key in selected:
            previous, previous_review = selected[record_key]
            reason = "DUPLICATE_POST" if post is not None else "DUPLICATE_URL"
            # The copy with a verified quote may lack the original repost marker.
            event_key = previous.get("event_key") or row.get("event_key")
            if event_key:
                previous["event_key"] = row["event_key"] = event_key
            if previous_review or not review:
                excluded[source_id] = reason
                continue
            excluded[previous["id"]] = reason
        selected[record_key] = (row, review)

    records = [row for row, _ in selected.values()]
    evidence = [review for _, review in selected.values() if review]
    packet = {"as_of": end.isoformat(), "records": records, "reviewer": spec.get("reviewer"),
              "evidence": evidence}
    if records:
        cross_source_discovery.prepare(packet)
    coverage = {"market": "roblox", "window": [start.isoformat(), end.isoformat()],
                "included_source_ids": [row["id"] for row in records],
                "reviewed_source_ids": [row["document_id"] for row in evidence],
                "excluded": excluded, "input_sha256": digest(spec)}
    return packet, coverage


def run(spec, root, *, call=None):
    packet, coverage = prepare(spec)
    root.mkdir(mode=0o700, parents=True, exist_ok=False)
    _private_create(root / "roblox-coverage.json", coverage)
    if any(row["role"] != "alternative" for row in packet["records"]):
        event_keys = {row["id"]: row["event_key"] for row in packet["records"] if row.get("event_key")}
        result = cross_source_discovery.run(packet, root / "v2-run", call=call, event_keys=event_keys)
    else:
        result = {"status": "NO_VERIFIED_DEMAND", "documents": len(packet["records"])}
    _private_create(root / "result.json", result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", type=Path)
    source.add_argument("--live", action="store_true")
    parser.add_argument("--as-of", type=date.fromisoformat, default=date.today())
    parser.add_argument("--limit", type=int, default=8)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--check", action="store_true")
    mode.add_argument("--out-dir", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.live:
            if not args.out_dir:
                parser.error("--live requires --out-dir")
            args.out_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
            spec, log = collect_public(args.as_of, limit=args.limit)
            _private_create(args.out_dir / "collection.json", log)
            _private_create(args.out_dir / "originals.json", spec)
            if log["status"] == "FAILED":
                parser.error("Public collection failed. See collection.json")
            args.out_dir = args.out_dir / "assessment"
        else:
            spec = json.loads(args.input.read_text(encoding="utf-8"))
        if args.check:
            _, result = prepare(spec)
        else:
            result = run(spec, args.out_dir)
    except (KeyError, OSError, TypeError, ValueError, ValidationError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False))
    return int(result.get("status") == "INCOMPLETE")


if __name__ == "__main__":
    raise SystemExit(main())
