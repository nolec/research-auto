# Demand Intelligence Engine

사람들의 공개된 행동과 불만을 사업 기회로 변환하는 수요 탐지 엔진.

이 프로젝트의 첫 사용자는 외부 고객이 아니라 우리 자신이다. V1의 목표는 공개 데이터에서 반복되는 문제를 발견하고 Evidence·Actionability·Review Value를 분리해 평가한 뒤, 사람이 검토할 가치가 가장 높은 Opportunity Card TOP 20을 제공하는 것이다.

## 제품 원칙

- 아이디어를 지어내지 않고 관찰된 수요를 증거와 함께 보여준다.
- 산업을 먼저 고정하지 않는다. 데이터가 강한 문제와 시장을 발견하게 한다.
- 경쟁의 부재보다 지불 흔적과 기존 해결책에 대한 불만을 중요하게 본다.
- 공개 데이터와 공식 API를 우선하며 로그인 우회나 약관 위반 수집은 하지 않는다.
- V1은 대시보드보다 반복 실행 가능한 결과 생성에 집중한다.

## V1 흐름

`수집 → 정제 → 문제 추출 → 문제 클러스터링 → Evidence → Actionability → Review Value → TOP 20 → 사람 감사`

현재 권위 있는 제품 계약은 [`docs/prd.md`](docs/prd.md), 구현 진행 상황과 다음 작업은 [`docs/roadmap.md`](docs/roadmap.md)를 참고한다. 초기 아이디어를 정리한 [`docs/v1-spec.md`](docs/v1-spec.md)는 역사적 초안이다.

수요 탐색 엔진, 납품용 서비스, 독립 실험의 코드 경계와 실행 명령은 [프로젝트 구조](docs/project-structure.md)를 참고한다. 기존 검증 기록의 경로·해시를 유지하기 위해 엔진 패키지는 이동하지 않으며, 납품용 구현만 `src/services/`로 분리했다.

## 국내 웹에서 주제 없이 탐색

```sh
python3 -m src.extraction.domestic_web_search_cli plan --out-dir NEW_OUTPUT
python3 -m src.extraction.domestic_web_search_cli web --run-dir NEW_OUTPUT
python3 -m src.extraction.domestic_web_search_cli assess --run-dir NEW_OUTPUT \
  --observations NEW_OUTPUT/web-observations.json
```

색인 결과 중 지원하는 공개 게시물은 실제 본문과 게시일을 확인한 뒤 V2에 전달한다. `web`은 네이버 카페·지식iN 탭에서 요청별로 이전에 보지 않은 원문 링크를 최대 5건씩 가져온다. `assess`에서 카페 공개 글을 읽으려면 Chrome과 Python Playwright(`python3 -m pip install playwright`)가 필요하다. 로그인 없는 별도 Chrome 창이 열리며, 원문 확인에 실패하면 검색 요약으로 대체하지 않는다. 브라우저 확인 결과도 함께 평가하려면 같은 검색 계획의 SHA-256에 연결된 관측을 `--observations VERIFIED_BROWSER.json`으로 추가한다. 독립 수요 근거를 검토했다면 같은 검색 계획의 해시와 검토자, 기존 V2 근거 배열을 담은 JSON을 `assess --source-review FILE`로 전달한다. 관측 구조와 확인 기준은 [국내 탐색 계획](docs/superpowers/plans/2026-12-07-domestic-web-discovery.md)에 있다. 확인한 원문만 국내 V2에 들어가며, 조회 범위와 실패는 `coverage.json`에 남는다.

이전 국내 탐색 기록을 함께 쓸 때는 `plan --history-dir PAST_RUNS`로 이력을 연결한다. 검색 기록에는 제외된 URL도 남는다. 평가는 이미 본 개별 원문을 제외하고, 기존 후보와 작업 및 결과물이 같은 후보는 다음 조사 후보에서 건너뛴다. 이전에 본 앱 페이지에서도 새 리뷰는 수집할 수 있다.

이미 검토한 국내 원문 묶음은 `python3 -m src.extraction.autonomous_discovery --market domestic --domestic-input REVIEWED_PACKET.json --out-dir NEW_OUTPUT`으로 분석할 수 있다.

