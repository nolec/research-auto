# 국내 엔진의 반복 수요 인식 개선 계획

**목표** — 같은 고객이 같은 결과를 얻지 못한 원문을 후속 탐색에서 연결하고, 확인된 독립 수요를 세부 작업의 V2 판정과 함께 보여준다.

**설계** — 국내 후속 조사에서 기준 원문과 새 수요 원문을 한 번 더 대조한다. 사용자, 계기, 원하는 결과, 실제로 남은 일을 원문 인용으로 확인한다. 공통된 필요와 직접 이관·복구 안내·재작업 같은 세부 작업을 결과에 각각 표시한다.

**기반** — 기존 Python, V2 모델 호출과 JSON 스키마 검증, 출처·인용·독립성 검증, pytest.

**근거 문서** — [프로젝트 목표](../../project-goal.md), [국내 웹 탐색 계획](2026-12-07-domestic-web-discovery.md), [시장 공백 판정 계획](2026-12-07-market-gap-and-entry.md).

## 확인한 원인

- 교통카드 실행에서 기준 리뷰는 잔액 직접 이관으로 분류됐다. 지식iN과 삼성 멤버스의 새 원문은 이전 안내와 복구·환불 안내로 분류됐다. 세 그룹은 관련군으로 남았고 기준 그룹에 들어간 새 수요는 0건이었다. V2는 `HOLD`, 시장 결과는 `UNKNOWN`이었다.
- 비공개 테스트 실행도 참여자 유지와 중도 이탈 후 재시작을 다른 그룹으로 분류했다. 둘은 관련군으로 남았고 기준 그룹에 들어간 새 수요는 0건이었다. 인원 유지에 대한 시장 결과는 `COVERED`였다.
- `domestic_followup.judge_market`은 기준 후보의 `references`와 겹치는 새 수요만 집계한다. `market_gap_research.plan_supply_search`는 관련군 ID를 표시하되 시장 수요는 기준 후보의 출처와 검토된 독립성에서 가져온다. `cross_source_discovery._link_candidates`는 발주를 포함한 그룹이 없으면 연결 검토를 건너뛴다.
- 두 실행의 검토 근거는 이미 각자의 V2 그룹에 연결돼 있다. 두 사례에서 드러난 손실 지점은 수집 이후, 관련 작업이 서로 다른 그룹으로 남았을 때 반복 수요를 읽어내는 경로다. 원문이 없는 후보들의 검색 성능은 별도로 측정한다.

저장된 기준 실행은 `artifacts/extraction/calibration/audit-local/domestic-market-transit-card-20261208/`와 `artifacts/extraction/calibration/audit-local/domestic-market-refresh-20261208/followup/`를 사용한다. 각 실행의 `market-followup.json`, `v2-run/v2/assessment.json`, `v2-run/packet.json`이 비교 근거다.

## 접근 선택

| 접근 | 범위와 비용 |
| --- | --- |
| 국내 후속 조사에서 같은 필요를 출처 단위로 검토 | **이번 계획의 제안.** 기존 관련군을 검토 순서에 활용하고, 관련군 밖에 있는 새 원문도 직접 대조한다. 기존 두 실행을 다시 사용할 수 있고 영향 범위가 한정된다. |
| V2의 작업 추출·군집을 전역에서 변경 | 같은 산출물을 묶는 기존 합의와 발주 연결까지 영향을 받는다. 기존 데이터 전반의 회귀와 정확도 비교가 필요하다. |
| 관련군 전체를 반복 수요로 집계 | 구현은 쉽다. 초기 테스터 모집이나 하차 태그처럼 같은 분야에서 다른 결과를 원하는 사례도 수요에 섞인다. |

## 공통 제약과 판정 예시

- 기존 V2 작업 단위, 최근성·독립성·경제성·승격 기준, 공급의 범위와 실제 사용 결과를 확인하는 시장 기준을 적용한다. 반복 수요 요약은 제품 구매, 지급액, 시장 공백의 독립 증거로 승격할 수 없다.
- 기준 원문과 이번 후속에서 확인한 새 국내 수요 원문을 비교한다. 이전에 본 URL, 동일인·같은 사건의 재게시, 제목과 발췌만 확보한 글, 공급자의 제안은 새 독립 근거에서 제외한다. 익명 원문은 같은 필요의 신호로 표시할 수 있고, 작성자·게시 맥락의 독립성을 검토한 사례와 별도로 집계한다.
- 교통카드의 공통 필요는 기존 선불 잔액을 다시 쓸 수 있게 하는 것이다. 갤럭시에서 아이폰으로 옮긴 사례와 카드 재등록 뒤 복구·환불을 문의한 사례는 원문의 목적과 결과에 따라 검토한다. 후불 결제 전환과 하차 태그는 별개다.
- 비공개 테스트의 공통 필요는 중도 이탈 때문에 비공개 테스트 기간을 다시 세는 일을 피하는 것이다. 첫 모집 또는 진행 중 부족 인원 보충에서 **이탈 근거가 없는 사례**, 제품 피드백을 별도로 받으려는 사례는 독립 반복 수요에 넣지 않는다.
- 기존 자료는 읽기 전용으로 사용하고 비교 자료는 새 출력 폴더에 저장한다. 제품 코드 반영과 Git 작업은 각각 사용자 요청 범위에서 진행한다.

