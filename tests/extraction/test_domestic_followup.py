from datetime import date

import pytest

from src.extraction import domestic_followup as followup


TODAY = date(2026, 12, 8)
SEED = {"id": "seed", "url": "https://www.alba.co.kr/story/albastory/Detail?bidx=497380",
        "role": "user", "summary": "예매 내역을 통합하고 싶어요.", "published_date": "2026-12-07"}
OTHER = {**SEED, "id": "other", "url": "https://www.fmkorea.com/23"}
CANDIDATES = [
    {"id": "g1", "name": "예매 내역 통합", "decision": "HOLD",
     "references": [{"source_id": "seed", "role": "user"}]},
    {"id": "g2", "name": "일정 공유", "decision": "HOLD",
     "references": [{"source_id": "other", "role": "user"}]},
]
CHOICE = {"document_id": "domestic-followup", "candidate_id": "g1", "reason": "사용자가 결과물을 요청함",
          "demand_query": "예매 내역 통합 불편", "naver_query": "예매 내역 모아서 보기",
          "product_query": "예매 내역 통합 앱", "provider_query": "예매 내역 통합 서비스 업체"}


def test_model_selects_only_grounded_candidate_and_builds_distinct_queries():
    def choose(stage, rows, prompt, schema):
        assert [row["id"] for row in rows] == ["g1"]
        assert rows[0]["sources"][0]["summary"] == SEED["summary"]
        return CHOICE

    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], covered_ids={"g2"}, call=choose)
    assert plan["window"] == ["2026-09-10", "2026-12-08"]
    assert plan["seed_records"] == [SEED]
    assert plan["selected"]["candidate_id"] == "g1"
    assert {x["surface"] for x in plan["requests"]} == {"WEB", "NAVER_CAFE", "NAVER_KIN"}
    assert {x["purpose"] for x in plan["requests"]} == {"DEMAND", "PRODUCT", "PROVIDER"}
    with pytest.raises(ValueError, match="unlisted candidate"):
        followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], covered_ids={"g2"},
                            call=lambda *args: {**CHOICE, "candidate_id": "g2"})
    with pytest.raises(ValueError, match="distinct Korean"):
        followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: {
            **CHOICE, "product_query": CHOICE["demand_query"],
        })


def test_packet_retains_seed_and_excludes_rediscovery_and_other_seed_cases():
    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    repeated = {**SEED, "id": "repeat", "url": SEED["url"] + "&page=2", "access": "ORIGINAL"}
    new = {**OTHER, "id": "new", "url": "https://www.fmkorea.com/25", "access": "ORIGINAL"}
    observations = [{"request_id": "demand-web", "method": "DIRECT_BROWSER",
                     "search_url": "https://search.example.org/?q=known",
                     "status": "COMPLETE", "hits": [repeated, {**OTHER, "access": "ORIGINAL"}, new]}]
    packet, coverage = followup.prepare_packet(plan, observations)
    assert [row["id"] for row in packet["records"]] == ["seed", "new"]
    assert coverage["new_source_ids"] == ["new"]
    assert [hit["reason"] for hit in coverage["requests"]["demand-web"]["hits"]][:2] == [
        "SEED_ALREADY_SEEN", "SEED_ALREADY_SEEN",
    ]


def test_market_only_uses_v2_group_with_seed_and_bound_supply_quote():
    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    demand = {**OTHER, "id": "new-demand"}
    supply = {**OTHER, "id": "product", "role": "alternative", "summary": "예매 내역을 통합합니다."}
    reviews = [{"source_id": "product", "purpose": "PRODUCT", "quote": supply["summary"],
                "scope_match": "SAME", "outcome": "FULL_COVERAGE", "evidence_kind": "OFFER"}]
    direct = {"candidates": [CANDIDATES[0], {**CANDIDATES[1],
              "references": [{"source_id": "new-demand", "role": "user"}]}]}
    packet = {"records": [SEED, demand, supply]}
    result = followup.judge_market(plan, packet, {"business_families": []}, direct, reviews,
                                  {"product": {"PRODUCT"}})
    assert result["market"]["status"] == "COVERED"
    assert result["matched_new_demand_ids"] == []
    assert result["separate_new_demand_ids"] == ["new-demand"]
    with pytest.raises(ValueError, match="verified source"):
        followup.judge_market(plan, packet, {}, direct, [{**reviews[0], "quote": "없는 인용"}],
                              {"product": {"PRODUCT"}})
    with pytest.raises(ValueError, match="verified source"):
        followup.judge_market(plan, packet, {}, direct, reviews, {"product": {"PROVIDER"}})


