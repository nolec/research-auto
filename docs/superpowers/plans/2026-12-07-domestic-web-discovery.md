# Domestic Web Discovery Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers-subagent-driven-development (recommended) or superpowers-executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 주제를 입력하지 않아도 국내 웹의 필요 신호를 찾고, 출처별 탐색 범위와 원문 근거를 보존해 기존 V2에 전달한다.

**Architecture:** 원문 URL 식별부터 복구한다. 별도 국내 탐색 진입점은 한국어 검색 요청을 만들고 웹 검색 또는 연결된 Chrome에서 얻은 관측을 동일한 형식으로 검증한 뒤, 검토 원문만 기존 국내 패킷 경로로 전달한다. 국내 탐색 결과와 V2 결과는 두 번째 계획의 시장 조사 입력이 된다.

**Tech Stack:** Python 표준 라이브러리, 기존 jsonschema와 pytest, Codex CLI의 읽기 전용 웹 검색, 연결된 Chrome에서의 원문 확인.

**Spec:** [프로젝트 목표 1단계](../../project-goal.md). 후속 [시장 공백·진입 계획](2026-12-07-market-gap-and-entry.md).

## Global Constraints

- 주제나 업종을 미리 정하지 않는다. 불편, 기능·서비스 요청, 하고 싶은 일, 해결 방법 질문, 우회 방법, 외주 요청을 모두 탐색한다.
- 국내 공개 웹과 실제 열 수 있는 원문을 대상으로 한다. 네이버 직접 검색과 일반 검색 엔진 색인 결과는 따로 기록한다. 접근이 막힌 곳은 확인 범위에서 구분한다.
- 기본 90일은 기존 국내 처리의 기본값으로 쓰고 실행별로 기간을 기록한다. 현재 국내 입력 형식, 해외 자동 수집, V2 판정 기준, 과거 결과를 보존한다.
- [네이버 블로그 API 결정](../../decisions/naver-blog-source-feasibility.md)을 적용한다. API 검색 응답의 영구 말뭉치는 범위 밖이다. 브라우저에서 접근 가능한 원문의 URL, 게시일, 짧은 근거와 접근 상태 중심으로 기록한다.
- 기준점은 감사 당시 작업본이다. `57d8fbb`에는 국내 모듈이 없고 관련 수정이 작업 중이다. 구현을 시작할 때 선택한 환경에 감사 기준 파일이 있는지 검증하고 기존 변경과 산출물을 보존한다. 승인된 작업 범위를 확인한 뒤 Task별 커밋을 만든다.

## Review Focus

- 서로 다른 글이 쿼리값으로만 구별되는 경우 전부 입력에 남고, 동일 글의 추적값은 중복이다. Task 1.
- 하나의 URL에 서로 다른 필수 식별값이 있으면 어느 쪽으로도 귀속하지 않는다. Task 1.
- 일반 색인에서 네이버 글을 발견해도 직접 검색하거나 본문을 읽은 것으로 기록하지 않는다. Task 2.
- 오래된 글, 날짜 미상, 접속 제한이 섞여도 실제 확인 범위가 재현 가능하다. Task 2.
- 검색 결과가 한 주제에 쏠리거나 공급자가 응답하지 않을 때 조사 완료로 표시하지 않는다. Task 3.

---

### Task 1: 서로 다른 국내 원문을 한 패킷에 보존

**Files:**
- Modify: `src/source_spike/fresh_integrated_discovery.py:41`의 `canonical`
- Test: `tests/source_spike/test_fresh_integrated_discovery.py`, `tests/extraction/test_cross_source_discovery.py`

**Interfaces:** 기존 `canonical(url: object) -> tuple[str, str] | None`을 유지한다. 두 번째 원소에는 필요한 경우에만 정규화된 문서 식별값을 붙인다. 원문 URL 문자열은 그대로 보존한다. `cross_source_discovery.prepare(spec)`와 `candidate_assessment._unit(record)`은 같은 식별자를 계속 사용한다.

