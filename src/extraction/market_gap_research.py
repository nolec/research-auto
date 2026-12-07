"""Plan supply comparisons for V2 demand groups and evaluate supported market gaps."""

from collections import defaultdict

from src.source_spike.fresh_integrated_discovery import canonical, digest


_TERMS = {
    "PRODUCT": "기능 제품 기존 솔루션",
    "PROVIDER": "제공 업체 서비스 외주",
    "WORKAROUND": "해결 방법 실제 사용 후기 한계",
}
_STATES = {"VERIFIED", "EXCERPT", "BLOCKED", "NO_RESULTS"}
_OUTCOMES = {"FULL_COVERAGE", "PARTIAL_COVERAGE", "OBSERVED_RESOLUTION", "RESIDUAL_NEED", "UNKNOWN"}


def plan_supply_search(analysis: dict, assessment: dict, *, linked_analysis: dict | None = None) -> list[dict]:
    families = defaultdict(set)
    for family in analysis.get("business_families", []):
        members = family["group_ids"]
        for group_id in members:
            families[group_id].update(members)
    links = {row["id"]: row["v2_group_ids"] for row in (linked_analysis or {}).get("candidates", [])
             if "v2_group_ids" in row}
    requests = []
    for candidate in assessment["candidates"]:
        group_ids = sorted(set(links.get(candidate["id"], [candidate["id"]])))
        source_ids = sorted({row["source_id"] for row in candidate["references"]
                             if row["role"] in ("user", "buyer")})
        if not source_ids:
            continue
        recurrence = candidate.get("recurrence", {})
        authors = recurrence.get("verified_independent_author_count") or 0
        groups = recurrence.get("verified_independent_group_count") or 0
        outcome = candidate["name"]
        market = {
            "market_id": "market-" + digest(group_ids)[:16],
            "candidate_id": candidate["id"],
            "group_ids": group_ids,
            "related_group_ids": sorted(set().union(*(families[group_id] for group_id in group_ids)) - set(group_ids)),
            "demand_source_ids": source_ids,
            "target_outcome": outcome,
            "verified_independent_demand": min(authors, groups, len(source_ids)) >= 2,
        }
        requests.extend({**market, "query": f'{outcome} {terms}', "purpose": purpose}
                        for purpose, terms in _TERMS.items())
    return requests


def _verified_observation(row):
    quote = row.get("quote")
    outcome = row.get("outcome")
    evidence_kind = row.get("evidence_kind")
    if (canonical(row.get("url")) is None or not isinstance(quote, str) or not quote.strip()
            or row.get("scope_match") not in ("SAME", "ADJACENT", "UNKNOWN")
            or outcome not in _OUTCOMES or evidence_kind not in ("OFFER", "USAGE_REPORT")):
        raise ValueError("Verified supply requires a public URL, quote, scoped outcome, and evidence kind")
    if outcome in ("OBSERVED_RESOLUTION", "RESIDUAL_NEED") and evidence_kind != "USAGE_REPORT":
        raise ValueError("Resolution or residual need requires observed use")
    if outcome == "RESIDUAL_NEED" and (
            not isinstance(row.get("remaining_outcome"), str) or not row["remaining_outcome"].strip()):
        raise ValueError("Residual need requires the remaining outcome")
    key = row.get("alternative_key")
    if outcome in ("PARTIAL_COVERAGE", "RESIDUAL_NEED") and (not isinstance(key, str) or not key.strip()):
        raise ValueError("Partial coverage and residual need require the observed alternative key")
    names = ("purpose", "url", "quote", "scope_match", "outcome", "evidence_kind")
    return {**{field: row[field] for field in names}, "remaining_outcome": row.get("remaining_outcome"),
            "alternative_key": key.strip().casefold() if isinstance(key, str) else None}


def evaluate_market_gaps(requests: list[dict], observations: list[dict]) -> list[dict]:
    by_market = defaultdict(dict)
    for request in requests:
        market_id, purpose = request["market_id"], request["purpose"]
        if purpose in by_market[market_id]:
            raise ValueError("Duplicate market supply request")
        by_market[market_id][purpose] = request

    seen = defaultdict(list)
    verified = defaultdict(list)
    for row in observations:
        market_id, purpose, state = row["market_id"], row["purpose"], row["state"]
        if purpose not in by_market.get(market_id, {}) or state not in _STATES:
            raise ValueError("Unknown supply request or observation status")
        seen[market_id].append({"purpose": purpose, "state": state, "url": row.get("url")})
        if state == "VERIFIED":
            evidence = _verified_observation(row)
            if evidence not in verified[market_id]:
                verified[market_id].append(evidence)

    reports = []
    for market_id, purposes in by_market.items():
        request = next(iter(purposes.values()))
        sources = verified[market_id]
        same = [row for row in sources if row["scope_match"] == "SAME"]
        outcomes = {row["outcome"] for row in same}
        residual = [row for row in same if row["outcome"] == "RESIDUAL_NEED"]
        partial_keys = {row["alternative_key"] for row in same if row["outcome"] == "PARTIAL_COVERAGE"}
        matched = [row for row in residual if row["alternative_key"] in partial_keys]
        covered = bool(outcomes & {"FULL_COVERAGE", "OBSERVED_RESOLUTION"})
        partial = "PARTIAL_COVERAGE" in outcomes
        independent = request["verified_independent_demand"]
        missing = []
        if covered and residual:
            missing.append("CONFLICTING_SUPPLY_EVIDENCE")
        elif not covered:
            if not independent:
                missing.append("INDEPENDENT_DEMAND_UNVERIFIED")
            if not partial:
                missing.append("PARTIAL_ALTERNATIVE_UNVERIFIED")
            if not residual:
                missing.append("RESIDUAL_NEED_UNVERIFIED")
            elif partial and not matched:
                missing.append("RESIDUAL_ALTERNATIVE_UNBOUND")
        status = "UNKNOWN"
        if covered and not residual:
            status = "COVERED"
        elif not covered and not missing:
            status = "GAP_CANDIDATE"
        keys = ("market_id", "candidate_id", "group_ids", "related_group_ids", "demand_source_ids",
                "target_outcome", "verified_independent_demand")
        reports.append({
            **{key: request[key] for key in keys},
            "status": status,
            "supply_sources": sources,
            "supply_observations": seen[market_id],
            "unsearched_purposes": sorted(set(purposes) - {row["purpose"] for row in seen[market_id]}),
            "unserved_outcome": " / ".join(sorted({
                row["remaining_outcome"] for row in (matched if status == "GAP_CANDIDATE" else residual)
            })) or None,
            "missing_evidence": missing,
        })
    return reports
