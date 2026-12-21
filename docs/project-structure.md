# Research-Auto 기능별 구조

## 경계

| 역할 | 구현 위치 | 책임 |
| --- | --- | --- |
| 엔진 입력/계약 | `src/source_spike/`, `src/contracts/` | 공개 자료 수집과 근거 계약 검증 |
| 엔진 분석 및 동결된 진단 | `src/extraction/` | 문제 추출, 경제 신호, 군집, 반증, 실험 replay |
| 엔진 실행/조회 | `src/research_console.py`, `src/evidence_pilot_cli.py` | 로컬 저장 자료 조회·검토 |
| Excel/CSV 검수 | `src/services/spreadsheet.py` | 파일 정리·충돌·중복·검수 결과 |
| 정기 보고서 | `src/services/periodic_report.py` | spreadsheet 검수 재사용 및 기간별 실적 |
| 송장 대조 | `src/services/invoice_reconciliation.py` | 송장과 입금 대조의 좁은 로컬 파일럿 |
| 스캔 PDF 주문 | `src/services/scanned_pdf/order.py` | 실제 주문 범위 선택·로컬 OCR·사람 검수·XLSX |
| 스캔 PDF 연구 | `src/scanned_pdf_experiment/` | 동결된 OCR·숫자 판단·평가; 주문 호환 경로 포함 |
| 신규 독립 실험 | `experiments/excel_pdf/` | 고정된 가상 Excel 변환 실험. 판매용 처리기 아님 |
| 기존 데모·실험 | `src/paid_pilot_demo.py`, `scripts/`, `artifacts/evidence-pilot/` 내 기존 연구 스크립트 | 역사적 실행 경로 보존; 앞으로 생성물 폴더에 실행 코드를 추가하지 않음 |
| 결과 및 근거 | `artifacts/`, `outputs/`, `generated_images/` | 실험 기록·샘플 결과·이미지. 엔진 소스와 함께 일괄 커밋하지 않음 |
| 테스트·설정 | `tests/`, `config/source-spike/`, `configs/extraction/`, `schemas/` | 계약/회귀 테스트와 수집·분석 설정 |

기존 `src/extraction/`, `src/source_spike/` 및 `src/contracts/`은 이미 해시/경로가 결합된 검증 결과를 보존하기 위해 그대로 둔다. 현재 엔진과 엔진 연구는 동일 패키지에서 별도 버전으로 실행되는 부분이 남아 있다. 향후 전면 `src/engine/` 이동은 독립적으로 마이그레이션과 기록 호환성을 검증해야 한다. `config/`는 기존 source-spike 설정, `configs/`는 추출 평가와 군집 설정의 역사적 경로이므로 이 정리에서는 통합하지 않는다.

분리 규칙: 엔진은 납품 서비스를 import하지 않고 납품 서비스는 엔진을 import하지 않는다. 정기 보고서가 `spreadsheet`를 재사용하는 것과 스캔 주문이 기존 숫자 파서·OCR 자원을 재사용하는 것은 허용된 의존이다. `tests/test_service_boundaries.py`가 정적 import 경계와 생성 파일 혼입을 검사한다.

## 실행 방법

저장소 루트에서 사용할 명령이다. 기존 Python 모듈 경로도 같은 구현 객체를 참조하므로 이전 실행 명령과 테스트를 보존한다.

| 기능 | 새 진입점 | 기존 진입점 |
| --- | --- | --- |
| 수요 탐색 UI | `python3 -m src.research_console --serve` | 동일 |
| 실제 후보 판정 | `python3 -m src.extraction.candidate_assessment --help` | V2 수집·분석 결과 사용 |
| Excel 정리 | `python3 -m src.services.spreadsheet --help` | `python3 -m src.spreadsheet_pilot --help` |
| 기간별 보고서 | `python3 -m src.services.periodic_report --help` | `python3 -m src.periodic_report --help` |
| 송장 대조 | `from src.services.invoice_reconciliation import reconcile` | `from src.invoice_reconciliation_pilot import reconcile` |
| 스캔 PDF | `python3 -m src.services.scanned_pdf.order --help` | `python3 -m src.scanned_pdf_experiment.order --help` |
| Excel→PDF 가상 실험 | [실험 실행 안내](../experiments/excel_pdf/README.md) | 이전 파일 위치는 실험 기록 참고 |

