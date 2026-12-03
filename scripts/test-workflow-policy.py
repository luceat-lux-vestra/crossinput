#!/usr/bin/env python3
"""Negative fixtures for scripts/check-workflow-policy.py.

Each case mutates a throwaway copy of the real `.github/` tree and asserts the
gate turns red with the expected finding code. A gate that cannot be made to
fail is not a gate, so the unmutated tree must also pass. Run:

    python3 scripts/test-workflow-policy.py

Exit 0 = all fixtures pass.
"""

import copy
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from unittest.mock import patch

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
        mutate(root)
        status, output = run_checker(root)
        if status != 1:
            FAILURES.append(f"{name}: expected exit 1, got {status}\n{output}")
        elif expect_code not in output:
            FAILURES.append(f"{name}: expected finding {expect_code}, got:\n{output}")
        else:
            print(f"  ok  {name} -> {expect_code}")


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


def live_ruleset_fixtures():
    # Independent fixture: desired fields and observed API response are
    # deliberately not generated from the implementation or the live repository.
    spec = importlib.util.spec_from_file_location("crossinput_policy_checker", CHECKER)
    checker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(checker)
    policy = {
        "repository_full_name": "fixture/crossinput",
        "protected_branch": "main",
        "branch_ruleset": {
            "name": "Fixture main", "enforcement": "active", "allow_bypass_actors": False,
            "required_rule_types": ["deletion", "non_fast_forward", "required_linear_history",
                                    "pull_request", "required_status_checks"],
            "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": True,
            "required_reviewers": [], "require_code_owner_review": False,
            "require_last_push_approval": False, "required_review_thread_resolution": True,
            "require_extra_approval_for_unattributed_changes": True,
            "allowed_merge_methods": ["squash"], "strict_required_status_checks_policy": False,
            "do_not_enforce_on_create": False,
        },
        "tag_ruleset": {
            "name": "Fixture tags", "enforcement": "active", "allow_bypass_actors": False,
            "ref_pattern": "refs/tags/v*", "required_rule_types": ["deletion", "update"],
        },
        "required_status_checks": [{"context": "Fixture Gate", "integration_id": 42}],
        "manual_live_readbacks": {"rulesets/branch/bypass_actors": "admin",
                                  "rulesets/tag/bypass_actors": "admin"},
    }
    branch = {
        "id": 71, "name": "Fixture main", "target": "branch", "source_type": "Repository",
        "source": "fixture/crossinput", "enforcement": "active", "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["refs/heads/main"], "exclude": []}},
        "rules": [{"type": "deletion"}, {"type": "non_fast_forward"},
                  {"type": "required_linear_history"},
                  {"type": "pull_request", "parameters": {
                      "required_approving_review_count": 0, "dismiss_stale_reviews_on_push": True,
                      "required_reviewers": [], "require_code_owner_review": False,
                      "require_last_push_approval": False, "required_review_thread_resolution": True,
                      "require_extra_approval_for_unattributed_changes": True,
                      "allowed_merge_methods": ["squash"]}},
                  {"type": "required_status_checks", "parameters": {
                      "strict_required_status_checks_policy": False, "do_not_enforce_on_create": False,
                      "required_status_checks": [{"context": "Fixture Gate", "integration_id": 42}]}}],
    }
    tag = {
        "id": 72, "name": "Fixture tags", "target": "tag", "source_type": "Repository",
        "source": "fixture/crossinput", "enforcement": "active", "bypass_actors": [],
        "conditions": {"ref_name": {"include": ["refs/tags/v*"], "exclude": []}},
        "rules": [{"type": "deletion"}, {"type": "update"}],
    }

    def observe(name, target, original, mutate, code=None):
        current = copy.deepcopy(original)
        mutate(current)
        findings = checker.Findings()
        checker._evaluate_ruleset(current, {"id": original["id"]}, target, policy, findings, name)
        codes = [item[0] for item in findings.items]
        if code is None:
            good = not codes
        elif code == "MANUAL_UNVERIFIED":
            good = codes == [code] and not findings.fatal
        else:
            good = code in codes and bool(findings.fatal)
        if not good:
            FAILURES.append(f"{name}: expected {code}, got {findings.items}")
        else:
            print(f"  ok  {name}")

    for target, original in (("branch", branch), ("tag", tag)):
        observe(f"{target} clean readback", target, original, lambda r: None)
        observe(f"{target} omitted bypass", target, original,
                lambda r: r.pop("bypass_actors"), "MANUAL_UNVERIFIED")
        for field, wrong in (("id", 99), ("name", "other"), ("source", "other/repo"),
                             ("source_type", "Organization"), ("target", "other"),
                             ("enforcement", "disabled")):
            observe(f"{target} wrong {field}", target, original,
                    lambda r, key=field, value=wrong: r.update({key: value}), "RULESET_DRIFT")
        for wrong in (None, {}, [{"actor_id": 3}]):
            observe(f"{target} observable bad bypass {wrong}", target, original,
                    lambda r, value=wrong: r.update(bypass_actors=value), "RULESET_BYPASS")
        observe(f"{target} missing excludes", target, original,
                lambda r: r["conditions"]["ref_name"].pop("exclude"), "RULESET_DRIFT")
        observe(f"{target} broad scope", target, original,
                lambda r: r["conditions"]["ref_name"]["include"].append("refs/heads/other"),
                "RULESET_DRIFT")
        observe(f"{target} duplicate rule", target, original,
                lambda r: r["rules"].append(r["rules"][0]), "RULESET_DRIFT")
        observe(f"{target} malformed rule", target, original,
                lambda r: r["rules"].append(None), "RULESET_DRIFT")
        observe(f"{target} missing rule", target, original,
                lambda r: r["rules"].pop(0), "RULESET_DRIFT")

    review = branch["rules"][3]["parameters"]
    for field, wrong in (("required_approving_review_count", 1),
                         ("dismiss_stale_reviews_on_push", False),
                         ("required_reviewers", [{"id": 7}]),
                         ("require_code_owner_review", True),
                         ("require_last_push_approval", True),
                         ("required_review_thread_resolution", False),
                         ("require_extra_approval_for_unattributed_changes", False),
                         ("allowed_merge_methods", ["merge"])):
        assert field in review
        observe(f"wrong review {field}", "branch", branch,
                lambda r, key=field, value=wrong: r["rules"][3]["parameters"].update({key: value}),
                "RULESET_DRIFT")
        observe(f"missing review {field}", "branch", branch,
                lambda r, key=field: r["rules"][3]["parameters"].pop(key), "RULESET_DRIFT")
    for field in ("strict_required_status_checks_policy", "do_not_enforce_on_create"):
        observe(f"wrong status {field}", "branch", branch,
                lambda r, key=field: r["rules"][4]["parameters"].update({key: True}), "RULESET_DRIFT")
        observe(f"missing status {field}", "branch", branch,
                lambda r, key=field: r["rules"][4]["parameters"].pop(key), "RULESET_DRIFT")
    for index in (3, 4):
        observe(f"missing parameters {index}", "branch", branch,
                lambda r, i=index: r["rules"][i].pop("parameters"), "RULESET_DRIFT")
    for wrong in (None, 43, "42", True):
        observe(f"wrong producer {wrong}", "branch", branch,
                lambda r, value=wrong: r["rules"][4]["parameters"]["required_status_checks"][0].update(integration_id=value),
                "RULESET_DRIFT")
    observe("missing producer", "branch", branch,
            lambda r: r["rules"][4]["parameters"]["required_status_checks"][0].pop("integration_id"),
            "RULESET_DRIFT")
    observe("duplicate status context", "branch", branch,
            lambda r: r["rules"][4]["parameters"]["required_status_checks"].append(
                {"context": "Fixture Gate", "integration_id": 42}), "RULESET_DRIFT")
    observe("malformed status context", "branch", branch,
            lambda r: r["rules"][4]["parameters"]["required_status_checks"].append(None), "RULESET_DRIFT")
    observe("missing required context", "branch", branch,
            lambda r: r["rules"][4]["parameters"].update(required_status_checks=[]),
            "RULESET_CHECK_MISSING")
    observe("unexpected required context", "branch", branch,
            lambda r: r["rules"][4]["parameters"]["required_status_checks"].append(
                {"context": "Extra", "integration_id": 42}), "RULESET_CHECK_STALE")

    for name, inventory in (("missing", []), ("ambiguous", [branch, branch]),
                            ("wrong identity", [{**branch, "name": "other"}]),
                            ("malformed", [None])):
        findings = checker.Findings()
        result = checker._select_ruleset(inventory, "branch", policy, findings)
        if result is not None or not findings.fatal:
            FAILURES.append(f"{name} ruleset inventory accepted")
        else:
            print(f"  ok  {name} ruleset inventory")
    findings = checker.Findings()
    if checker._select_ruleset([branch, tag], "branch", policy, findings) != branch or findings.items:
        FAILURES.append("valid ruleset inventory rejected")
    else:
        print("  ok  valid ruleset inventory")

    # Exercise the real API decoder and its consumers together, not a mocked
    # gh_api return value. Include multi-page inventory and a legitimate push
    # ruleset to distinguish missing evidence from an unrelated control.
    policy["codeql_authority"] = "custom-workflow"
    policy["actions_policy"] = {
        "sha_pinning_required": True,
        "default_workflow_permissions": "read",
        "can_approve_pull_request_reviews": False,
    }
    policy["manual_live_readbacks"].update({
        "codeql": "admin", "actions/permissions": "admin",
        "actions/permissions/workflow": "admin",
    })
    repo = policy["repository_full_name"]
    inventory_path = f"repos/{repo}/rulesets"
    branch_path = f"{inventory_path}/{branch['id']}"
    tag_path = f"{inventory_path}/{tag['id']}"
    codeql_path = f"repos/{repo}/code-scanning/default-setup"
    actions_path = f"repos/{repo}/actions/permissions"
    token_path = f"{actions_path}/workflow"
    push = {"id": 73, "name": "Fixture push", "target": "push"}
    pages = [[branch, push], [tag]]
    responses = {
        inventory_path: pages,
        branch_path: branch,
        tag_path: tag,
        codeql_path: {"state": "not-configured"},
        actions_path: {"sha_pinning_required": True},
        token_path: {"default_workflow_permissions": "read",
                     "can_approve_pull_request_reviews": False},
    }

    def readback(name, path=None, value=None, *, raw=None, error=False, expected=None):
        calls = []

        def fake_run(command, **kwargs):
            endpoint = command[2]
            calls.append(command)
            if endpoint not in responses:
                raise AssertionError(f"unexpected endpoint {endpoint}")
            if endpoint == path and error:
                return subprocess.CompletedProcess(command, 1, "", "permission denied")
            payload = value if endpoint == path else responses[endpoint]
            output = raw if endpoint == path and raw is not None else json.dumps(payload)
            return subprocess.CompletedProcess(command, 0, output, "")

        findings = checker.Findings()
        with patch.object(checker.subprocess, "run", side_effect=fake_run):
            checker.check_live(repo, policy, findings)
        codes = [item[0] for item in findings.items]
        good = (not codes if expected is None else
                codes == [expected] and
                bool(findings.fatal) == (expected not in ("SKIPPED", "MANUAL_UNVERIFIED")))
        if not good or calls[0] != ["gh", "api", inventory_path, "--paginate", "--slurp"]:
            FAILURES.append(f"{name}: expected {expected}, got {findings.items}; calls={calls}")
        else:
            print(f"  ok  {name}")

    readback("complete paginated live readback")
    for path in responses:
        readback(f"successful null {path}", path, None, expected="LIVE_READBACK_MALFORMED")
        readback(f"successful scalar {path}", path, 1, expected="LIVE_READBACK_MALFORMED")
        readback(f"successful invalid JSON {path}", path, raw="{", expected="LIVE_READBACK_MALFORMED")
    for path in (branch_path, tag_path, codeql_path, actions_path, token_path):
        readback(f"successful array {path}", path, [], expected="LIVE_READBACK_MALFORMED")
    for path in (inventory_path, branch_path, tag_path):
        readback(f"required read unavailable {path}", path, error=True, expected="SKIPPED")
    for path in (codeql_path, actions_path, token_path):
        readback(f"admin read unavailable {path}", path, error=True, expected="MANUAL_UNVERIFIED")
    for bad in ([], [None], {}, [branch, tag]):
        readback(f"invalid pagination shape {bad!r}", inventory_path, bad,
                 expected="LIVE_READBACK_MALFORMED")
    readback("integer not boolean for Actions permission", actions_path,
             {"sha_pinning_required": 1}, expected="ACTIONS_POLICY_DRIFT")
    readback("integer not boolean for workflow permission", token_path,
             {"default_workflow_permissions": "read", "can_approve_pull_request_reviews": 0},
             expected="ACTIONS_POLICY_DRIFT")

    for name, entry in (
            ("empty entry", {}),
            ("missing target", {"id": 74, "name": "Other"}),
            ("unknown target", {"id": 74, "name": "Other", "target": "other"}),
            ("malformed target", {"id": 74, "name": "Other", "target": []}),
            ("invalid id", {"id": True, "name": "Other", "target": "push"}),
            ("missing name", {"id": 74, "target": "push"}),
            ("duplicate identity across targets", {**push, "id": branch["id"]})):
        findings = checker.Findings()
        result = checker._select_ruleset([branch, tag, entry], "branch", policy, findings)
        if result is not None or not findings.fatal:
            FAILURES.append(f"{name}: malformed inventory accepted")
        else:
            print(f"  ok  {name}")
    findings = checker.Findings()
    if checker._select_ruleset([branch, tag, push], "branch", policy, findings) != branch or findings.items:
        FAILURES.append("valid unrelated push ruleset rejected")
    else:
        print("  ok  valid unrelated push ruleset")


