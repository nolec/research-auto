# Market Gap and Entry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-subagent-driven-development (recommended) or superpowers-executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 여러 국내 수요 신호를 시장 단위로 묶고, 확인된 공급의 공백과 접근 가능한 진입 기회를 근거와 함께 보여준다.

**Architecture:** 기존 V2 작업군·대안 링크와 검토 판정을 재사용한다. 출처 검토와 실행 조건을 판정에 전달하는 문제를 고친 뒤, V2 가족군을 출발점으로 공급을 조사하고 새 시장 조사 결과물을 생성한다. 기존 V2 판정과 별도로 시장 후보와 직접 수주 후보의 근거를 보여준다.

**Tech Stack:** Python 표준 라이브러리, 기존 jsonschema와 pytest, V2 분석 JSON과 검토 JSON, Markdown 결과.

**Spec:** [프로젝트 목표 2·3단계](../../project-goal.md). [국내 탐색 계획](2026-12-07-domestic-web-discovery.md)이 생성한 국내 원문, 검색 범위와 V2 실행을 재사용한다. 저장된 완료 V2 실행으로도 독립 검증한다.

## Global Constraints

- 공급을 보지 않았거나 검색이 차단됐으면 시장 공백은 미확인이다. 기존 제품에 기능이 있다는 사실, 사용자 업무에서 실제 해결된 결과, 공급의 미충족 범위를 구분한다.
- V2의 최근성·독립 근거·비용 기준, 기존 `HOLD`·`REVIEW`·`REJECT` 의미와 과거 결과를 보존한다. 게시 예산, 지불 의사, 실제 거래를 구분한다.
- 웹·앱 개발, 서비스·자동화, 직접 수주를 모두 진입 경로로 다룬다. 모집 중인 발주 한 건은 직접 지원할 근거가 될 수 있다. 시장 전체의 수요와 공급을 평가하는 근거는 별도로 제시한다.
- 조사 단계에서 외부 지원·제안 제출은 수행하지 않는다. 사용자 실행 결과를 출처가 있는 관측으로 추가할 수 있게 한다.
- 감사 기준의 기존 작업 중 변경과 체크포인트를 보존하고 새 출력 폴더를 사용한다. 사용자에게 승인받은 작업 파일만 커밋한다.

## Review Focus

- 충분한 검토 인용이 있더라도 검토값이 다른 후보나 다른 분석 해시에 귀속되면 반영하면 안 된다. Task 1.
- 제품 소개의 기능 문구는 실제 사용 성공이 아니다. 확인되지 않은 기능이나 조사 실패는 공급 공백으로 올리지 않는다. Task 2.
- 이미 해결된 인접 기능과 아직 남은 같은 고객의 요구가 함께 보이면 해당 요구 범위에서만 시장 공백을 판단한다. Task 2.
- 마감됐거나 모집 상태 미상인 공고는 바로 지원하는 대상이 될 수 없다. Task 3.
- 게시 예산만 들어왔을 때 실제 지불과 납품 상태는 미확인으로 남는다. Task 3.

---

### Task 1: V2 판정에 후보별 검토 조건 연결

**Files:**
- Modify: `src/extraction/cross_source_discovery.py:409`, `src/extraction/candidate_assessment.py:109`의 검토 조건 검증 재사용 범위
- Test: `tests/extraction/test_cross_source_discovery.py`, `tests/extraction/test_candidate_assessment.py`

**Interfaces:**

- `apply_candidate_checks(run_root: Path, checks_path: Path, out_dir: Path) -> dict`를 교차 출처 모듈에 추가한다. `run_root`는 완료된 교차 출처 실행의 `assessment.json`, `intake.json`, `source-review.json` 및 실제 사용한 분석 파일을 갖는다. 분석은 `linked-analysis.json` 또는 `v2/result.json` 중 기존 판정의 해시와 일치하는 파일을 사용한다.
- 새 입력은 `{"analysis_sha256", "reviewer", "candidates"}` 구조다. `candidates`는 유효 후보 ID를 키로 하고 `counter`, `blocker`, `scope`, `online`, `solo`, `initial_cost_krw`는 기존 `checks` 형식이다. 기존 `source-review.json`의 근거와 검토 출처는 보존한다. 새 `out_dir`에 원래 인용과 새 확인 조건을 결합한 `review.json`, 각 검토 출처와 해시, 새 `assessment.json`, `review.md`를 쓴다.
- CLI는 `python3 -B -m src.extraction.cross_source_discovery --apply-checks RUN_DIR --checks CHECKS.json --out-dir NEW_OUTPUT`을 지원한다. `--apply-checks`는 신규 패킷 실행·재생 인자와 배타적이다. 검토 경로는 완료된 분석을 읽고 기존 판정만 다시 적용한다.