def test_direct_user_workaround_can_support_same_alternative_gap():
    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    demand = {**OTHER, "id": "use", "summary": "통합 앱을 써도 일부 예매를 볼 수 없어요."}
    offer = {**OTHER, "id": "tool", "role": "alternative", "summary": "일부 예매만 불러옵니다."}
    card = {**CANDIDATES[0], "references": [*CANDIDATES[0]["references"],
            {"source_id": "use", "role": "user"}],
            "recurrence": {"verified_independent_author_count": 2, "verified_independent_group_count": 2}}
    comparison = [
        {"source_id": "tool", "purpose": "PRODUCT", "evidence_kind": "OFFER", "quote": offer["summary"],
         "scope_match": "SAME", "outcome": "PARTIAL_COVERAGE", "alternative_key": "existing"},
        {"source_id": "use", "purpose": "WORKAROUND", "evidence_kind": "USAGE_REPORT", "quote": demand["summary"],
         "scope_match": "SAME", "outcome": "RESIDUAL_NEED", "remaining_outcome": "나머지 예매 통합",
         "alternative_key": "existing"},
    ]
    result = followup.judge_market(plan, {"records": [SEED, demand, offer]}, {}, {"candidates": [card]},
                                  comparison, {"tool": {"PRODUCT"}, "use": {"DEMAND"}})
    assert result["matched_new_demand_ids"] == ["use"]
    assert result["market"]["status"] == "GAP_CANDIDATE"


def test_next_plan_skips_tried_candidate_and_previously_read_originals():
    prior = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    previously_read = "https://www.fmkorea.com/40"
    coverage = {"plan_sha256": followup.digest(prior), "requests": {"demand-web": {
        "hits": [{"url": previously_read, "access": "ORIGINAL", "reason": None},
                 {"url": "https://www.fmkorea.com/41", "access": "BLOCKED", "reason": "ACCESS_BLOCKED"}],
    }}}
    outcome = {"plan_sha256": followup.digest(prior), "status": "ASSESSED",
               "matched_new_demand_ids": [], "market": {"status": "UNKNOWN"}}
    history = followup.advance_history(prior, coverage, outcome)
    same_candidate = {**CANDIDATES[0], "id": "g3", "name": "  예매 내역   통합 "}
    seen_anchor = {**OTHER, "id": "already-read", "url": previously_read}
    already_explored = {**CANDIDATES[1], "id": "g4", "name": "예약일 달력 공유",
                        "references": [{"source_id": "already-read", "role": "user"}]}
    def pick(stage, input_data, prompt, schema):
        assert [row["id"] for row in input_data["candidates"]] == ["g2"]
        assert input_data["previous_needs"] == ["예매 내역 통합"]
        return {**CHOICE, "candidate_id": "g2"}

    next_plan = followup.build_plan(TODAY, [*CANDIDATES, same_candidate, already_explored],
                                    [SEED, OTHER, seen_anchor], history=history, call=pick)
    assert next_plan["selected"]["candidate_id"] == "g2"
    assert next_plan["seed_records"] == [OTHER]
    assert next_plan["history"]["attempts"][0]["reason"] == "NO_SAME_TASK_CASES"

    observation = {"request_id": "demand-web", "method": "DIRECT_BROWSER", "status": "COMPLETE",
                   "search_url": "https://example.org/search", "hits": [
                       {**OTHER, "id": "previous", "url": previously_read + "?ref=search", "access": "ORIGINAL"},
                       {**OTHER, "id": "read-now", "url": "https://www.fmkorea.com/41", "access": "ORIGINAL"},
                   ]}
    packet, audit = followup.prepare_packet(next_plan, [observation])
    assert [r["id"] for r in packet["records"]] == ["other", "read-now"]
    assert audit["requests"]["demand-web"]["hits"][0]["reason"] == "SEED_ALREADY_SEEN"


def test_verified_independent_case_stops_rotation_and_ambiguous_scope_is_not_a_negative():
    scoped = {"status": "ASSESSED", "matched_new_demand_ids": ["new"],
              "independent_new_demand_ids": ["new"]}
    assert followup.rotation_reason(scoped) == "INDEPENDENT_CASE_FOUND"
    assert followup.rotation_reason({**scoped, "independent_new_demand_ids": []}) == "INDEPENDENCE_UNVERIFIED"
    assert followup.rotation_reason({**scoped, "status": "AMBIGUOUS_SEED_SCOPE"}) == "NEEDS_SCOPE_REVIEW"


