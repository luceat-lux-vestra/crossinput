#!/usr/bin/env python3
"""Selective read-only PR compatibility adapter for production-pinned CodeQL runtime."""

from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent


def load_module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPT_DIR / filename)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {filename}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_verdict = load_module("crossinput_pr_runtime_verdict", "release_codeql_verdict.py")
_gate = load_module("crossinput_pr_runtime_gate", "release_codeql_gate.py")
_repository_path = load_module("crossinput_pr_runtime_repository_path", "lib/repository_path.py")

SHA = re.compile(r"[0-9a-f]{40}\Z")
JAVA_COMPATIBILITY_MAJOR = "25"
JOB = re.compile(r"^  ([A-Za-z0-9_-]+):\s*$", re.MULTILINE)
RELEVANT_PATHS = frozenset({
    ".github/hardening-policy.json",
    ".github/workflows/codeql.yml",
    ".github/workflows/java-lts.yml",
    ".github/workflows/ci.yml",
    "scripts/check-workflow-policy.py",
    "scripts/test-workflow-policy.py",
    "scripts/lib/repository_path.py",
    "scripts/lib/repository_path_fixtures.py",
    "scripts/release_codeql_verdict.py",
    "scripts/release_codeql_gate.py",
    "scripts/trusted-codeql-runtime-validation.py",
})


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def read_linux_arm64_runner(root: Path) -> str:
    try:
        path = _repository_path.repository_path(root, ".github", "hardening-policy.json")
        policy = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, _repository_path.RepositoryPathError) as error:
        raise ValueError(f"cannot read canonical runner policy: {error}") from error
    value = (policy.get("runner_policy") or {}).get("linux_arm64")
    require(
        isinstance(value, str)
        and re.fullmatch(r"ubuntu-[0-9]+[.][0-9]+-arm", value) is not None,
        "canonical linux ARM runner is missing or invalid",
    )
    return value


def linux_arm64_runner() -> str:
    return read_linux_arm64_runner(SCRIPT_DIR.parent)


def alternate_linux_arm64_runner(label: str) -> str:
    match = re.fullmatch(r"ubuntu-([0-9]+)[.]([0-9]+)-arm", label)
    require(match is not None, "invalid Linux ARM runner fixture source")
    return f"ubuntu-{int(match.group(1)) + 1}.{match.group(2)}-arm"


def safe_path(value: object) -> str:
    require(isinstance(value, str) and value, "missing changed-file path")
    require(not value.startswith("/") and ".." not in value.split("/"),
            "unsafe changed-file path")
    return value


