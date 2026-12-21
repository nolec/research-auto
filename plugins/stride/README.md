# Stride 0.3 · Roblox Studio

Motor6D 다족 모델을 제자리에서 걷게 하는 1초짜리 클립을 만들고 확인하는 로컬 플러그인입니다.

## 소스에서 로컬 빌드

이 폴더에서 Python 3으로 다음 명령을 실행한다. `Stride-local.zip`은 몸통 동점 판별을 포함한 로컬 빌드이며 기존 배포 ZIP은 변경하지 않는다.

```sh
python3 build.py
python3 demo.py
python3 delivery_test.py
python3 package.py
```

선택적으로 Node.js에서 `npm install --no-save --no-package-lock --ignore-scripts luau-web@1.4.0` 후 `node torso_test.mjs`로 Luau 컴파일과 몸통 선택 회귀 테스트를 실행한다. Studio 재생 검증은 별도로 진행한다.

## 시작하기

1. Roblox Studio를 닫고 ZIP의 Stride.rbxmx를 로컬 Plugins 폴더에 복사합니다. macOS 경로는 ~/Documents/Roblox/Plugins 입니다. 기존 버전은 폴더 밖에 백업하고 같은 이름으로 교체합니다.
2. StrideDemo.rbxlx를 열고 Explorer에서 Workspace 아래 DuneWalker를 선택합니다. Plugins 탭에서 Stride를 엽니다.
3. Generate로 복사본에 보행을 만들고 Pause와 Play로 움직임을 확인합니다. < 와 > 는 30도씩 회전하고 − 와 + 는 축소 및 확대합니다. Fit은 처음 시점으로 돌립니다. 속도 버튼을 누르면 1배, 0.5배, 2배 순으로 바뀝니다. 속도는 미리보기에만 적용됩니다.
4. Save로 모델 아래 StrideClips에 새 Walk 번호로 저장합니다. Studio에서 장소 파일도 저장해야 나중에 다시 열 수 있습니다. Roblox에 업로드하지 않습니다.
5. Clips 목록에서 저장한 보행을 선택하거나 Explorer에서 Walk_1을 선택합니다. 기존 클립은 직접 재생하며 Save를 비활성화합니다. 새 초안은 Generate로 시작합니다.

## 저장한 클립 사용하기

저장한 뒤 Use를 누릅니다. 작은 패널에서는 메뉴 안에서 아래로 스크롤합니다. 작업 대상은 맨 위의 클립과 모델 이름으로 확인합니다.

- Export file…을 누르면 Studio의 로컬 저장 창이 열립니다. .rbxm은 KeyframeSequence를 담는 파일입니다. 다른 장소에서는 호환되는 모델 아래 StrideClips 폴더에 시퀀스를 넣습니다.
- Apply · Studio only는 해당 모델에 StridePlayback 서버 스크립트를 추가하거나 같은 도구의 설정을 갱신합니다. Studio 플레이 모드에서 NPC가 제자리 보행을 반복합니다. 클립은 삭제하지 마세요. 로컬 테스트 모드는 라이브 서버에서 실행을 중단합니다.
- Publish dialog…는 현재 시퀀스를 선택하고 Studio의 Roblox 저장 창을 요청합니다. 애니메이션 유형과 소유자를 확인하세요. 애니메이션 게시 화면이 아니면 취소하고 Studio의 애니메이션 편집기에서 게시하세요. 등록 완료 여부와 권한은 Studio에서 확인해야 합니다.
- 애니메이션으로 등록한 뒤 숫자 ID를 입력하고 Apply published ID를 누르면 해당 ID로 서버에서 재생하도록 설정합니다. 게임에 사용 권한이 있는지 별도로 확인하세요. 실제 업로드와 게시된 서버 재생은 이번 검증 범위 밖입니다.

두 Apply 동작 모두 모델 하나에 루프 하나를 설정합니다. 다른 방식을 적용하면 이전 설정을 교체합니다. 되돌리려면 Studio의 실행 취소를 사용하거나 해당 모델의 StridePlayback 스크립트를 제거합니다. 스크립트가 필요한 권한을 확인한 뒤 사용하세요. 캐릭터의 위치 이동, 경로 탐색, 속도에 따른 대기 전환은 포함하지 않습니다. 기존 캐릭터 제어 스크립트가 있으면 복사본에서 먼저 테스트하세요. 플레이 중 생성되는 Animator는 편집 모드 모델에 저장되지 않습니다.

작은 패널에서는 여백이 줄고 매우 작으면 스크롤됩니다. 빈 공간을 누르거나 패널을 닫으면 미리보기가 멈춥니다. 같은 모델을 다시 선택하고 Play를 누르세요. 다른 모델이나 저장 클립을 열거나 새로 생성하면 이전 초안이 대체됩니다. 관절 연결을 바꾼 뒤에는 다시 생성하세요.

## 지원 범위

이름으로 관절을 구분할 수 있고 모델 안에서 연결된 Motor6D를 사용합니다. 저장 목록은 StrideClips 아래의 Stride 31키 루프용입니다. 임의의 외부 애니메이션, Bone 리그, 역방향 관절은 지원 범위에 포함되지 않습니다. 미리보기는 복사본의 관절을 직접 구동합니다. 실제 게임의 이동, 물리, 게시 후 재생을 보증하지 않습니다. StudsPerCycle은 한 주기의 권장 이동 거리입니다. 플러그인을 제거하려면 Studio 종료 후 Stride.rbxmx만 삭제하세요.

## 개발

python3 -B delivery_test.py로 패키지 구성을 검사하고 python3 -B build.py로 플러그인을, python3 -B demo.py로 스크립트 없는 예제를 생성합니다. python3 -B smoke.py B는 격리된 테스트용 플러그인과 장소를 만듭니다. python3 -B package.py로 ZIP을 만듭니다. 배포본에는 테스트 스크립트가 없습니다.