## 작업 1. 저장된 원문으로 비교 기준 고정

**파일** — `tests/extraction/fixtures/domestic_repeated_need.json`, `tests/extraction/test_domestic_need_recurrence.py`.

- [ ] 두 실행의 기준 원문과 판정에 필요한 짧은 원문 인용, 공개 URL, 원래 출처 ID를 고정한다. 독립성 테스트는 기존 검토 자료의 가명화된 ID를 사용한다.
- [ ] 두 실행의 새 원문 각각에 기대 관계를 미리 표시한다. 양성은 삼성 멤버스의 재등록 후 미조회, 지식iN의 기기 변경 후 미조회, OKKY의 이탈 후 재시작이다. 음성은 후불 전환, 하차 태그, 이탈 근거 없는 추가·초기 모집, 별도 사용성 피드백이다.
- [ ] 새 독립 근거의 기대치는 교통카드 삼성 멤버스 1건과 비공개 테스트 OKKY 1건이다. 지식iN은 익명이라 같은 필요 집계에는 포함하고 검토된 독립 근거 집계에서는 제외한다. 기존 직접 작업 일치가 두 실행 모두 0건인 결과를 비교 기준에 보존한다.
- [ ] 이 두 사례와 별도로 미리 라벨링한 국내 원문 묶음 1개를 확보한다. 기준 원문, 같은 목적의 새 원문, 분야만 비슷한 음성 원문을 포함하고 묶음의 출처와 라벨을 고정한다. 그 결과는 정답에 맞춰 모델 입력을 조정하는 데 쓰지 않는다.

## 작업 2. 원문 단위의 같은 필요 판정

**파일** — `src/extraction/domestic_need_recurrence.py`, `src/extraction/domestic_followup.py`, `tests/extraction/test_domestic_need_recurrence.py`.

**인터페이스** — `review_repeated_need(plan, packet, same_task_source_ids, related_source_ids, *, call) -> dict`. 출력은 `status`(`COMPLETE`, `NO_NEW_DEMAND`, `PARTIAL`, `UNAVAILABLE`), 원문별 관계·근거, `same_need_source_ids`, `independent_same_need_source_ids`, 한도를 초과해 미검토한 출처 ID를 포함한다. `call`은 기존 V2 호출 방식과 동일하게 주입한다.

- [ ] 기준 원문과 모든 적격 새 수요를 직접 비교한다. 검토 순서는 V2에서 이미 일치한 원문, 관련군 원문, 나머지 적격 원문 순이다. 각 구간을 출처 ID로 정렬하고 첫 구현은 한 호출에 최대 12개 새 원문을 검토한다. 넘친 입력은 미검토 ID와 `PARTIAL` 상태로 노출한다. 새 수요가 없으면 모델 호출을 생략한다.
- [ ] 모델 응답에 출처 ID, 기준 원문 ID, `SAME_NEED`·`RELATED`·`DIFFERENT`·`UNCERTAIN` 중 관계, 기준·새 원문 각각의 짧은 인용, 관계 이유를 요구한다. 같은 원인이거나 같은 산업이라는 이유만으로 같은 필요를 인정하는 응답은 회귀 평가에서 실패로 잡는다.
- [ ] 응답 ID와 인용을 실제 입력의 `summary`·`followup`과 검증한다. 제출하지 않은 출처, 중복 판정, 누락된 판정, 원문과 불일치하는 인용은 `UNAVAILABLE`로 표시한다. 기준 후보가 여러 그룹에 걸쳐 기존 실행이 범위 모호를 반환하면 새 집계를 보류한다.
- [ ] 독립성은 검증된 `problem` 인용과 관계 근거의 연결이 확인된 기록만 사용한다. 기존 `_independent_new_demand`와 출처 묶음 방식은 공통 계산에 재사용한다. 동일 작성자·사건·원문, 익명·검토가 없는 원문, 단순 관련군은 독립 수를 늘리지 않아야 한다.
- [ ] 먼저 실패하는 테스트를 추가한다. `test_repeated_need_keeps_original_task_groups_distinct`, `test_repeated_need_excludes_same_author_or_event`, `test_repeated_need_requires_quotes_from_both_originals`, `test_repeated_need_reports_unreviewed_sources_at_limit`, `test_repeated_need_requires_evidence_for_independence`가 위 조건과 입력 순서 변화에 대한 결과 안정성을 검증한다.