- [ ] **Step 1: 회귀 테스트 추가.** `test_apply_candidate_checks_restores_review_with_same_evidence`는 기존 `test_source_bound_review_can_reach_review_and_cost_gate_stays_separate`의 독립 원문 10건과 검토 근거 18개를 재사용한다.

  ```python
  assert before["decision"] == "HOLD"
  assert after["decision"] == "REVIEW"
  assert after["reviewed_evidence"] == before["reviewed_evidence"]
  assert after["execution"]["fit"] == "PASS"
  ```

  `test_apply_candidate_checks_rejects_foreign_analysis_or_candidate`는 다른 해시 또는 없는 후보 ID를 보내고 오류가 발생하며 새 판정은 기록되지 않는지 검사한다. 두 테스트에서 모델 호출은 검증용 실패 함수로 치환한다. 기존 `500_000` 통과 및 `500_001` 거절 회귀를 유지한다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/extraction/test_cross_source_discovery.py -k apply_candidate_checks`는 진입점 부재로 실패한다.
- [ ] **Step 3: 검토 조건 전달 구현.** 기존 `assessment.assess_run(..., review_path=...)`로 다시 판정한다. 현재 분석·수집·검토 파일을 저장된 해시로 확인하고 승인된 확인 조건만 합친다. `CLEAR` 또는 진입 적합 조건을 모델 가설에서 자동 채우지 않는다.
- [ ] **Step 4: GREEN 확인.** Step 2 명령과 `python3 -B -m pytest -q tests/extraction/test_cross_source_discovery.py tests/extraction/test_candidate_assessment.py`가 통과한다.
- [ ] **Step 5: 승인된 범위 커밋.** 판정 연결 수정과 회귀 테스트를 `fix: carry reviewed candidate checks into V2 assessment`로 커밋한다.

### Task 2: 수요군별 공급 조사와 공백 후보 판정

**Files:**
- Create: `src/extraction/market_gap_research.py`
- Test: `tests/extraction/test_market_gap_research.py`

**Interfaces:**

- `plan_supply_search(analysis: dict, assessment: dict, *, linked_analysis: dict | None = None) -> list[dict]`는 교차 출처 `v2/result.json`의 `business_families[].group_ids`와 실제 판정의 `references`를 이용한다. 연결 판정에서 그룹 ID가 바뀌면 `linked_analysis["candidates"][...]["v2_group_ids"]`로 각 최종 그룹을 원래 그룹에 대응시킨다. 요청은 `market_id`, `group_ids`, `demand_source_ids`, `target_outcome`, `query`, `purpose`(`PRODUCT`, `PROVIDER`, `WORKAROUND`)를 갖는다. `market_id`는 같은 고객·요구 결과로 확인한 그룹의 정렬된 원래 ID 집합에서 생성한다. 결과가 다른 작업은 별도 ID 집합을 갖는다.
- `evaluate_market_gaps(requests: list[dict], observations: list[dict]) -> list[dict]`는 시장별 `status`(`UNKNOWN`, `COVERED`, `GAP_CANDIDATE`), `demand_source_ids`, `supply_sources`, `unserved_outcome`, `missing_evidence`를 생성한다. 관측은 `market_id`, `purpose`, `state`(`VERIFIED`, `EXCERPT`, `BLOCKED`, `NO_RESULTS`), `url`, `quote`, `scope_match`(`SAME`, `ADJACENT`, `UNKNOWN`), `outcome`(`FULL_COVERAGE`, `PARTIAL_COVERAGE`, `OBSERVED_RESOLUTION`, `RESIDUAL_NEED`, `UNKNOWN`)을 갖는다. `PARTIAL_COVERAGE`와 `RESIDUAL_NEED`는 원문에서 확인한 동일 대안의 `alternative_key`를 공유해야 한다. `FULL_COVERAGE`는 제안된 결과를 현재 공급이 제공한다는 관측이다. `OBSERVED_RESOLUTION`은 그 업무에서 실제 사용 결과다.
- 첫 분류 기준은 제안으로 문서화한다. `GAP_CANDIDATE`는 관련 수요가 독립 출처들에서 확인되고, 같은 작업에 적용 가능한 기존 대안과 그 뒤에 남은 요구를 원문에서 확인한 경우다. 독립성은 검토 기록으로 확인하며 URL 개수만으로 판단하지 않는다. `COVERED`는 같은 고객 범위·요구 결과를 충족하는 공급 근거가 있고 해당 범위의 미충족 근거가 없는 경우다. 확인된 적합 대안과 미충족 보고가 충돌하면 `UNKNOWN`으로 유지하고 확인할 차이를 적는다. 이 분류는 기존 V2 승격 기준과 별개다.

- [ ] **Step 1: 시장 공백 테스트 추가.** `test_supply_search_keeps_distinct_outcomes_and_linked_group_mapping`은 기존 가족군 내 요청 대상이 다른 작업과 여러 원래 그룹이 합쳐진 판정을 섞고, `demand_source_ids` 중복이나 대상 결과의 교차 연결 없이 비교 요청이 나오는지 검사한다. `test_unsearched_or_indexed_supply_is_unknown`은 미실행·발췌·차단·검색 결과 없음에서 `status == "UNKNOWN"`을 각각 검사한다.

  ```python
  assert supported_residual["status"] == "GAP_CANDIDATE"
  assert directly_served["status"] == "COVERED"
  assert conflicting_evidence["status"] == "UNKNOWN"
  assert neighboring_feature["status"] == "UNKNOWN"
  ```

  `test_market_gap_requires_same_scope_and_residual_evidence`에서 위 네 경우를 실제 입력 스키마로 고정하고, 후보에 남은 요구와 인용 URL이 모두 기록되는지 검사한다. 기능 문서만으로 `OBSERVED_RESOLUTION`을 생성하면 입력이 거부되도록, 후자의 원문은 사용 결과를 명시한 관측이어야 한다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/extraction/test_market_gap_research.py`는 모듈 또는 기능 부재로 실패한다.
