#!/usr/bin/env bash
# =============================================================================
# iOS 빌드 → Archive → (선택) TestFlight 업로드 자동화.
#
# Xcode GUI 의 Product > Archive + Organizer > Distribute App 과 같은 일을
# xcodebuild 로 수행한다. 어디서 실행해도 되도록 스크립트 위치 기준으로 이동한다.
#
#   ./ios/archive.sh                 웹빌드 + sync + archive + .ipa export
#   ./ios/archive.sh --upload        위 + App Store Connect(TestFlight) 업로드
#   ./ios/archive.sh --no-web        웹빌드/cap sync 생략 (dist 재사용)
#   ./ios/archive.sh --version 1.1   MARKETING_VERSION(표시 버전) 지정
#   ./ios/archive.sh --submit        업로드 + 빌드 처리 대기 + 심사 제출(ios/asc-submit.mjs). --upload 를 포함한다
#   ./ios/archive.sh --submit --release after   승인되면 바로 출시(기본은 manual: 승인 후 직접 출시)
#   ./ios/archive.sh --upload --allow-no-push   Firebase 설정이 이 앱 것이 아니어도 업로드(푸시가 안 될 수 있음)
#
# 빌드번호(CFBundleVersion)는 기본값이 현재시각(YYYYMMDDHHMM) 이다.
#   - pbxproj 의 CURRENT_PROJECT_VERSION 이 1 로 하드코딩돼 있어 그대로 올리면
#     "이미 사용된 빌드번호" 로 업로드가 거부된다.
#   - 파일을 고쳐 커밋하는 방식(agvtool)은 이 프로젝트에선 쓸 수 없다 —
#     VERSIONING_SYSTEM 이 설정돼 있지 않아 agvtool 이 동작하지 않는다.
#     그래서 빌드 시점에 build setting 을 덮어쓴다(파일 변경 없음 = 커밋 불필요).
#   - 시각 기반이라 항상 단조 증가하므로 중복이 구조적으로 불가능하다.
#   - BUILD_NUMBER 환경변수로 덮을 수 있다.
#
# 업로드(--upload)에 필요한 App Store Connect API 키 — 환경변수로 넘긴다:
#   ASC_KEY_ID      키 ID. AuthKey_XXXXXXXXXX.p8 의 XXXXXXXXXX 부분
#   ASC_ISSUER_ID   Issuer ID (App Store Connect > 사용자 및 액세스 > 통합)
#   ASC_KEY_PATH    .p8 파일 경로 (생략 시 secret-store-vue/AuthKey_<ASC_KEY_ID>.p8)
#   ※ 키는 7W7TPXLDH7(팀 XQ4FHT4N2Y)를 쓴다. 49JM9DT87K 는 이전 팀 키다(2026-12-26).
#   또는 ios/asc.env.local 에 같은 이름으로 적어 두면 자동으로 읽는다.
# 이 값들을 주면 archive 단계도 Apple 과 통신해 프로비저닝/인증서를 자동 갱신한다
# (-allowProvisioningUpdates). 주지 않으면 Xcode 에 로그인된 계정으로 서명한다.
#
# 번들 ID 는 pbxproj 의 PRODUCT_BUNDLE_IDENTIFIER(com.chagoklabs.secret-store)를 그대로 쓴다(2026-12-26 변경, 안드로이드는 secretstore 유지).
# =============================================================================
set -euo pipefail

cd "$(dirname "$0")/.."          # secret-store-vue/
ROOT="$(pwd)"

PROJECT="ios/App/App.xcodeproj"
SCHEME="App"
TEAM_ID="XQ4FHT4N2Y"             # pbxproj 의 DEVELOPMENT_TEAM
BUILD_DIR="$ROOT/ios/App/build"  # ios/.gitignore 에 이미 포함된 경로
ARCHIVE="$BUILD_DIR/App.xcarchive"
EXPORT_DIR="$BUILD_DIR/export"
PLIST="$BUILD_DIR/ExportOptions.plist"