V2 실행 전에 `python3 -m src.extraction.domestic_web_search_cli preview --run-dir NEW_OUTPUT --observations NEW_OUTPUT/web-observations.json`으로 채널별 원문 수, 확인 방식과 제외 사유를 점검할 수 있다. 원문을 다시 확인하므로 네트워크를 사용할 수 있으며 결과는 표준 출력으로만 표시한다.

`plan --profile everyday`에서는 앱 소개를 사용자 리뷰로 세지 않고 Google Play 사용자 리뷰에 한글 본문이 있는지 확인한다. 원문이 없는 채널은 `fallback_requests`에 대체 검색어를 한 번 제안한다. 재검색한 관측은 같은 요청 ID에 `fallback: true`를 붙여 기존 관측과 함께 전달한다.

## 국내 후속 탐색

여러 후보를 비교하려면 완료된 국내 실행 디렉터리와 새 출력 경로를 지정한다.

```sh
python3 -m src.extraction.domestic_web_search_cli batch --seed-run ORIGINAL_RUN --out-dir NEW_BATCH --count 5
```

`batch`는 최근 90일의 후보 5~10개를 선택하고 후보별로 국내 웹, 네이버 카페·지식iN, 제품과 서비스 공급자를 검색한다. 한 번 선택한 후보와 그 기준 원문은 다음 후보 선택에서 제외한다. 각 후보는 별도 디렉터리에서 기존 V2를 실행한다.

네이버 후속 검색은 채널마다 상위 20개 글의 제목과 본문 미리보기에서 같은 결과를 요청하거나 시도한 글을 최대 5개 선정한다. 댓글과 답변은 선별에서 제외한다. 검색 미리보기는 수요 근거로 쓰지 않으며 원문과 게시일을 별도로 확인한다. `web-observations.json`의 `preview_count`는 선별 대상 수다. 검색 실패는 `FAILED`로, 선별을 마쳤지만 관련 글을 찾지 못한 경우는 `COMPLETE`와 빈 링크 목록으로 구분한다.

동일 원문이 서로 다른 후보에 등장할 수 있으므로 후보별 건수를 독립 출처 수로 합산하지 않는다.

`batch.json`에는 후보별 검색 상태와 함께 동일 작업, 동일 필요, 검증된 독립 근거, V2가 추출한 잔여 문제가 구분되어 있다. 기준 원문이 여러 그룹으로 나뉘면 최초 후보의 원문 인용만 사용해 같은 필요인지 별도로 비교한다. 이 결과는 `scoped-recurrence.json`에 기록하며 V2 판정에는 합산하지 않는다. 단일 원문에서 여러 작업이 나와 기준 그룹을 확정하지 못한 경우와 검색 실패, 후보 소진은 부분 완료로 기록한다. `batch-market.json`은 공급 검토 전 결과다. 공급자 링크만으로 기능 지원이나 시장 공백을 확정하지 않는다. 독립성 검토가 필요하면 해당 검색 계획과 관측을 새 디렉터리로 복사해 `assess --source-review`를 사용한다. 공급 원문은 검증된 관측으로 추가하고 `market --supply-review`로 대조한다.

완료된 국내 탐색 결과를 넘기면 모델이 해결 여부가 불확실한 필요 하나를 골라 국내 웹, 네이버 카페·지식iN, 기존 제품, 서비스 공급자 검색어를 정한다. 기존 시장 결과에서 확인된 해결 사례는 건너뛴다.

```sh
python3 -m src.extraction.domestic_web_search_cli follow-up --seed-run ORIGINAL_RUN --out-dir FOLLOWUP
python3 -m src.extraction.domestic_web_search_cli web --run-dir FOLLOWUP
python3 -m src.extraction.domestic_web_search_cli assess --run-dir FOLLOWUP \
  --observations FOLLOWUP/web-observations.json --observations VERIFIED_BROWSER.json
python3 -m src.extraction.domestic_web_search_cli market --run-dir FOLLOWUP --supply-review SUPPLY_REVIEW.json
```

후속 탐색에서도 네이버 검색을 자동으로 실행하고, 웹 색인 후보의 본문은 원문에서 확인한다. 이전 실행에서 본 주소는 발견 기록에는 남고 V2에 다시 추가되지 않는다. `market-followup.json`은 기존 원문과 같은 V2 그룹에 붙은 새 수요, 다른 그룹에 남은 수요, 공급 공백 판정을 따로 보여준다.

