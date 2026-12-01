#!/usr/bin/env python3
"""Select the locally installed JDK matching Adoptium's live latest LTS patch.

No static version, cached fallback, download, or system mutation. CI uses the
canonical reusable workflow instead; this selector serves local build entrypoints.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlencode

API = "https://api.adoptium.net/v3"


def read_json(path, request=subprocess.run):
    # Use the same HTTPS-only curl transport as the reviewed CI resolver.
    # No user curl config, redirects, credentials, cached result or fallback.
    endpoint = path.split("?", 1)[0]
    try:
        result = request(
            ["curl", "--disable", "--fail", "--silent", "--show-error",
             "--proto", "=https", "--connect-timeout", "10", "--max-time", "30",
             "--max-filesize", "1000000", "--header", "Accept: application/json",
             API + path],
            capture_output=True, check=True, timeout=35,
        )
    except (OSError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", b"") or b""
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace").strip()
        raise ValueError(f"Adoptium metadata request failed at {endpoint}: "
                         f"{detail or error}") from error
    if len(result.stdout) > 1_000_000:
        raise ValueError(f"oversized Adoptium metadata at {endpoint}")
    try:
        return json.loads(result.stdout)
    except (ValueError, UnicodeError) as error:
        raise ValueError(f"invalid Adoptium JSON at {endpoint}") from error


def latest_major(data):
    versions = data["available_lts_releases"]
    current = data["most_recent_lts"]
    if (type(current) is not int or not isinstance(versions, list)
            or not versions or any(type(v) is not int or v <= 0 for v in versions)
            or current != max(versions)):
        raise ValueError("invalid latest LTS metadata")
    return current


def patch_key(value):
    if not isinstance(value, str):
        raise ValueError("missing Java version")
    match = re.fullmatch(r"([1-9][0-9]*(?:\.[0-9]+)*)(?:\+[0-9]+(?:-LTS)?)?", value)
    if not match:
        raise ValueError("not a stable Java version")
    parts = list(map(int, match.group(1).split(".")))
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def latest_patch(assets, major, os_name, arch):
    if not isinstance(assets, list) or not assets:
        raise ValueError("no stable JDK asset for current LTS")
    versions = set()
    for asset in assets:
        binary = asset["binary"]
        if (binary["os"] != os_name or binary["architecture"] != arch
                or binary["image_type"] != "jdk" or binary["jvm_impl"] != "hotspot"
                or asset["vendor"] != "eclipse"):
            raise ValueError("unexpected JDK asset identity")
        version = patch_key(asset["version"]["openjdk_version"])
        if version[0] != major:
            raise ValueError("JDK asset does not match current LTS")
        versions.add(version)
    if len(versions) != 1:
        raise ValueError("ambiguous latest JDK patch metadata")
    return versions.pop()


def host():
    systems = {"Darwin": "mac", "Linux": "linux"}
    machines = {"arm64": "aarch64", "aarch64": "aarch64",
                "x86_64": "x64", "amd64": "x64"}
    try:
        return systems[platform.system()], machines[platform.machine().lower()]
    except KeyError as error:
        raise ValueError("unsupported local JDK discovery platform") from error


def candidates():
    home = Path.home()
    if os.environ.get("JAVA_HOME"):
        yield Path(os.environ["JAVA_HOME"])
    java = shutil.which("java")
    if java:
        yield Path(java).resolve().parent.parent
    for root, pattern in (
        (home / ".sdkman/candidates/java", "*"),
        (home / ".jdks", "*"),
        (home / "Library/Java/JavaVirtualMachines", "*/Contents/Home"),
        (Path("/Library/Java/JavaVirtualMachines"), "*/Contents/Home"),
        (Path("/usr/lib/jvm"), "*"),
    ):
        yield from sorted(root.glob(pattern))


def installed_patch(home):
    java, javac = home / "bin/java", home / "bin/javac"
    if not (os.access(java, os.X_OK) and os.access(javac, os.X_OK)):
        return None
    try:
        result = subprocess.run([str(java), "-XshowSettings:properties", "-version"],
                                capture_output=True, text=True, timeout=10, check=True)
        matches = re.findall(r"(?m)^\s*java\.version\s*=\s*(\S+)\s*$",
                             result.stdout + "\n" + result.stderr)
        return patch_key(matches[0]) if len(matches) == 1 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def select_home(homes, required, probe=installed_patch):
    seen = set()
    for home in homes:
        home = home.resolve()
        if home in seen:
            continue
        seen.add(home)
        if probe(home) == required:
            return home
    raise ValueError("no installed JDK matches latest LTS patch "
                     + ".".join(map(str, required))
                     + "; install the current LTS from https://adoptium.net/ "
                       "and set JAVA_HOME (no older/GA fallback)")


def resolve():
    major = latest_major(read_json("/info/available_releases"))
    os_name, arch = host()
    query = urlencode({"architecture": arch, "image_type": "jdk",
                       "os": os_name, "vendor": "eclipse"})
    required = latest_patch(read_json(f"/assets/latest/{major}/hotspot?{query}"),
                            major, os_name, arch)
    return select_home(candidates(), required)


def self_test():
    def reject(call):
        try:
            call()
        except (ValueError, KeyError, TypeError):
            return
        raise AssertionError("invalid LTS metadata or fallback was accepted")

    # Validate the actual metadata transport contract independently of the
    # live integration probe. Network failures must not select a cached JDK.
    def request_ok(args, **kwargs):
        assert args[:5] == ["curl", "--disable", "--fail", "--silent", "--show-error"]
        assert args[args.index("--proto") + 1] == "=https"
        assert args[-1] == API + "/info/available_releases"
        assert "--location" not in args and "-L" not in args
        assert kwargs == {"capture_output": True, "check": True, "timeout": 35}
        return subprocess.CompletedProcess(args, 0, stdout=b'{"ok":true}', stderr=b"")

    def request_denied(args, **kwargs):
        raise subprocess.CalledProcessError(22, args, stderr=b"HTTP 403")

    def request_invalid(args, **kwargs):
        return subprocess.CompletedProcess(args, 0, stdout=b"not JSON", stderr=b"")

    assert read_json("/info/available_releases", request_ok) == {"ok": True}
    reject(lambda: read_json("/info/available_releases", request_denied))
    reject(lambda: read_json("/info/available_releases", request_invalid))

    # Future-version fixtures prove the contract is not tied to today's LTS.
    assert latest_major({"available_lts_releases": [17, 29, 33],
                         "most_recent_lts": 33, "most_recent_feature_release": 34}) == 33
    reject(lambda: latest_major({"available_lts_releases": [29, 33], "most_recent_lts": 29}))
    reject(lambda: latest_major({"available_lts_releases": [29, True], "most_recent_lts": 29}))
    reject(lambda: latest_major({"available_lts_releases": [], "most_recent_lts": 33}))
    assert patch_key("33.0.7.1+2-LTS") == (33, 0, 7, 1)
    reject(lambda: patch_key("34-ea"))
    asset = {"vendor": "eclipse", "version": {"openjdk_version": "33.0.7.1+2-LTS"},
             "binary": {"os": "mac", "architecture": "aarch64",
                        "image_type": "jdk", "jvm_impl": "hotspot"}}
    required = latest_patch([asset], 33, "mac", "aarch64")
    reject(lambda: latest_patch([asset], 29, "mac", "aarch64"))
    reject(lambda: latest_patch([asset], 33, "mac", "x64"))
    reject(lambda: latest_patch([], 33, "mac", "aarch64"))
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        homes = [root / name for name in ("old-lts", "old-patch", "new-ga", "current")]
        observed = dict(zip(homes, [(29, 0, 8), (33, 0, 7), (34, 0, 1), required]))
        assert select_home(homes, required, observed.get) == homes[-1]
        reject(lambda: select_home(homes[:-1], required, observed.get))
    print("Latest-LTS local JDK selection and fail-closed negative controls: PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    try:
        if args.self_test:
            self_test()
        else:
            print(resolve())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Java LTS selection failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