- [ ] **Step 1: 회귀 테스트 추가.**

  `test_domestic_sources_keep_original_identity`는 네 URL을 서로 다르게 식별하고, `test_prepare_keeps_four_distinct_domestic_originals`는 네 URL/ID를 모두 전달했을 때 `len(prepare(spec)[1]) == 4`를 검증한다.

  ```python
  urls = [
      "https://www.alba.co.kr/story/albastory/Detail?bidx=497380",
      "https://www.alba.co.kr/story/albastory/Detail?bidx=497097",
      "https://play.google.com/store/apps/details?id=com.dongnealba.app.android&hl=ko",
      "https://play.google.com/store/apps/details?gl=kr&id=kr.co.saramin.brandapp",
  ]
  assert len({canonical(url) for url in urls}) == 4
  assert canonical(urls[0]) == canonical(urls[0] + "&page=1")
  assert canonical(urls[2]) == canonical(urls[2] + "&gl=kr")
  assert canonical(urls[0] + "&bidx=497097") is None
  ```

  같은 정규화 테스트에서 지식iN `/qna/detail.naver`는 `docId`가 다르면 구분하고 `answerNo`와 `dirId`만 달라지면 같은 질문으로 취급한다. Google Play 앱 내 개별 리뷰를 구분할 수 있는 공개 `reviewId`가 있으면 함께 식별하고, 앱 주소만으로 동일 앱의 리뷰들을 서로 다른 원문으로 가정하지 않는다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/source_spike/test_fresh_integrated_discovery.py tests/extraction/test_cross_source_discovery.py -k 'domestic_sources_keep_original_identity or prepare_keeps_four_distinct_domestic_originals'`는 식별 충돌로 실패한다.
- [ ] **Step 3: 호스트와 경로별 식별값을 적용.** 해당 페이지의 `bidx`, `id`와 공개 `reviewId`, `docId`만 정규화에 사용한다. 값이 없는 기존 URL은 기존 경로 식별로 처리하고, 상충하는 값이 있으면 `None`을 반환한다. 나머지 사이트와 Stack Exchange 기존 규칙을 보존한다.
- [ ] **Step 4: GREEN 확인.** Step 2 명령에서 새 테스트 2개가 통과하고, `python3 -B -m pytest -q tests/source_spike/test_fresh_integrated_discovery.py tests/extraction/test_cross_source_discovery.py tests/extraction/test_candidate_assessment.py`가 통과한다.
- [ ] **Step 5: 승인된 범위 커밋.** 위 소스와 테스트 두 파일만 `fix: preserve domestic original URL identities`로 커밋한다.

### Task 2: 한국어 무주제 요청과 관측 형식

**Files:**
- Create: `src/extraction/domestic_web_discovery.py`
- Test: `tests/extraction/test_domestic_web_discovery.py`

**Interfaces:**

- `build_search_plan(as_of: date, lookback_days: int = 90) -> dict`는 `{"as_of", "window", "requests"}`를 반환한다. 각 요청은 고유 `id`, `surface`, `query`, `purpose`를 갖는다. 표면은 `WEB`, `NAVER_CAFE`, `NAVER_KIN`, `APP_REVIEW`, `CONTRACT`이고 범용 웹에 업종별 포럼 탐색을 포함한다.
- `prepare_observations(plan: dict, observations: list[dict]) -> tuple[dict, dict]`는 `(packet, coverage)`를 반환한다. 관측은 `request_id`, `method`(`WEB_INDEX` 또는 `DIRECT_BROWSER`), 요청의 실제 URL인 `search_url`, `status`(`COMPLETE`, `BLOCKED`, `FAILED`), `hits`를 갖는다. 각 발견은 `id`, `url`, `role`, `published_date`, `summary`, `access`(`ORIGINAL`, `EXCERPT`, `BLOCKED`)를 갖는다. 원문이 확인된 발주의 `posted_budget`은 기존 형식을 사용한다.
- `packet`은 기존 `{"as_of", "records"}`와 같고 채택 원문은 `market="domestic"`이다. `coverage`는 요청별 검색어, 기간, 방법, 상태, 발견 URL별 열람 상태, 채택 ID 및 제외 사유, 미실행 요청 ID를 포함한다. `ORIGINAL`은 실제 본문을 열고 확인한 경우만 쓴다.

- [ ] **Step 1: 관측 계약 테스트 추가.**

  ```python
  assert set(request["surface"] for request in plan["requests"]) == {
      "WEB", "NAVER_CAFE", "NAVER_KIN", "APP_REVIEW", "CONTRACT",
  }
  assert plan["window"] == ["2026-09-09", "2026-12-07"]
  assert [row["id"] for row in packet["records"]] == ["verified-original"]
  assert coverage["requests"]["naver-cafe"]["method"] == "WEB_INDEX"
  assert coverage["requests"]["naver-cafe"]["status"] == "INCOMPLETE"
  ```

  `test_topic_free_plan_spans_surfaces_and_need_signals`에서 기준일 `2026-12-07`의 위 기간과 불편, 필요, 해결 질문, 우회, 외주가 드러나는 한국어 검색 요청을 검사한다. `test_observations_do_not_upgrade_indexes_or_unknown_dates`에서 네이버 검색 결과 발췌, 날짜 미상, 기한 밖, 접근 제한 및 정상 원문을 섞고 정상 원문만 채택되는지 검사한다. 같은 원문을 두 채널에서 찾으면 한 번만 채택하고 두 요청의 출처 발견을 모두 기록한다. 알려지지 않은 요청 ID는 거부한다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/extraction/test_domestic_web_discovery.py -k 'topic_free_plan or observations_do_not_upgrade'`는 모듈 또는 계약 부재로 실패한다.