def require_supported_codeql_patch(entry: dict) -> None:
    require(entry.get("status") == "modified",
            "unsupported CodeQL workflow change type")
    patch = entry.get("patch")
    require(isinstance(patch, str) and patch,
            "CodeQL workflow change has no reviewable patch")

    # Exact one-time structural transition; no other changed lines admitted.
    migration_lines = [
        "+  java-lts:",
        "+    uses: $/.github/workflows/java-lts.yml",
        "+    permissions: {}",
        "-    needs: scan-guard",
        "+    needs: [scan-guard, java-lts]",
        "-          java-version: '25'",
        "+          java-version: ${{ needs.java-lts.outputs.major }}",
        "-      - name: Verify Java 25 / Android 17 toolchain",
        "+      - name: Verify Java LTS / Android 17 toolchain",
        "+        env:",
        "+          JAVA_LTS_MAJOR: ${{ needs.java-lts.outputs.major }}"
    ]
    changed_lines = [
        line for line in patch.splitlines()
        if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))
    ]
    if sorted(changed_lines) == sorted(migration_lines):
        return

    action_line = re.compile(
        r"uses:\s*("
        r"github/codeql-action/(?:init|analyze|autobuild)"
        r"|actions/setup-java|gradle/actions/wrapper-validation"
        r")@[0-9a-f]{40}(?:\s+#.*)?\Z"
    )
    runner_line = re.compile(
        r"(?:runs-on|os):\s*(ubuntu-[0-9]+[.][0-9]+-arm)\Z"
    )

    removed_actions = []
    added_actions = []
    removed_runners = []
    added_runners = []
    removed_swift_runner = []
    added_swift_runner = []
    changed = 0

    for line in patch.splitlines():
        if line.startswith(("+++", "---")) or not line.startswith(("+", "-")):
            continue
        changed += 1
        body = line[1:].strip()

        action = action_line.fullmatch(body)
        if action is not None:
            (added_actions if line.startswith("+") else removed_actions).append(
                action.group(1)
            )
            continue

        runner = runner_line.fullmatch(body)
        if runner is not None:
            (added_runners if line.startswith("+") else removed_runners).append(
                runner.group(1)
            )
            continue

        # Exact old Swift matrix OS -> official GA channel, with full
        # matrix validation independently enforced by hardening policy.
        if body == "os: macos-15" and line.startswith("-"):
            removed_swift_runner.append(body)
            continue
        if body == "os: macos-latest" and line.startswith("+"):
            added_swift_runner.append(body)
            continue

        require(False,
                "CodeQL workflow mutation exceeds approved maintenance changes")

    require(changed > 0, "CodeQL workflow patch has no changed lines")

    if removed_actions or added_actions:
        require(removed_actions and added_actions,
                "CodeQL action pin update must include old and new pins")
        require(sorted(removed_actions) == sorted(added_actions),
                "CodeQL action identity changed instead of pin-only update")

    if removed_runners or added_runners:
        target_runner = linux_arm64_runner()
        require(
            len(removed_runners) == len(added_runners)
            and len(removed_runners) > 0
            and len(set(removed_runners)) == 1
            and removed_runners[0] != target_runner
            and set(added_runners) == {target_runner},
            "CodeQL Linux ARM runner migration must replace one legacy versioned "
            "label uniformly with the canonical policy target",
        )

    if removed_swift_runner or added_swift_runner:
        require(removed_swift_runner == ["os: macos-15"]
                and added_swift_runner == ["os: macos-latest"],
                "Swift CodeQL maintenance must replace one old matrix OS with the GA channel")


def classify(pull: dict, pages: list, expected_head: str) -> bool:
    require(SHA.fullmatch(expected_head or "") is not None,
            "invalid expected PR head")
    require(isinstance(pull, dict), "invalid pull request metadata")
    require((pull.get("head") or {}).get("sha") == expected_head,
            "pull request head does not match event head")
    changed_files = pull.get("changed_files")
    require(isinstance(changed_files, int) and changed_files > 0,
            "invalid pull request changed-file count")
    require(isinstance(pages, list) and pages,
            "missing paginated changed-file response")

    entries = []
    for page in pages:
        require(isinstance(page, list), "malformed changed-file page")
        entries.extend(page)
    require(len(entries) == changed_files,
            "changed-file enumeration is incomplete")

    seen = set()
    required = False
    for entry in entries:
        require(isinstance(entry, dict), "malformed changed-file entry")
        path = safe_path(entry.get("filename"))
        require(path not in seen, "duplicate changed-file entry")
        seen.add(path)
        status = entry.get("status")
        require(status in {"added", "modified", "removed"},
                "unsupported changed-file status")
        if path not in RELEVANT_PATHS:
            continue
        required = True
        if path == ".github/workflows/codeql.yml":
            require_supported_codeql_patch(entry)
    return required


def extract_job(workflow: str, job_id: str) -> str:
    marker = re.search(rf"^  {re.escape(job_id)}:\s*$", workflow, re.MULTILINE)
    require(marker is not None, f"missing workflow job {job_id}")
    tail = workflow[marker.end():]
    end = JOB.search(tail)
    return tail[:end.start()] if end else tail


def step_block(job: str, name: str) -> str:
    marker = re.search(rf"^      - name: {re.escape(name)}\s*$", job, re.MULTILINE)
    require(marker is not None, f"missing step {name}")
    tail = job[marker.end():]
    end = re.search(r"^      - (?:name:|uses:)", tail, re.MULTILINE)
    return tail[:end.start()] if end else tail


def action_pin(text: str, action: str) -> str:
    pins = re.findall(
        rf"uses:\s*{re.escape(action)}@([0-9a-f]{{40}})(?:\s+#.*)?$",
        text,
        re.MULTILINE,
    )
    require(len(pins) == 1, f"expected exactly one {action} pin")
    return pins[0]