같은 V2 작업과 연결된 새 독립 사례가 없으면 `market`에 `--seed-run ORIGINAL_RUN --next-out-dir NEXT_RUN`을 함께 줘 다음 후보 선정과 웹 검색을 바로 시작한다. 이미 완료된 후속 실행을 기준으로 넘어갈 때는 `next --seed-run ORIGINAL_RUN --previous-run FOLLOWUP --out-dir NEXT_RUN`을 사용한다. 조사한 후보와 이미 본 원문은 후속 실행에도 전달하고, 같은 범위의 독립 사례가 확인되면 후보를 전환하지 않는다. 원문 확인과 네이버 직접 검색은 다음 계획에 맞춰 연결된 브라우저에서 진행한다.

공급 검토 파일은 `plan_sha256`과 `observations` 배열을 담는다. 각 검토는 공급 검색에서 수집된 원문의 `source_id`, `purpose`(`PRODUCT`, `PROVIDER` 또는 수요 검색에서 확인된 사용자 사례의 `WORKAROUND`), 본문에서 확인한 `quote`, 비교 범위 `scope_match`, `outcome`, `evidence_kind`를 쓴다. 같은 기존 대안의 부분 제공과 남은 필요를 연결하려면 양쪽에 같은 `alternative_key`와 사용 사례의 `remaining_outcome`이 필요하다. 근거가 없으면 빈 관측 배열로 시장 판정을 실행할 수 있다.

## 시장 공백과 진입 기회

국내 실행의 교차 출처 결과(`v2-run/v2/`)에서 공급 조사 요청을 만든다. 검토 조건을 별도로 적용한 경우 `plan`에 `--reviewed-run CHECKED_OUTPUT`을 함께 지정할 수 있다.

```sh
python3 -m src.extraction.market_entry_report plan --v2-run V2_OUTPUT --out-dir NEW_REPORT
python3 -m src.extraction.market_entry_report report --run-dir NEW_REPORT \
  --observations SUPPLY_OBSERVATIONS.json --entry-reviews ENTRY_REVIEWS.json
```

공급 조사 범위, 확인된 공백과 다음 행동은 `market-gaps.json` 및 `entry-opportunities.md`에 기록한다. 사용자 또는 연결된 브라우저가 확인한 공급 원문과 시장·공고 검토 기록을 같은 검색 계획에 연결한다. 조사 근거가 부족한 시장에는 추가 검증 행동을 표시한다. [시장 공백과 진입 계획](docs/superpowers/plans/2026-12-07-market-gap-and-entry.md)

## 주제 없이 최근 수요 탐색

```sh
python3 -m src.extraction.autonomous_discovery --out-dir NEW_OUTPUT
```

공개 Stack Exchange·TED API에서 최근 90일 자료를 모아 후보와 후속 검색어를 고른다. 검색 결과에 새 원문이 없으면 다른 후보로 한 번 더 찾아본다. 추가 원문을 기존 V2로 판정한다. 기준일은 한국 날짜이며 `--as-of YYYY-MM-DD`로 지정할 수 있다. 실행에는 네트워크와 기존 V2 모델 실행 환경이 필요하다.

`seed.json`, `plan.json`, `followup.json`에 원문 발췌와 검색 경로가 남는다. `result.json`의 `matched_followup`은 최초 근거와 같은 V2 후보에 들어간 추가 출처다. 후보별 판정과 부족한 근거는 `v2/review.md`에서 확인한다. 검토된 지급·손실 근거와 사업 기회 승격은 기존 판정 계약을 따른다.

해외 탐색에 이전 실행 이력을 추가할 때는 `--history-dir PAST_RUNS`를 사용한다. 국내 입력과 함께 사용할 수 없다.

## 테스트

새 체크아웃에서 `python3 -m pytest`로 기본 테스트를 실행한다. 이 테스트는 저장소에 포함된 입력과 실행 중 생성하는 합성 데이터를 사용한다.

과거 연구 자료를 대조하는 테스트는 해당 스냅샷과 모델 실행 기록이 있는 작업공간에서 `python3 -m pytest -m historical_replay`로 실행한다. 자료를 읽을 수 없거나 계약에 맞지 않으면 해당 검증이 실패한다.