스캔 주문 작업은 [운영 가이드](scanned-pdf-order-runbook.md), 정기 보고서는 [운영 가이드](periodic-report-runbook.md) 참고. 납품은 여전히 좁은 파일 유형·범위와 사람의 검수 조건을 전제로 한다. 현재 실험 성공은 사업성 또는 공식 사업 기회 승격을 뜻하지 않는다.

## 로컬 검증과 자료 보존

2026-11-24 확인 환경에서 프레임워크 Python 3.11에는 pytest/jsonschema가 있고 openpyxl이 없었으며, 번들 Python에는 pytest/openpyxl이 있으나 jsonschema가 없었다. 따라서 전체 엔진 테스트와 XLSX 테스트를 각각 실행한다. 기존 환경을 바꾸거나 추가 설치할 필요는 없다.

```sh
PYTHONDONTWRITEBYTECODE=1 python3 -m pytest -q -rs -p no:cacheprovider
runtime="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies"
PYTHONDONTWRITEBYTECODE=1 "$runtime/python/bin/python3" -m pytest -q -p no:cacheprovider \
  tests/test_service_boundaries.py tests/test_spreadsheet_pilot.py tests/test_periodic_report.py
```

일부 historical replay는 `artifacts/extraction/calibration/audit-local/` 및 `artifacts/evidence-pilot/`의 로컬 관측, 해시 결합 manifest를 필요로 한다. Git에서 코드만 조회해도 이전 측정 자료 전체를 얻을 수 있는 것은 아니다. 고객 데이터·원본 문서·미검토 공개 발췌·대용량 이미지·실행 산출물은 로컬에 남긴다. 기존 자료는 이번 정리에서 삭제하지 않았다.

정리 설계: [설계](superpowers/specs/2026-11-24-feature-boundaries-design.md), [실행 계획](superpowers/plans/2026-11-24-feature-boundaries.md), [기능별 커밋 대상](feature-commit-plan-20261124.md).

## 실제 후보 판정

`python3 -m src.extraction.candidate_assessment --intake <수집 JSON> --analysis <V2 분석 JSON> --out-dir <새 폴더>`로 실행한다. 같은 입력에 결합된 보강 결과는 `--enrichment`로 제공한다. `review.md`에 후보별 판정이 나오며 `result.json`에는 원문 인용, 모델 신호, 공개 추정액, 기준별 누락 항목이 들어 있다.

사람이 원문을 확인했다면 `--review`에 분석 파일의 `analysis_sha256`, 검토자 `reviewer`, 후보 ID로 묶은 `candidates`를 전달한다. 후보별 `evidence`는 [근거 계약](../schemas/evidence.schema.json)을 사용한다. `checks`에는 반증(`counter`), 제약(`blocker`), 납품 범위(`scope`), 온라인·1인 가능 여부(`online`, `solo`), 원화 초기 비용(`initial_cost_krw`)을 기록한다. `REVIEW`는 사람 검토 대상이다. 공식 사업 기회 승격은 별도 단계다.

### 발주와 사용자 원문을 함께 판정

```sh
python3 -m src.extraction.cross_source_discovery --input PACKET.json --check
python3 -m src.extraction.cross_source_discovery --input PACKET.json --out-dir NEW_OUTPUT
```