def check_contract(codeql: str, pr_workflow: str) -> None:
    require("  pull_request:" not in codeql and "  push:" not in codeql,
            "production CodeQL must remain schedule/manual-only")
    require("      security-events: write" in codeql,
            "production CodeQL lost isolated security-events authority")

    prod_init = action_pin(codeql, "github/codeql-action/init")
    prod_analyze = action_pin(codeql, "github/codeql-action/analyze")
    require(prod_init == prod_analyze,
            "production CodeQL init/analyze pins must match")

    job = extract_job(pr_workflow, "dependencySubmissionValidation")
    header = job.split("\n    steps:", 1)[0]
    require(
        re.search(
            r"^    permissions:\n"
            r"      contents: read\n"
            r"      pull-requests: read$",
            header,
            re.MULTILINE,
        ) is not None,
        "PR CodeQL runtime permissions must be exactly read-only contents/pull-requests",
    )
    require(re.search(r"^\s+\S+:\s*write(?:\s+#.*)?$", header, re.MULTILINE) is None,
            "PR CodeQL runtime job gained write authority")

    checkout = step_block(job, "Checkout exact PR head")
    require(
        "repository: ${{ github.event.pull_request.head.repo.full_name }}" in checkout
        and "ref: ${{ github.event.pull_request.head.sha }}" in checkout,
        "PR CodeQL runtime must checkout exact PR-head repository/SHA",
    )
    require("persist-credentials: false" in checkout,
            "PR CodeQL runtime checkout credentials must not persist")

    policy = step_block(job, "Verify CodeQL PR runtime adapter policy")
    for fragment in (
        "trusted-codeql-runtime-validation.py self-test",
        "trusted-codeql-runtime-validation.py check-contract",
    ):
        require(fragment in policy, f"PR CodeQL runtime lost policy fragment {fragment}")

    classifier = step_block(job, "Classify CodeQL runtime validation scope")
    for fragment in (
        'gh api "repos/$GITHUB_REPOSITORY/pulls/$PR_NUMBER"',
        "gh api --paginate --slurp",
        "trusted-codeql-runtime-validation.py classify",
    ):
        require(fragment in classifier, f"PR CodeQL classifier lost fragment {fragment}")

    init = step_block(job, "Initialize PR-only CodeQL runtime")
    analyze = step_block(job, "Analyze PR-only CodeQL runtime without upload")
    verify = step_block(job, "Verify local PR-only CodeQL runtime SARIF and reject promotion")

    require(action_pin(init, "github/codeql-action/init") == prod_init,
            "PR CodeQL init pin does not match production")
    require(action_pin(analyze, "github/codeql-action/analyze") == prod_analyze,
            "PR CodeQL analyze pin does not match production")
    require("          languages: actions" in init,
            "PR CodeQL representative language drifted")
    require("          build-mode: none" in init,
            "PR CodeQL runtime must remain build-mode:none")
    require('          category: "/language:actions"' in analyze,
            "PR CodeQL runtime category drifted")
    require("          upload: never" in analyze,
            "PR CodeQL runtime must never upload security evidence")
    require("          output: ${{ runner.temp }}/pr-codeql-runtime" in analyze,
            "PR CodeQL runtime must keep SARIF local")
    require("trusted-codeql-runtime-validation.py verify" in verify,
            "PR CodeQL runtime lost fail-closed local SARIF validation")

    merge_gate = extract_job(pr_workflow, "mergeGate")
    require("dependencySubmissionValidation" in merge_gate,
            "CodeQL runtime adapter disappeared from Merge Gate authority")


def prove_no_production_promotion(source_sha: str) -> None:
    now = _gate.dt.datetime.now(_gate.dt.timezone.utc)
    fake_run = {
        "workflow_id": 77,
        "path": ".github/workflows/codeql.yml",
        "event": "pull_request",
        "head_repository": {"full_name": "luceat-lux-vestra/crossinput"},
        "head_branch": "feature",
        "head_sha": source_sha,
        "status": "completed",
        "conclusion": "success",
        "id": 99,
        "run_attempt": 1,
        "created_at": now.isoformat(),
    }
    try:
        _gate.metadata_ok(
            fake_run,
            {"id": 77},
            {"total_count": 0, "jobs": []},
            {"total_count": 0, "artifacts": []},
            "luceat-lux-vestra/crossinput",
            source_sha,
            now,
        )
    except ValueError:
        return
    raise ValueError("PR CodeQL runtime was admitted as trusted production evidence")