- [ ] **Step 3: 공급 조사 요청과 분류 구현.** 가족군은 관련 수요를 찾는 단서로 쓰고, 구매자와 요구 결과가 다른 세부 작업은 분리한다. 제품, 공급자와 직접 해결법 검색은 국내 탐색 계획의 관측·출처 규칙을 따른다. 비교는 공급자의 제목이 아니라 실제 근거에 드러난 업무와 납품 범위를 기준으로 한다.
- [ ] **Step 4: GREEN 확인.** Step 2 명령이 통과한다. 기존 V2 분석을 대상으로 신규 블루오션 분류를 생성하고 원래 `assessment.json`의 해시가 유지되는지 확인한다.
- [ ] **Step 5: 승인된 범위 커밋.** 시장 공백 판단 모듈과 테스트를 `feat: assess domestic supply gaps from verified evidence`로 커밋한다.

### Task 3: 개발·서비스·수주 진입 기회 출력

**Files:**
- Create: `src/extraction/market_entry_report.py` (보고서 조립·CLI)
- Test: `tests/extraction/test_market_entry_report.py`
- Modify: `README.md`, `docs/project-structure.md` (실행 결과와 검증 범위 설명)

**Interfaces:**

- `build_entry_report(markets: list[dict], leads: list[dict], outcomes: list[dict] | None = None) -> dict`는 `markets`, `contract_leads`, `outcomes`를 반환한다. 시장 카드는 `market_id`, `target_customer`, `requested_outcome`, `gap_status`, `evidence_urls`, `delivery_scope`, `route`(`BUILD_PRODUCT`, `OFFER_SERVICE`, `VERIFY_FIRST`), `next_action`, `why`를 갖는다. 수주 카드는 별도 `route="APPLY_CONTRACT"`에 `original_url`, `checked_at`, `recruitment_status`, `posted_budget`, `delivery_scope`, `deadline`, `next_action`을 요구한다. 수요·공급으로부터 확인되지 않은 고객·공급 범위나 지불 사실은 추정값 또는 미확인으로 표시한다.
- `python3 -B -m src.extraction.market_entry_report plan --v2-run DIR [--reviewed-run CHECKED_OUTPUT] --out-dir NEW_OUTPUT`의 `DIR`은 `assessment.json`이 있는 교차 출처 실행 폴더다. 첫 계획의 출력이라면 `v2-run/v2/`다. 이 명령은 기준 분석과 원문 스냅샷 해시를 `supply-search-plan.json`에 저장한다. 같은 출력 경로에서 `report --run-dir NEW_OUTPUT --observations FILE --entry-reviews FILE [--outcomes FILE] [--as-of DATE]`는 `market-gaps.json`, `entry-opportunities.json`, `entry-opportunities.md`를 생성한다. 관측 파일은 `{"plan_sha256", "observations"}`, 검토 파일은 `{"plan_sha256", "markets", "leads"}`이며 해시가 같아야 한다. 검토된 고객·제안 범위·공고 상태는 기존 원문 ID와 URL에 연결한다. 검토 없는 시장은 `VERIFY_FIRST`다.
- 실행 결과는 `market_id` 또는 공고 `original_url`에 연결하고 `event`(`OFFERED`, `APPLIED`, `USED`, `PAID`, `DELIVERED`), `recorded_at`, `reference`를 보존한다. 각 사건은 사용자가 제공한 기록이나 확인된 출처로만 반영한다.