입력에 기준일 `as_of`와 `records` 배열을 넣는다. 각 출처의 필드는 `id`, `url`, `role`(`buyer`, `user`, `alternative`), `published_date`, 원문 `summary`다. 대체 기능 문서의 게시일이 불명확하면 비워 둔다. 인용할 수 있는 후속 결과는 `followup`에 넣고, 배경 설명은 `context`에 넣는다. 발주 원문의 예산 표시는 `buyer` 자료의 `posted_budget`에 짧은 원문 인용으로 넣는다. V2는 한 발주에서 작업 하나가 추출된 경우 해당 작업의 예산 신호로 기록한다. 결제 또는 계약 체결 신호에는 해당 사실을 보여주는 별도 원문이 필요하다.

V2가 작업을 추출해 묶는다. 모든 발주 원문이 하나의 공통 작업을 뒷받침하면 발주 그룹을 먼저 통합한다. 같은 작업을 뒷받침하는 사용자 그룹을 연결하고, 판정에서 각 출처를 한 번씩 집계한다. 통합 후에도 사용자 출처가 서로 다른 발주 후보에 걸치면 해당 연결을 보류하고 사유를 저장한다. 원문 검토 기록은 후보 ID 없이 `reviewer`와 `evidence`로 전달할 수 있다. 한 출처가 여러 후보에 걸치거나 인용이 해당 작업과 맞지 않으면 그 기록의 적용을 보류한다. 판정에는 기존 기준을 사용한다.

`result.json`은 발주와 사용자 사례가 함께 있는 후보 ID와 검토 근거 연결 결과를 보여 준다. `v2/`에는 분석 단계별 기록, `source-links.json`과 `linked-analysis.json`에는 연결 인용과 판정에 전달한 후보, `assessment.json`과 `review.md`에는 판정 결과가 저장된다. V2가 시간 초과, CLI 오류 이벤트 또는 작업 프로세스 강제 종료로 중단되면 동일한 입력에 `--resume-from PREVIOUS_OUTPUT/v2`를 사용해 확인된 단계부터 다시 실행할 수 있다. V2 분석까지 완료했다면 `--v2-result PREVIOUS_OUTPUT/v2/result.json`으로 연결과 판정만 실행할 수 있다.

### 새 후보 판정과 이전 실행 비교

```sh
python3 -m src.extraction.rerun_discovery \
  --input PACKET.json \
  --previous PREVIOUS_RUN_DIR \
  --out-dir NEW_OUTPUT
```

`--previous`에는 완료된 교차 출처 실행의 디렉터리를 지정한다. 명령은 이전 입력과 판정의 연결을 확인한 뒤 새 V2 실행과 후보 판정을 수행한다. 새 출력에는 엔진의 `assessment.json`과 `review.md`, 출처별 공고 예산·지불 의향과 실제 결제 신호를 비교한 `comparison.md`와 `comparison.json`이 남는다. 비교는 출처 ID와 URL을 기준으로 한다. 실행이 중단되면 종료 코드 1과 엔진의 실패 기록으로 중단 지점을 확인한다. 출력 디렉터리는 새 경로를 사용한다.

V2 분석 중 실행 프로세스가 중단되면 같은 입력을 사용해 `--resume-from INTERRUPTED_RUN_DIR/v2`를 추가하고 새 출력 디렉터리를 지정하면 검증된 단계부터 이어간다.

교차 출처 V2는 검증을 마친 모델 요청을 `v2/progress.json`에 기록한다. 강제 종료 후 최종 결과 파일이 없으면, 새 실행은 이전 프로세스가 종료된 상태에서 이 체크포인트를 읽고 입력·모델·요청 파일 및 스키마 해시를 대조한다. 체크포인트에 올라간 요청은 재사용한다.

### 비교 한 건을 백그라운드에서 실행

```sh
python3 -m src.extraction.unattended_rerun start \
  --input PACKET.json \
  --previous PREVIOUS_RUN_DIR \
  --job-dir NEW_JOB_DIR \
  --time-limit 300 \
  --max-restarts 1

python3 -m src.extraction.unattended_rerun status --job-dir NEW_JOB_DIR
```

시작 명령은 입력과 기준 판정을 새 작업 폴더에 복사하고 별도 세션에서 실행기를 시작한다. 작업 폴더의 `execution.log`와 상태 명령에서 시도별 결과를 확인한다. 완료 상태의 `comparison`은 비교 보고서 경로다.