def verify_runtime(directory: Path, source_sha: str) -> dict:
    require(SHA.fullmatch(source_sha or "") is not None,
            "invalid PR source SHA")
    verdict = _verdict.check(directory, "actions", source_sha)
    require(verdict["high_or_critical"] == 0,
            "PR CodeQL runtime verdict failed")
    prove_no_production_promotion(source_sha)
    return {
        "schema": 1,
        "trust_domain": "untrusted-pr-codeql-runtime",
        "production_evidence": False,
        "event": "pull_request",
        "source_sha": source_sha,
        "language": "actions",
        "sarif_sha256": verdict["sarif_sha256"],
        "rules": verdict["rules"],
        "results": verdict["results"],
        "extracted_files": verdict["extracted_files"],
        "expected_source_files": verdict["expected_source_files"],
        "high_or_critical": verdict["high_or_critical"],
    }


def prove_runner_policy_confinement() -> None:
    """Check real file/link semantics without contacting a provider or running CI."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        root = base / "repo"
        path = root / ".github" / "hardening-policy.json"
        path.parent.mkdir(parents=True)
        inside = root / "runner.json"
        outside = base / "runner.json"
        good_label = "ubuntu-24.04-arm"
        inside.write_text(json.dumps({"runner_policy": {"linux_arm64": good_label}}), encoding="utf-8")
        outside.write_text(json.dumps({"runner_policy": {"linux_arm64": "ubuntu-99.99-arm"}}), encoding="utf-8")
        path.symlink_to(inside)
        require(read_linux_arm64_runner(root) == good_label, "confined runner policy rejected")
        path.unlink()
        path.symlink_to(outside)
        try:
            read_linux_arm64_runner(root)
        except ValueError as error:
            require(isinstance(error.__cause__, _repository_path.RepositoryEscapeError),
                    "external runner policy rejected for the wrong reason")
        else:
            raise AssertionError("external canonical runner policy was accepted")
        path.unlink()
        outside.unlink()
        outside.symlink_to(inside)
        path.symlink_to(outside)
        try:
            read_linux_arm64_runner(root)
        except ValueError as error:
            require(isinstance(error.__cause__, _repository_path.RepositoryEscapeError),
                    "external runner link chain rejected for the wrong reason")
        else:
            raise AssertionError("external canonical runner link chain was accepted")


def self_test() -> None:
    prove_runner_policy_confinement()
    sha = "a" * 40
    pull = {"head": {"sha": sha}, "changed_files": 1}
    assert classify(pull, [[{
        "filename": "scripts/trusted-codeql-runtime-validation.py",
        "status": "added",
    }]], sha)
    require(classify(pull, [[{
        "filename": "scripts/lib/repository_path.py",
        "status": "modified",
    }]], sha), "repository path helper changes must require CodeQL runtime validation")
    require(classify(pull, [[{
        "filename": "scripts/lib/repository_path_fixtures.py",
        "status": "modified",
    }]], sha), "repository path fixtures must require CodeQL runtime validation")
    assert not classify(pull, [[{
        "filename": "README.md",
        "status": "modified",
    }]], sha)

    legacy_java_patch = f"{JAVA_COMPATIBILITY_MAJOR}.0.0"
    target_runner = linux_arm64_runner()
    legacy_runner = alternate_linux_arm64_runner(target_runner)
    unexpected_runner = alternate_linux_arm64_runner(legacy_runner)

    pin_patch = (
        "@@ -1,4 +1,4 @@\n"
        "-        uses: github/codeql-action/init@" + "b" * 40 + " # old\n"
        "+        uses: github/codeql-action/init@" + "c" * 40 + " # new\n"
        "-        uses: actions/setup-java@" + "d" * 40 + " # old\n"
        "+        uses: actions/setup-java@" + "e" * 40 + " # new\n"
        "-        uses: github/codeql-action/autobuild@" + "b" * 40 + " # old\n"
        "+        uses: github/codeql-action/autobuild@" + "c" * 40 + " # new\n"
        "-        uses: github/codeql-action/analyze@" + "b" * 40 + " # old\n"
        "+        uses: github/codeql-action/analyze@" + "c" * 40 + " # new"
    )
    assert classify(pull, [[{
        "filename": ".github/workflows/codeql.yml",
        "status": "modified",
        "patch": pin_patch,
    }]], sha)

    runtime_patch = "\n".join([
        "+  java-lts:",
        "+    uses: $/.github/workflows/java-lts.yml",
        "+    permissions: {}",
        "-    needs: scan-guard",
        "+    needs: [scan-guard, java-lts]",
        "-          java-version: '25'",
        "+          java-version: ${{ needs.java-lts.outputs.major }}",
        "-      - name: Verify Java 25 / Android 17 toolchain",
        "+      - name: Verify Java LTS / Android 17 toolchain",
        "+        env:",
        "+          JAVA_LTS_MAJOR: ${{ needs.java-lts.outputs.major }}"
    ])
    assert classify(pull, [[{
        "filename": ".github/workflows/codeql.yml",
        "status": "modified",
        "patch": runtime_patch,
    }]], sha)
    for unsafe in (runtime_patch + "\n+        upload: never",
                   runtime_patch.replace("+    permissions: {}", "+    permissions: write-all"),
                   runtime_patch.replace("+    needs: [scan-guard, java-lts]", "+    needs: scan-guard")):
        try:
            require_supported_codeql_patch({"status": "modified", "patch": unsafe})
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe Java LTS migration accepted")

    runner_patch = (
        "@@ -1,4 +1,4 @@\n"
        f"-    runs-on: {legacy_runner}\n"
        f"+    runs-on: {target_runner}\n"
        f"-            os: {legacy_runner}\n"
        f"+            os: {target_runner}"
    )
    assert classify(pull, [[{
        "filename": ".github/workflows/codeql.yml",
        "status": "modified",
        "patch": runner_patch,
    }]], sha)

    swift_runner_patch = (
        "@@ -80,4 +80,4 @@\n"
        "           - language: swift\n"
        "             build-mode: autobuild\n"
        "-            os: macos-15\n"
        "+            os: macos-latest"
    )
    assert classify(pull, [[{
        "filename": ".github/workflows/codeql.yml",
        "status": "modified",
        "patch": swift_runner_patch,
    }]], sha)

    bad_cases = (
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": swift_runner_patch.replace("+            os: macos-latest", "+            os: xcode-27"),
        }]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": swift_runner_patch + "\n+        upload: never",
        }]], sha),
        ({"head": {"sha": sha}, "changed_files": 2},
         [[{"filename": "README.md", "status": "modified"}]], sha),
        (pull, [[{"filename": "../bad", "status": "modified"}]], sha),
        (pull, [[{"filename": "new", "status": "renamed"}]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": "@@ -1 +1 @@\n-upload: always\n+upload: never",
        }]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": (
                "@@ -1 +1 @@\n"
                "-uses: github/codeql-action/init@" + "b" * 40 + "\n"
                "+uses: github/codeql-action/autobuild@" + "c" * 40
            ),
        }]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": (
                "@@ -1,3 +1,4 @@\n"
                f"-          java-version: '{legacy_java_patch}'\n"
                "+          java-version: '26'\n"
                "+          check-latest: true"
            ),
        }]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": (
                "@@ -1,3 +1,4 @@\n"
                f"-          java-version: '{legacy_java_patch}'\n"
                f"+          java-version: '{JAVA_COMPATIBILITY_MAJOR}'\n"
                "+          cache-read-only: false"
            ),
        }]], sha),
        (pull, [[{
            "filename": ".github/workflows/codeql.yml",
            "status": "modified",
            "patch": (
                "@@ -1 +1 @@\n"
                f"-    runs-on: {legacy_runner}\n"
                f"+    runs-on: {unexpected_runner}"
            ),
        }]], sha),
        (pull, [[{"filename": "README.md", "status": "modified"}]], "d" * 40),
    )
    for bad_pull, bad_pages, bad_sha in bad_cases:
        try:
            classify(bad_pull, bad_pages, bad_sha)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe CodeQL PR classification was accepted")

    pin = "1" * 40
    prod = (
        "on:\n  workflow_dispatch:\n  schedule:\n"
        "jobs:\n  analyze:\n"
        "    permissions:\n      security-events: write\n"
        "    steps:\n"
        f"      - name: Initialize CodeQL\n        uses: github/codeql-action/init@{pin}\n"
        f"      - name: Perform CodeQL Analysis\n        uses: github/codeql-action/analyze@{pin}\n"
    )
    pr = (
        "jobs:\n"
        "  dependencySubmissionValidation:\n"
        "    permissions:\n      contents: read\n      pull-requests: read\n"
        "    steps:\n"
        "      - name: Checkout exact PR head\n"
        "        uses: actions/checkout@" + "2" * 40 + "\n"
        "        with:\n"
        "          repository: ${{ github.event.pull_request.head.repo.full_name }}\n"
        "          ref: ${{ github.event.pull_request.head.sha }}\n"
        "          persist-credentials: false\n"
        "      - name: Verify CodeQL PR runtime adapter policy\n"
        "        run: |\n"
        "          python3 scripts/trusted-codeql-runtime-validation.py self-test\n"
        "          python3 scripts/trusted-codeql-runtime-validation.py check-contract\n"
        "      - name: Classify CodeQL runtime validation scope\n"
        "        run: |\n"
        "          gh api \"repos/$GITHUB_REPOSITORY/pulls/$PR_NUMBER\"\n"
        "          gh api --paginate --slurp x\n"
        "          python3 scripts/trusted-codeql-runtime-validation.py classify\n"
        "      - name: Initialize PR-only CodeQL runtime\n"
        f"        uses: github/codeql-action/init@{pin}\n"
        "        with:\n          languages: actions\n          build-mode: none\n"
        "      - name: Analyze PR-only CodeQL runtime without upload\n"
        f"        uses: github/codeql-action/analyze@{pin}\n"
        "        with:\n"
        "          category: \"/language:actions\"\n"
        "          upload: never\n"
        "          output: ${{ runner.temp }}/pr-codeql-runtime\n"
        "      - name: Verify local PR-only CodeQL runtime SARIF and reject promotion\n"
        "        run: python3 scripts/trusted-codeql-runtime-validation.py verify\n"
        "  mergeGate:\n"
        "    needs: [dependencySubmissionValidation]\n"
        "    steps:\n      - run: echo dependencySubmissionValidation\n"
    )
    check_contract(prod, pr)

    for mutated in (
        pr.replace("upload: never", "upload: always"),
        pr.replace("pull-requests: read", "security-events: write"),
        pr.replace("github/codeql-action/init@" + pin,
                   "github/codeql-action/init@" + "3" * 40, 1),
        pr.replace("languages: actions", "languages: java-kotlin"),
        pr.replace("trusted-codeql-runtime-validation.py verify", "echo skip"),
        pr.replace("dependencySubmissionValidation", "removedAdapter"),
    ):
        try:
            check_contract(prod, mutated)
        except ValueError:
            pass
        else:
            raise AssertionError("unsafe CodeQL PR runtime contract was accepted")

    prove_no_production_promotion(sha)
    with tempfile.TemporaryDirectory() as tmp:
        try:
            _verdict.check(Path(tmp), "actions", sha)
        except ValueError:
            pass
        else:
            raise AssertionError("missing PR CodeQL SARIF was accepted")
    print("trusted CodeQL PR runtime adapter self-tests passed")


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)

    classify_p = sub.add_parser("classify")
    classify_p.add_argument("--pull", type=Path, required=True)
    classify_p.add_argument("--pages", type=Path, required=True)
    classify_p.add_argument("--head", required=True)

    contract_p = sub.add_parser("check-contract")
    contract_p.add_argument("--codeql", type=Path, required=True)
    contract_p.add_argument("--pr-workflow", type=Path, required=True)

    verify_p = sub.add_parser("verify")
    verify_p.add_argument("--dir", type=Path, required=True)
    verify_p.add_argument("--head", required=True)

    sub.add_parser("self-test")
    args = parser.parse_args()

    try:
        if args.command == "classify":
            required = classify(
                json.loads(args.pull.read_text(encoding="utf-8")),
                json.loads(args.pages.read_text(encoding="utf-8")),
                args.head,
            )
            print("required=" + str(required).lower())
        elif args.command == "check-contract":
            check_contract(
                args.codeql.read_text(encoding="utf-8"),
                args.pr_workflow.read_text(encoding="utf-8"),
            )
        elif args.command == "verify":
            print(json.dumps(verify_runtime(args.dir, args.head), sort_keys=True))
        else:
            self_test()
    except (
        ValueError,
        OSError,
        KeyError,
        TypeError,
        RuntimeError,
        json.JSONDecodeError,
    ) as exc:
        print(
            f"::error::Trusted CodeQL PR runtime validation rejected: {exc}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