- [ ] **Step 3: 계획 생성과 관측 정규화 구현.** 한국어 일반 탐색 문구를 사용하고 요청 ID에 표면이 드러나게 한다. 예를 들어 `naver-cafe`는 직접 카페 검색 요청이다. 직접 검색 여부는 관측 방법과 실제 표면이 일치할 때만 인정한다. 날짜 미상 또는 기간 밖의 수요와 발췌는 발견 기록에 보존한다. 날짜가 불명인 공식 대안 자료는 두 번째 계획의 공급 검토에서 사용할 수 있다.
- [ ] **Step 4: GREEN 확인.** Step 2 명령에서 새 테스트 2개가 통과한다.
- [ ] **Step 5: 승인된 범위 커밋.** 모듈과 테스트를 `feat: define domestic search requests and observation coverage`로 커밋한다.

### Task 3: 실제 검색과 V2 인계

**Files:**
- Create: `src/extraction/domestic_web_search_cli.py` (CLI 및 웹 검색 실행)
- Modify: `src/extraction/domestic_discovery.py:23` (선택 인자 `lookback_days: int = 90`), `README.md` 국내 실행 안내
- Test: `tests/extraction/test_domestic_web_search_cli.py`, `tests/extraction/test_autonomous_discovery.py`

**Interfaces:**