작업 프로세스가 시그널로 종료되거나 재개 가능한 Codex CLI 오류가 발생하면 설정한 시간과 재시도 횟수 안에서 이어간다. 검증된 V2 요청은 체크포인트에서 재사용하고, V2 분석이 완료된 경우 그 결과를 기준으로 후보 연결과 판정을 이어간다. 시간이나 재시도 한도에 도달하면 상태는 `INCOMPLETE`로 끝난다. 자동 재개는 별도로 실행 중인 제어 프로세스가 맡는다.

macOS에서 제어기 자체의 강제 종료까지 복구하는 작업은 시작 명령에 `--restart-controller`를 추가한다. 현재 로그인한 사용자의 launchd가 비정상 종료된 제어기를 다시 띄운다. 새 제어기는 작업 폴더에 저장된 마감과 재시도 횟수를 이어받고, 이전 작업 프로세스가 종료된 뒤 마지막 체크포인트를 읽는다. 완료나 한도 도달을 기록하고 정상 종료하면 launchd의 재시작도 멈춘다. 완료 후 시작 출력의 `service` 식별자로 `launchctl bootout SERVICE`를 실행하면 해당 등록을 제거할 수 있다.

### 등록한 비교 한 건을 Mac 재부팅 후 이어가기

`submit`으로 등록한 비교를 계획된 재부팅 뒤에 이어가려면 그 작업 ID로 예약한다. 실행기는 작업 프로세스를 멈추고 남은 실행 시간을 저장한다. 사용자 로그인 서비스는 새 부팅에서 같은 작업 ID와 체크포인트를 사용한다.

```sh
python3 -m src.extraction.unattended_rerun schedule-reboot --job-id JOB_ID
python3 -m src.extraction.unattended_rerun status --job-id JOB_ID
```

`WAITING_FOR_REBOOT` 상태와 `reboot_launch_agent` 파일을 확인한 뒤 Mac을 재부팅하고 로그인한다. 등록 오류가 있으면 같은 작업 ID로 예약을 다시 실행할 수 있다. 로그인 후 로그는 작업 폴더의 `reboot-login.log`에 남고, 완료나 한도 도달 뒤 LaunchAgent 파일을 제거한다. 계획된 재부팅을 이어가는 시도는 오류 재시도 횟수에 포함되지 않는다.

### 제어기를 따로 시작하는 경우

macOS를 재부팅할 예정이라면 제어기와 작업 프로세스를 종료한 뒤 아래 명령으로 남은 실행 시간을 저장한다. 새 부팅에서 제어기가 시작되는 시점부터 남은 시간을 사용하며, 마지막 체크포인트와 재시도 횟수를 이어받는다. 로그인 후 제어기 시작은 별도의 LaunchAgent 등록이 맡는다.

```sh
python3 -m src.extraction.unattended_rerun pause-for-reboot --job-dir JOB_DIR
```

## 국내 탐색과 시장 진입 결과의 경계

`domestic_web_discovery`는 국내 검색 요청과 출처 관측을 정규화하고, `domestic_web_search_cli`는 색인 후보와 브라우저에서 확인한 원문을 구분해 기존 국내 V2 경로에 넘긴다. `cross_source_discovery --apply-checks`는 완료한 V2 분석과 인용을 재사용하고 후보별 검토 조건을 별도 출력에 적용한다.

`market_gap_research`는 V2에 연결된 수요를 기준으로 제품·공급자·우회 방법을 대조한다. `market_entry_report`는 근거가 있는 시장의 개발·서비스 경로와 확인한 직접 수주 후보를 출력한다. 실행 명령과 자료 형식은 [국내 탐색 계획](superpowers/plans/2026-12-07-domestic-web-discovery.md) 및 [시장 공백·진입 계획](superpowers/plans/2026-12-07-market-gap-and-entry.md)에 있다.
