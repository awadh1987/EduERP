#!/usr/bin/env bash
# ==============================================================================
# school-erp-saas — Reproducible White-Label Android (.apk & .aab) Build Script
# ==============================================================================
# Usage:
#   bash mobile_app/scripts/build_android_release.sh future_academy_ye
#   bash mobile_app/scripts/build_android_release.sh sanaa_public_01
#
# Required signing env vars (never hardcoded):
#   ANDROID_KEYSTORE_PATH, ANDROID_KEYSTORE_PASSWORD,
#   ANDROID_KEY_ALIAS, ANDROID_KEY_PASSWORD
# ==============================================================================
set -euo pipefail

FLAVOR="${1:-future_academy_ye}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
FLAVOR_JSON="${APP_DIR}/flavors/${FLAVOR}.json"
DIST_DIR="${APP_DIR}/dist/${FLAVOR}"

if [[ ! -f "${FLAVOR_JSON}" ]]; then
  echo "[ERROR] Unknown white-label flavor config: ${FLAVOR_JSON}" >&2
  exit 1
fi

if [[ "${ALLOW_UNSIGNED_CI:-false}" != "true" ]]; then
  : "${ANDROID_KEYSTORE_PATH:?Set ANDROID_KEYSTORE_PATH for signed release builds}"
  : "${ANDROID_KEYSTORE_PASSWORD:?Set ANDROID_KEYSTORE_PASSWORD via secret store}"
  : "${ANDROID_KEY_ALIAS:?Set ANDROID_KEY_ALIAS via secret store}"
  : "${ANDROID_KEY_PASSWORD:?Set ANDROID_KEY_PASSWORD via secret store}"
  if [[ ! -f "${ANDROID_KEYSTORE_PATH}" ]]; then
    echo "[ERROR] Release keystore file not found: ${ANDROID_KEYSTORE_PATH}" >&2
    exit 1
  fi
  if [[ ! -f "${APP_DIR}/android/key.properties" ]]; then
    echo "[ERROR] Missing ${APP_DIR}/android/key.properties — refusing debug-signed release APK." >&2
    exit 1
  fi
fi

mkdir -p "${DIST_DIR}"
cd "${APP_DIR}"

echo "==> Fetching Flutter packages for flavor '${FLAVOR}'"
flutter pub get

echo "==> Building signed Android APK (arm64-v8a / armeabi-v7a)"
flutter build apk --release --split-per-abi \
  --dart-define-from-file="${FLAVOR_JSON}" \
  --obfuscate --split-debug-info="${DIST_DIR}/symbols"

echo "==> Building Play Store Android App Bundle (.aab)"
flutter build appbundle --release \
  --dart-define-from-file="${FLAVOR_JSON}" \
  --obfuscate --split-debug-info="${DIST_DIR}/symbols"

cp build/app/outputs/flutter-apk/*.apk "${DIST_DIR}/"
cp build/app/outputs/bundle/release/*.aab "${DIST_DIR}/"
sha256sum "${DIST_DIR}"/*.apk "${DIST_DIR}"/*.aab > "${DIST_DIR}/SHA256SUMS.txt"

echo "[OK] Reproducible Android artifacts ready in ${DIST_DIR}"