DO_WEB=1
DO_UPLOAD=0
DO_SUBMIT=0
ALLOW_NO_PUSH=0
RELEASE="manual"
MARKETING_VERSION=""
BUILD_NUMBER="${BUILD_NUMBER:-$(date +%Y%m%d%H%M)}"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --upload)  DO_UPLOAD=1; shift ;;
    --submit)  DO_UPLOAD=1; DO_SUBMIT=1; shift ;;
    --release) RELEASE="${2:?--release 뒤에 manual 또는 after 가 필요합니다}"; shift 2 ;;
    --no-web)  DO_WEB=0; shift ;;
    --allow-no-push) ALLOW_NO_PUSH=1; shift ;;
    --version) MARKETING_VERSION="${2:?--version 뒤에 버전이 필요합니다}"; shift 2 ;;
    -h|--help) sed -n '2,34p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "알 수 없는 옵션: $1 (--help 참고)" >&2; exit 2 ;;
  esac
done

# 표시 버전은 App Store 규칙상 숫자 최대 3개(예: 1.2.3). 4자리(1.2.2.1)는 archive 가 끝난 뒤 export 검증에서야 떨어지므로 먼저 막는다.
if [[ -n "$MARKETING_VERSION" && ! "$MARKETING_VERSION" =~ ^[0-9]+(\.[0-9]+){0,2}$ ]]; then
  echo ">>> [ERROR] --version '$MARKETING_VERSION' 은 쓸 수 없습니다. 숫자 3개까지만 됩니다(예: 1.2.3)" >&2
  exit 2
fi

# ── App Store Connect 인증 플래그 (3개가 모두 있을 때만 사용) ────────────────
# 매번 환경변수로 넘기지 않도록 ios/asc.env.local 이 있으면 읽는다(*.local 은 gitignore 대상).
#   ASC_KEY_ID=7W7TPXLDH7
#   ASC_ISSUER_ID=<issuer-uuid>
# 명령줄에서 넘긴 환경변수가 있으면 그쪽이 우선한다.
ASC_LOCAL="$ROOT/ios/asc.env.local"
if [[ -f "$ASC_LOCAL" ]]; then
  _KEY_ID="${ASC_KEY_ID:-}"; _ISSUER_ID="${ASC_ISSUER_ID:-}"; _KEY_PATH="${ASC_KEY_PATH:-}"
  # shellcheck disable=SC1090
  source "$ASC_LOCAL"
  ASC_KEY_ID="${_KEY_ID:-${ASC_KEY_ID:-}}"
  ASC_ISSUER_ID="${_ISSUER_ID:-${ASC_ISSUER_ID:-}}"
  ASC_KEY_PATH="${_KEY_PATH:-${ASC_KEY_PATH:-}}"
fi

# xcodebuild 는 Xcode 에 로그인된 계정을 못 보는 환경(터미널·CI)이 있어, 키 없이는
# 클라우드 서명이 안 되고 export 가 'No signing certificate "iOS Distribution" found' 로 실패한다
# (이 Mac 키체인엔 Apple Development 인증서만 있다). 그래서 업로드가 아니어도 키를 쓰는 걸 권장.
ASC_KEY_ID="${ASC_KEY_ID:-}"
ASC_ISSUER_ID="${ASC_ISSUER_ID:-}"
ASC_KEY_PATH="${ASC_KEY_PATH:-}"
if [[ -n "$ASC_KEY_ID" && -z "$ASC_KEY_PATH" ]]; then
  ASC_KEY_PATH="$ROOT/AuthKey_${ASC_KEY_ID}.p8"
fi

