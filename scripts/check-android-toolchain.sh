#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
if [[ "${GITHUB_ACTIONS:-}" != true ]]; then
  JAVA_HOME="$(python3 "$ROOT/scripts/select-java-lts.py")"
fi
: "${JAVA_HOME:?Selected Java LTS JAVA_HOME is required}"
export JAVA_HOME

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

[ -x "$JAVA_HOME/bin/java" ] || fail "JAVA_HOME does not contain java: $JAVA_HOME"
JAVA_VERSION="$("$JAVA_HOME/bin/java" -version 2>&1 | awk -F'"' '/version/ {print $2; exit}')"
JAVA_MAJOR="${JAVA_VERSION%%.*}"
[[ "$JAVA_MAJOR" =~ ^[1-9][0-9]*$ ]] || fail "Invalid Java version: $JAVA_VERSION"
if [[ "${GITHUB_ACTIONS:-}" == true ]]; then
  [[ "${JAVA_LTS_MAJOR:-}" =~ ^[1-9][0-9]*$ ]] ||
    fail "Missing or invalid resolved Java LTS major"
  [ "$JAVA_MAJOR" = "$JAVA_LTS_MAJOR" ] ||
    fail "Resolved Java LTS $JAVA_LTS_MAJOR required; found $JAVA_VERSION"
fi
# Android DEX runtime compatibility is defined by the Android SDK contract.
# Verify that intermediate JVM classfiles follow the selected LTS, not a static major.
CLASSFILE_MAJOR=$(( JAVA_MAJOR + 44 ))

[ -f "$ANDROID_HOME/platforms/android-37.0/android.jar" ] ||
  fail "Android 17 platform missing: $ANDROID_HOME/platforms/android-37.0/android.jar"
[ -d "$ANDROID_HOME/build-tools/37.0.0" ] ||
  fail "Android build-tools 37.0.0 missing: $ANDROID_HOME/build-tools/37.0.0"

# The wrapper distribution is the reviewed version authority. Validate the
# official stable binary distribution before running it, without duplicating
# the wrapper's version in this checker.
GRADLE_WRAPPER_PROPERTIES="$ROOT/android/helper/gradle/wrapper/gradle-wrapper.properties"
[ "$(grep -c '^distributionUrl=' "$GRADLE_WRAPPER_PROPERTIES" || true)" = "1" ] ||
  fail "Expected exactly one Gradle wrapper distributionUrl"
GRADLE_EXPECTED_VERSION="$(
  sed -nE 's@^distributionUrl=https\\://services\.gradle\.org/distributions/gradle-([0-9]+\.[0-9]+\.[0-9]+)-bin\.zip$@\1@p' "$GRADLE_WRAPPER_PROPERTIES"
)"
[ -n "$GRADLE_EXPECTED_VERSION" ] ||
  fail "Gradle wrapper distribution must be an official stable Gradle bin.zip"
GRADLE_INFO="$(
  cd "$ROOT/android/helper"
  JAVA_HOME="$JAVA_HOME" ANDROID_HOME="$ANDROID_HOME" ./gradlew --version
)"
printf '%s\n' "$GRADLE_INFO"
printf '%s\n' "$GRADLE_INFO" | grep -Fxq "Gradle $GRADLE_EXPECTED_VERSION" ||
  fail "Running Gradle does not match pinned wrapper version $GRADLE_EXPECTED_VERSION"
printf '%s\n' "$GRADLE_INFO" | grep -Eq "^(Launcher JVM|JVM):[[:space:]]+$JAVA_MAJOR([.[:space:]+-]|$)" ||
  fail "Gradle launcher is not running on selected Java $JAVA_MAJOR"

python3 - "$ROOT/android/helper/app/build" "$CLASSFILE_MAJOR" "$JAVA_MAJOR" <<'PY'
from pathlib import Path
import sys

build = Path(sys.argv[1])
expected_major = int(sys.argv[2])
java_major = int(sys.argv[3])
candidates = [
    p for p in build.rglob("*.class")
    if "/com/crossinput/helper/" in p.as_posix()
]

if not candidates:
    searched = "\n".join(
        str(p.relative_to(build))
        for p in sorted(build.rglob("*.class"))[:50]
    )
    raise SystemExit(
        "ERROR: no compiled helper Kotlin classes found under app/build"
        + (f"\nObserved classfiles:\n{searched}" if searched else "")
    )

bad = []
for path in candidates:
    data = path.read_bytes()[:8]
    if len(data) < 8 or data[:4] != b"\xca\xfe\xba\xbe":
        bad.append((path, "invalid-classfile"))
        continue
    major = int.from_bytes(data[6:8], "big")
    if major != expected_major:
        bad.append((path, f"major={major}"))

if bad:
    for path, reason in bad[:20]:
        print(f"ERROR: {path}: {reason}", file=sys.stderr)
    raise SystemExit(
        f"ERROR: expected Java {java_major} classfile major {expected_major}; {len(bad)} class(es) differ"
    )

print(f"Verified {len(candidates)} Kotlin classfiles at Java {java_major} major {expected_major}")
PY

echo "Toolchain verified: Java=$JAVA_VERSION Android=37 BuildTools=37.0.0 Gradle=$GRADLE_EXPECTED_VERSION classfile=$CLASSFILE_MAJOR"