- [ ] **Step 1: 보고서·CLI 테스트 추가.** `test_reports_development_and_service_with_grounded_next_action`은 같은 공백에 대해 검토된 웹·앱과 서비스 사례의 진입 경로, 고객, 첫 검증 행동과 출처 URL을 검사하고, 미확인 공급은 `VERIFY_FIRST`인지 검사한다. `test_only_confirmed_open_contract_has_apply_action`은 `OPEN`, `CLOSED`, `UNKNOWN` 공고 3건을 주고 `OPEN`의 검토된 범위에만 바로 지원 행동이 생기는지 검사한다.

  ```python
  assert open_lead["route"] == "APPLY_CONTRACT"
  assert open_lead["posted_budget"] == "2,000,000원"
  assert open_lead["payment_status"] == "UNVERIFIED"
  assert recorded_delivery["event"] == "DELIVERED"
  ```

  `test_cli_preserves_decisions_and_rejects_unbound_observations`는 국내 V2 결과, 공급 관측, 진입 검토를 묶은 테스트 입력으로 명령을 실행한다. 세 결과 파일과 기존 V2 해시 불변을 확인하고, 다른 검색 계획 또는 다른 원문에 연결된 진입 검토는 거부하는지 검사한다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/extraction/test_market_entry_report.py`는 모듈 또는 기능 부재로 실패한다.
- [ ] **Step 3: 보고서와 CLI 구현.** 결과의 각 진입 행동은 확인된 고객·공고 또는 다음 검증에 연결한다. 공고 마감일·모집 여부와 게시 예산은 관측 시점을 유지한다. 제품 기회에도 첫 고객 검증을 붙이고, 지원이나 거래를 외부에서 실행하지 않는다.
- [ ] **Step 4: GREEN 및 종단 인수 확인.** Step 2 명령과 `python3 -B -m pytest -q -p no:cacheprovider`가 통과한다. 첫 계획의 최신 국내 실행을 사용해 수요가 겹치는 시장 하나와 이미 충족됐거나 조사되지 않은 대조 사례 하나를 비교한다. 시장별 근거와 앱·웹, 서비스 또는 직접 수주 중 가능한 다음 행동을 원문과 대조한다. 실제 데이터에서 공백을 뒷받침하지 못했다면 결과는 미확인으로 남긴다. 실제 검색, V2 모델 호출, 저장 자료 재사용, 실제 지급·납품 여부를 구분해 기록한다.
- [ ] **Step 5: 승인된 범위 커밋.** 출력 모듈과 테스트 및 사용 문서만 `feat: report grounded market entry opportunities`로 커밋한다.