## 작업 3. 기존 시장 판정 옆에 반복 수요 결과 연결

**파일** — `src/extraction/domestic_followup.py`, `tests/extraction/test_domestic_followup.py`, `tests/extraction/test_market_gap_research.py`. CLI 진입점 검증에서 필요할 때 `tests/extraction/test_domestic_web_search_cli.py`에 회귀를 추가한다.

- [ ] `market_from_run(root, plan, supply_review_path, *, need_call=None)`에서 기존 평가를 먼저 수행한다. 해시 검증을 통과한 패킷과 판정의 검토 근거로 새 비교를 실행하고 `market-followup.json`에 `need_recurrence`를 추가한다. 실행과 비교 근거를 추적할 수 있도록 계획·패킷·분석 해시와 관계 판정 이유를 보존한다.
- [ ] 시장 결과에는 같은 작업의 독립 사례, 같은 필요의 사례와 검토된 독립 사례, 실제 남은 일을 각각 확인할 수 있어야 한다. 기존 시장 점수 계산은 같은 범위의 공급·실사용 근거와 기존 작업군 독립성으로 실행한다. 이번 변경에서 같은 필요 결과는 표시와 검증에만 사용한다.
- [ ] 모델 오류 또는 부분 검토에서는 기존 판정은 기록하고 반복 수요만 실패 또는 부분 확인 상태로 남긴다. `rotation_reason`과 후보·출처 제외의 기존 동작을 회귀 테스트로 확인한다. 같은 필요만 확인됐을 때 다음 후보 자동 전환에 이 근거를 쓸지는 실측 이후 별도 결정한다.
- [ ] `test_market_reports_same_need_without_changing_same_task_counts`에서 두 실행의 직접 작업 일치 0건, 기존 `HOLD` 판정, 각각의 `UNKNOWN`·`COVERED`가 유지되는지 확인한다. 공급자의 문서에 언급이 없다는 사실이나 이름이 다른 대안에서 실패한 경험만으로 `GAP_CANDIDATE`가 나오는 경우는 실패다.

## 작업 4. 전후 비교와 통과 기준

- [ ] `python3 -B -m pytest -q tests/extraction/test_domestic_need_recurrence.py tests/extraction/test_domestic_followup.py tests/extraction/test_market_gap_research.py tests/extraction/test_cross_source_discovery.py`를 실행한다. 각 변경의 타깃 회귀가 RED에서 GREEN으로 바뀌고 기존 발주 연결·중복 제외·시장 판정 테스트가 통과하면 저장된 실행 비교로 진행한다.
- [ ] 두 저장 실행에서 해시가 동일한 입력을 사용해 새 비교 단계를 각각 세 번 실행한다. 양성 3건을 모두 같은 필요로 찾고, 음성 5건을 모두 제외하며, 매 실행에서 검토된 새 독립 근거가 두 후보 각각 1건이어야 한다. `HOLD`·`UNKNOWN`·`COVERED`와 직접 작업 일치 수가 기준 실행과 동일하고, 기준 파일 해시가 유지돼야 한다.
- [ ] 고정된 별도 국내 원문 묶음으로 같은 검증을 수행한다. 잘못 묶은 원문 수, 놓친 같은 필요 수, 새 모델 호출 횟수와 소요 시간을 함께 기록한다. 한 파일럿으로 전체 정확도를 추정하지 않는다.
- [ ] 통과하면 다음 실제 국내 탐색에서 자동 선정부터 원문 확인, 반복 수요, V2, 시장 결과까지 한 번 실행한다. 이때 처음 본 후보에서 유효한 독립 원문이 확보되는지, 공급 이후 남은 일까지 근거로 이어지는지 확인한다. 독립 사례 부재, 접근 제한, 시장 기준 미충족도 각각 기록한다.

## 실측 후 결정

같은 필요를 안정적으로 확인하면, 시장 공백 보고서에 그 필요를 참고 근거로 표시할 범위와 자동 전환 조건을 검토한다. 시장 판정에 반영하려면 같은 대상의 미해결 결과를 다시 정의하고, 그 결과를 충족하는 기존 공급과 사용 후 남은 일을 같은 범위에서 검증한다.