def main():
    baseline()
    live_ruleset_fixtures()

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
             "needs: [macos-app, macos-15-compat, android-helper, markdown, scripts, dependencySubmissionValidation, dependencyReview]",
             "needs: [macos-app, macos-15-compat, android-helper, markdown, scripts]",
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
         lambda root: edit(workflow(root, "ci.yml"),
                           "  markdown:\n    name: Documentation Validation\n",
                           "  markdown:\n    name: Documentation Validation\n"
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
             workflow(root, "ci.yml"),
             'or . == "AGENTS.md"\n',
             'or . == "AGENTS.md"\n'
             '                or . == ".github/workflows/ci.yml"\n',
             1),
         "CI_SCOPE_POLICY")

    case("docs-only runtime guard cannot disappear",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "if: ${{ steps.scope.outputs.docs_only != 'true' && (github.event_name != 'pull_request' || github.event.action != 'ready_for_review' || steps.fast-evidence.outputs.reuse != 'true') }}",
             "if: ${{ github.event_name != 'pull_request' || github.event.action != 'ready_for_review' || steps.fast-evidence.outputs.reuse != 'true' }}",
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
                           "permissions:\n  actions: read # Needed to inspect the canonical exact-SHA ci.yml workflow run.\n  contents: read\n",
                           "permissions:\n  actions: read # Needed to inspect the canonical exact-SHA ci.yml workflow run.\n  contents: write\n"),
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
                           "        if: ${{ github.event_name != 'pull_request' || github.event.action != 'ready_for_review' || steps.fast-evidence.outputs.reuse != 'true' }}\n"
                           '        run: |\n',
                           '      - name: "bash -n"\n'
                           "        if: ${{ github.event_name != 'pull_request' || github.event.action != 'ready_for_review' || steps.fast-evidence.outputs.reuse != 'true' }}\n"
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

    # Scheduled drift must distinguish known administration-only readbacks
    # from unexpected infrastructure loss, and its owned issue must recover.
    case("manual live-readback inventory cannot silently shrink",
         lambda root: policy_edit(
             root,
             lambda policy: policy["manual_live_readbacks"].pop("codeql")),
         "LIVE_READBACK_POLICY")

    case("hardening drift reporter must retain recovery close",
         lambda root: edit(
             workflow(root, "hardening-audit.yml"),
             "                  ...context.repo, issue_number: owned.number, state: 'closed',\n",
             "                  ...context.repo, issue_number: owned.number, state: 'open',\n"),
         "AUDIT_RECOVERY")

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
             "      pull-requests: read\n",
             "      pull-requests: write\n", 1),
         "ANDROID_DEPS_SUBMISSION")
    case("Android PR dependency adapter action pin must match production",
         lambda root: edit(
             workflow(root, "ci.yml"),
             "gradle/actions/dependency-submission@8da46b539cd8fe6ab27ca75128919a18d757604c",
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
             '            "Dependency submission PR validation=$DEPENDENCY_SUBMISSION_RESULT" \\\n',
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

    case("Ready compatibility cannot download omitted reused artifact",
         lambda root: edit(workflow(root, "ci.yml"),
                           "      - name: Download macOS 27 packaged candidate\n"
                           "        if: ${{ needs.macos-app.outputs.docs_only != 'true' && needs.macos-app.outputs.reused_compat != 'true' }}",
                           "      - name: Download macOS 27 packaged candidate\n"
                           "        if: ${{ needs.macos-app.outputs.docs_only != 'true' }}"),
         "CI_FAST_COMPAT_REUSE")

    case("Native reuse requires proven consumer evidence",
         lambda root: edit(workflow(root, "ci.yml"),
                           'EXPECTED_JOB="macOS 15 Packaged App Compatibility"',
                           'EXPECTED_JOB="unrelated job"'),
         "CI_FAST_COMPAT_REUSE")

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
