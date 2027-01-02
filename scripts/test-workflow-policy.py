#!/usr/bin/env python3
"""Negative fixtures for scripts/check-workflow-policy.py.

Each case mutates a throwaway copy of the real `.github/` tree and asserts the
gate turns red with the expected finding code. A gate that cannot be made to
fail is not a gate, so the unmutated tree must also pass. Run:

    python3 scripts/test-workflow-policy.py

Exit 0 = all fixtures pass.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CHECKER = os.path.join(HERE, "check-workflow-policy.py")

FAILURES = []


def run_checker(root):
    completed = subprocess.run(
        [sys.executable, CHECKER, "--root", root],
        capture_output=True, text=True, check=False)
    return completed.returncode, completed.stdout + completed.stderr


def workflow(root, name):
    return os.path.join(root, ".github", "workflows", name)


def codeql_action_pin(path, action):
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(
        rf"github/codeql-action/{re.escape(action)}@([0-9a-f]{{40}})",
        text,
    )
    if not match:
        raise AssertionError(f"CodeQL {action} pin not found in {path}")
    return match.group(1)


LIFECYCLE_WORKFLOW = """name: Lifecycle fixture
on:
  workflow_dispatch:
permissions:
  contents: read
concurrency:
  group: lifecycle-fixture
  cancel-in-progress: true
jobs:
  probe:
    runs-on: ubuntu-latest
    timeout-minutes: 5
    steps:
      - run: echo safe
"""


def add_lifecycle_workflow(root, name, owner=True, retire=True):
    headers = []
    if owner:
        headers.append("# lifecycle-owner: issue #261")
    if retire:
        headers.append("# lifecycle-retire: remove after bounded research evidence is recorded")
    path = workflow(root, name)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write("\n".join(headers + [LIFECYCLE_WORKFLOW]))


def positive_case(name, mutate):
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(ROOT, ".github"), os.path.join(root, ".github"))
        classifier_src = os.path.join(ROOT, "scripts", "classify_ci_scope.py")
        if os.path.isfile(classifier_src):
            os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
            shutil.copy2(classifier_src, os.path.join(root, "scripts", "classify_ci_scope.py"))
        mutate(root)
        status, output = run_checker(root)
        if status != 0:
            FAILURES.append(f"{name}: expected exit 0, got {status}\n{output}")
        else:
            print(f"  ok  {name}")


def edit(path, old, new, count=1):
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    if old not in text:
        raise AssertionError(f"fixture anchor not found in {path}: {old!r}")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text.replace(old, new, count))


def case(name, mutate, expect_code):
    """Apply `mutate` to a copy of .github/ and require `expect_code`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(ROOT, ".github"), os.path.join(root, ".github"))
        classifier_src = os.path.join(ROOT, "scripts", "classify_ci_scope.py")
        if os.path.isfile(classifier_src):
            os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
            shutil.copy2(classifier_src, os.path.join(root, "scripts", "classify_ci_scope.py"))
        mutate(root)
        status, output = run_checker(root)
        if status != 1:
            FAILURES.append(f"{name}: expected exit 1, got {status}\n{output}")
        elif expect_code not in output:
            FAILURES.append(f"{name}: expected finding {expect_code}, got:\n{output}")
        else:
            print(f"  ok  {name} -> {expect_code}")


def redirect_scope_classifier(root, *, directory):
    """Keep classifier bytes valid, but place them in a sibling path."""
    scripts = os.path.join(root, "scripts")
    outside = root + "-external"
    if directory:
        os.rename(scripts, outside)
        os.symlink(outside, scripts, target_is_directory=True)
    else:
        os.makedirs(outside)
        classifier = os.path.join(scripts, "classify_ci_scope.py")
        target = os.path.join(outside, "classify_ci_scope.py")
        os.rename(classifier, target)
        os.symlink(target, classifier)


def redirect_repository_entry(root, relative):
    """Move an unchanged file or directory into a sibling with the same prefix."""
    path = os.path.join(root, relative)
    directory = os.path.isdir(path)
    outside = root + "-external"
    os.rename(path, outside)
    os.symlink(outside, path, target_is_directory=directory)


def redirect_workflow_ancestor_back_inside(root):
    """All workflow files still resolve inside, but their directory escapes."""
    directory = os.path.join(root, ".github", "workflows")
    contained = os.path.join(root, "contained-workflows")
    outside = root + "-external"
    os.rename(directory, contained)
    os.makedirs(outside)
    for name in os.listdir(contained):
        os.symlink(os.path.join(contained, name), os.path.join(outside, name))
    os.symlink(outside, directory, target_is_directory=True)


def redirect_workflow_link_chain(root):
    """The first symlink target is external; a second link returns inside."""
    source = workflow(root, "ci.yml")
    contained = os.path.join(root, "contained-ci.yml")
    outside = root + "-external"
    os.rename(source, contained)
    os.symlink(contained, outside)
    os.symlink(outside, source)


def internal_repository_link(root, *, relative=False):
    source = workflow(root, "ci.yml")
    target = os.path.join(root, "contained-ci.yml")
    os.rename(source, target)
    link = os.path.relpath(target, os.path.dirname(source)) if relative else target
    os.symlink(link, source)


def internal_workflow_target(root, shape):
    """Test the actual kernel semantics of an apparently contained link."""
    source = workflow(root, "ci.yml")
    contained = os.path.join(root, "contained-ci.yml")
    os.rename(source, contained)
    if shape in ("missing-parent", "regular-parent", "directory-parent"):
        intermediate = os.path.join(root, "intermediate")
        if shape == "regular-parent":
            with open(intermediate, "w", encoding="utf-8") as handle:
                handle.write("not a directory")
        elif shape == "directory-parent":
            os.mkdir(intermediate)
        target = os.path.join(intermediate, "..", "contained-ci.yml")
    else:
        target = contained + shape
    os.symlink(target, source)
    try:
        os.stat(source)
    except (FileNotFoundError, NotADirectoryError):
        if shape == "directory-parent":
            raise AssertionError("valid directory/.. fixture failed native lookup")
    else:
        if shape != "directory-parent":
            raise AssertionError("invalid link fixture unexpectedly has a native target")


