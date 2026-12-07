import pytest

from src.extraction import market_gap_research as research


def _reference(key):
    return {"source_id": key, "role": "user", "url": f"https://example.org/{key}"}


def demand_review(name="g1", *, verified=True):
    return {
        "id": name, "name": "주문별 정산 차이 검토", "references": [_reference("one"), _reference("two")],
        "recurrence": {"verified_independent_author_count": 2 if verified else None,
                       "verified_independent_group_count": 2 if verified else None},
    }


def market_requests(*, verified=True):
    analysis = {"business_families": [{"group_ids": ["g1"]}]}
    return research.plan_supply_search(analysis, {"candidates": [demand_review(verified=verified)]})


def supply(requests, result, *, match="SAME", state="VERIFIED", kind="OFFER", key="supply", purpose="PRODUCT"):
    return {
        "market_id": requests[0]["market_id"], "purpose": purpose, "state": state,
        "url": f"https://example.org/{key}", "quote": "이 도구는 주문별 차이만 표시합니다.",
        "scope_match": match, "outcome": result, "evidence_kind": kind,
        "alternative_key": "tested-tool",
        "remaining_outcome": "정산 유형별 오류 분류" if result == "RESIDUAL_NEED" else None,
    }


def test_supply_search_keeps_distinct_outcomes_and_linked_group_mapping():
    analysis = {"business_families": [{"group_ids": ["g1", "g2", "g3"]}]}
    assessment = {"candidates": [demand_review(), {
        "id": "g3", "name": "송장 수집", "references": [_reference("three")],
    }]}
    linked = {"candidates": [{"id": "g1", "v2_group_ids": ["g2", "g1"]}, {"id": "g3"}]}
    rows = research.plan_supply_search(analysis, assessment, linked_analysis=linked)
    recon = [row for row in rows if row["group_ids"] == ["g1", "g2"]]
    invoice = [row for row in rows if row["group_ids"] == ["g3"]]
    assert {row["purpose"] for row in recon} == {"PRODUCT", "PROVIDER", "WORKAROUND"}
    assert all(row["demand_source_ids"] == ["one", "two"] for row in recon)
    assert all(row["demand_source_ids"] == ["three"] for row in invoice)
    assert recon[0]["market_id"] != invoice[0]["market_id"]


@pytest.mark.parametrize("state", [None, "EXCERPT", "BLOCKED", "NO_RESULTS"])
def test_unsearched_or_indexed_supply_is_unknown(state):
    requests = market_requests()
    obs = [supply(requests, "FULL_COVERAGE", state=state)] if state else []
    [report] = research.evaluate_market_gaps(requests, obs)
    assert report["status"] == "UNKNOWN"
    assert not report["supply_sources"]


def test_market_gap_requires_same_scope_and_residual_evidence():
    requests = market_requests()
    partial = supply(requests, "PARTIAL_COVERAGE")
    residual = supply(requests, "RESIDUAL_NEED", kind="USAGE_REPORT", key="user", purpose="WORKAROUND")
    full = supply(requests, "FULL_COVERAGE", key="complete", purpose="PROVIDER")
    supported, = research.evaluate_market_gaps(requests, [partial, residual])
    directly_served, = research.evaluate_market_gaps(requests, [full])
    conflicting, = research.evaluate_market_gaps(requests, [partial, residual, full])
    neighboring, = research.evaluate_market_gaps(requests, [{**full, "scope_match": "ADJACENT"}])
    assert supported["status"] == "GAP_CANDIDATE"
    assert supported["unserved_outcome"] == "정산 유형별 오류 분류"
    assert {source["url"] for source in supported["supply_sources"]} == {partial["url"], residual["url"]}
    assert directly_served["status"] == "COVERED"
    assert conflicting["status"] == neighboring["status"] == "UNKNOWN"
    with pytest.raises(ValueError, match="observed use"):
        research.evaluate_market_gaps(requests, [{**full, "outcome": "OBSERVED_RESOLUTION"}])
    weak = market_requests(verified=False)
    weak_report, = research.evaluate_market_gaps(weak, [partial, residual])
    assert weak_report["status"] == "UNKNOWN"
    assert "INDEPENDENT_DEMAND_UNVERIFIED" in weak_report["missing_evidence"]


def test_gap_does_not_combine_unrelated_alternatives():
    requests = market_requests()
    alternative = supply(requests, "PARTIAL_COVERAGE")
    residual = supply(requests, "RESIDUAL_NEED", kind="USAGE_REPORT", purpose="WORKAROUND", key="user")
    alternative["alternative_key"] = "tool-a"
    residual["alternative_key"] = "tool-b"
    [report] = research.evaluate_market_gaps(requests, [alternative, residual])
    assert report["status"] == "UNKNOWN"
    assert "RESIDUAL_ALTERNATIVE_UNBOUND" in report["missing_evidence"]