- `python3 -B -m src.extraction.domestic_web_search_cli`의 `plan --as-of DATE --lookback-days N --out-dir DIR`은 새 폴더에 `search-plan.json`을 쓰고, `web --run-dir DIR`은 같은 폴더에 `web-observations.json`을 쓴다. `assess --run-dir DIR --observations FILE`은 `coverage.json`, `reviewed-packet.json`, `v2-run/`, `result.json`을 쓴다. `--observations`는 반복 가능하며 웹 결과 파일과 연결된 Chrome의 직접 검색·원문 열람 기록을 명시해 함께 전달한다. 색인에서 찾은 원문을 브라우저에서 열었다면 해당 요청의 기존 색인 URL과 대조하고 `search_url: null`로 기록한다. 글로벌 호스트의 채택에는 검토한 국내 분류가 필요하다. `--source-review FILE`은 `{"plan_sha256", "reviewer", "evidence"}`를 받아 같은 패킷의 원문 인용과 독립 근거를 기존 V2 검토에 전달한다. `assess`는 `domestic_discovery.run(as_of, root, input_path, *, lookback_days=90)`을 호출한다. 교차 출처 산출물은 `v2-run/v2/`에 있다. V2 자체의 90일 판정 기준은 기존 그대로다.
- `run_index_search(plan: dict, *, cli: str = "codex") -> list[dict]`는 CLI로 일반 웹·앱·발주 공개 결과의 후보 URL을 찾고 JSONL 내 실제 검색 이벤트와 연결된 결과에 한해 `WEB_INDEX` 관측을 만든다. Chrome에서 직접 열람 가능한 국내 원문은 사용자가 주제를 정하거나 패킷을 직접 편집하는 과정 없이, 연결된 브라우저가 있는 Codex 채팅이 관측 양식을 채워 인계한다. 단독 터미널 실행의 자동 검색 범위는 웹 색인까지다.
- `result.json`은 `coverage_status`(`COMPLETE`, `PARTIAL`, `NO_VERIFIED_ORIGINALS`)와 기존 판정 상태를 따로 기록한다. 웹 검색은 한국어 광역 탐색으로 시작하고 한 업종에만 집중된 경우 실행하지 않은 요청은 미실행으로 남긴다. 승인된 원문이 없으면 V2를 호출하지 않는다.

- [ ] **Step 1: CLI 계약 테스트 추가.** `test_cli_passes_only_verified_sources_once`는 인계 파일에서 직접 확인한 원문 하나와 색인 발췌 하나를 주고 `captured_packet["records"]`에 확인한 원문만 있고 V2 호출은 한 번임을 검사한다. `test_missing_live_search_evidence_does_not_mark_complete`는 성공 종료했지만 실제 검색 이벤트가 없는 가짜 CLI 출력과 한 표면에만 응답한 관측을 넣고, 해당 요청의 실패·미실행과 `coverage_status != "COMPLETE"`를 검사한다. `test_domestic_collection_window_can_expand_without_changing_v2_rules`는 120일 탐색에 들어온 91일 전 자료가 패킷에 남고 기존 V2의 최근 사례에서는 빠지는지 검사한다.
- [ ] **Step 2: RED 확인.** `python3 -B -m pytest -q tests/extraction/test_domestic_web_search_cli.py tests/extraction/test_autonomous_discovery.py -k 'verified_sources_once or missing_live_search or collection_window_can_expand'`는 새 경로가 없어 실패한다.
- [ ] **Step 3: CLI와 인계 구현.** 설치 CLI에서 `codex --search exec --json --sandbox read-only --ephemeral`의 실제 검색 이벤트 형태를 공개 질의 한 건으로 확인한 후 해당 이벤트를 검증한다. 반환 URL은 사실 후보로만 사용하고, 검색 실패·제한·무응답은 요청별로 기록한다. 입력 검증을 통과한 국내 원문으로만 V2를 호출한다. 기존 수동 패킷 경로와 해외 기본 명령은 같은 인자로 동작해야 한다.
- [ ] **Step 4: GREEN과 실제 검색 인수 확인.** Step 2 명령과 `python3 -B -m pytest -q tests/extraction/test_domestic_web_discovery.py tests/extraction/test_domestic_web_search_cli.py tests/extraction/test_autonomous_discovery.py`가 통과한다. 새 출력 경로에서 주제 없이 `plan` → `web` → 연결된 Chrome의 네이버 카페·지식iN 직접 탐색 → `assess`를 진행하고, 여러 주제와 표면의 검색 기록, 본문 검토/차단 구분, 기존 V2 결과를 대조한다. 인증이나 접근 문제로 빠진 표면은 `PARTIAL`로 남긴다. 이 실행은 이전 자료 재생 테스트와 따로 보고한다.
- [ ] **Step 5: 승인된 범위 커밋.** 위 진입점·호환 변경·테스트·README 범위를 `feat: connect topic-free Korean web discovery to V2`로 커밋한다.