# 빈 배열을 "${AUTH_ARGS[@]}" 로 펼치면 macOS 기본 bash 3.2 + set -u 에서 unbound variable 로 죽는다
# (ASC 키 없이 실행할 때). 아래 사용처는 ${AUTH_ARGS[@]+"${AUTH_ARGS[@]}"} 형태로 쓴다.
AUTH_ARGS=()
if [[ -n "$ASC_KEY_ID" && -n "$ASC_ISSUER_ID" && -n "$ASC_KEY_PATH" ]]; then
  if [[ ! -f "$ASC_KEY_PATH" ]]; then
    echo ">>> [ERROR] .p8 키를 찾을 수 없습니다: $ASC_KEY_PATH" >&2
    exit 1
  fi
  # -authenticationKeyPath 는 절대경로를 요구한다.
  AUTH_ARGS=(
    -allowProvisioningUpdates
    -authenticationKeyPath "$ASC_KEY_PATH"
    -authenticationKeyID "$ASC_KEY_ID"
    -authenticationKeyIssuerID "$ASC_ISSUER_ID"
  )
  echo ">>> App Store Connect API 키 사용 (keyID=$ASC_KEY_ID)"
elif [[ $DO_UPLOAD -eq 1 ]]; then
  echo ">>> [ERROR] --upload 에는 ASC_KEY_ID / ASC_ISSUER_ID 가 필요합니다." >&2
  echo "    예) ASC_KEY_ID=7W7TPXLDH7 ASC_ISSUER_ID=<issuer-uuid> ./ios/archive.sh --upload" >&2
  exit 1
else
  echo ">>> ASC 키 없음 → Xcode 에 로그인된 계정으로 서명합니다."
fi

# ── 0) iOS SDK 버전 확인 ─────────────────────────────────────────────────────
# Apple: 2027-04 부터 iOS 27 SDK(Xcode 27) 이상으로 빌드해야 업로드·제출 가능(ITMS-90725).
# 그 전에는 경고만 나오므로 여기서 미리 알려 준다. Xcode 를 올리면 이 경고는 사라진다.
REQUIRED_SDK_MAJOR=27
SDK_VERSION="$(xcrun --sdk iphoneos --show-sdk-version 2>/dev/null || echo 0)"
if [[ "${SDK_VERSION%%.*}" -lt $REQUIRED_SDK_MAJOR ]]; then
  echo ">>> [경고] iOS SDK $SDK_VERSION ($(xcodebuild -version | head -1)) — 2027-04 부터 iOS ${REQUIRED_SDK_MAJOR} SDK 이상이어야 업로드됩니다. Xcode 를 올려 두세요." >&2
fi