def internal_repository_directory(root, suffix):
    source = os.path.join(root, ".github")
    target = os.path.join(root, "contained-github")
    os.rename(source, target)
    # Optional entries may genuinely be missing beneath a valid internal alias.
    os.unlink(os.path.join(target, "labeler.yml"))
    os.symlink(target + suffix, source, target_is_directory=True)
    if not os.path.isdir(source):
        raise AssertionError("valid internal directory link fixture failed native lookup")


def selected_root_aliases():
    """The selected root, not the invocation path, defines confinement."""
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(ROOT, ".github"), os.path.join(root, ".github"))
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy2(os.path.join(ROOT, "scripts", "classify_ci_scope.py"),
                     os.path.join(root, "scripts", "classify_ci_scope.py"))
        alias = os.path.join(tmp, "selected-alias")
        os.symlink(root, alias, target_is_directory=True)
        for label, path in (("absolute", root), ("relative", os.path.relpath(root)),
                            ("selected root symlink", alias)):
            status, output = run_checker(path)
            name = f"scope classifier accepts {label} root"
            if status != 0:
                FAILURES.append(f"{name}: expected exit 0, got {status}\n{output}")
            else:
                print(f"  ok  {name}")


def selected_root_native_parent():
    """An explicit root must resolve as the OS sees it, not a lexical decoy."""
    with tempfile.TemporaryDirectory() as tmp:
        decoy = os.path.join(tmp, "repo")
        child = os.path.join(tmp, "redirect", "child")
        native = os.path.join(tmp, "redirect", "repo")
        os.makedirs(child)
        for root in (decoy, native):
            os.makedirs(root)
            shutil.copytree(os.path.join(ROOT, ".github"), os.path.join(root, ".github"))
            os.mkdir(os.path.join(root, "scripts"))
            shutil.copy2(os.path.join(ROOT, "scripts", "classify_ci_scope.py"),
                         os.path.join(root, "scripts", "classify_ci_scope.py"))
        alias = os.path.join(tmp, "alias")
        os.symlink(child, alias, target_is_directory=True)
        selected = os.path.join(alias, "..", "repo")
        if not os.path.samefile(selected, native):
            raise AssertionError("native root fixture did not select the intended directory")

        def check(name, path, expected, needle=""):
            status, output = run_checker(path)
            if status != expected or needle not in output:
                FAILURES.append(f"{name}: expected {expected} ({needle}), got {status}\n{output}")
            else:
                print(f"  ok  {name}")

        original_policy = os.path.join(ROOT, ".github", "hardening-policy.json")
        native_policy = os.path.join(native, ".github", "hardening-policy.json")
        decoy_policy = os.path.join(decoy, ".github", "hardening-policy.json")
        with open(native_policy, "w", encoding="utf-8") as handle:
            handle.write("not valid JSON")
        check("repository reader rejects invalid native root despite valid lexical decoy",
              selected, 2, "AUDIT ABORTED:")
        shutil.copy2(original_policy, native_policy)
        with open(decoy_policy, "w", encoding="utf-8") as handle:
            handle.write("not valid JSON")
        check("repository reader accepts valid native root despite invalid lexical decoy", selected, 0)
        shutil.copy2(original_policy, decoy_policy)

        for kind in ("missing", "regular"):
            invalid_parent = os.path.join(tmp, kind)
            if kind == "regular":
                with open(invalid_parent, "w", encoding="utf-8") as handle:
                    handle.write("not a directory")
            selected = os.path.join(invalid_parent, "..", "repo")
            check(f"repository reader rejects {kind} intermediate in selected root",
                  selected, 1, "ROOT_BOUNDARY:")


def baseline():
    status, output = run_checker(ROOT)
    if status != 0:
        FAILURES.append(f"baseline: real .github/ must pass, got exit {status}\n{output}")
    else:
        print("  ok  baseline (real .github/ passes)")


def policy_edit(root, mutate):
    path = os.path.join(root, ".github", "hardening-policy.json")
    with open(path, "r", encoding="utf-8") as handle:
        policy = json.load(handle)
    mutate(policy)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(policy, handle, indent=2)


def linux_arm64_runner(root):
    path = os.path.join(root, ".github", "hardening-policy.json")
    with open(path, "r", encoding="utf-8") as handle:
        value = (json.load(handle).get("runner_policy") or {}).get("linux_arm64")
    if not isinstance(value, str) or not value:
        raise AssertionError("runner_policy.linux_arm64 is missing")
    return value


def alternate_linux_arm64_runner(label):
    match = re.fullmatch(r"ubuntu-([0-9]+)[.]([0-9]+)-arm", label)
    if match is None:
        raise AssertionError(f"invalid canonical Linux ARM runner: {label!r}")
    return f"ubuntu-{int(match.group(1)) + 1}.{match.group(2)}-arm"


def drift_linux_arm64_runner(root):
    target = linux_arm64_runner(root)
    edit(
        workflow(root, "ci.yml"),
        f"    runs-on: {target}\n",
        f"    runs-on: {alternate_linux_arm64_runner(target)}\n",
        1,
    )


def remove_actionlint_runner_override(root):
    target = linux_arm64_runner(root)
    edit(
        os.path.join(root, ".github", "actionlint.yaml"),
        f"    - {target}\n",
        "",
        1,
    )


