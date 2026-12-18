# TTD ETOR Prices v2 — 시세 및 한글 아이템 사전 자동 동기화

ETOR의 정규 시즌(Standard/Regular) 및 하드코어 시즌(Hardcore) 전체 시세 스냅샷을 TTD 호환 JSON으로 생성하는 독립적인 프로젝트입니다.

> 정규 시즌은 영구 서버가 아닌 현재 시즌 일반 난이도 서버입니다. API 사용 및 수집 데이터 재배포 허용 여부는 ETOR 운영자에게 확인한 뒤 공개 저장소로 운영하세요. 인증이 없는 API라는 사실만으로 재배포가 허용되는 것은 아닙니다.

## 결과 구조

```
.github/workflows/update-ttd-prices.yml
tools/
  generate_ttd_prices.py
  update_item_names.py
  item_names_ko.json
  item_names_state.json
  generated/
    standard/
      ttd_price.json
      snapshot_info.json
    hardcore/
      ttd_price.json
      snapshot_info.json
tests/test_converter.py
tests/test_item_names.py
LICENSE
README.md
```

- 두 시장은 별개 JSON입니다. 어느 쪽도 다른 쪽을 덮어쓰지 않습니다.
- 같은 파일 이름을 유지하기 위해 `standard/`와 `hardcore/` 하위 폴더로 분리했습니다.
- 아이템 ID당 한 줄, UTF-8, 최상위 키는 아이템 ID입니다.
- ETOR 가격(float32)의 원래 정밀도를 보존하며 임의 반올림하지 않습니다.
- ETOR에 가격이 없는 ID를 이름표만 보고 추가하지 않습니다. 예외: 최초의 불꽃 결정 100300은 API에 없어도 1.0으로 넣습니다.
- 아이템 사전은 기존 TTD 항목과 ETOR의 최신 한글 사전을 병합합니다. ETOR에 있는 ID는 name/type을 최신값으로 갱신하고, ETOR에 없는 기존 ID는 보존합니다. 시세는 변경하지 않고 이름/분류만 동기화합니다. 찾지 못한 ID는 빈 문자열로 유지합니다.
- 첨부된 최초 시세는 2026-12-19 KST 조회 응답으로 생성한 것이고 다음 성공 실행에서 갱신됩니다.

## 데이터 출처와 탐색

정규: https://etor-zero.981001.xyz/etor-api/api/prices-snapshot/1601?format=protobuf

하드코어: https://etor-zero.981001.xyz/etor-api/api/prices-snapshot/1631?format=protobuf

2026-12-19 KST 조회 결과: 정규 1,530개 / 하드코어 1,526개, 다음 후보 1701/1731은 0개.
현재 시즌과 다음 시즌 후보를 따로 탐색하고, 정상 스냅샷 중 최신 시즌을 선택합니다.
시즌 이전으로 되돌아가지 않게 마지막 확정 시즌을 snapshot_info.json에 유지합니다.
규칙: 시즌마다 +100, 하드코어는 정규 ID +30 (규칙이 바뀌면 코드 수정 필요).

API의 `price`를 그대로 사용합니다. 실제 판매 체결가/거래량/가격 범위/ETOR 자체 집계 방식은 이 스냅샷만으로 보장할 수 없습니다.
API 자체 갱신 시점에 따라 10분 실행에도 실제 가격이 변경되지 않을 수 있습니다.

## v1 → v2 업데이트 (기존 GitHub 운영자 추천)

최초 설치라면 아래 새 저장소 설치 절차를 사용하세요.
이미 v1을 운영 중이라면 **TTD_ETOR_GitHub_AutoPrice_v2_patch.zip**을 압축 해제한 후
본인 저장소 루트에 덮어쓰세요. 패치 ZIP에는 현재 시세 JSON, 아이템 사전 및 상태 파일을
포함하지 않아 기존 저장소에서 수집 중인 가격과 기존 사전을 덮어쓰지 않습니다.

업데이트 파일:
- .github/workflows/update-ttd-prices.yml
- tools/generate_ttd_prices.py
- tools/update_item_names.py
- tests/test_converter.py
- tests/test_item_names.py
- README.md

PowerShell에서 기존 Git 저장소 루트 기준:

```powershell
git add .github/workflows/update-ttd-prices.yml tools/generate_ttd_prices.py tools/update_item_names.py tests/test_converter.py tests/test_item_names.py README.md
git commit -m "Update ETOR item names automatically"
git push
```

GitHub → Actions → Update ETOR TTD prices → Run workflow를 눌러 첫 갱신을 실행합니다.
수동 실행 시 사전 캐시를 무시하고 ETOR 한글 사전을 다시 조회한 뒤 두 서버 시세에 반영합니다.
워크플로가 생성한 tools/item_names_state.json의 last_status가 ok인지 확인하세요.

## 아이템 사전 자동 갱신 방식

