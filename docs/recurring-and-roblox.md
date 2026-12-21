# 반복 행동과 Roblox Studio 공개 수요 탐색

빈 실행 경로를 지정한다. 두 경로는 기존 V2 호출용 Codex CLI를 사용한다. 국내 카페의 동적 본문 확인에는 기존 Playwright와 Chrome 환경이 필요하다.

## 국내 반복 행동

```sh
d=run/recurring-example
m=src.extraction.domestic_web_search_cli
python3 -m "$m" plan --profile recurring --request-limit 6 --out-dir "$d"
python3 -m "$m" web --run-dir "$d"
python3 -m "$m" assess --run-dir "$d" --observations "$d/web-observations.json"
```

기본 기간은 실행일 포함 90일이다. 처음 여섯 요청은 공개 커뮤니티, 네이버 카페와 지식iN, 앱 리뷰를 다룬다. 원문 확인과 날짜 검사를 거친 뒤 같은 문장 안에서 시간·빈도 표현과 근처의 행동을 찾는다. 불편을 호소하지 않아도 통과할 수 있다. coverage.json의 recurring_signals에 출처별 최초 단서와 인용을 남긴다. 해당 표현이 없으면 NO_RECURRING_ACTION으로 분리한다. 이는 한국어 표현 기반 선별이며 실제 수행 횟수나 지불 의사를 입증하지 않는다. 희망하는 동작과 직접 수행한 행동을 원문으로 구분한다.

reviewed-packet.json에는 문맥을 유지한 원문을 전달한다. V2는 같은 글의 다른 필요를 추출하거나 작업을 찾지 못할 수 있다. 반복 행동을 집계할 때는 출처 ID와 작업 인용을 함께 대조한다.

## Roblox Studio

```sh
python3 -m src.extraction.roblox_discovery --live --limit 6 --out-dir run/roblox-example
```

DevForum Studio Features의 수동 작업과 UI 검색 결과를 번갈아 사용한다. 한 번에 최대 25개 주제를 시도한다. 기간은 기준일 포함 90일이며 첫 글의 게시 날짜로 다시 확인한다. 수집 시 답글과 인용 블록은 제외한다. collection.json은 검색별 후보와 시도 결과, originals.json은 저장 입력, assessment는 기존 검증 및 V2 결과다. 일부 수집 실패는 PARTIAL로 남긴다. 목록만으로 실제 수요를 인정하지 않는다. 접근한 주제의 숫자는 독립 수요 수와 다르다.

```sh
python3 -m src.extraction.roblox_discovery --input run/roblox-example/originals.json --check
python3 -m src.extraction.roblox_discovery --input run/roblox-example/originals.json --out-dir run/roblox-recheck
```

자동 수집에 검토 완료 표시는 붙이지 않는다. 독립 근거 검토가 필요하면 별도 입력 사본에서 원문과 일치하는 reviewed_problem_quote, 작성자 식별자, reviewer를 검토 후 지정한다. 기존 판정 기준과 검증 오류 처리가 적용된다. INCOMPLETE는 판정 완료로 해석하지 않는다.