def test_next_starts_index_search_after_selecting_currently_eligible_candidate(tmp_path, monkeypatch):
    import json

    from src.extraction import domestic_web_search_cli as cli

    previous = tmp_path / "previous"
    previous.mkdir()
    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    (previous / "search-plan.json").write_text(json.dumps(plan))
    outcome = {"plan_sha256": followup.digest(plan), "status": "ASSESSED", "matched_new_demand_ids": []}
    (previous / "market-followup.json").write_text(json.dumps(outcome))
    next_plan = {**plan, "selected": {**plan["selected"], "candidate_id": "g2"}}
    calls = []

    def plan_next(seed, day, days, *, previous_run):
        assert previous_run == previous
        assert day == TODAY
        return next_plan

    def search(input_plan, *, seen_urls):
        assert seen_urls == {followup.canonical(url) for url in input_plan["seen_source_urls"]}
        calls.append(input_plan["selected"]["candidate_id"])
        return [{"status": "COMPLETE"}]

    monkeypatch.setattr(followup, "plan_from_run", plan_next)
    monkeypatch.setattr(cli, "run_index_search", search)
    result = cli._start_next(tmp_path / "seed", previous, tmp_path / "new", TODAY, 90)
    assert result["reason"] == "NO_SAME_TASK_CASES"
    assert calls == ["g2"]
    assert json.loads((tmp_path / "new/web-observations.json").read_text())["plan_sha256"] == followup.digest(next_plan)

    outcome.update(matched_new_demand_ids=["new"], independent_new_demand_ids=["new"])
    (previous / "market-followup.json").write_text(json.dumps(outcome))
    assert cli._start_next(tmp_path / "seed", previous, tmp_path / "stopped", TODAY, 90) == {
        "status": "NOT_ADVANCED", "reason": "INDEPENDENT_CASE_FOUND",
    }
    assert calls == ["g2"]
    assert not (tmp_path / "stopped").exists()


def test_already_seen_index_result_is_marked_without_reopening_it():
    plan = followup.build_plan(TODAY, CANDIDATES, [SEED, OTHER], call=lambda *args: CHOICE)
    result = {"request_id": "demand-web", "method": "WEB_INDEX", "status": "COMPLETE",
              "search_url": None, "hits": [{"id": "already-known", "access": "EXCERPT",
                                          "url": SEED["url"] + "&page=2"}]}
    packet, coverage = followup.prepare_packet(plan, [result])
    assert [row["id"] for row in packet["records"]] == ["seed"]
    [hit] = coverage["requests"]["demand-web"]["hits"]
    assert hit["reason"] == "SEED_ALREADY_SEEN"
    assert hit["access"] == "EXCERPT"


def test_two_reviewed_new_sources_can_establish_independence_without_a_seed_quote():
    def evidence(key, author, group, quote):
        return {"document_id": key, "kind": "problem", "author_hash": author,
                "evidence_group_id": group, "quote": quote}

    candidate = {"reviewed_evidence": [
        evidence("kin", "author-one", "thread-one", "게임 화면이 검게 변함"),
        evidence("inven", "author-two", "thread-two", "게임 실행 중 화면과 입력이 멈춤"),
    ]}
    assert followup._independent_new_demand(candidate, {"seed"}, {"kin", "inven"}) == ["inven", "kin"]
    candidate["reviewed_evidence"][1]["evidence_group_id"] = "thread-one"
    assert followup._independent_new_demand(candidate, {"seed"}, {"kin", "inven"}) == []


def test_followup_keeps_new_reviews_from_a_seen_app_on_demand_side():
    app = "https://apps.apple.com/kr/app/notes/id6464237904"
    seed = {**SEED, "url": app + "?reviewId=101", "role": "user"}
    plan = followup.build_plan(TODAY, CANDIDATES, [seed, OTHER], call=lambda *args: CHOICE)
    plan["seen_source_urls"].append(app)
    new = {**seed, "id": "new", "url": app + "?reviewId=102"}
    calls = []

    def verify(hit):
        calls.append(hit["id"])
        return [{**row, "access": "ORIGINAL", "market": "domestic"} for row in (seed, new)], None

    observations = [
        {"request_id": request, "method": "WEB_INDEX", "search_url": None, "status": "COMPLETE",
         "hits": [{"id": request, "url": app, "access": "EXCERPT"}]}
        for request in ("demand-web", "supply-product")
    ]
    packet, coverage = followup.prepare_packet(plan, observations, verify_index_records=verify)
    assert calls == ["demand-web"]
    assert [row["id"] for row in packet["records"]] == ["seed", "new"]
    assert coverage["new_source_ids"] == ["new"]
    assert coverage["requests"]["supply-product"]["accepted_source_ids"] == []
    assert any(row["reason"] == "SEED_ALREADY_SEEN" for row in coverage["requests"]["demand-web"]["hits"])