1. ETOR /prices 페이지의 main module 경로를 찾습니다.
2. main JS 파일에서 현재 한국어 아이템 bundle(locale_items_ko_KR-*.js)의 변경 가능한 해시 주소를 탐색합니다.
3. bundle에 포함된 JSON.parse 데이터만 읽고 JS 코드를 실행하지 않습니다.
4. ID, 이름, 분류, 중복 여부, 전체 항목 수, 주요 ID 및 기존 시세 ID 커버리지를 검증합니다.
5. ETOR의 ID가 기존 사전에 있으면 name/type이 바뀐 경우 새 값으로 반영하고, 없으면 추가합니다.
6. ETOR에서 없는 기존 ID는 삭제하지 않습니다(기존 TTD 전용 아이템 보존).
7. 같은 최종 사전으로 정규·하드코어 시세 JSON을 다시 생성합니다.

- 정상 사전 조회는 마지막 성공 기준 24시간마다 실행합니다. 10분 예약 실행 중 조건을 확인합니다.
- 기존에 없던 ID, 또는 name/type이 비어 있는 신규 미해결 ID가 발견되면 즉시 사전 갱신을 시도합니다.
- 사전에 없는 것으로 이미 확인한 ID는 10분마다 재조회하지 않고 하루 주기에 다시 확인합니다.
- 사전 네트워크 오류나 구조 변경 등 실패는 1시간 뒤 재시도합니다. 새 미등록 ID나 수동 실행 시에는 즉시 재확인합니다.
- 사전 오류라도 기존 정상 사전을 유지하고 정상적으로 조회된 시세는 갱신합니다. 신규 ID의 이름이 비어 있을 수 있습니다.
- 가격 API가 실패하거나 가격 스냅샷 검증에 실패하면 이전 파일을 유지합니다.
- 사전 원본의 항목 수가 1,000개 미만이거나 이전 사전 원본 대비 25% 넘게 줄면 갱신을 거부합니다.
- 상태 파일 tools/item_names_state.json에는 확인 시각(UTC), 사전 원본 주소, SHA256, 상태, 마지막 오류 및 변경 통계가 기록됩니다.
- ETOR의 기존 이름·분류를 우선한다는 정책에 따라 수동 편집한 동일 ID의 name/type도 ETOR 값으로 돌아갑니다. 기존 사전에서 ETOR에 없는 ID는 그대로 보존합니다.
- ETOR의 파일명 해시 변경은 자동 대응합니다. 향후 ETOR가 파일명 규칙이나 데이터 구조 자체를 바꾸면 코드 업데이트가 필요할 수 있습니다.

## GitHub에 설치하는 방법

1. https://github.com/new 에서 본인 계정으로 새 저장소를 만듭니다. 이름 예시: `ttd-etor-prices`.
2. 재배포 허용 여부를 확인했고 공개 다운로드가 필요한 경우 Public을 선택합니다. README, .gitignore, License 자동 생성을 선택하지 않고 빈 저장소를 생성합니다.
3. ZIP을 풀고, 압축 안의 README.md와 .github 폴더가 함께 있는 디렉터리에서 PowerShell을 엽니다.
4. Git for Windows가 없다면 https://git-scm.com/download/win 에서 설치합니다.
5. 아래 명령에서 YOUR_GITHUB_ID를 실제 사용자명으로 수정한 뒤 실행합니다.

```powershell
git init -b main
git add .
git commit -m "Initial ETOR price updater"
git remote add origin https://github.com/YOUR_GITHUB_ID/ttd-etor-prices.git
git push -u origin main
```

Git 사용자 이름과 이메일을 설정하라는 메시지가 나오면 본인의 GitHub 정보로 git config user.name, git config user.email을 설정한 뒤 다시 커밋하세요.
인증 창이 열리면 GitHub 본인 계정으로 로그인합니다. 토큰이나 비밀번호를 소스 파일 또는 채팅에 작성하지 마세요.

6. GitHub 웹 저장소 → Settings → Actions → General → Workflow permissions → 필요한 경우 Read and write permissions → Save. 워크플로 자체에도 contents: write가 명시되어 있습니다. 조직 정책으로 저장소에 쓰기가 금지되어 있다면 정책 확인이 필요합니다.
7. Actions → Update ETOR TTD prices → Run workflow → main → Run workflow를 누릅니다.
8. 초록색 성공 표시를 확인합니다. 로그에 두 시즌 ID, 항목 개수, 이름 매칭 통계가 나타납니다.
9. Code 탭의 tools/generated/standard 및 tools/generated/hardcore를 열어 결과 파일을 확인합니다. 시세 또는 메타데이터가 실제 바뀐 경우에만 커밋됩니다.

### 다운로드 URL (공개 저장소의 경우)