def gate_behavior():
    # Exercise the actual two-tier Merge Gate verdict rather than freezing shell details.
    sys.path.insert(0, os.path.join(HERE, "lib"))
    import workflow_yaml

    gate = workflow_yaml.load_file(workflow(ROOT, "ci.yml"))["jobs"]["mergeGate"]
    step = gate["steps"][0]
    env_map = step["env"]
    result_vars = {}
    scope_output_vars = {}
    event_var = None
    for variable, expression in env_map.items():
        res_match = re.fullmatch(
            r"\$\{\{\s*needs(?:\['([^']+)'\]|\.([\w-]+))\.result\s*\}\}", expression
        )
        if res_match:
            result_vars[res_match.group(1) or res_match.group(2)] = variable
            continue
        out_match = re.fullmatch(
            r"\$\{\{\s*needs\.scope\.outputs\.([\w-]+)\s*\}\}", expression
        )
        if out_match:
            scope_output_vars[out_match.group(1)] = variable
            continue
        if expression == "${{ github.event_name }}":
            event_var = variable
            continue
        FAILURES.append(f"Merge Gate: unrecognized env binding {variable}={expression!r}")
        return
    expected_outputs = {
        "scope_valid",
        "unrelated_label",
        "full_qualification",
        "docs_only",
        "macos_required",
        "android_required",
        "pr_draft",
    }
    if event_var is None or set(scope_output_vars) != expected_outputs:
        FAILURES.append("Merge Gate: missing or unexpected scope output bindings")
        return
    if set(result_vars) != set(gate["needs"]) or len(result_vars) != len(gate["needs"]):
        FAILURES.append("Merge Gate: every dependency must supply one result")
        return

    def build_env(*, event="pull_request", outputs=None, results=None):
        eff_outputs = {
            "scope_valid": "true",
            "unrelated_label": "false",
            "full_qualification": "false",
            "docs_only": "false",
            "macos_required": "true",
            "android_required": "true",
            "pr_draft": "false",
            **(outputs or {}),
        }
        eff_results = {
            "scope": "success",
            "macos-app": "success",
            "macos-15-compat": "skipped",
            "android-helper": "success",
            "markdown": "success",
            "scripts": "success",
            "dependencySubmissionValidation": "success",
            "dependencyReview": "success",
            **(results or {}),
        }
        env = {event_var: event}
        for key, var in scope_output_vars.items():
            env[var] = eff_outputs[key]
        for job_id, var in result_vars.items():
            env[var] = eff_results[job_id]
        return env

    cases = [
        ("fast PR both required", build_env(), True),
        (
            "android-only PR",
            build_env(outputs={"macos_required": "false"}, results={"macos-app": "skipped"}),
            True,
        ),
        (
            "macos-only PR",
            build_env(outputs={"android_required": "false"}, results={"android-helper": "skipped"}),
            True,
        ),
        (
            "docs-only PR",
            build_env(
                outputs={"docs_only": "true", "macos_required": "false", "android_required": "false"},
                results={"macos-app": "skipped", "android-helper": "skipped"},
            ),
            True,
        ),
        (
            "full PR qualification",
            build_env(outputs={"full_qualification": "true"}, results={"macos-15-compat": "success"}),
            True,
        ),
        (
            "unrelated label PR",
            build_env(
                outputs={"unrelated_label": "true", "macos_required": "false", "android_required": "false"},
                results={
                    "macos-app": "skipped",
                    "macos-15-compat": "skipped",
                    "android-helper": "skipped",
                    "markdown": "skipped",
                    "scripts": "skipped",
                    "dependencySubmissionValidation": "skipped",
                    "dependencyReview": "skipped",
                },
            ),
            True,
        ),
        (
            "fail-closed fallback PR",
            build_env(
                outputs={"scope_valid": "false", "full_qualification": "true"},
                results={"macos-15-compat": "success"},
            ),
            True,
        ),
        (
            "push main qualification",
            build_env(
                event="push",
                outputs={"full_qualification": "true"},
                results={
                    "macos-15-compat": "success",
                    "dependencySubmissionValidation": "skipped",
                    "dependencyReview": "skipped",
                },
            ),
            True,
        ),
        ("required android skipped on fast PR", build_env(results={"android-helper": "skipped"}), False),
        (
            "optional compat failed on fast PR",
            build_env(results={"macos-15-compat": "failure"}),
            False,
        ),
        (
            "full PR missing compat",
            build_env(outputs={"full_qualification": "true"}, results={"macos-15-compat": "skipped"}),
            False,
        ),
        (
            "docs-only flag mismatch",
            build_env(outputs={"docs_only": "true"}),
            False,
        ),
        (
            "fail-closed flag mismatch",
            build_env(outputs={"scope_valid": "false", "full_qualification": "false"}),
            False,
        ),
        ("invalid scope flag", build_env(outputs={"macos_required": ""}), False),
    ]
    for job_id, var in result_vars.items():
        if job_id == "macos-15-compat":
            continue
        cases.append((f"{job_id}=failure", build_env(results={job_id: "failure"}), False))
    for label, results, expected in cases:
        env = {**os.environ, **results}
        run = subprocess.run(["bash", "-c", step["run"]], env=env,
                             capture_output=True, text=True, check=False)
        if (run.returncode == 0) != expected:
            FAILURES.append(
                f"Merge Gate {label}: unexpected exit {run.returncode}\n{run.stderr}"
            )
    print(f"  exercised {len(cases)} Merge Gate result cases")


