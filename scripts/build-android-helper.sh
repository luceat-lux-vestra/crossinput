#!/usr/bin/env bash
set -euo pipefail

# Android helper build script
# Usage: ./scripts/build-android-helper.sh [assembleDebug|test|clean...]
# Default: assembleDebug
#
# Resolve the newest upstream LTS patch at invocation; reject stale or non-LTS
# installations. The selected JDK becomes both build and intermediate JVM target.

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TASK="${1:-assembleDebug}"

ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
JAVA_HOME="$(python3 "$ROOT/scripts/select-java-lts.py")"
export JAVA_HOME
JAVA_VERSION="$("$JAVA_HOME/bin/java" -version 2>&1 | awk -F'"' '/version/ {print $2; exit}')"

if [ ! -f "$ANDROID_HOME/platforms/android-37.0/android.jar" ]; then
  echo "ERROR: Android 17 platform (API 37) is missing under $ANDROID_HOME" >&2
  echo '  install with: sdkmanager --install "platforms;android-37.0" "build-tools;37.0.0"' >&2
  exit 1
fi

if [ ! -d "$ANDROID_HOME/build-tools/37.0.0" ]; then
  echo "ERROR: Android build-tools 37.0.0 is missing under $ANDROID_HOME" >&2
  echo '  install with: sdkmanager --install "platforms;android-37.0" "build-tools;37.0.0"' >&2
  exit 1
fi

echo "==> build-android-helper: $TASK"
echo "    JAVA_HOME=$JAVA_HOME"
echo "    JAVA_VERSION=$JAVA_VERSION"
echo "    ANDROID_HOME=$ANDROID_HOME"

if [ ! -x "$ROOT/android/helper/gradlew" ]; then
  echo "ERROR: gradle wrapper missing: android/helper/gradlew" >&2
  echo "  open android/helper in Android Studio to generate 'gradle wrapper', or" >&2
  echo "  run the following with an installed gradle: gradle -p android/helper wrapper" >&2
  exit 1
fi

JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$ANDROID_HOME" \
  "$ROOT/android/helper/gradlew" -p "$ROOT/android/helper" "$TASK" --console=plain