```
https://raw.githubusercontent.com/YOUR_GITHUB_ID/ttd-etor-prices/main/tools/generated/standard/ttd_price.json
https://raw.githubusercontent.com/YOUR_GITHUB_ID/ttd-etor-prices/main/tools/generated/hardcore/ttd_price.json
```

YOUR_GITHUB_ID와 저장소 이름, 브랜치가 다르면 실제 값으로 바꾸세요. GitHub Actions는 기본 브랜치에 있는 워크플로만 예약 실행합니다.

## 로컬 실행 (Windows)

Python 3.10 이상과 curl이 필요하며 pip 패키지는 필요하지 않습니다.
Windows 10/11에는 일반적으로 curl.exe가 포함되고, GitHub ubuntu-latest 러너에도 curl과 python3이 설치되어 있습니다.
ZIP을 푼 프로젝트 루트에서 PowerShell을 엽니다.

```powershell
py -m unittest discover -s tests -v
py tools/generate_ttd_prices.py
```

사전과 두 시장을 강제로 다시 조회하려면:

```powershell
py tools/generate_ttd_prices.py --refresh-names
```

특정 서버만 로컬에서 갱신:

```powershell
py tools/generate_ttd_prices.py --market standard
py tools/generate_ttd_prices.py --market hardcore
```

## 운영 정책

- GitHub Actions는 매시 03/13/23/33/43/53분 (10분 간격) 예약 실행. 시각 혼잡을 피하고자 3분 오프셋을 사용했습니다. 실행 지연 가능성은 있습니다.
- 정상 상태에서는 시장당 현재/다음 후보 두 요청, 합계 4회. 하루 144회 실행 시 약 576회 가격 GET 요청. 사전 정상 일일 갱신은 페이지, main JS, 한글 bundle의 GET 3회(수동 실행/신규 ID/재시도/시즌 탐색 증가 제외).
- 공개 저장소의 표준 GitHub 호스트 러너는 무료입니다. 비공개 저장소는 사용 시간 제한/과금 정책이 다릅니다.
- 60일간 활동 없는 공개 저장소의 예약 작업은 자동 중단될 수 있습니다. Actions 탭을 주기적으로 확인하세요.
- 두 시장 모두 검증된 후 파일을 씁니다. HTTP 오류, 네트워크 실패, 깨진 protobuf, 잘못된 시즌, 부분 스냅샷(mode/count), 비정상 가격이면 기존 커밋은 그대로 유지합니다.
- 새 시즌 전환을 포함해 아이템 수가 종전보다 25% 넘게 줄면 작은 파일의 실수 배포를 막기 위해 실패로 처리합니다. 새 시즌 데이터가 충분해질 때까지 이전 정상 파일을 보존합니다. 정상적으로 항목 수가 크게 감소하는 시즌이라면 기준을 검토해야 합니다.
- 스냅샷에 ETOR 응답의 모든 ID를 유지합니다(가격이 0이어도 유지).
- 동시 워크플로 실행을 제어하며, 시세·아이템 사전·검사 상태 등 파일 변화가 없다면 커밋/푸시하지 않습니다. 정상 24시간 사전 점검 시에는 확인 시각이 갱신되므로 가격 변경이 없어도 상태 파일 커밋이 생길 수 있습니다.
- 실패 시 Actions 로그를 확인합니다. 필요시 운영을 일시 중단하고 API 서버 정책/스키마를 확인하세요.
- 파일이 생성되어도 TTD Client나 ttdiablo.com에서 해당 파일을 읽게 하는 작업은 별도입니다. 기존 TTD 시세에 있던 prev_price, price_diff, range_low/high, market_count 등은 ETOR 스냅샷에서 제공되지 않아 만들어 넣지 않았습니다.
- TTD 클라이언트에서는 서버 선택에 따라 URL과 캐시를 분리해야 하며 기존 정규 파일을 하드코어로 덮어쓰지 않는 것을 권장합니다.
- D1·R2·Cloudflare Pages를 직접 호출하거나 변경하지 않습니다.

## 출처 / 라이선스

- mTTD, https://github.com/listil/mttd, 커밋 9af9ddc837eb9a7063f6461e0ec8239215492812 (사용자가 제공한 ZIP).
- 원본 MIT 라이선스 및 저작권 표시를 LICENSE에 보존했습니다.
- 원본 item_names_ko.json에서 name/type만 발췌했습니다. Protobuf 구조와 시즌 규칙은 원본 구현 및 가이드를 참고했습니다. ETOR 한글 아이템 bundle에서 ID/name/type만 읽습니다. 이미지는 저장하거나 배포하지 않습니다.
- ETOR는 외부 시세 제공자이며 본 프로젝트와 무관합니다. MIT 라이선스는 ETOR 데이터의 재배포 권리를 자동으로 부여하지 않습니다.

## GitHub 공식 운영 문서

- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule
- https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow
- https://docs.github.com/en/actions/concepts/billing-and-usage