def main():
    baseline()
    gate_behavior()

    case("required check producer policy must be explicit",
         lambda root: policy_edit(root, lambda policy: policy["required_status_checks"][0].pop("integration_id")),
         "RULESET_POLICY")
    case("required review fields must be explicit",
         lambda root: policy_edit(root, lambda policy: policy["branch_ruleset"].pop("required_review_thread_resolution")),
         "RULESET_POLICY")

    positive_case(
        "ephemeral workflow with lifecycle metadata",
        lambda root: add_lifecycle_workflow(root, "research-lifecycle-fixture.yml"),
    )
    case(
        "ephemeral workflow missing lifecycle owner",
        lambda root: add_lifecycle_workflow(
            root, "temporary-lifecycle-fixture.yml", owner=False
        ),
        "WORKFLOW_LIFECYCLE",
    )
    case(
        "ephemeral workflow missing lifecycle retirement condition",
        lambda root: add_lifecycle_workflow(
            root, "experiment-lifecycle-fixture.yaml", retire=False
        ),
        "WORKFLOW_LIFECYCLE",
    )
    positive_case(
        "maintained workflow filename needs no lifecycle metadata",
        lambda root: add_lifecycle_workflow(
            root, "ci-lifecycle-fixture.yml", owner=False, retire=False
        ),
    )

    # A required producer is renamed: the ruleset context would simply never be
    # reported again and the PR would sit "expected" forever - or, worse, the
    # context is dropped from the ruleset later to unblock it.
    case("renamed required producer",
         lambda root: edit(workflow(root, "ci.yml"),
                           "name: Documentation Validation",
                           "name: Docs Validation"),
         "GATE_NAME_DRIFT")

    # The producing job is deleted outright.
    case("missing required producer",
         lambda root: edit(workflow(root, "ci.yml"),
                           "  markdown:\n    name: Documentation Validation\n",
                           "  markdown-removed:\n    name: Documentation Validation\n"),
         "GATE_MISSING_JOB")

    # The policy still demands a context nothing produces any more.
    case("stale policy entry",
         lambda root: policy_edit(root, lambda policy: policy["required_status_checks"].append(
             {"context": "Ghost Check", "workflow": "ci.yml", "job": "ghost"})),
         "GATE_MISSING_JOB")

    case("missing staged producer",
         lambda root: policy_edit(root, lambda policy: policy.setdefault("staged_status_checks", []).append(
             {"context": "Ghost Staged Check", "workflow": "ci.yml", "job": "missing-staged"})),
         "GATE_MISSING_JOB")

    case("Merge Gate cannot omit a component",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "needs: [scope, macos-app, macos-15-compat, android-helper, markdown, scripts, dependencySubmissionValidation, dependencyReview]",
             "needs: [scope, macos-app, macos-15-compat, android-helper, markdown, scripts]",
             1),
         "GATE_AGGREGATE")

    # Path filters are the classic silent fail-open: the check never starts, so
    # it never turns red, and a strict ruleset can still be satisfied.
    case("path filter on required workflow",
         lambda root: edit(workflow(root, "ci.yml"),
                           "  pull_request:\n",
                           "  pull_request:\n    paths:\n      - 'apps/**'\n"),
         "GATE_PATH_FILTER")

    # A skipped job reports success to a required check.
    case("condition on required job",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "  markdown:\n"
             "    name: Documentation Validation\n"
             "    needs: [scope]\n"
             "    if: ${{ needs.scope.outputs.scope_valid != 'true' || needs.scope.outputs.unrelated_label != 'true' }}\n",
             "  markdown:\n"
             "    name: Documentation Validation\n"
             "    needs: [scope]\n"
             "    if: github.actor != 'dependabot[bot]'\n"),
         "GATE_CONDITIONAL")

    case("pull_request_target on required gate",
         lambda root: policy_edit(
             root,
             lambda policy: policy["required_status_checks"][0].update(
                 {"trigger": "pull_request_target"})),
         "GATE_TARGET_TRIGGER_SCOPE")

    case("continue-on-error on required job",
         lambda root: edit(workflow(root, "ci.yml"),
                           "  markdown:\n    name: Documentation Validation\n",
                           "  markdown:\n    name: Documentation Validation\n"
                           "    continue-on-error: true\n"),
         "GATE_FAIL_OPEN")

    case("continue-on-error on ordinary required step",
         lambda root: edit(
             workflow(root, "ci.yml"),
             '      - name: "Repository hardening policy (workflows vs .github/hardening-policy.json)"\n',
             '      - name: "Repository hardening policy (workflows vs .github/hardening-policy.json)"\n'
             '        continue-on-error: true\n',
             1),
         "GATE_FAIL_OPEN")

    case("zizmor expected-failure verifier must check outcome",
         lambda root: edit(
             workflow(root, "ci.yml"),
             '          if [ "$ZIZMOR_NEGATIVE_OUTCOME" != "failure" ]; then\n',
             '          if false; then\n',
             1),
         "EXPECTED_FAILURE_CONTRACT")

    case("docs-only allowlist cannot include workflow files",
         lambda root: edit(
             os.path.join(root, "scripts", "classify_ci_scope.py"),
             'DOC_EXACT = frozenset({"README.md", "CONTRIBUTING.md", "AGENTS.md"})',
             'DOC_EXACT = frozenset({"README.md", "CONTRIBUTING.md", "AGENTS.md", ".github/workflows/ci.yml"})',
             1),
         "CI_SCOPE_POLICY")

    scope_escape = "CI_SCOPE_POLICY: scripts/classify_ci_scope.py: scope classifier resolves outside selected root"
    case("scope classifier cannot be a symlink outside selected root",
         lambda root: redirect_scope_classifier(root, directory=False), scope_escape)
    case("scope classifier ancestor cannot be a symlink outside selected root",
         lambda root: redirect_scope_classifier(root, directory=True), scope_escape)
    selected_root_aliases()
    selected_root_native_parent()
    for relative in (
        ".github",
        ".github/workflows",
        ".github/workflows/ci.yml",
        ".github/hardening-policy.json",
        ".github/dependency-update-policy.json",
        ".github/actionlint.yaml",
        ".github/workflows/java-lts.yml",
        ".github/workflows/issue-labeler.yml",
        ".github/workflows/pr-labeler.yml",
        ".github/workflows/release.yml",
        ".github/labeler.yml",
        ".github/ISSUE_TEMPLATE",
        ".github/ISSUE_TEMPLATE/bug.yml",
        ".github/dependabot.yml",
    ):
        case(f"repository reader rejects external {relative}",
             lambda root, path=relative: redirect_repository_entry(root, path),
             "ROOT_BOUNDARY:")
    case("repository reader rejects external ancestor returning inside",
         redirect_workflow_ancestor_back_inside, "ROOT_BOUNDARY:")
    case("repository reader rejects external symlink chain returning inside",
         redirect_workflow_link_chain, "ROOT_BOUNDARY:")
    positive_case("repository reader accepts contained workflow symlink", internal_repository_link)
    positive_case("repository reader accepts contained relative workflow symlink",
                  lambda root: internal_repository_link(root, relative=True))
    for shape in ("missing-parent", "regular-parent", "/", "/."):
        case(f"repository reader rejects invalid internal symlink target {shape}",
             lambda root, target_shape=shape: internal_workflow_target(root, target_shape),
             "ROOT_BOUNDARY:")
    positive_case("repository reader accepts valid directory/.. internal target",
                  lambda root: internal_workflow_target(root, "directory-parent"))
    for suffix in ("/", "/."):
        positive_case(f"repository reader accepts directory alias {suffix} with optional missing file",
                      lambda root, ending=suffix: internal_repository_directory(root, ending))

    case("Swift Build cannot duplicate the test route",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      - name: Swift Build\n"
             "        if: ${{ needs.scope.outputs.scope_valid == 'true' && needs.scope.outputs.pr_draft == 'true' }}",
             "      - name: Swift Build",
             1),
         "CI_SCOPE_POLICY")

    case("Swift Test cannot skip non-Draft qualification",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      - name: Swift Test\n"
             "        if: ${{ needs.scope.outputs.scope_valid != 'true' || needs.scope.outputs.pr_draft != 'true' }}",
             "      - name: Swift Test\n        if: ${{ false }}",
             1),
         "CI_SCOPE_POLICY")

    case("Swift Build cannot omit draft compilation",
         lambda root: edit(workflow(root, "ci.yml"), "          swift build\n", "          true\n", 1),
         "CI_SCOPE_POLICY")

    case("release packaging full qualification guard cannot disappear",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      - name: Package release app\n"
             "        if: ${{ needs.scope.outputs.scope_valid != 'true' || needs.scope.outputs.full_qualification == 'true' }}",
             "      - name: Package release app",
             1),
         "CI_SCOPE_POLICY")

    case("scope classifier checkout must pin trusted base SHA",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "          ref: ${{ github.event_name == 'pull_request' && github.event.pull_request.base.sha || github.sha }}\n",
             "",
             1),
         "CI_SCOPE_POLICY")

    case("classifier self-test step cannot be disabled with if",
         lambda root: edit(
             workflow(root, "ci.yml"),
             '      - name: "CI validation scope classifier self-test"\n',
             '      - name: "CI validation scope classifier self-test"\n'
             '        if: ${{ false }}\n',
             1),
         "CI_SCOPE_POLICY")

    case("classifier self-test step cannot be replaced with a print",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "        run: python3 scripts/classify_ci_scope.py --self-test\n",
             "        run: echo python3 scripts/classify_ci_scope.py --self-test\n",
             1),
         "CI_SCOPE_POLICY")

    case("scope outputs cannot swap macOS and Android bindings",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      macos_required: ${{ steps.classify.outputs.macos_required }}\n",
             "      macos_required: ${{ steps.classify.outputs.android_required }}\n",
             1),
         "CI_SCOPE_POLICY")

    case("release packaging guard cannot be bypassed with trailing condition",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      - name: Packaged app launch smoke\n"
             "        if: ${{ needs.scope.outputs.scope_valid != 'true' || needs.scope.outputs.full_qualification == 'true' }}",
             "      - name: Packaged app launch smoke\n"
             "        if: ${{ (needs.scope.outputs.scope_valid != 'true' || needs.scope.outputs.full_qualification == 'true') && false }}",
             1),
         "CI_SCOPE_POLICY")

    # Mutable action reference.
    case("mutable action ref",
         lambda root: edit(workflow(root, "ci.yml"),
                           "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
                           "actions/checkout@v7"),
         "ACTION_NOT_PINNED")

    case("branch-pinned action ref",
         lambda root: edit(workflow(root, "ci.yml"),
                           "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1",
                           "actions/checkout@main"),
         "ACTION_NOT_PINNED")

    # Workflow-wide write permission instead of a job-scoped one.
    case("top-level write permission",
         lambda root: edit(workflow(root, "ci.yml"),
                           "permissions:\n  contents: read\n",
                           "permissions:\n  contents: write\n"),
         "PERM_TOP_LEVEL_WRITE")

    case("undeclared job write permission",
         lambda root: edit(workflow(root, "ci.yml"),
                           "  markdown:\n    name: Documentation Validation\n",
                           "  markdown:\n    name: Documentation Validation\n"
                           "    permissions:\n      contents: write\n"),
         "PERM_UNDECLARED_WRITE")

    # Trust boundary: fork-controlled code executed by a privileged trigger.
    case("pull_request_target checks out code",
         lambda root: edit(workflow(root, "pr-labeler.yml"),
                           "    steps:\n",
                           "    steps:\n"
                           "      - uses: actions/checkout"
                           "@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1\n"
                           "        with:\n"
                           "          persist-credentials: false\n"
                           "          ref: ${{ github.event.pull_request.head.sha }}\n"),
         "TRUST_PRT_CHECKOUT")

    case("pull_request_target branch scope drift",
         lambda root: edit(workflow(root, "pr-labeler.yml"),
                           "    branches: [main]\n",
                           "    branches: [release]\n"),
         "TRUST_PRT_SCOPE")

    case("pull_request_target repository guard removed",
         lambda root: edit(workflow(root, "pr-labeler.yml"),
                           "    if: github.repository == 'luceat-lux-vestra/crossinput'\n",
                           ""),
         "TRUST_PRT_SCOPE")

    # Attacker-controlled text interpolated into shell.
    case("shell injection from PR title",
         lambda root: edit(workflow(root, "ci.yml"),
                           '      - name: "bash -n"\n'
                           '        run: |\n',
                           '      - name: "bash -n"\n'
                           '        run: |\n'
                           '          echo "${{ github.event.pull_request.title }}"\n'),
         "TRUST_SHELL_INJECTION")

    case("checkout persists credentials",
         lambda root: edit(workflow(root, "ci.yml"),
                           "          persist-credentials: false\n",
                           "",
                           1),
         "TRUST_PERSISTED_CREDENTIALS")

    case("job without timeout",
         lambda root: edit(
             workflow(root, "ci.yml"),
             f"    runs-on: {linux_arm64_runner(root)}\n    timeout-minutes: 10\n",
             f"    runs-on: {linux_arm64_runner(root)}\n"),
         "HYGIENE_NO_TIMEOUT")

    case("versioned Ubuntu ARM runner must match policy",
         drift_linux_arm64_runner,
         "RUNNER_POLICY")

    case("consumer compatibility runner cannot follow maintenance channel",
         lambda root: edit(workflow(root, "ci.yml"),
                           "    runs-on: macos-15\n",
                           "    runs-on: macos-latest\n"),
         "RUNNER_POLICY")
    case("runner ownership cannot silently lose an active workflow",
         lambda root: edit(
             os.path.join(root, ".github", "dependency-update-policy.json"),
             '        ".github/workflows/android-cache-seed.yml",\n', ""),
         "RUNNER_POLICY")
    case("Canonical Java LTS resolver cannot gain token authority",
         lambda root: edit(workflow(root, "java-lts.yml"),
                           "permissions: {}\n", "permissions:\n  contents: read\n"),
         "JAVA_LIFECYCLE")
    case("Canonical Java LTS resolver must have a bounded job timeout",
         lambda root: edit(workflow(root, "java-lts.yml"),
                           "    timeout-minutes: 2\n", ""),
         "HYGIENE_NO_TIMEOUT")
    case("Java lifecycle cannot silently disable latest patch selection",
         lambda root: edit(workflow(root, "android-cache-seed.yml"),
                           "          check-latest: true\n", "          check-latest: false\n"),
         "JAVA_LIFECYCLE")
    case("Java lifecycle cannot silently diverge from the reviewed major",
         lambda root: edit(workflow(root, "android-cache-seed.yml"),
                           "          java-version: ${{ needs.java-lts.outputs.major }}\n", "          java-version: '21'\n"),
         "JAVA_LIFECYCLE")
    case("Java consumer must depend directly on resolver",
         lambda root: edit(workflow(root, "android-cache-seed.yml"),
                           "    needs: java-lts\n", ""),
         "JAVA_LIFECYCLE")
    case("Java resolver caller cannot gain authority",
         lambda root: edit(workflow(root, "android-cache-seed.yml"),
                           "    permissions: {}\n", "    permissions:\n      contents: read\n"),
         "JAVA_LIFECYCLE")
    case("Java runtime evidence must compare with resolved LTS",
         lambda root: edit(workflow(root, "android-cache-seed.yml"),
                           "          JAVA_LTS_MAJOR: ${{ needs.java-lts.outputs.major }}\n",
                           "          JAVA_LTS_MAJOR: '25'\n"),
         "JAVA_LIFECYCLE")
    case("Live local LTS selection cannot be disabled",
         lambda root: edit(workflow(root, "ci.yml"),
                           "      - name: Verify live local latest LTS selection\n",
                           "      - name: Removed live local latest LTS selection\n"),
         "JAVA_LIFECYCLE")
    case("consumer floor requires concrete compatibility classification",
         lambda root: edit(os.path.join(root, ".github", "dependency-update-policy.json"),
                           '"constraint": "COMPATIBILITY"', '"constraint": "EVIDENCE"'),
         "RUNNER_POLICY")
    case("actionlint runner catalog override must match policy",
         remove_actionlint_runner_override,
         "RUNNER_POLICY")

    # Automation referencing a label nothing guarantees exists.
    case("labeler references unmanaged label",
         lambda root: edit(os.path.join(root, ".github", "labeler.yml"),
                           "area/docs:\n", "area/nonexistent:\n"),
         "LABEL_UNMANAGED")

    case("issue form references unmanaged label",
         lambda root: edit(os.path.join(root, ".github", "ISSUE_TEMPLATE", "bug.yml"),
                           "labels: type/bug", "labels: type/gone"),
         "LABEL_UNMANAGED")

    # Manual issue backlog reconciliation is destructive metadata automation;
    # prove that its safe defaults and dry-run guards cannot silently regress.
    case("issue backfill requires explicit opt-in",
         lambda root: edit(
             workflow(root, "issue-labeler.yml"),
             "backfill:\n        description: Reconcile all open issues\n"
             "        required: true\n        default: false\n",
             "backfill:\n        description: Reconcile all open issues\n"
             "        required: true\n        default: true\n"),
         "LABEL_BACKFILL_POLICY")

    case("issue backfill defaults to dry-run",
         lambda root: edit(
             workflow(root, "issue-labeler.yml"),
             "dry_run:\n        description: Report intended changes without mutating labels or issues\n"
             "        required: true\n        default: true\n",
             "dry_run:\n        description: Report intended changes without mutating labels or issues\n"
             "        required: true\n        default: false\n"),
         "LABEL_BACKFILL_POLICY")

    case("issue dry-run blocks issue mutation",
         lambda root: edit(workflow(root, "issue-labeler.yml"),
                           "              if (dryRun) return;\n",
                           "              if (false) return;\n"),
         "LABEL_DRYRUN_MUTATION")

    case("issue dry-run blocks label catalog mutation",
         lambda root: edit(workflow(root, "issue-labeler.yml"),
                           "              if (!dryRun) await ensureLabels();\n",
                           "              await ensureLabels();\n"),
         "LABEL_CATALOG_GUARD")
    case("issue body inference is forbidden",
         lambda root: edit(
             workflow(root, "issue-labeler.yml"),
             '            const { reconcileIssue } = require("./scripts/issue-metadata.cjs");\n',
             '            const { reconcileIssue } = require("./scripts/issue-metadata.cjs");\n'
             '            const body = (context.payload.issue.body || "").toLowerCase();\n'),
         "LABEL_BODY_INFERENCE")

    case("mutating issue backfill requires default-branch guard",
         lambda root: edit(
             workflow(root, "issue-labeler.yml"),
             '              core.setFailed(`Mutating backfill must run from ${defaultBranchRef}; got ${context.ref}`);\n',
             '              core.setFailed(`Mutating bulk operation rejected`);\n'),
         "LABEL_DEFAULT_BRANCH_GUARD")


    # Release provenance is a security contract, not documentation. Mutations
    # must turn the already-required Evidence & Tooling Validation context red.
    case("release recovery must run from exact tag ref",
         lambda root: edit(
             workflow(root, "release.yml"),
             '          expected_ref="refs/tags/${RELEASE_TAG}"\n',
             ''),
         "RELEASE_REF_GUARD")

    case("release attestation action cannot disappear",
         lambda root: edit(
             workflow(root, "release.yml"),
             "      - name: Attest verified DMG build provenance\n",
             "      - name: Removed provenance step\n"),
         "RELEASE_ATTESTATION")

    case("release attestation must precede publication",
         lambda root: edit(
             workflow(root, "release.yml"),
             "      - name: Attest verified DMG build provenance\n",
             "      - name: Create or refresh GitHub Release\n"
             "        if: ${{ false }}\n"
             "        run: echo negative-fixture\n\n"
             "      - name: Attest verified DMG build provenance\n"),
         "RELEASE_ATTESTATION_ORDER")

    case("release attestation permissions cannot be removed",
         lambda root: edit(
             workflow(root, "release.yml"),
             "      attestations: write\n",
             "      attestations: read\n"),
         "RELEASE_ATTESTATION_PERMISSION")

    case("release attestation cannot drift to custom predicate mode",
         lambda root: edit(
             workflow(root, "release.yml"),
             "          subject-path: ${{ steps.artifact.outputs.dmg }}\n",
             "          subject-path: ${{ steps.artifact.outputs.dmg }}\n"
             "          predicate-type: https://example.invalid/custom\n"
             "          predicate: '{}'\n"),
         "RELEASE_ATTESTATION_MODE")

    # Android dependency graph publisher: generate only from trusted main,
    # only when dependency inputs change, and never write Gradle cache state.
    case("Android dependency publisher cannot run on pull requests",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             "  workflow_dispatch:\n",
             "  pull_request:\n  workflow_dispatch:\n"),
         "ANDROID_DEPS_SUBMISSION")
    case("Android dependency publisher must stay on main",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             "    if: ${{ github.ref == 'refs/heads/main' }}\n",
             ""),
         "ANDROID_DEPS_SUBMISSION")
    case("Android dependency publisher must keep compile/runtime scope",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             '          dependency-graph-include-configurations: ".*(Compile|Runtime)Classpath"\n',
             "", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Android dependency publisher cache must stay read-only",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             "          cache-read-only: true\n",
             "          cache-read-only: false\n"),
         "ANDROID_DEPS_SUBMISSION")
    case("Android dependency publisher must submit generated graph",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             "          dependency-graph: generate-and-submit\n",
             "          dependency-graph: generate-and-upload\n"),
         "ANDROID_DEPS_SUBMISSION")
    case("Android dependency publisher cannot broaden input scope",
         lambda root: edit(
             workflow(root, "android-dependency-submission.yml"),
             "      - \".github/workflows/android-dependency-submission.yml\"\n",
             "      - \"apps/macos/Sources/**\"\n"
             "      - \".github/workflows/android-dependency-submission.yml\"\n"),
         "ANDROID_DEPS_SUBMISSION")

    case("Android PR dependency adapter cannot submit",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "          dependency-graph: generate-and-upload\n",
             "          dependency-graph: generate-and-submit\n", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Android PR dependency adapter must mirror compile/runtime scope",
         lambda root: edit(
             workflow(root, "ci.yml"),
             '          dependency-graph-include-configurations: ".*(Compile|Runtime)Classpath"\n',
             '          dependency-graph-include-configurations: ".*RuntimeClasspath"\n', 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Android PR dependency adapter cannot gain write authority",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "    timeout-minutes: 20\n    permissions:\n      contents: read\n      pull-requests: read\n",
             "    timeout-minutes: 20\n    permissions:\n      contents: read\n      pull-requests: write\n", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Android PR dependency adapter action pin must match production",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "gradle/actions/dependency-submission@e8fca55a592a1b6a1217db26eec54c8faaf5aceb",
             "gradle/actions/dependency-submission@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Merge Gate must expose Android dependency adapter result",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "          DEPENDENCY_SUBMISSION_RESULT: ${{ needs.dependencySubmissionValidation.result }}\n",
             "          DEPENDENCY_SUBMISSION_RESULT: success\n", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Merge Gate must aggregate Android dependency adapter result",
         lambda root: edit(
             workflow(root, "ci.yml"),
             '          require_conditional "$pr_required" "Dependency submission PR validation=$DEPENDENCY_SUBMISSION_RESULT"\n',
             "", 1),
         "ANDROID_DEPS_SUBMISSION")

    # Native Android producer input contract: only files that can change the
    # setup-java Gradle cache identity may auto-seed protected main.
    case("android cache seed broadened to Gradle launcher",
         lambda root: edit(
             workflow(root, "android-cache-seed.yml"),
             "      - '.github/workflows/android-cache-seed.yml'\n",
             "      - 'android/helper/gradlew'\n"
             "      - '.github/workflows/android-cache-seed.yml'\n"),
         "ANDROID_SEED_INPUTS")
    case("android cache seed broadened to native SDK installer",
         lambda root: edit(
             workflow(root, "android-cache-seed.yml"),
             "      - '.github/workflows/android-cache-seed.yml'\n",
             "      - 'scripts/setup-android-arm64-build-tools.sh'\n"
             "      - '.github/workflows/android-cache-seed.yml'\n"),
         "ANDROID_SEED_INPUTS")
    case("Android cache seed broadened to unrelated Swift sources",
         lambda root: edit(
             workflow(root, "android-cache-seed.yml"),
             "      - '.github/workflows/android-cache-seed.yml'\n",
             "      - 'apps/macos/Sources/**'\n"
             "      - '.github/workflows/android-cache-seed.yml'\n"),
         "ANDROID_SEED_INPUTS")

    # CodeQL authority: both a custom workflow and a default-setup policy.
    case("codeql dual authority",
         lambda root: policy_edit(
             root, lambda policy: policy.update({"codeql_authority": "default-setup"})),
         "CODEQL_AUTHORITY")

    case("CodeQL external tools override",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "          build-mode: ${{ matrix.build-mode }}\n",
                           "          build-mode: ${{ matrix.build-mode }}\n"
                           "          tools: https://example.invalid/codeql-bundle.tar.zst\n"),
         "CODEQL_TOOLS_OVERRIDE")

    case("CodeQL PR runtime upload must stay disabled",
         lambda root: edit(workflow(root, "ci.yml"),
                           "          upload: never\n",
                           "          upload: always\n", 1),
         "CODEQL_PR_RUNTIME")

    case("CodeQL PR runtime pin must match production",
         lambda root: edit(
             workflow(root, "ci.yml"),
             f"github/codeql-action/init@{codeql_action_pin(workflow(root, 'ci.yml'), 'init')}",
             "github/codeql-action/init@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 1),
         "CODEQL_PR_RUNTIME")

    case("CodeQL PR runtime verifier cannot disappear",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "      - name: Verify local PR-only CodeQL runtime SARIF and reject promotion\n",
             "      - name: Removed PR CodeQL runtime verifier\n", 1),
         "CODEQL_PR_RUNTIME")

    # Stage B prevents accidental restoration of PR CodeQL and scope shortcuts.
    case("PR CodeQL trigger must stay disabled",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "  schedule:\n", "  pull_request:\n  schedule:\n"),
         "CODEQL_RELEASE_TRIGGER")

    case("CodeQL PR classifier job must stay retired",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "  scan-guard:\n",
                           f"  scope:\n    runs-on: {linux_arm64_runner(root)}\n"
                           "    steps:\n      - run: echo obsolete\n  scan-guard:\n"),
         "CODEQL_SCOPE_RETIRED")

    case("Swift CodeQL still requires macOS",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "            os: macos-latest\n",
                           f"            os: {linux_arm64_runner(root)}\n"),
         "CODEQL_FULL_MATRIX")

    case("Swift official autobuild cannot be skipped",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "        if: matrix.language == 'swift'\n",
                           "        if: matrix.language == 'java-kotlin'\n"),
         "CODEQL_FULL_MATRIX")

    # Stage B exact-SHA security evidence and new-Release gate must be regressible.
    case("manual CodeQL trigger is mandatory",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "  workflow_dispatch:\n", "  missing_manual_dispatch:\n"),
         "CODEQL_RELEASE_TRIGGER")

    case("main exact SHA proof cannot be removed",
         lambda root: edit(workflow(root, "codeql.yml"),
                           '.merge_base_commit.sha == $sha',
                           '.merge_base_commit.sha == "wrong"', 1),
         "CODEQL_RELEASE_SOURCE")

    case("CodeQL exact checkout cannot regress to full-history fetch",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "          fetch-depth: 1\n",
                           "          fetch-depth: 0\n"),
         "CODEQL_RELEASE_CHECKOUT")

    case("post-checkout main ancestry check cannot vanish",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "      - name: Verify scanned source checkout and ancestry",
                           "      - name: Removed post-checkout ancestry check"),
         "CODEQL_RELEASE_CHECKOUT")

    case("post-checkout exact source identity cannot vanish",
         lambda root: edit(workflow(root, "codeql.yml"),
                           '[[ "$(git rev-parse HEAD)" == "$EXPECTED_SHA" ]] || exit 1',
                           'true # intentionally broken exact checkout assertion'),
         "CODEQL_RELEASE_CHECKOUT")

    case("raw CodeQL SARIF retention cannot be removed",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "      - name: Retain exact-main raw CodeQL SARIF",
                           "      - name: Removed raw SARIF"),
         "CODEQL_RELEASE_SARIF")

    case("CodeQL SARIF severity verdict cannot be removed",
         lambda root: edit(workflow(root, "codeql.yml"),
                           "python3 scripts/release_codeql_verdict.py",
                           "echo not-verified"),
         "CODEQL_RELEASE_VERDICT")

    case("release pre-publication CodeQL gate cannot be removed",
         lambda root: edit(workflow(root, "release.yml"),
                           "scripts/release_codeql_gate.py",
                           "scripts/removed-security-gate.py"),
         "RELEASE_CODEQL_GATE")

    case("release scanner cannot gain publication authority",
         lambda root: edit(workflow(root, "release.yml"),
                           "      contents: read\n",
                           "      contents: write\n", 1),
         "RELEASE_CODEQL_PRIVILEGE")

    case("DMG publisher cannot gain actions write",
         lambda root: edit(workflow(root, "release.yml"),
                           "    permissions:\n"
                           "      contents: write\n"
                           "      id-token: write\n",
                           "    permissions:\n"
                           "      actions: write\n"
                           "      contents: write\n"
                           "      id-token: write\n", 1),
         "RELEASE_CODEQL_PRIVILEGE")

    case("release publisher cannot bypass CodeQL preflight dependency",
         lambda root: edit(workflow(root, "release.yml"),
                           "    needs: codeql-preflight\n", ""),
         "RELEASE_CODEQL_PRIVILEGE")

    case("release verifier must come from trusted main",
         lambda root: edit(workflow(root, "release.yml"),
                           "          ref: main\n",
                           "          ref: ${{ env.RELEASE_TAG }}\n", 1),
         "RELEASE_CODEQL_GATE")

    case("recovery classification cannot bypass first-publication check",
         lambda root: edit(workflow(root, "release.yml"),
                           "new:HTTP*\\ 404*)", "recovery:HTTP*\\ 404*)"),
         "RELEASE_CODEQL_GATE")

    # An unparsable workflow must abort the audit (exit 2), never pass quietly.
    with tempfile.TemporaryDirectory() as tmp:
        root = os.path.join(tmp, "repo")
        os.makedirs(root)
        shutil.copytree(os.path.join(ROOT, ".github"), os.path.join(root, ".github"))
        with open(workflow(root, "broken.yml"), "w", encoding="utf-8") as handle:
            handle.write("name: broken\nbase: &anchor\n  a: 1\ncopy: *anchor\n")
        status, output = run_checker(root)
        if status != 2 or "AUDIT ABORTED" not in output:
            FAILURES.append(f"unparsable workflow: expected exit 2 + abort, got {status}\n{output}")
        else:
            print("  ok  unparsable workflow -> AUDIT ABORTED")

    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"- {failure}")
        return 1
    print("\nall workflow-policy fixtures passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