## 현재 상태

### 실제 사용: Research Console

기존 저장 자료를 선택해 `rule_v1` 추출과 단일 관측 평가를 실행하고, 문서별 인용·원문·보류 사유를 확인한다. 모델 기반 군집 및 Opportunity Card 생성은 아직 지원하지 않는다. 새 수집·외부 API 호출·기존 기록 변경은 하지 않는다.

```sh
python3 -m src.research_console --serve
```

브라우저에서 `http://127.0.0.1:8765`를 열고 저장된 데이터와 처리할 문서 수를 선택한다. 로컬 서버가 제한된 환경에서는 다음 명령으로 독립 HTML 결과를 생성할 수 있다.

```sh
python3 -m src.research_console --list
python3 -m src.research_console --run ff2ac41d-73bb-4593-9e3e-9aa3a93369dd --limit 100 --output research-result.html
python3 -m src.research_console --snapshot --output research-console.html
```

`--snapshot`은 저장된 실행별 최대 100건을 분석하고 하나의 HTML에 결과를 포함한다. 브라우저에서 파일을 열면 서버 없이 실행별 결과를 선택하고 검색할 수 있다. 실행 기록 사이 중복 문서가 있을 수 있으며, 오프라인 버튼은 재분석이 아닌 결과 조회다.

기존 결과를 덮어쓰지 않도록 새 출력 파일명을 사용한다. 키워드 검출 건수는 확정 손실·지불 의사나 검증된 사업 기회 건수가 아니다.

Task 1 Opportunity Card 계약은 완료됐다. Task 2 Source Spike는 GitHub, Stack Exchange, Steam, TED에서 각각 실제 analysis dataset **100/100**, 총 **400/500**을 확보한 상태로 동결했다. 네 source의 primary human review는 모두 **20/20** 완료됐고 독립 secondary는 각각 **0/5**라 official eligibility와 canonical source-quality report는 아직 deferred다. 기존 source-spike holdout은 이미 검토 과정에 노출됐으므로 extractor의 독립 평가셋이 아니라 `source_spike_reserved` 이력으로 취급한다.

Task 3는 deterministic calibration baseline, evaluator, provenance-bound metric bundle generator와 count-aware calibration gate에 더해 첫 OpenAI GPT-5.6 inference profile, strict Responses transport, one-shot 40-record calibration runner, synthetic bounded provider-preflight executor까지 구현됐다. preflight는 별도 atomic claim, active/orphan 판별, 최대 3회 operational attempt, 보수적 $0.10 비용 상한, metric claim 불변 검증, semantic sanity hard-stop, hash-bound aggregate-only terminal artifact와 상태별 CLI exit code를 강제한다. 실제 `rule_v1` 40건 aggregate bundle은 implementation hash `555d9a2e…caa98`로 동결됐고 valid 40, invalid 0, abstention 26, coverage 35%이며 Problem precision/recall은 100%/30.3%, Money는 75%/33.3%, usable evidence는 100%/42.4%다. Promotion-candidate receipt scaffold는 model·card·source·review hash를 기록하지만 authoritative card-generation·source-eligibility producer가 없어 제품 승격을 항상 차단한다.

현재 상태는 단일 완성도 백분율이 아니라 다음 네 축으로 판단한다.

| 축 | 상태 | 근거 |
|---|---|---|
| Calibration infrastructure | `READY` | 로컬 계약·baseline·calibration gate·provider 실행 경로가 준비됨 |
| Operational validation | `UNVERIFIED` | 실제 OpenAI provider preflight와 40건 모델 추출을 실행하지 않음 |
| Product capability | `PRODUCT_OUTPUT_NOT_AVAILABLE` | fixture-only Opportunity Card 계약 경로는 구현됐지만 model-backed 카드, human-value 승격 receipt, TOP 20은 아직 없음 |
| Evaluation evidence | `NOT_STARTED` | frozen four-week evaluation과 human audit을 실행하지 않음 |

현재 collect-only 기준 전체 **653 tests**다. 이번 구현에서는 focused handoff tests만 실행했으며 전체 suite와 local-custody integration의 skip 결과는 재실행하지 않았다. 이 수치는 테스트 목록 규모이며 제품 완성도 백분율이 아니다.