# ── 0-1) 업로드 전 점검 — 몇 분 걸리는 빌드를 하기 전에 막는다 ────────────────
# GoogleService-Info.plist 는 gitignore 라 예전 앱 파일이 남아 있어도 빌드는 성공하고, 푸시만 조용히 안 된다.
# capacitor.config 의 appId 는 안드로이드 이름이라 iOS 번들 ID 와 다르다 → Xcode 프로젝트에서 읽는다.
APP_ID="$(sed -nE 's/.*PRODUCT_BUNDLE_IDENTIFIER = "?([^";]+)"?;.*/\1/p' "$ROOT/ios/App/App.xcodeproj/project.pbxproj" | head -1)"
[[ -n "$APP_ID" ]] || { echo ">>> [ERROR] Xcode 프로젝트에서 번들 ID 를 찾지 못했습니다." >&2; exit 1; }
FIREBASE_PLIST="$ROOT/ios/App/App/GoogleService-Info.plist"
FIREBASE_ID="파일 없음"
[[ -f "$FIREBASE_PLIST" ]] && FIREBASE_ID="$(/usr/libexec/PlistBuddy -c 'Print :BUNDLE_ID' "$FIREBASE_PLIST")"
if [[ "$FIREBASE_ID" != "$APP_ID" ]]; then
  echo ">>> [경고] GoogleService-Info.plist 의 번들 ID 가 '$FIREBASE_ID' 입니다(앱은 $APP_ID). 이대로면 푸시가 안 될 수 있습니다." >&2
  echo "    Firebase 콘솔에서 $APP_ID iOS 앱을 등록하고 받은 파일로 교체하세요: $FIREBASE_PLIST" >&2
  if [[ $DO_UPLOAD -eq 1 && $ALLOW_NO_PUSH -eq 0 ]]; then
    echo ">>> [ERROR] 업로드를 중단합니다. 푸시 없이 올리려면 --allow-no-push 를 붙이세요." >&2
    exit 1
  fi
fi

# --submit 은 스토어 메타데이터가 비어 있으면 어차피 제출이 안 되므로 빌드 전에 확인한다(읽기만).
if [[ $DO_SUBMIT -eq 1 ]]; then
  echo ">>> 심사 제출 준비 상태 확인"
  if ! node "$ROOT/ios/asc-submit.mjs" --check ${MARKETING_VERSION:+--version "$MARKETING_VERSION"}; then
    echo ">>> [ERROR] 위 항목을 채운 뒤 다시 실행하세요. TestFlight 에만 올리려면 --submit 대신 --upload 를 쓰세요." >&2
    exit 1
  fi
fi

# ── 1) 웹 자산 빌드 + 네이티브 동기화 ────────────────────────────────────────
# cap:prod 가 .env.prd 로 빌드까지 수행한다(vite.config.js 의 mode 처리).
# 이 단계를 건너뛰면 "직전에 아무 env 로 구워둔 dist" 가 앱에 들어간다.
if [[ $DO_WEB -eq 1 ]]; then
  echo ">>> [1/4] 웹 빌드 + cap sync (npm run cap:prod)"
  npm run cap:prod
else
  echo ">>> [1/4] 웹 빌드 생략 (--no-web) — dist/ 를 그대로 사용합니다"
fi

# 비밀상회 API 는 secret-store 도메인이다. yangbong-store 는 양봉상회 서버라 자동매매·전략 API 가 없고 회원 DB 도 다르다.
if ! grep -rqF 'https://secret-store.chagoklabs.com/batches' ios/App/App/public/assets \
   || grep -rqF 'https://yangbong-store.chagoklabs.com' ios/App/App/public/assets; then
  echo ">>> [ERROR] 앱에 들어간 API 주소가 비밀상회 서버가 아닙니다. .env.prd 의 VITE_SERVER_URL·VITE_BATCH_SERVER_URL 을 확인하세요." >&2
  exit 1
fi

# 개발용 설정(cap:dev)이 남은 채 --no-web 으로 빌드하면 localhost 를 여는 앱이 만들어진다.
SYNCED_URL="$(node -p "require('./ios/App/App/capacitor.config.json').server?.url || ''")"
if [[ -n "$SYNCED_URL" ]]; then
  echo ">>> [ERROR] 앱에 개발용 서버 주소($SYNCED_URL)가 들어 있습니다. --no-web 없이 다시 실행하세요." >&2
  exit 1
fi

# ── 2) Archive ───────────────────────────────────────────────────────────────
echo ">>> [2/4] xcodebuild archive (build=$BUILD_NUMBER${MARKETING_VERSION:+, version=$MARKETING_VERSION})"
rm -rf "$ARCHIVE" "$EXPORT_DIR"
mkdir -p "$BUILD_DIR"

VERSION_ARGS=(CURRENT_PROJECT_VERSION="$BUILD_NUMBER")
[[ -n "$MARKETING_VERSION" ]] && VERSION_ARGS+=(MARKETING_VERSION="$MARKETING_VERSION")

xcodebuild \
  -project "$PROJECT" \
  -scheme "$SCHEME" \
  -configuration Release \
  -destination 'generic/platform=iOS' \
  -archivePath "$ARCHIVE" \
  "${VERSION_ARGS[@]}" \
  CODE_SIGNING_ALLOWED=NO \
  clean archive

# 자동 서명 archive 는 개발용 프로파일을 만드는데, 팀에 등록된 기기가 없으면 실패한다(2026-12-26 새 팀 XQ4FHT4N2Y).
# 앱스토어 배포에는 개발용 서명이 필요 없으므로 서명 없이 archive 하고, 권한(푸시·Apple 로그인)만 임시 서명에 담는다.
# 4) export 가 배포용 인증서로 다시 서명하면서 이 권한을 이어받는다. 이 단계를 빼면 ipa 에서 권한이 조용히 빠진다.
ARCHIVED_APP="$ARCHIVE/Products/Applications/App.app"
for fw in "$ARCHIVED_APP"/Frameworks/*.framework; do
  [[ -d "$fw" ]] || continue
  codesign -v "$fw" 2>/dev/null || codesign --force --sign - "$fw"
done
codesign --force --sign - --entitlements "$ROOT/ios/App/App/App.entitlements" "$ARCHIVED_APP"

# ── 3) ExportOptions.plist 생성 ──────────────────────────────────────────────
# 파일로 커밋하지 않고 매번 생성한다 — destination(export/upload) 이 옵션에 따라
# 달라지는데, 두 벌의 plist 를 두면 어느 쪽이 쓰였는지 헷갈린다.
DESTINATION="export"
[[ $DO_UPLOAD -eq 1 ]] && DESTINATION="upload"

echo ">>> [3/4] ExportOptions.plist (method=app-store-connect, destination=$DESTINATION)"
cat > "$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <!-- Xcode 15.3+ 이름. 예전 'app-store' 는 deprecated. -->
  <key>method</key><string>app-store-connect</string>
  <key>teamID</key><string>${TEAM_ID}</string>
  <key>signingStyle</key><string>automatic</string>
  <key>uploadSymbols</key><true/>
  <key>destination</key><string>${DESTINATION}</string>
  <!-- 기본값이 true 라서 Xcode 가 업로드 시 빌드번호를 또 손댄다.
       위에서 시각 기반으로 이미 정했으므로 끈다(로그의 번호와 실제 업로드 번호 일치). -->
  <key>manageAppVersionAndBuildNumber</key><false/>
</dict>
</plist>
PLIST_EOF
plutil -lint "$PLIST" >/dev/null

# ── 4) Export / Upload ───────────────────────────────────────────────────────
echo ">>> [4/4] xcodebuild -exportArchive"
xcodebuild -exportArchive \
  -archivePath "$ARCHIVE" \
  -exportOptionsPlist "$PLIST" \
  -exportPath "$EXPORT_DIR" \
  ${AUTH_ARGS[@]+"${AUTH_ARGS[@]}"}

echo ""
echo ">>> DONE  (build number = $BUILD_NUMBER)"
echo "    archive : $ARCHIVE"
if [[ $DO_UPLOAD -eq 1 ]]; then
  echo "    업로드 완료 → App Store Connect 에서 처리(수 분) 후 TestFlight 에 보입니다."
  if [[ $DO_SUBMIT -eq 1 ]]; then
    # 빌드 처리 완료를 기다렸다가 버전 연결·메타데이터 점검·심사 제출까지 한다.
    # 빠진 메타데이터가 있으면 제출하지 않고 무엇이 빠졌는지 알려 준다(업로드는 이미 끝난 상태).
    echo ""
    echo ">>> [5/5] 심사 제출 (ios/asc-submit.mjs, 출시 방식=$RELEASE)"
    node "$ROOT/ios/asc-submit.mjs" --build "$BUILD_NUMBER" \
      ${MARKETING_VERSION:+--version "$MARKETING_VERSION"} --release "$RELEASE"
  fi
else
  echo "    ipa     : $(ls "$EXPORT_DIR"/*.ipa 2>/dev/null || echo "$EXPORT_DIR")"
  echo "    업로드까지 하려면 --upload 를 붙여 다시 실행하세요."
fi
