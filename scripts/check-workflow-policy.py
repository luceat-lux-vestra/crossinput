#!/usr/bin/env python3
"""Repository hardening gate: workflows vs. `.github/hardening-policy.json`.

Static mode (default, offline) answers "can a required gate silently vanish or
fail open, and is every workflow pinned and least-privilege?".

    python3 scripts/check-workflow-policy.py

Live mode additionally reads the actual GitHub configuration through `gh` and
compares it with the same policy file.

    python3 scripts/check-workflow-policy.py --live

Exit codes: 0 = no findings, 1 = findings, 2 = the audit itself could not run
(unparsable workflow, missing policy). Live readbacks that cannot be performed
are reported as SKIPPED findings rather than being treated as a pass; use
--allow-live-skip to keep those non-fatal.
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "lib"))

import workflow_yaml  # noqa: E402

SHA_PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
LABEL_DEF = re.compile(r"\[\s*'([A-Za-z0-9/_-]+)'\s*,\s*'[0-9A-Fa-f]{6}'")
FRONT_MATTER_LABELS = re.compile(r"^labels:\s*(.+)$", re.MULTILINE)
# Contexts that carry attacker-influenced text straight into an expression.
UNTRUSTED_EXPRESSION = re.compile(
    r"\$\{\{\s*(github\.event\.|github\.head_ref|inputs\.|github\.actor|env\.GITHUB_HEAD_REF)"
)
READ_ONLY_PERMISSIONS = {"read", "none", None}
EPHEMERAL_WORKFLOW = re.compile(
    r"^(?:research|temporary|tmp|experiment)(?:[-_].*)?\.ya?ml$",
    re.IGNORECASE,
)
LIFECYCLE_OWNER = re.compile(
    r"^\s*#\s*lifecycle-owner:\s*(\S.*)$",
    re.IGNORECASE,
)
LIFECYCLE_RETIRE = re.compile(
    r"^\s*#\s*lifecycle-retire:\s*(\S.*)$",
    re.IGNORECASE,
)


class Findings:
    def __init__(self):
        self.items = []

    def add(self, code, where, message):
        self.items.append((code, where, message))

    def skip(self, where, message):
        self.items.append(("SKIPPED", where, message))

    def manual_unverified(self, where, message):
        self.items.append(("MANUAL_UNVERIFIED", where, message))

    @property
    def fatal(self):
        return [
            item for item in self.items
            if item[0] not in {"SKIPPED", "MANUAL_UNVERIFIED"}
        ]


def load_workflows(root):
    directory = os.path.join(root, ".github", "workflows")
    workflows = {}
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yml", ".yaml")):
            continue
        path = os.path.join(directory, name)
        try:
            workflows[name] = workflow_yaml.load_file(path)
        except workflow_yaml.WorkflowYamlError as error:
            print(f"AUDIT ABORTED: {path}: {error}", file=sys.stderr)
            raise SystemExit(2)
    return workflows


def check_workflow_lifecycle(root, findings):
    """Require explicit ownership and retirement for ephemeral default-branch workflows."""
    directory = os.path.join(root, ".github", "workflows")
    for name in sorted(os.listdir(directory)):
        if not EPHEMERAL_WORKFLOW.fullmatch(name):
            continue
        path = os.path.join(directory, name)
        with open(path, "r", encoding="utf-8") as handle:
            header = handle.read().splitlines()[:20]

        owner = next(
            (match.group(1).strip() for line in header
             if (match := LIFECYCLE_OWNER.match(line))),
            "",
        )
        retire = next(
            (match.group(1).strip() for line in header
             if (match := LIFECYCLE_RETIRE.match(line))),
            "",
        )
        if not owner:
            findings.add(
                "WORKFLOW_LIFECYCLE",
                name,
                "ephemeral workflow requires non-empty # lifecycle-owner: header metadata",
            )
        if not retire:
            findings.add(
                "WORKFLOW_LIFECYCLE",
                name,
                "ephemeral workflow requires non-empty # lifecycle-retire: header metadata",
            )


def triggers(workflow):
    on = workflow.get("on")
    if isinstance(on, dict):
        return on
    if isinstance(on, list):
        return {key: None for key in on}
    if isinstance(on, str):
        return {on: None}
    return {}


def steps_of(job):
    return job.get("steps") or []


def needs_of(job):
    value = job.get("needs")
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return set(value)
    return set()


def check_android_dependency_submission_contract(workflows, findings):
    """Keep Android dependency publication narrow, trusted, and cache read-only."""
    filename = "android-dependency-submission.yml"
    workflow = workflows.get(filename)
    if workflow is None:
        findings.add("ANDROID_DEPS_SUBMISSION", filename,
                     "missing protected-main Android dependency publisher")
        return

    events = triggers(workflow)
    push = events.get("push")
    expected_paths = {
        "android/helper/**/*.gradle*",
        "android/helper/**/gradle.properties",
        "android/helper/**/gradle-wrapper.properties",
        "android/helper/gradle/**",
        ".github/workflows/android-dependency-submission.yml",
        ".github/workflows/java-lts.yml",
    }
    actual_paths = (push or {}).get("paths") if isinstance(push, dict) else None
    if (
        not isinstance(push, dict)
        or push.get("branches") != ["main"]
        or not isinstance(actual_paths, list)
        or len(actual_paths) != len(expected_paths)
        or set(actual_paths) != expected_paths
        or "workflow_dispatch" not in events
        or "pull_request" in events
        or "pull_request_target" in events
    ):
        findings.add(
            "ANDROID_DEPS_SUBMISSION",
            filename,
            f"publisher trigger/input scope drift: push={push!r}, events={sorted(events)}",
        )

    submit = (workflow.get("jobs") or {}).get("submit") or {}
    if submit.get("if") != "${{ github.ref == 'refs/heads/main' }}":
        findings.add("ANDROID_DEPS_SUBMISSION", filename,
                     "publisher job must be fenced to refs/heads/main")
    if submit.get("permissions") != {"contents": "write"}:
        findings.add("ANDROID_DEPS_SUBMISSION", filename,
                     "publisher job must hold only contents: write")

    step = next(
        (step for step in steps_of(submit)
         if step.get("name") == "Generate and submit Android Gradle dependency graph"),
        None,
    )
    if not step:
        findings.add("ANDROID_DEPS_SUBMISSION", filename,
                     "missing Gradle dependency-submission step")
        return

    uses = step.get("uses") or ""
    if not uses.startswith("gradle/actions/dependency-submission@"):
        findings.add("ANDROID_DEPS_SUBMISSION", filename,
                     f"unexpected dependency publisher action: {uses!r}")

    inputs = step.get("with") or {}
    expected_inputs = {
        "build-root-directory": "android/helper",
        "dependency-graph": "generate-and-submit",
        "dependency-graph-include-configurations": ".*(Compile|Runtime)Classpath",
        "cache-read-only": True,
        "validate-wrappers": True,
    }
    for key, expected in expected_inputs.items():
        if inputs.get(key) != expected:
            findings.add(
                "ANDROID_DEPS_SUBMISSION",
                filename,
                f"{key} must be {expected!r}, got {inputs.get(key)!r}",
            )

    ci = workflows.get("ci.yml")
    if ci is None:
        findings.add("ANDROID_DEPS_SUBMISSION", "ci.yml",
                     "missing PR dependency-submission counterpart")
        return
    ci_jobs = ci.get("jobs") or {}
    adapter = ci_jobs.get("dependencySubmissionValidation") or {}
    adapter_where = "ci.yml:dependencySubmissionValidation"
    if adapter.get("name") != "Dependency submission PR validation":
        findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                     "PR dependency adapter job name drifted")
    if adapter.get("if") is not None:
        findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                     "PR dependency adapter must remain an unconditional gate component")
    if adapter.get("permissions") != {"contents": "read", "pull-requests": "read"}:
        findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                     "PR dependency adapter permissions must be exactly read-only contents/pull-requests")

    adapter_steps = [s for s in steps_of(adapter) if isinstance(s, dict)]
    production_steps = [s for s in steps_of(submit) if isinstance(s, dict)]

    def one_action(job_steps, prefix, where):
        matches = [
            s for s in job_steps
            if str(s.get("uses") or "").startswith(prefix + "@")
        ]
        if len(matches) != 1:
            findings.add("ANDROID_DEPS_SUBMISSION", where,
                         f"expected exactly one {prefix} action, got {len(matches)}")
            return {}
        return matches[0]

    for prefix in (
        "actions/checkout",
        "actions/setup-java",
        "android-actions/setup-android",
        "gradle/actions/dependency-submission",
    ):
        prod_action = one_action(production_steps, prefix, filename)
        pr_action = one_action(adapter_steps, prefix, adapter_where)
        if prod_action and pr_action and prod_action.get("uses") != pr_action.get("uses"):
            findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                         f"{prefix} pin must match production publisher")

    checkout = one_action(adapter_steps, "actions/checkout", adapter_where)
    checkout_inputs = checkout.get("with") or {}
    if (
        checkout_inputs.get("repository")
        != "${{ github.event.pull_request.head.repo.full_name }}"
        or checkout_inputs.get("ref") != "${{ github.event.pull_request.head.sha }}"
        or checkout_inputs.get("persist-credentials") is not False
    ):
        findings.add(
            "ANDROID_DEPS_SUBMISSION",
            adapter_where,
            "PR dependency adapter must checkout exact PR-head repository/SHA "
            "without persisted credentials",
        )

    prod_java = one_action(production_steps, "actions/setup-java", filename)
    pr_java = one_action(adapter_steps, "actions/setup-java", adapter_where)
    for key in ("distribution", "java-version"):
        if (pr_java.get("with") or {}).get(key) != (prod_java.get("with") or {}).get(key):
            findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                         f"PR dependency adapter Java {key} must match production")

    prod_sdk = next(
        (s for s in production_steps if s.get("name") == "Install Android 17 SDK"),
        {},
    )
    pr_sdk = next(
        (s for s in adapter_steps if s.get("name") == "Install Android 17 SDK"),
        {},
    )
    if str(pr_sdk.get("run") or "").strip() != str(prod_sdk.get("run") or "").strip():
        findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                     "PR dependency adapter Android SDK setup must match production")

    pr_submit = one_action(
        adapter_steps, "gradle/actions/dependency-submission", adapter_where
    )
    pr_inputs = pr_submit.get("with") or {}
    expected_pr_inputs = {
        "build-root-directory": "android/helper",
        "dependency-graph": "generate-and-upload",
        "dependency-graph-report-dir": "dependency-graph-reports-pr",
        "dependency-graph-include-configurations": ".*(Compile|Runtime)Classpath",
        "cache-read-only": True,
        "validate-wrappers": True,
    }
    for key, expected in expected_pr_inputs.items():
        if pr_inputs.get(key) != expected:
            findings.add(
                "ANDROID_DEPS_SUBMISSION",
                adapter_where,
                f"PR dependency adapter {key} must be {expected!r}, "
                f"got {pr_inputs.get(key)!r}",
            )

    policy_step = next(
        (s for s in adapter_steps
         if s.get("name") == "Verify dependency-submission PR adapter policy"),
        {},
    )
    policy_run = str(policy_step.get("run") or "")
    for fragment in (
        "trusted-dependency-submission-validation.py self-test",
        "trusted-dependency-submission-validation.py check-contract",
    ):
        if fragment not in policy_run:
            findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                         f"PR dependency adapter lost policy fragment {fragment!r}")

    verify_step = next(
        (s for s in adapter_steps
         if s.get("name") == "Verify PR dependency graph provenance and coverage"),
        {},
    )
    if "trusted-dependency-submission-validation.py verify" not in str(
        verify_step.get("run") or ""
    ):
        findings.add("ANDROID_DEPS_SUBMISSION", adapter_where,
                     "PR dependency adapter lost graph provenance/coverage verification")

    merge_gate = ci_jobs.get("mergeGate") or {}
    merge_steps = [s for s in steps_of(merge_gate) if isinstance(s, dict)]
    gate_run = "\n".join(str(s.get("run") or "") for s in merge_steps)
    gate_env = {}
    for gate_step in merge_steps:
        gate_env.update(gate_step.get("env") or {})
    if gate_env.get("DEPENDENCY_SUBMISSION_RESULT") != (
        "${{ needs.dependencySubmissionValidation.result }}"
    ):
        findings.add("ANDROID_DEPS_SUBMISSION", "ci.yml:mergeGate",
                     "Merge Gate does not expose dependencySubmissionValidation result")
    if "Dependency submission PR validation=$DEPENDENCY_SUBMISSION_RESULT" not in gate_run:
        findings.add("ANDROID_DEPS_SUBMISSION", "ci.yml:mergeGate",
                     "Merge Gate does not aggregate dependencySubmissionValidation result")


def check_codeql_pr_runtime_contract(workflows, findings):
    """Selective PR CodeQL runtime must stay read-only and production-pinned."""
    ci = workflows.get("ci.yml") or {}
    codeql = workflows.get("codeql.yml") or {}
    ci_jobs = ci.get("jobs") or {}
    adapter = ci_jobs.get("dependencySubmissionValidation") or {}
    where = "ci.yml:dependencySubmissionValidation"

    if adapter.get("permissions") != {"contents": "read", "pull-requests": "read"}:
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime must stay in the exact read-only dependency adapter job")

    adapter_steps = [s for s in steps_of(adapter) if isinstance(s, dict)]
    analyze_job = ((codeql.get("jobs") or {}).get("analyze") or {})
    production_steps = [s for s in steps_of(analyze_job) if isinstance(s, dict)]

    def one_action(job_steps, prefix, action_where):
        matches = [s for s in job_steps
                   if str(s.get("uses") or "").startswith(prefix + "@")]
        if len(matches) != 1:
            findings.add("CODEQL_PR_RUNTIME", action_where,
                         f"expected exactly one {prefix} action, got {len(matches)}")
            return {}
        return matches[0]

    prod_init = one_action(production_steps, "github/codeql-action/init", "codeql.yml:analyze")
    prod_analyze = one_action(production_steps, "github/codeql-action/analyze", "codeql.yml:analyze")
    pr_init = one_action(adapter_steps, "github/codeql-action/init", where)
    pr_analyze = one_action(adapter_steps, "github/codeql-action/analyze", where)

    def immutable_pin(step, action_where):
        uses = str(step.get("uses") or "")
        match = re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@([0-9a-f]{40})", uses)
        if not match:
            findings.add("CODEQL_PR_RUNTIME", action_where,
                         f"CodeQL action is not immutably SHA-pinned: {uses!r}")
            return None
        return match.group(1)

    prod_init_pin = immutable_pin(prod_init, "codeql.yml:analyze") if prod_init else None
    prod_analyze_pin = immutable_pin(prod_analyze, "codeql.yml:analyze") if prod_analyze else None
    pr_init_pin = immutable_pin(pr_init, where) if pr_init else None
    pr_analyze_pin = immutable_pin(pr_analyze, where) if pr_analyze else None

    if prod_init_pin and prod_analyze_pin and prod_init_pin != prod_analyze_pin:
        findings.add("CODEQL_PR_RUNTIME", "codeql.yml:analyze",
                     "production CodeQL init/analyze pins must match")
    if prod_init_pin and pr_init_pin and prod_init_pin != pr_init_pin:
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL init pin must match production")
    if prod_analyze_pin and pr_analyze_pin and prod_analyze_pin != pr_analyze_pin:
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL analyze pin must match production")

    checkout = next((s for s in adapter_steps if s.get("name") == "Checkout exact PR head"), {})
    checkout_inputs = checkout.get("with") or {}
    if (checkout_inputs.get("repository") != "${{ github.event.pull_request.head.repo.full_name }}"
        or checkout_inputs.get("ref") != "${{ github.event.pull_request.head.sha }}"
        or checkout_inputs.get("persist-credentials") is not False):
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime must checkout exact PR head without persisted credentials")

    named = {s.get("name"): s for s in adapter_steps if s.get("name")}
    policy = named.get("Verify CodeQL PR runtime adapter policy") or {}
    policy_run = str(policy.get("run") or "")
    if ("trusted-codeql-runtime-validation.py self-test" not in policy_run
        or "trusted-codeql-runtime-validation.py check-contract" not in policy_run):
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime policy/self-test step is missing")

    classifier = named.get("Classify CodeQL runtime validation scope") or {}
    classifier_run = str(classifier.get("run") or "")
    if ("gh api --paginate --slurp" not in classifier_run
        or "trusted-codeql-runtime-validation.py classify" not in classifier_run):
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime classifier lost complete changed-file enumeration")

    init = named.get("Initialize PR-only CodeQL runtime") or {}
    init_inputs = init.get("with") or {}
    if init_inputs.get("languages") != "actions" or init_inputs.get("build-mode") != "none":
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime must remain Actions/build-mode:none")

    analyze = named.get("Analyze PR-only CodeQL runtime without upload") or {}
    analyze_inputs = analyze.get("with") or {}
    if (analyze_inputs.get("category") != "/language:actions"
        or analyze_inputs.get("upload") != "never"
        or analyze_inputs.get("output") != "${{ runner.temp }}/pr-codeql-runtime"):
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL analysis must keep Actions SARIF local with upload:never")

    verify = named.get("Verify local PR-only CodeQL runtime SARIF and reject promotion") or {}
    if "trusted-codeql-runtime-validation.py verify" not in str(verify.get("run") or ""):
        findings.add("CODEQL_PR_RUNTIME", where,
                     "PR CodeQL runtime lost local SARIF/evidence-promotion verdict")

    merge_gate = ci_jobs.get("mergeGate") or {}
    if "dependencySubmissionValidation" not in (merge_gate.get("needs") or []):
        findings.add("CODEQL_PR_RUNTIME", "ci.yml:mergeGate",
                     "CodeQL runtime adapter job disappeared from Merge Gate authority")


def check_android_seed_contract(workflows, findings):
    """Only trusted main may write, and only real Gradle cache-key inputs seed."""
    filename = "android-cache-seed.yml"
    workflow = workflows.get(filename)
    if workflow is None:
        findings.add("ANDROID_SEED_INPUTS", filename, "missing trusted-main Android producer")
        return
    events = triggers(workflow)
    push = events.get("push")
    expected = {
        "android/helper/**/*.gradle*",
        "android/helper/**/gradle.properties",
        "android/helper/**/gradle-wrapper.properties",
        "android/helper/gradle/**",
        ".github/workflows/android-cache-seed.yml",
        ".github/workflows/java-lts.yml",
    }
    actual = (push or {}).get("paths") if isinstance(push, dict) else None
    if (
        not isinstance(actual, list)
        or len(actual) != len(expected)
        or set(actual) != expected
        or push.get("branches") != ["main"]
        or "workflow_dispatch" not in events
    ):
        findings.add("ANDROID_SEED_INPUTS", filename,
                     f"protected-main dependency input guard drift: paths={actual!r}")
    jobs = workflow.get("jobs") or {}
    seed = jobs.get("seed") or {}
    if seed.get("if") != "${{ github.ref == 'refs/heads/main' }}":
        findings.add("ANDROID_SEED_AUTHORITY", filename, "seed must write only on main")
    java = next((step for step in seed.get("steps", [])
                 if step.get("name") == "Seed architecture-matched Java LTS / Gradle caches"), {})
    with_input = java.get("with") or {}
    if with_input.get("cache-read-only") is not False:
        findings.add("ANDROID_SEED_AUTHORITY", filename,
                     "trusted-main producer must be the only explicit Android writer")


def expected_failure_step_guarded(filename, job_id, steps, index, policy, findings):
    step = steps[index]
    step_id = step.get("id")
    contracts = (
        (policy.get("workflow_static_analysis") or {}).get("expected_failure_steps")
        or []
    )
    contract = next(
        (
            item
            for item in contracts
            if item.get("workflow") == filename
            and item.get("job") == job_id
            and item.get("id") == step_id
        ),
        None,
    )
    if contract is None:
        return False

    where = f"{filename}:{job_id}:{step_id}"
    uses = str(step.get("uses") or "")
    action = str(contract.get("action") or "")
    if not action or not uses.startswith(f"{action}@"):
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            f"expected-failure action {uses!r} does not match policy action {action!r}",
        )
        return False

    verifier_index = index + 1
    if verifier_index >= len(steps) or not isinstance(steps[verifier_index], dict):
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            "expected-failure step must be followed immediately by its verifier",
        )
        return False

    verifier = steps[verifier_index]
    verifier_name = str(contract.get("verifier_name") or "")
    if verifier.get("name") != verifier_name:
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            f"next step {verifier.get('name')!r} is not verifier {verifier_name!r}",
        )
        return False
    if verifier.get("continue-on-error"):
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            "expected-failure verifier cannot continue on error",
        )
        return False

    outcome_env = str(contract.get("outcome_env") or "")
    expected_outcome = str(contract.get("expected_outcome") or "")
    expected_finding = str(contract.get("expected_finding") or "")
    verifier_env = verifier.get("env") or {}
    expected_expression = "${{ steps." + step_id + ".outcome }}"
    if verifier_env.get(outcome_env) != expected_expression:
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            f"verifier env {outcome_env!r} must read {expected_expression!r}",
        )
        return False

    verifier_run = str(verifier.get("run") or "")
    expected_outcome_test = f'if [ "${outcome_env}" != "{expected_outcome}" ]; then'
    required_tokens = (expected_outcome_test, expected_finding)
    missing = [token for token in required_tokens if token not in verifier_run]
    if missing:
        findings.add(
            "EXPECTED_FAILURE_CONTRACT",
            where,
            f"verifier is missing required contract token(s): {missing!r}",
        )
        return False

    return True

def check_required_gates(workflows, policy, findings):
    """Contexts <-> producing jobs, and no way for a producer to disappear."""
    seen = set()
    for entry in policy["required_status_checks"]:
        context, filename, job_id = entry["context"], entry["workflow"], entry["job"]
        where = f"{filename}:{job_id}"
        if context in seen:
            findings.add("GATE_DUPLICATE", where, f"duplicate required context {context!r}")
        seen.add(context)

        workflow = workflows.get(filename)
        if workflow is None:
            findings.add("GATE_MISSING_WORKFLOW", where,
                         f"required context {context!r} has no producing workflow {filename}")
            continue
        jobs = workflow.get("jobs") or {}
        job = jobs.get(job_id)
        if job is None:
            findings.add("GATE_MISSING_JOB", where,
                         f"required context {context!r} has no producing job {job_id!r}")
            continue
        if job.get("name") != context:
            findings.add("GATE_NAME_DRIFT", where,
                         f"job name {job.get('name')!r} no longer produces required context "
                         f"{context!r}; the ruleset check would never report")

        components = entry.get("components") or []
        if components:
            expected_component_ids = {component["job"] for component in components}
            actual_needs = needs_of(job)
            if actual_needs != expected_component_ids:
                findings.add(
                    "GATE_AGGREGATE",
                    where,
                    f"aggregate needs {sorted(actual_needs)!r}, expected "
                    f"{sorted(expected_component_ids)!r}",
                )

            for component in components:
                component_id = component["job"]
                expected_name = component["name"]
                component_where = f"{filename}:{component_id}"
                component_job = jobs.get(component_id)
                if component_job is None:
                    findings.add("GATE_MISSING_JOB", component_where,
                                 "Merge Gate component job is missing")
                    continue
                if component_job.get("name") != expected_name:
                    findings.add(
                        "GATE_NAME_DRIFT",
                        component_where,
                        f"component name {component_job.get('name')!r}, expected {expected_name!r}",
                    )
                if component_job.get("if") is not None:
                    findings.add(
                        "GATE_CONDITIONAL",
                        component_where,
                        "Merge Gate component has a job-level if condition and can disappear",
                    )
                if component_job.get("continue-on-error"):
                    findings.add("GATE_FAIL_OPEN", component_where,
                                 "Merge Gate component sets continue-on-error")
                component_steps = steps_of(component_job)
                for index, step in enumerate(component_steps):
                    if isinstance(step, dict) and step.get("continue-on-error"):
                        if expected_failure_step_guarded(
                            filename,
                            component_id,
                            component_steps,
                            index,
                            policy,
                            findings,
                        ):
                            continue
                        findings.add(
                            "GATE_FAIL_OPEN",
                            component_where,
                            f"step {step.get('name') or step.get('uses')!r} sets continue-on-error",
                        )

        trigger = entry.get("trigger", "pull_request")
        if trigger == "pull_request_target":
            findings.add("GATE_TARGET_TRIGGER_SCOPE", where,
                         "required status producers must use unprivileged pull_request")
            continue
        if trigger != "pull_request":
            findings.add("GATE_TRIGGER_UNSUPPORTED", where,
                         f"{filename} declares unsupported required trigger {trigger!r}")
            continue

        on = triggers(workflow)
        event_config = on.get(trigger)
        if trigger not in on:
            findings.add("GATE_NOT_ON_PR", where,
                         f"{filename} does not run on {trigger}; the required context "
                         f"would never be reported")
        elif isinstance(event_config, dict):
            for filter_key in ("paths", "paths-ignore"):
                if filter_key in event_config:
                    findings.add("GATE_PATH_FILTER", where,
                                 f"{filename} {trigger} has a {filter_key} filter; the required "
                                 f"context can silently never start on some PRs")
            if "branches-ignore" in event_config:
                findings.add("GATE_BRANCH_FILTER", where,
                             f"{filename} {trigger} uses branches-ignore")
            branches = event_config.get("branches")
            if branches is not None and policy["protected_branch"] not in branches:
                findings.add("GATE_BRANCH_FILTER", where,
                             f"{filename} {trigger} branches {branches} exclude "
                             f"{policy['protected_branch']!r}")

        condition = job.get("if")
        if components:
            normalized_condition = str(condition or "").strip()
            if normalized_condition not in {"${{ always() }}", "always()"}:
                findings.add(
                    "GATE_AGGREGATE",
                    where,
                    f"aggregate must use exact always(); got {normalized_condition!r}",
                )
        elif condition is not None:
            findings.add("GATE_CONDITIONAL", where,
                         f"required job has an `if:` condition and can be skipped "
                         f"(a skipped required check never turns red)")
        if job.get("continue-on-error"):
            findings.add("GATE_FAIL_OPEN", where, "required job sets continue-on-error")
        required_steps = steps_of(job)
        for index, step in enumerate(required_steps):
            if isinstance(step, dict) and step.get("continue-on-error"):
                if expected_failure_step_guarded(
                    filename,
                    job_id,
                    required_steps,
                    index,
                    policy,
                    findings,
                ):
                    continue
                findings.add("GATE_FAIL_OPEN", where,
                             f"step {step.get('name') or step.get('uses')!r} sets continue-on-error")

    # Stale/duplicate producers: a job that emits a required context but is not
    # the one the policy points at is a rename waiting to break the ruleset.
    declared = {(entry["workflow"], entry["job"]): entry["context"]
                for entry in policy["required_status_checks"]}
    contexts = set(declared.values())
    for filename, workflow in workflows.items():
        for job_id, job in (workflow.get("jobs") or {}).items():
            name = job.get("name")
            if name in contexts and declared.get((filename, job_id)) != name:
                findings.add("GATE_UNDECLARED_PRODUCER", f"{filename}:{job_id}",
                             f"job also produces required context {name!r} but is not the "
                             f"declared producer in .github/hardening-policy.json")


def check_docs_only_fast_path(workflows, findings):
    """Keep the bounded documentation fast path narrow and fail-closed."""
    workflow = workflows.get("ci.yml")
    if workflow is None:
        findings.add("CI_SCOPE_POLICY", "ci.yml", "CI workflow is missing")
        return

    expected_exact = {"README.md", "CONTRIBUTING.md", "AGENTS.md"}
    expected_regex = 'test("^docs/.*[.]md$")'

    for job_id in ("macos-app", "android-helper"):
        job = (workflow.get("jobs") or {}).get(job_id)
        where = f"ci.yml:{job_id}"
        if job is None:
            findings.add("CI_SCOPE_POLICY", where, "docs-only product job is missing")
            continue

        steps = [step for step in steps_of(job) if isinstance(step, dict)]
        scope_steps = [step for step in steps if step.get("name") == "Detect documentation-only scope"]
        if len(scope_steps) != 1:
            findings.add("CI_SCOPE_POLICY", where,
                         "expected exactly one documentation-only scope detector")
            continue

        run = str(scope_steps[0].get("run") or "")
        exact_paths = set(re.findall(r'\. == "([^"]+)"', run))
        if exact_paths != expected_exact or expected_regex not in run:
            findings.add(
                "CI_SCOPE_POLICY",
                where,
                f"docs-only allowlist drifted: exact={sorted(exact_paths)!r}",
            )
        for fragment in (
            "gh api --paginate --slurp",
            "Could not establish the changed-file set; using full validation.",
            "Changed-file set is empty or unreadable; using full validation.",
            'echo "docs_only=false" >> "$GITHUB_OUTPUT"',
        ):
            if fragment not in run:
                findings.add("CI_SCOPE_POLICY", where,
                             f"scope detector lost fail-closed fragment {fragment!r}")

        placeholders = [step for step in steps
                        if step.get("name") == "Documentation-only fast path"]
        if len(placeholders) != 1 or "steps.scope.outputs.docs_only == 'true'" not in str(
                placeholders[0].get("if") if placeholders else ""):
            findings.add("CI_SCOPE_POLICY", where,
                         "documentation-only success placeholder is missing or conditional drifted")

        for step in steps:
            if step in scope_steps or step in placeholders:
                continue
            condition = str(step.get("if") or "")
            if "steps.scope.outputs.docs_only != 'true'" not in condition:
                findings.add(
                    "CI_SCOPE_POLICY",
                    where,
                    f"step {step.get('name') or step.get('uses')!r} is not guarded by full-validation scope",
                )


def check_staged_gates(workflows, policy, findings):
    staged = policy.get("staged_status_checks") or []
    if not staged:
        return
    staged_policy = dict(policy)
    staged_policy["required_status_checks"] = staged
    check_required_gates(workflows, staged_policy, findings)


def check_action_pins(workflows, findings):
    for filename, workflow in workflows.items():
        for job_id, job in (workflow.get("jobs") or {}).items():
            for step in steps_of(job):
                if not isinstance(step, dict):
                    continue
                uses = step.get("uses")
                if uses is None or uses.startswith(("./", "docker://")):
                    continue
                if not SHA_PINNED.match(uses):
                    findings.add("ACTION_NOT_PINNED", f"{filename}:{job_id}",
                                 f"`uses: {uses}` is not pinned to a full 40-character commit SHA")


def check_permissions(workflows, policy, findings):
    allowed = policy["workflows_allowed_write_permissions"]
    observed = {}
    for filename, workflow in workflows.items():
        top = workflow.get("permissions")
        if top is None:
            findings.add("PERM_MISSING", filename,
                         "workflow does not declare top-level `permissions:`")
        elif isinstance(top, str):
            findings.add("PERM_TOP_LEVEL_WRITE", filename,
                         f"top-level `permissions: {top}` is not least-privilege")
        else:
            for scope, value in top.items():
                if value not in READ_ONLY_PERMISSIONS:
                    findings.add("PERM_TOP_LEVEL_WRITE", filename,
                                 f"top-level permission {scope}: {value} must be job-scoped")

        writes = set()
        for job_id, job in (workflow.get("jobs") or {}).items():
            job_permissions = job.get("permissions")
            if isinstance(job_permissions, str):
                findings.add("PERM_JOB_BROAD", f"{filename}:{job_id}",
                             f"`permissions: {job_permissions}` is not least-privilege")
                continue
            for scope, value in (job_permissions or {}).items():
                if value in READ_ONLY_PERMISSIONS:
                    continue
                writes.add(scope)
                if scope not in allowed.get(filename, []):
                    findings.add("PERM_UNDECLARED_WRITE", f"{filename}:{job_id}",
                                 f"write permission {scope}: {value} is not declared in "
                                 f".github/hardening-policy.json")
        observed[filename] = writes

    for filename, scopes in allowed.items():
        if filename not in workflows:
            findings.add("PERM_POLICY_STALE", filename,
                         "policy allows write permissions for a workflow that no longer exists")
            continue
        for scope in scopes:
            if scope not in observed.get(filename, set()):
                findings.add("PERM_POLICY_STALE", filename,
                             f"policy allows unused write permission {scope!r}")


def check_trust_boundaries(workflows, policy, findings):
    protected_branch = policy["protected_branch"]
    repository_full_name = policy["repository_full_name"]
    for filename, workflow in workflows.items():
        trigger_map = triggers(workflow)
        privileged = "pull_request_target" in trigger_map
        if privileged:
            config = trigger_map.get("pull_request_target")
            branches = config.get("branches") if isinstance(config, dict) else None
            if branches != [protected_branch]:
                findings.add(
                    "TRUST_PRT_SCOPE",
                    filename,
                    f"pull_request_target must be limited to {protected_branch!r}; got {branches!r}",
                )
        for job_id, job in (workflow.get("jobs") or {}).items():
            where = f"{filename}:{job_id}"
            if privileged:
                condition = str(job.get("if") or "")
                expected_guard = f"github.repository == '{repository_full_name}'"
                if expected_guard not in condition:
                    findings.add(
                        "TRUST_PRT_SCOPE",
                        where,
                        f"pull_request_target job must carry repository guard {expected_guard!r}",
                    )
            for step in steps_of(job):
                if not isinstance(step, dict):
                    continue
                uses = step.get("uses") or ""
                if privileged and uses.startswith("actions/checkout@"):
                    findings.add("TRUST_PRT_CHECKOUT", where,
                                 "pull_request_target workflow checks out a ref; fork-controlled "
                                 "code must never run with the privileged token")
                run = step.get("run")
                if isinstance(run, str) and UNTRUSTED_EXPRESSION.search(run):
                    match = UNTRUSTED_EXPRESSION.search(run).group(0)
                    findings.add("TRUST_SHELL_INJECTION", where,
                                 f"`run:` interpolates {match}...; pass it through `env:` instead")
                if uses.startswith("actions/checkout@"):
                    with_block = step.get("with") or {}
                    ref = with_block.get("ref")
                    if isinstance(ref, str) and UNTRUSTED_EXPRESSION.search(ref) and privileged:
                        findings.add("TRUST_PRT_CHECKOUT", where,
                                     f"checkout ref {ref!r} is attacker-controllable")
                    if with_block.get("persist-credentials") is not False:
                        findings.add("TRUST_PERSISTED_CREDENTIALS", where,
                                     "checkout leaves the job token in .git/config; set "
                                     "`persist-credentials: false` unless a later step pushes")


def check_runner_policy(root, workflows, policy, findings):
    """Keep explicit versioned Ubuntu ARM runners aligned to one policy target."""
    spec = policy.get("runner_policy") or {}
    target = spec.get("linux_arm64")
    expected_overrides = spec.get("actionlint_catalog_overrides")
    swift_target = spec.get("swift_codeql")
    compat_target = spec.get("macos_compatibility")
    macos_build = spec.get("macos_build")
    ci_jobs = (workflows.get("ci.yml") or {}).get("jobs") or {}
    release_jobs = (workflows.get("release.yml") or {}).get("jobs") or {}
    if swift_target != "macos-latest" or not isinstance(compat_target, str) or re.fullmatch(r"macos-[0-9]+", compat_target) is None:
        findings.add("RUNNER_POLICY", ".github/hardening-policy.json",
                     "Swift CodeQL must follow the GA channel separately from an explicit consumer floor")
    if (ci_jobs.get("macos-15-compat") or {}).get("runs-on") != compat_target:
        findings.add("RUNNER_POLICY", "ci.yml:macos-15-compat",
                     "consumer compatibility lane must retain its reviewed runner")
    if (not isinstance(macos_build, str) or re.fullmatch(r"xcode-[0-9]+", macos_build) is None
        or (ci_jobs.get("macos-app") or {}).get("runs-on") != macos_build
        or (release_jobs.get("dmg") or {}).get("runs-on") != macos_build):
        findings.add("RUNNER_POLICY", ".github/workflows",
                     "macOS build and release must use the same reviewed Xcode runner")

    if not isinstance(target, str) or re.fullmatch(r"ubuntu-[0-9]+[.][0-9]+-arm", target) is None:
        findings.add(
            "RUNNER_POLICY",
            ".github/hardening-policy.json",
            f"runner_policy.linux_arm64 must be an explicit versioned ARM label, got {target!r}",
        )
        return
    if (
        not isinstance(expected_overrides, list)
        or not expected_overrides
        or any(not isinstance(value, str) or not value for value in expected_overrides)
        or len(set(expected_overrides)) != len(expected_overrides)
    ):
        findings.add(
            "RUNNER_POLICY",
            ".github/hardening-policy.json",
            "runner_policy.actionlint_catalog_overrides must be a non-empty unique string list",
        )
        return

    versioned_arm = re.compile(r"ubuntu-[0-9]+[.][0-9]+-arm")
    observed = []
    for filename, workflow in workflows.items():
        for job_id, job in (workflow.get("jobs") or {}).items():
            labels = []
            runs_on = job.get("runs-on")
            if isinstance(runs_on, str):
                labels.append(runs_on)
            elif isinstance(runs_on, list):
                labels.extend(value for value in runs_on if isinstance(value, str))

            matrix = ((job.get("strategy") or {}).get("matrix") or {})
            include = matrix.get("include") if isinstance(matrix, dict) else None
            if isinstance(include, list):
                for row in include:
                    if isinstance(row, dict) and isinstance(row.get("os"), str):
                        labels.append(row["os"])

            for label in labels:
                if versioned_arm.fullmatch(label) is None:
                    continue
                observed.append((filename, job_id, label))
                if label != target:
                    findings.add(
                        "RUNNER_POLICY",
                        f"{filename}:{job_id}",
                        f"versioned Ubuntu ARM runner {label!r} must match policy target {target!r}",
                    )

    if not observed:
        findings.add(
            "RUNNER_POLICY",
            ".github/workflows",
            f"runner policy target {target!r} is not used by any workflow job or matrix",
        )

    # The central audit consumes the same tracked ownership registry.
    try:
        with open(os.path.join(root, ".github", "dependency-update-policy.json"), encoding="utf-8") as handle:
            entries = json.load(handle)["entries"]
        owners = {entry["id"]: entry for entry in entries}
        linux_owner = owners["github-hosted-linux-arm64"]
        floor_owner = owners["macos-consumer-compatibility-floor"]
        swift_owner = owners["swift-codeql-ga-channel"]
        build_owner = owners["xcode-build-runner"]
        java_owner = owners["android-java-lts-major"]
        resolver = ".github/workflows/java-lts.yml"
        selector = "${{ needs.java-lts.outputs.major }}"
        caller = {"uses": "$/" + resolver, "permissions": {}}
        java_paths = {resolver}
        java_valid = (
            java_owner["source"] == resolver
            and java_owner["strategy"] == "CHANNEL"
            and java_owner["authority"] == "https://api.adoptium.net/v3/info/available_releases"
            and java_owner["provenance"] == {
                "resolver": "adoptium-lts/v1", "resolver_path": resolver}
        )
        for filename, workflow in workflows.items():
            jobs = workflow.get("jobs") or {}
            count = 0
            for job in jobs.values():
                for step in steps_of(job):
                    if not isinstance(step, dict) or not str(step.get("uses", "")).startswith("actions/setup-java@"):
                        continue
                    count += 1
                    inputs = step.get("with") or {}
                    if (inputs.get("java-version") != selector
                            or inputs.get("distribution") != "temurin"
                            or inputs.get("check-latest") is not True
                            or any(key in inputs for key in ("java-version-file", "architecture", "java-package"))
                            or "java-lts" not in needs_of(job)
                            or any("continue-on-error" in item
                                   or re.search(r"(?:always|failure|cancelled)\s*\(", str(item.get("if", "")))
                                   for item in (job, step))):
                        java_valid = False
            calls = [key for key, job in jobs.items()
                     if str(job.get("uses", "")).removeprefix("./").removeprefix("$/") == resolver]
            if count:
                java_paths.add(".github/workflows/" + filename)
                if calls != ["java-lts"] or jobs.get("java-lts") != caller:
                    java_valid = False
            elif calls:
                java_valid = False
        # Real build producers must verify the selected runtime separately
        # and its derived intermediate classfile target without a static override.
        for filename, job_id in (("ci.yml", "android-helper"),
                                 ("codeql.yml", "analyze"),
                                 ("android-cache-seed.yml", "seed")):
            job = (workflows.get(filename, {}).get("jobs") or {}).get(job_id, {})
            checks = [step for step in steps_of(job)
                      if step.get("name") == "Verify Java LTS / Android 17 toolchain"]
            if (len(checks) != 1 or
                    (checks[0].get("env") or {}).get("JAVA_LTS_MAJOR") != selector
                    or checks[0].get("run") not in (
                        "scripts/check-android-toolchain.sh", "bash scripts/check-android-toolchain.sh")):
                java_valid = False
        live_job = (workflows.get("ci.yml", {}).get("jobs") or {}).get("android-helper", {})
        live_steps = [step for step in steps_of(live_job)
                      if step.get("name") == "Verify live local latest LTS selection"]
        if (len(live_steps) != 1 or
                live_steps[0].get("if") != "${{ steps.scope.outputs.docs_only != 'true' }}" or
                "continue-on-error" in live_steps[0] or
                str(live_steps[0].get("run", "")).strip() != (
                    'set -euo pipefail\n'
                    'selected="$(python3 scripts/select-java-lts.py)"\n'
                    '[[ "$selected" == "$(realpath "$JAVA_HOME")" ]]\n'
                    'echo "Live latest LTS patch matches setup-java JDK"')):
            java_valid = False
        fixture_job = (workflows.get("ci.yml", {}).get("jobs") or {}).get("scripts", {})
        fixture_steps = [step for step in steps_of(fixture_job)
                         if step.get("name") == "Latest Java LTS local selection fixtures"]
        if (len(fixture_steps) != 1 or
                fixture_steps[0].get("run") != "python3 scripts/select-java-lts.py --self-test"):
            java_valid = False
        metadata = owners["java-lts-metadata-runner"]
        if (not java_valid or java_paths == {resolver}
                or set(java_owner["source_paths"]) != java_paths
                or len(java_owner["source_paths"]) != len(java_paths)
                or metadata["strategy"] != "CHANNEL"
                or metadata["source"] != resolver or metadata["source_paths"] != [resolver]
                or metadata["provenance"] != {"label": "ubuntu-latest"}):
            findings.add("JAVA_LIFECYCLE", ".github/dependency-update-policy.json",
                         "Java maintenance must use the unique isolated LTS resolver and latest patch")
        if (len(owners) != len(entries)
            or linux_owner["strategy"] != "UPDATE_PR"
            or linux_owner["provenance"]["label"] != target
            or set(linux_owner["source_paths"]) != {".github/workflows/" + filename for filename, _, _ in observed}
            or floor_owner["strategy"] != "REVIEWED_FREEZE"
            or floor_owner["revisit"]["constraint"] != "COMPATIBILITY"
            or floor_owner["source_paths"] != [".github/workflows/ci.yml"]
            or floor_owner["provenance"] != {"label": compat_target, "job": "macos-15-compat"}
            or swift_owner["strategy"] != "CHANNEL"
            or swift_owner["source_paths"] != [".github/workflows/codeql.yml"]
            or swift_owner["provenance"]["selector"] != swift_target
            or build_owner["strategy"] != "UPDATE_PR"
            or build_owner["provenance"]["label"] != macos_build
            or set(build_owner["source_paths"]) != {".github/workflows/ci.yml", ".github/workflows/release.yml"}):
            findings.add("RUNNER_POLICY", ".github/dependency-update-policy.json",
                         "runner ownership must match actual workflows and canonical runner policy")
    except (OSError, ValueError, KeyError, TypeError) as error:
        findings.add("RUNNER_POLICY", ".github/dependency-update-policy.json",
                     f"cannot validate runner ownership: {error}")

    config_path = os.path.join(root, ".github", "actionlint.yaml")
    try:
        actionlint = workflow_yaml.load_file(config_path)
    except (OSError, workflow_yaml.WorkflowYamlError) as error:
        findings.add("RUNNER_POLICY", ".github/actionlint.yaml",
                     f"cannot read actionlint runner catalog overrides: {error}")
        return

    actual_overrides = (
        ((actionlint.get("self-hosted-runner") or {}).get("labels"))
        if isinstance(actionlint, dict)
        else None
    )
    if (
        not isinstance(actual_overrides, list)
        or actual_overrides != expected_overrides
    ):
        findings.add(
            "RUNNER_POLICY",
            ".github/actionlint.yaml",
            f"actionlint catalog overrides {actual_overrides!r} must exactly match policy "
            f"{expected_overrides!r}",
        )


def check_java_lts_resolver(root, findings):
    """Bind the isolated, read-only reusable workflow to EG's reviewed v1 contract."""
    path = ".github/workflows/java-lts.yml"
    try:
        with open(os.path.join(root, path), "rb") as handle:
            raw = handle.read()
        blob = hashlib.sha1(f"blob {len(raw)}\0".encode("ascii") + raw).hexdigest()
    except OSError as error:
        findings.add("JAVA_LIFECYCLE", path, f"cannot read canonical resolver: {error}")
        return
    if blob != "00f2397d37f525d56e73bf16a537f9b6df02af60":
        findings.add("JAVA_LIFECYCLE", path, "canonical Java LTS resolver drift")


def check_hygiene(workflows, findings):
    for filename, workflow in workflows.items():
        # The exact canonical resolver is reusable metadata-only; it has no
        # independent trigger or workflow concurrency. Its job timeout remains required.
        if filename != "java-lts.yml" and "concurrency" not in workflow:
            findings.add("HYGIENE_NO_CONCURRENCY", filename,
                         "workflow does not declare `concurrency:`")
        for job_id, job in (workflow.get("jobs") or {}).items():
            if job == {"uses": "$/.github/workflows/java-lts.yml", "permissions": {}}:
                continue  # exact callee hash and timeout are separately enforced
            if job.get("timeout-minutes") is None:
                findings.add("HYGIENE_NO_TIMEOUT", f"{filename}:{job_id}",
                             "job does not declare `timeout-minutes:`")


def managed_labels(root):
    """Labels the labeler workflows create/maintain, i.e. guaranteed to exist."""
    names = set()
    for filename in ("issue-labeler.yml", "pr-labeler.yml"):
        path = os.path.join(root, ".github", "workflows", filename)
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as handle:
            names.update(LABEL_DEF.findall(handle.read()))
    return names


def check_labels(root, findings):
    managed = managed_labels(root)
    if not managed:
        findings.add("LABEL_NO_MANAGED_SET", ".github/workflows",
                     "no managed label definitions found; label drift cannot be checked")
        return

    labeler_path = os.path.join(root, ".github", "labeler.yml")
    if os.path.exists(labeler_path):
        for key, value in workflow_yaml.load_file(labeler_path).items():
            if not isinstance(value, list):
                continue  # labeler tuning knobs, not label keys
            if key not in managed:
                findings.add("LABEL_UNMANAGED", ".github/labeler.yml",
                             f"path rule applies label {key!r} that no workflow guarantees exists")

    template_dir = os.path.join(root, ".github", "ISSUE_TEMPLATE")
    if os.path.isdir(template_dir):
        for name in sorted(os.listdir(template_dir)):
            path = os.path.join(template_dir, name)
            if not os.path.isfile(path):
                continue
            with open(path, "r", encoding="utf-8") as handle:
                text = handle.read()
            for raw in FRONT_MATTER_LABELS.findall(text):
                raw = raw.strip()
                if raw.startswith("["):
                    raw = raw[1:-1]
                for label in [part.strip().strip("\"'") for part in raw.split(",")]:
                    if label and label not in managed:
                        findings.add("LABEL_UNMANAGED", f".github/ISSUE_TEMPLATE/{name}",
                                     f"issue form applies label {label!r} that no workflow "
                                     f"guarantees exists")

    dependabot_path = os.path.join(root, ".github", "dependabot.yml")
    if os.path.exists(dependabot_path):
        for update in workflow_yaml.load_file(dependabot_path).get("updates") or []:
            for label in update.get("labels") or []:
                if label not in managed:
                    findings.add("LABEL_UNMANAGED", ".github/dependabot.yml",
                                 f"dependabot applies label {label!r} that no workflow "
                                 f"guarantees exists")



def check_issue_labeler_safety(root, workflows, findings):
    workflow = workflows.get("issue-labeler.yml")
    if workflow is None:
        findings.add("LABEL_BACKFILL_POLICY", "issue-labeler.yml",
                     "issue label automation is missing")
        return

    dispatch = triggers(workflow).get("workflow_dispatch")
    inputs = dispatch.get("inputs") if isinstance(dispatch, dict) else None
    if not isinstance(inputs, dict):
        findings.add("LABEL_BACKFILL_POLICY", "issue-labeler.yml",
                     "workflow_dispatch must declare explicit backfill/dry_run inputs")
        return

    backfill = inputs.get("backfill")
    dry_run = inputs.get("dry_run")
    if not isinstance(backfill, dict) or backfill.get("default") is not False:
        findings.add("LABEL_BACKFILL_POLICY", "issue-labeler.yml",
                     "manual backlog mutation must require backfill=true explicitly")
    if not isinstance(dry_run, dict) or dry_run.get("default") is not True:
        findings.add("LABEL_BACKFILL_POLICY", "issue-labeler.yml",
                     "workflow_dispatch dry_run must default to true")

    job = (workflow.get("jobs") or {}).get("classify") or {}
    env = job.get("env") or {}
    if "inputs.dry_run" not in str(env.get("DRY_RUN") or ""):
        findings.add("LABEL_DRYRUN_ENV", "issue-labeler.yml:classify",
                     "DRY_RUN must derive from workflow_dispatch dry_run input")
    if "inputs.backfill" not in str(env.get("BACKFILL") or ""):
        findings.add("LABEL_BACKFILL_ENV", "issue-labeler.yml:classify",
                     "BACKFILL must derive from workflow_dispatch backfill input")

    path = os.path.join(root, ".github", "workflows", "issue-labeler.yml")
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()

    required = {
        "LABEL_DRYRUN_MUTATION": "if (dryRun) return;",
        "LABEL_CATALOG_GUARD": "if (!dryRun) await ensureLabels();",
        "LABEL_BACKFILL_GUARD": 'if (context.eventName === "workflow_dispatch" && backfill)',
        "LABEL_NOOP_NOTICE": "No backlog reconciliation selected; no label or issue mutation performed.",
        "LABEL_CLASSIFIER_MODULE": 'require("./scripts/issue-metadata.cjs")',
        "LABEL_DEFAULT_BRANCH_GUARD": "Mutating backfill must run from",
    }
    for code, fragment in required.items():
        if fragment not in text:
            findings.add(code, "issue-labeler.yml",
                         f"missing fail-safe issue-labeler contract fragment: {fragment}")

    if "issue.body" in text or "const body =" in text:
        findings.add("LABEL_BODY_INFERENCE", "issue-labeler.yml",
                     "issue body text must not be used as authoritative metadata classification input")

def check_codeql_authority(root, workflows, policy, findings):
    """Single pinned CodeQL authority; weekly/manual full coverage, no PR analysis."""
    authority = policy["codeql_authority"]
    has_custom = "codeql.yml" in workflows
    if authority == "custom-workflow" and not has_custom:
        findings.add("CODEQL_AUTHORITY", ".github/workflows",
                     "custom CodeQL authority file is missing")
    if authority == "default-setup" and has_custom:
        findings.add("CODEQL_AUTHORITY", ".github/workflows/codeql.yml",
                     "duplicate custom and default CodeQL authority")
    if authority != "custom-workflow" or not has_custom:
        return

    workflow = workflows["codeql.yml"]
    jobs = workflow.get("jobs") or {}
    where = ".github/workflows/codeql.yml"
    for job_id, job in jobs.items():
        for step in steps_of(job):
            if not isinstance(step, dict):
                continue
            uses = str(step.get("uses") or "")
            if uses.startswith("github/codeql-action/init@"):
                if "tools" in (step.get("with") or {}):
                    findings.add("CODEQL_TOOLS_OVERRIDE", f"codeql.yml:{job_id}",
                                 "pinned CodeQL bundle must not be replaced by custom tools")

    if set(jobs) != {"scan-guard", "java-lts", "analyze"}:
        findings.add("CODEQL_SCOPE_RETIRED", where,
                     "PR scope/classifier and extra CodeQL jobs must stay retired")
    analyze = jobs.get("analyze") or {}
    if (needs_of(analyze) != {"scan-guard", "java-lts"}
        or analyze.get("if") != "needs.scan-guard.outputs.should_scan == 'true'"):
        findings.add("CODEQL_FULL_MATRIX", where,
                     "full matrix must run on explicit dispatch and changed scheduled main SHA")
    if analyze.get("runs-on") != "${{ matrix.os }}":
        findings.add("CODEQL_FULL_MATRIX", where,
                     "matrix runner must not selectively avoid the Swift macOS analysis")
    coverage = policy.get("codeql_coverage") or {}
    if "pr_language_scope" in coverage:
        findings.add("CODEQL_SCOPE_RETIRED", ".github/hardening-policy.json",
                     "obsolete PR classifier must not remain in active CodeQL policy")
    if coverage.get("active_languages") != ["actions", "java-kotlin", "python", "swift"]:
        findings.add("CODEQL_FULL_MATRIX", ".github/hardening-policy.json",
                     "all original four CodeQL languages must remain active")
    matrix = ((analyze.get("strategy") or {}).get("matrix") or {}).get("include") or []
    linux_arm64 = (policy.get("runner_policy") or {}).get("linux_arm64")
    expected_matrix = [
        {"language": "actions", "build-mode": "none", "os": linux_arm64},
        {"language": "java-kotlin", "build-mode": "manual", "os": linux_arm64},
        {"language": "python", "build-mode": "none", "os": linux_arm64},
        {"language": "swift", "build-mode": "autobuild", "os": (policy.get("runner_policy") or {}).get("swift_codeql")},
    ]
    if matrix != expected_matrix or (analyze.get("strategy") or {}).get("fail-fast") is not False:
        findings.add("CODEQL_FULL_MATRIX", where,
                     "all four language, runner, build-mode and no-fail-fast semantics required")
    steps = {s.get("name"): s for s in steps_of(analyze) if isinstance(s, dict)}
    if "Trusted scope skip" in steps or "scope" in jobs:
        findings.add("CODEQL_SCOPE_RETIRED", where, "PR scope skip cannot return")
    for step_name in ("Checkout repository", "Initialize CodeQL", "Perform CodeQL Analysis"):
        step = steps.get(step_name)
        if not isinstance(step, dict) or "if" in step:
            findings.add("CODEQL_FULL_MATRIX", f"codeql.yml:{step_name}",
                         "every full-scan language must initialize, checkout, and analyze")
    for name in ("Set up Java", "Set up Android SDK", "Install Android 17 SDK",
                 "Install native ARM64 Android 37 build tools", "Validate Gradle wrapper",
                 "Build Android helper for CodeQL", "Verify Java LTS / Android 17 toolchain"):
        step = steps.get(name)
        if not isinstance(step, dict) or step.get("if") != "matrix.language == 'java-kotlin'":
            findings.add("CODEQL_FULL_MATRIX", f"codeql.yml:{name}",
                         "Android CodeQL toolchain must remain scoped to Java/Kotlin")
    swift = steps.get("Autobuild Swift sources for CodeQL") or {}
    if (swift.get("if") != "matrix.language == 'swift'"
        or not str(swift.get("uses") or "").startswith("github/codeql-action/autobuild@")):
        findings.add("CODEQL_FULL_MATRIX", "codeql.yml:swift",
                     "full official Swift CodeQL autobuild remains mandatory")


def check_release_codeql_security(root, workflows, policy, findings):
    """Stage B: exact-SHA four-language full scans and release protection."""
    spec = policy.get("release_codeql_security")
    where = ".github/workflows/codeql.yml"
    if (not isinstance(spec, dict)
        or spec.get("workflow") != "codeql.yml"
        or spec.get("scan_events") != ["schedule", "workflow_dispatch"]
        or spec.get("retained_languages") != ["actions", "java-kotlin", "python", "swift"]
        or spec.get("exact_sha_input") != "candidate_sha"
        or spec.get("sarif_retention_days") != 90):
        findings.add("CODEQL_RELEASE_POLICY", ".github/hardening-policy.json",
                     "release security policy must retain full four-language exact-SHA evidence")
    codeql = workflows.get("codeql.yml") or {}
    events = triggers(codeql)
    manual = (events.get("workflow_dispatch") or {}).get("inputs", {})
    candidate = manual.get("candidate_sha") if isinstance(manual, dict) else None
    if (not isinstance(candidate, dict) or candidate.get("required") is not True
        or candidate.get("type") != "string"
        or set(events) != {"schedule", "workflow_dispatch"}):
        findings.add("CODEQL_RELEASE_TRIGGER", where,
                     "only weekly and mandatory exact-SHA manual dispatch allowed in Stage B")
    guard_job = (codeql.get("jobs") or {}).get("scan-guard") or {}
    decide = {v.get("name"): v for v in steps_of(guard_job) if isinstance(v, dict)}.get(
        "Decide whether full CodeQL is required", {})
    decide_run = str(decide.get("run") or "")
    if (guard_job.get("name") != "CodeQL schedule guard"
        or (guard_job.get("outputs") or {}).get("should_scan") != "${{ steps.decide.outputs.should_scan }}"
        or "event=schedule&status=success&branch=main&per_page=100" not in decide_run
        or 'and .head_sha == $sha' not in decide_run
        or "should_scan=false" not in decide_run
        or "should_scan=true" not in decide_run):
        findings.add("CODEQL_SCHEDULE_GUARD", where, "unchanged exact-main SHA guard missing")
    analyze = (codeql.get("jobs") or {}).get("analyze") or {}
    if (needs_of(analyze) != {"scan-guard", "java-lts"}
        or analyze.get("if") != "needs.scan-guard.outputs.should_scan == 'true'"):
        findings.add("CODEQL_SCHEDULE_GUARD", where, "matrix must depend on successful schedule guard")
    steps = {s.get("name"): s for s in steps_of(analyze) if isinstance(s, dict)}
    guard = steps.get("Require exact protected-main source for full CodeQL evidence") or {}
    guard_run = str(guard.get("run") or "")
    if ("if" in guard
        or not all(x in guard_run for x in (
            '[[ "$GITHUB_REF" == "refs/heads/main" ]]',
            'remote_main="$(gh api',
            'compare/${EXPECTED_SHA}...',
            '.merge_base_commit.sha == $sha',
        ))):
        findings.add("CODEQL_RELEASE_SOURCE", where, "exact main source verification missing")
    env = analyze.get("env") or {}
    if env.get("EXPECTED_SHA") != "${{ github.event_name == 'workflow_dispatch' && inputs.candidate_sha || github.sha }}":
        findings.add("CODEQL_RELEASE_SOURCE", where, "wrong expected candidate SHA selection")
    checkout = steps.get("Checkout repository") or {}
    checkout_opts = checkout.get("with") or {}
    if checkout_opts.get("ref") != "${{ env.EXPECTED_SHA }}":
        findings.add("CODEQL_RELEASE_SOURCE", where, "full scan checkout must pin expected exact SHA")
    # A full-history checkout previously timed out for ~20 minutes on macOS.
    # Use a single exact-SHA tree and preserve ancestry proof via the API.
    if (checkout_opts.get("fetch-depth") != 1
        or checkout_opts.get("persist-credentials") is not False):
        findings.add("CODEQL_RELEASE_CHECKOUT", where,
                     "immutable scan checkout must be shallow and credential-free")
    scanned = steps.get("Verify scanned source checkout and ancestry") or {}
    scanned_run = str(scanned.get("run") or "")
    if ("if" in scanned
        or (scanned.get("env") or {}).get("GH_TOKEN") != "${{ github.token }}"
        or not all(x in scanned_run for x in (
            '[[ "$(git rev-parse HEAD)" == "$EXPECTED_SHA" ]]',
            'remote_main="$(gh api',
            'compare/${EXPECTED_SHA}...',
            '.base_commit.sha == $sha',
            '.merge_base_commit.sha == $sha',
        ))):
        findings.add("CODEQL_RELEASE_CHECKOUT", where,
                     "post-checkout exact SHA and protected-main ancestry verification missing")
    operation = steps.get("Perform CodeQL Analysis") or {}
    analysis_options = operation.get("with") or {}
    if (operation.get("id") != "analyze"
        or analysis_options.get("upload") != "${{ github.event_name == 'workflow_dispatch' && 'never' || 'always' }}"
        or analysis_options.get("output") != "${{ runner.temp }}/release-codeql-${{ matrix.language }}"):
        findings.add("CODEQL_RELEASE_SARIF", where, "CodeQL must emit raw SARIF on every full scan")
    artifact = steps.get("Retain exact-main raw CodeQL SARIF") or {}
    opts = artifact.get("with") or {}
    if ("if" in artifact
        or not str(artifact.get("uses") or "").startswith("actions/upload-artifact@")
        or opts.get("name") != "release-codeql-${{ env.EXPECTED_SHA }}-${{ matrix.language }}"
        or opts.get("path") != "${{ steps.analyze.outputs.sarif-output }}"
        or opts.get("if-no-files-found") != "error"
        or opts.get("retention-days") != 90):
        findings.add("CODEQL_RELEASE_SARIF", where, "raw per-language SARIF artifact retention drift")
    manifest = steps.get("Retain source identity manifest") or {}
    manifest_opts = manifest.get("with") or {}
    if (manifest_opts.get("name") != "release-codeql-source-${{ env.EXPECTED_SHA }}-${{ matrix.language }}"
        or manifest_opts.get("retention-days") != 90
        or "Record exact source identity" not in steps):
        findings.add("CODEQL_RELEASE_SOURCE", where, "source identity manifest must be retained")
    verdict = steps.get("Reject invalid or High/Critical exact-main SARIF") or {}
    verdict_run = str(verdict.get("run") or "")
    if ("if" in verdict
        or "python3 scripts/release_codeql_verdict.py" not in verdict_run
        or '.merge_base_commit.sha == $sha' not in verdict_run):
        findings.add("CODEQL_RELEASE_VERDICT", where, "full scan must fail closed on SARIF and main drift")
    release_jobs = (workflows.get("release.yml") or {}).get("jobs") or {}
    preflight = release_jobs.get("codeql-preflight") or {}
    publisher = release_jobs.get("dmg") or {}
    if (spec.get("scanner_job") != "codeql-preflight"
        or spec.get("publisher_job") != "dmg"
        or spec.get("trusted_verifier_ref") != "main"):
        findings.add("CODEQL_RELEASE_POLICY", ".github/hardening-policy.json",
                     "release scanner/publisher trust-boundary policy drift")

    preflight_steps = steps_of(preflight)
    pn = {step.get("name"): (i, step) for i, step in enumerate(preflight_steps)
          if isinstance(step, dict)}
    required_preflight = (
        "Validate release tag input",
        "Resolve immutable release source",
        "Classify existing release recovery",
        "Checkout trusted release verifier",
        "Verify trusted release verifier ancestry",
        "Verify exact-tag CodeQL before first GitHub Release publication",
    )
    if any(name not in pn for name in required_preflight):
        findings.add("RELEASE_CODEQL_ORDER", "release.yml:codeql-preflight",
                     "trusted source, recovery classification, verifier checkout or CodeQL gate missing")
    else:
        vi = pn["Validate release tag input"][0]
        si, source_step = pn["Resolve immutable release source"]
        ri, state_step = pn["Classify existing release recovery"]
        ci, checkout_step = pn["Checkout trusted release verifier"]
        ai, ancestry_step = pn["Verify trusted release verifier ancestry"]
        gi, gate_step = pn["Verify exact-tag CodeQL before first GitHub Release publication"]
        if not (vi < si < ri < ci < ai < gi):
            findings.add("RELEASE_CODEQL_ORDER", "release.yml:codeql-preflight",
                         "source trust and CodeQL gate order drifted")
        source_run = str(source_step.get("run") or "")
        state_run = str(state_step.get("run") or "")
        gate_run = str(gate_step.get("run") or "")
        checkout_with = checkout_step.get("with") or {}
        if (source_step.get("id") != "source"
            or 'compare/${tag_commit}...${remote_main}' not in source_run
            or '.merge_base_commit.sha == $sha' not in source_run
            or "mode=new" not in state_run or "mode=recovery" not in state_run
            or checkout_step.get("if") != "steps.release_state.outputs.mode == 'new'"
            or checkout_with.get("ref") != "main"
            or checkout_with.get("persist-credentials") is not False
            or ancestry_step.get("if") != "steps.release_state.outputs.mode == 'new'"
            or "git merge-base --is-ancestor" not in str(ancestry_step.get("run") or "")
            or gate_step.get("if") != "steps.release_state.outputs.mode == 'new'"
            or "scripts/release_codeql_gate.py" not in gate_run
            or "--candidate-sha" not in gate_run):
            findings.add("RELEASE_CODEQL_GATE", "release.yml:codeql-preflight",
                         "trusted-main release preflight or first-publication gate drift")

    preflight_permissions = preflight.get("permissions") or {}
    if (preflight_permissions.get("actions") != "write"
        or preflight_permissions.get("contents") != "read"
        or any(scope not in {"actions", "contents"} for scope in preflight_permissions)):
        findings.add("RELEASE_CODEQL_PRIVILEGE", "release.yml:codeql-preflight",
                     "scanner dispatch must have only actions:write + contents:read")
    outputs = preflight.get("outputs") or {}
    if (outputs.get("source_commit") != "${{ steps.source.outputs.commit }}"
        or outputs.get("release_mode") != "${{ steps.release_state.outputs.mode }}"):
        findings.add("RELEASE_CODEQL_GATE", "release.yml:codeql-preflight",
                     "preflight source/recovery outputs drifted")

    publisher_permissions = publisher.get("permissions") or {}
    if (publisher.get("needs") != "codeql-preflight"
        or publisher_permissions.get("actions") not in (None, "read")
        or publisher_permissions.get("contents") != "write"
        or publisher_permissions.get("id-token") != "write"
        or publisher_permissions.get("attestations") != "write"):
        findings.add("RELEASE_CODEQL_PRIVILEGE", "release.yml:dmg",
                     "publisher must depend on preflight and must not retain actions:write")

    publisher_steps = steps_of(publisher)
    dn = {step.get("name"): (i, step) for i, step in enumerate(publisher_steps)
          if isinstance(step, dict)}
    source = dn.get("Verify checked-out tag identity")
    build = dn.get("Build DMG")
    publish = dn.get("Create or refresh GitHub Release")
    if not all((source, build, publish)):
        findings.add("RELEASE_CODEQL_ORDER", "release.yml:dmg",
                     "publisher source verification, build or mutation step missing")
    else:
        pi, publish_step = publish
        if not (source[0] < build[0] < pi):
            findings.add("RELEASE_CODEQL_ORDER", "release.yml:dmg",
                         "verified source/build must precede publication")
        source_run = str(source[1].get("run") or "")
        pub_run = str(publish_step.get("run") or "")
        publish_env = publish_step.get("env") or {}
        if ('test "$head_commit" = "$SOURCE_COMMIT"' not in source_run
            or publish_env.get("SOURCE_COMMIT")
               != "${{ needs.codeql-preflight.outputs.source_commit }}"
            or publish_env.get("RELEASE_MODE")
               != "${{ needs.codeql-preflight.outputs.release_mode }}"
            or "new:HTTP*" not in pub_run or "recovery:HTTP*" not in pub_run
            or 'live_tag_commit="$(gh api' not in pub_run
            or '[[ "$live_tag_commit" == "$SOURCE_COMMIT" ]]' not in pub_run):
            findings.add("RELEASE_CODEQL_GATE", "release.yml:dmg",
                         "fail-closed source/recovery publication fence drift")

    # Exact-SHA Ready-for-review Fast reuse is safe for a packaged consumer
    # only when both the native producer and macOS 15 smoke previously passed.
    ci_jobs = (workflows.get("ci.yml") or {}).get("jobs") or {}
    macos = ci_jobs.get("macos-app") or {}
    compat = ci_jobs.get("macos-15-compat") or {}
    native_steps = {v.get("name"): v for v in steps_of(macos) if isinstance(v, dict)}
    fast = native_steps.get("Reuse exact-SHA Fast evidence") or {}
    fast_run = str(fast.get("run") or "")
    if ((macos.get("outputs") or {}).get("reused_compat") != "${{ steps.fast-evidence.outputs.reuse }}"
        or 'EXPECTED_JOB="macOS 15 Packaged App Compatibility"' not in fast_run
        or 'cat "$compat_output" >> "$GITHUB_OUTPUT"' not in fast_run):
        findings.add("CI_FAST_COMPAT_REUSE", "ci.yml:macos-app",
                     "native Fast reuse must also verify exact-SHA macOS 15 consumer evidence")
    consumer_steps = {v.get("name"): v for v in steps_of(compat) if isinstance(v, dict)}
    for name in ("Download macOS 27 packaged candidate", "Extract packaged candidate",
                 "Launch Xcode 27 packaged app on macOS 15"):
        step = consumer_steps.get(name) or {}
        if (step.get("if") != "${{ needs.macos-app.outputs.docs_only != 'true' && needs.macos-app.outputs.reused_compat != 'true' }}"):
            findings.add("CI_FAST_COMPAT_REUSE", "ci.yml:macos-15-compat",
                         "packaged consumer must not download omitted reused producer artifact")

    scripts = (workflows.get("ci.yml") or {}).get("jobs", {}).get("scripts") or {}
    commands = {str(s.get("run") or "").strip() for s in steps_of(scripts) if isinstance(s, dict)}
    for cmd in ("python3 scripts/release_codeql_verdict.py --self-test",
                "python3 scripts/release_codeql_gate.py --self-test"):
        if cmd not in commands:
            findings.add("RELEASE_CODEQL_TESTS", "ci.yml:scripts", f"missing required offline negative fixture: {cmd}")


MANUAL_LIVE_READBACKS = {
    "codeql",
    "actions/permissions",
    "actions/permissions/workflow",
    "rulesets/branch/bypass_actors",
    "rulesets/tag/bypass_actors",
}


def check_manual_live_readback_policy(policy, findings):
    configured = policy.get("manual_live_readbacks")
    if not isinstance(configured, dict):
        findings.add(
            "LIVE_READBACK_POLICY",
            ".github/hardening-policy.json",
            "manual_live_readbacks must be an object naming every admin-only readback",
        )
        return

    actual = set(configured)
    missing = MANUAL_LIVE_READBACKS - actual
    unexpected = actual - MANUAL_LIVE_READBACKS
    if missing or unexpected:
        findings.add(
            "LIVE_READBACK_POLICY",
            ".github/hardening-policy.json",
            f"manual live-readback inventory drifted; missing={sorted(missing)}, "
            f"unexpected={sorted(unexpected)}",
        )

    for name, reason in configured.items():
        if not isinstance(reason, str) or not reason.strip():
            findings.add(
                "LIVE_READBACK_POLICY",
                ".github/hardening-policy.json",
                f"manual live readback {name!r} requires a non-empty rationale",
            )


def check_release_provenance(root, workflows, policy, findings):
    expected = policy.get("release_provenance")
    if not expected:
        return

    filename = expected.get("workflow")
    workflow = workflows.get(filename)
    if workflow is None:
        findings.add("RELEASE_PROVENANCE", filename or "<missing>",
                     "release provenance policy names a missing workflow")
        return

    jobs = workflow.get("jobs") or {}
    job = jobs.get(expected.get("job", "dmg"))
    if job is None:
        findings.add("RELEASE_PROVENANCE", filename,
                     "release provenance requires the canonical dmg job")
        return

    permissions = job.get("permissions") or {}
    for scope in ("contents", "id-token", "attestations"):
        if permissions.get(scope) != "write":
            findings.add("RELEASE_ATTESTATION_PERMISSION", filename,
                         f"release job must grant job-local {scope}: write")

    path = os.path.join(root, ".github", "workflows", filename)
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()

    ref_fragments = [
        'expected_ref="refs/tags/${RELEASE_TAG}"',
        'test "${GITHUB_REF}" = "${expected_ref}"',
        'gh workflow run release.yml --ref ${RELEASE_TAG} -f tag=${RELEASE_TAG}',
    ]
    for fragment in ref_fragments:
        if fragment not in text:
            findings.add("RELEASE_REF_GUARD", filename,
                         f"exact-tag recovery provenance guard is missing: {fragment}")

    expected_action = expected.get("attestation_action")
    attestation_fragments = [
        "Attest verified DMG build provenance",
        expected_action,
        "subject-path: ${{ steps.artifact.outputs.dmg }}",
    ]
    for fragment in attestation_fragments:
        if not fragment or fragment not in text:
            findings.add("RELEASE_ATTESTATION", filename,
                         f"release attestation contract is missing: {fragment}")

    attest_steps = [
        step for step in steps_of(job)
        if isinstance(step, dict) and step.get("name") == "Attest verified DMG build provenance"
    ]
    if len(attest_steps) != 1:
        findings.add("RELEASE_ATTESTATION", filename,
                     f"expected exactly one build-provenance attestation step, got {len(attest_steps)}")
    else:
        attest_step = attest_steps[0]
        if attest_step.get("uses") != expected_action:
            findings.add("RELEASE_ATTESTATION", filename,
                         f"attestation action drifted to {attest_step.get('uses')!r}")
        inputs = attest_step.get("with") or {}
        if inputs.get("subject-path") != "${{ steps.artifact.outputs.dmg }}":
            findings.add("RELEASE_ATTESTATION", filename,
                         "attestation subject must be the exact verified DMG output")
        # actions/attest defaults to SLSA build provenance only when no SBOM or
        # custom-predicate inputs are supplied. Pin that semantic mode, not just
        # the action SHA/name, so a future edit cannot silently change the claim.
        forbidden = {
            key for key in ("sbom-path", "predicate-type", "predicate", "predicate-path")
            if key in inputs
        }
        if forbidden:
            findings.add("RELEASE_ATTESTATION_MODE", filename,
                         "DMG attestation must remain default SLSA build provenance; "
                         f"found alternate predicate inputs: {sorted(forbidden)}")
        if inputs.get("push-to-registry") not in (None, False, "false"):
            findings.add("RELEASE_ATTESTATION_MODE", filename,
                         "file DMG provenance must not use registry-push attestation mode")

    verify_pos = text.find("Verify version, signature, and DMG integrity")
    attest_pos = text.find("Attest verified DMG build provenance")
    publish_pos = text.find("Create or refresh GitHub Release")
    if min(verify_pos, attest_pos, publish_pos) < 0 or not (verify_pos < attest_pos < publish_pos):
        findings.add("RELEASE_ATTESTATION_ORDER", filename,
                     "artifact verification must precede attestation, and attestation must precede release mutation")

def check_hardening_audit_lifecycle(root, workflows, findings):
    workflow = workflows.get("hardening-audit.yml")
    if workflow is None:
        findings.add("AUDIT_RECOVERY", "hardening-audit.yml", "missing hardening audit workflow")
        return

    report = (workflow.get("jobs") or {}).get("report")
    if report is None:
        findings.add("AUDIT_RECOVERY", "hardening-audit.yml:report", "missing report job")
        return

    if str(report.get("if") or "").strip() != "always()":
        findings.add(
            "AUDIT_RECOVERY",
            "hardening-audit.yml:report",
            "report job must run on both drift and recovery",
        )

    permissions = report.get("permissions") or {}
    if permissions.get("issues") != "write":
        findings.add(
            "AUDIT_RECOVERY",
            "hardening-audit.yml:report",
            "recovery reporter must isolate issues: write at job scope",
        )

    path = os.path.join(root, ".github", "workflows", "hardening-audit.yml")
    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    required = (
        "DETECT_RESULT: ${{ needs.detect.result }}",
        "if (process.env.DETECT_RESULT === 'success')",
        "Hardening audit recovered",
        "state: 'closed'",
    )
    for fragment in required:
        if fragment not in text:
            findings.add(
                "AUDIT_RECOVERY",
                "hardening-audit.yml:report",
                f"owned-issue recovery contract missing: {fragment}",
            )


def gh_api(path, findings, where, manual=False, *, paginate=False):
    def unreadable(message):
        if manual:
            findings.manual_unverified(where, message)
        else:
            findings.skip(where, message)

    command = ["gh", "api", path]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError) as error:
        unreadable(f"live readback unavailable: {error}")
        return None
    if completed.returncode != 0:
        unreadable(f"live readback failed ({completed.stderr.strip()[:200]})")
        return None
    try:
        payload = json.loads(completed.stdout)
    except json.JSONDecodeError:
        findings.add("LIVE_READBACK_MALFORMED", where, "successful readback returned invalid JSON")
        return None
    # A successful response with invalid data is not an unreadable admin
    # control. It must fail even when manual or live-skip coverage is allowed.
    if paginate:
        if (not isinstance(payload, list) or not payload or
                any(not isinstance(page, list) for page in payload)):
            findings.add("LIVE_READBACK_MALFORMED", where, "expected paginated JSON arrays")
            return None
        return [entry for page in payload for entry in page]
    if not isinstance(payload, dict):
        findings.add("LIVE_READBACK_MALFORMED", where, "expected a JSON object")
        return None
    return payload


def check_live(repo, policy, findings):
    manual = set((policy.get("manual_live_readbacks") or {}).keys())
    rulesets = gh_api(f"repos/{repo}/rulesets", findings, "rulesets", paginate=True)
    if rulesets is not None:
        for target in ("branch", "tag"):
            summary = _select_ruleset(rulesets, target, policy, findings)
            if summary is not None:
                _check_live_ruleset(repo, summary, target, policy, findings)

    default_setup = gh_api(
        f"repos/{repo}/code-scanning/default-setup",
        findings,
        "codeql",
        manual="codeql" in manual,
    )
    if default_setup is not None:
        state = default_setup.get("state")
        authority = policy["codeql_authority"]
        if authority == "custom-workflow" and state != "not-configured":
            findings.add("CODEQL_DUPLICATE_AUTHORITY", "code-scanning/default-setup",
                         f"default setup is {state!r} while the custom workflow is the declared "
                         f"authority; both would analyse the same code")
        if authority == "default-setup" and state != "configured":
            findings.add("CODEQL_AUTHORITY", "code-scanning/default-setup",
                         f"default setup is {state!r} but policy names it the authority")

    actions = gh_api(
        f"repos/{repo}/actions/permissions",
        findings,
        "actions/permissions",
        manual="actions/permissions" in manual,
    )
    expected = policy["actions_policy"]
    if actions is not None and (type(actions.get("sha_pinning_required")) is not bool or
                                actions["sha_pinning_required"] != expected["sha_pinning_required"]):
        findings.add("ACTIONS_POLICY_DRIFT", "actions/permissions",
                     f"sha_pinning_required={actions.get('sha_pinning_required')}, "
                     f"expected {expected['sha_pinning_required']}")

    workflow_permissions = gh_api(
        f"repos/{repo}/actions/permissions/workflow",
        findings,
        "actions/permissions/workflow",
        manual="actions/permissions/workflow" in manual,
    )
    if workflow_permissions is not None:
        for key in ("default_workflow_permissions", "can_approve_pull_request_reviews"):
            if (type(workflow_permissions.get(key)) is not type(expected[key]) or
                    workflow_permissions[key] != expected[key]):
                findings.add("ACTIONS_POLICY_DRIFT", "actions/permissions/workflow",
                             f"{key}={workflow_permissions.get(key)}, expected {expected[key]}")


def _select_ruleset(rulesets, target, policy, findings):
    expected = policy[f"{target}_ruleset"]
    # GitHub repository ruleset target kinds: branch, tag and push.
    # A well-formed unrelated push ruleset is not a branch/tag candidate.
    if not isinstance(rulesets, list) or any(
            not isinstance(item, dict) or
            item.get("target") not in ("branch", "tag", "push") or
            type(item.get("id")) is not int or item["id"] <= 0 or
            not isinstance(item.get("name"), str) or not item["name"].strip()
            for item in rulesets):
        findings.add("RULESET_DRIFT", "rulesets", "malformed ruleset inventory")
        return None
    if len({item["id"] for item in rulesets}) != len(rulesets):
        findings.add("RULESET_DRIFT", "rulesets", "duplicate ruleset identity")
        return None
    candidates = [item for item in rulesets if item["target"] == target]
    if len(candidates) != 1:
        findings.add("RULESET_MISSING" if not candidates else "RULESET_DRIFT",
                     "rulesets", f"expected exactly one {target} ruleset")
        return None
    summary = candidates[0]
    if summary["name"] != expected["name"]:
        findings.add("RULESET_DRIFT", "rulesets", f"{target} ruleset identity drift")
        return None
    return summary


_REVIEW_FIELDS = {
    "required_approving_review_count": int,
    "dismiss_stale_reviews_on_push": bool,
    "required_reviewers": list,
    "require_code_owner_review": bool,
    "require_last_push_approval": bool,
    "required_review_thread_resolution": bool,
    "require_extra_approval_for_unattributed_changes": bool,
    "allowed_merge_methods": list,
}
_STATUS_FIELDS = {
    "strict_required_status_checks_policy": bool,
    "do_not_enforce_on_create": bool,
}


def check_ruleset_policy(policy, findings):
    where = ".github/hardening-policy.json"
    for target in ("branch", "tag"):
        expected = policy.get(f"{target}_ruleset")
        if not isinstance(expected, dict):
            findings.add("RULESET_POLICY", where, f"missing {target} ruleset policy")
            continue
        if (not isinstance(expected.get("name"), str) or not expected["name"] or
                expected.get("enforcement") != "active" or
                expected.get("allow_bypass_actors") is not False):
            findings.add("RULESET_POLICY", where, f"invalid {target} ruleset identity/protection")
        types = expected.get("required_rule_types")
        if (not isinstance(types, list) or not types or
                any(not isinstance(item, str) or not item for item in types) or
                len(set(types)) != len(types)):
            findings.add("RULESET_POLICY", where, f"invalid {target} required rules")
        if target == "branch":
            for field, kind in {**_REVIEW_FIELDS, **_STATUS_FIELDS}.items():
                if type(expected.get(field)) is not kind:
                    findings.add("RULESET_POLICY", where, f"missing/malformed {field}")
            if (expected.get("allowed_merge_methods") != ["squash"] or
                    expected.get("required_review_thread_resolution") is not True or
                    expected.get("require_extra_approval_for_unattributed_changes") is not True):
                findings.add("RULESET_POLICY", where, "required merge/review protections drifted")
    required = policy.get("required_status_checks")
    if not isinstance(required, list) or not required or any(
            not isinstance(entry, dict) or
            not isinstance(entry.get("context"), str) or not entry["context"] or
            type(entry.get("integration_id")) is not int or entry["integration_id"] <= 0
            for entry in required):
        findings.add("RULESET_POLICY", where, "required check producer must be explicit")
    elif len({entry["context"] for entry in required}) != len(required):
        findings.add("RULESET_POLICY", where, "duplicate required check contexts")


def _check_live_ruleset(repo, summary, target, policy, findings):
    ruleset = gh_api(f"repos/{repo}/rulesets/{summary['id']}", findings, f"rulesets/{target}")
    if ruleset is None:
        return
    where = f"ruleset {summary['id']}"
    _evaluate_ruleset(ruleset, summary, target, policy, findings, where)


def _evaluate_ruleset(ruleset, summary, target, policy, findings, where):
    expected = policy[f"{target}_ruleset"]

    def drift(message):
        findings.add("RULESET_DRIFT", where, message)

    if not isinstance(ruleset, dict):
        drift("malformed ruleset detail")
        return
    identity = {
        "id": summary["id"],
        "name": expected["name"],
        "target": target,
        "source_type": "Repository",
        "source": policy["repository_full_name"],
        "enforcement": expected["enforcement"],
    }
    for field, value in identity.items():
        if type(ruleset.get(field)) is not type(value) or ruleset[field] != value:
            drift(f"ruleset {field} drift")
    if "bypass_actors" not in ruleset:
        control = f"rulesets/{target}/bypass_actors"
        if control in policy["manual_live_readbacks"]:
            findings.manual_unverified(control, "bypass_actors omitted; retain administrative readback proof")
        else:
            drift("bypass_actors omitted without manual coverage")
    elif ruleset["bypass_actors"] != []:
        findings.add("RULESET_BYPASS", where, "nonempty or malformed bypass_actors")

    ref = (f"refs/heads/{policy['protected_branch']}" if target == "branch"
           else expected["ref_pattern"])
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    if (not isinstance(ref_name, dict) or ref_name.get("include") != [ref] or
            ref_name.get("exclude") != []):
        drift("exact ref scope drift or missing include/exclude")

    observed = ruleset.get("rules")
    if not isinstance(observed, list) or any(
            not isinstance(rule, dict) or not isinstance(rule.get("type"), str)
            for rule in observed):
        drift("malformed rules")
        return
    rules = {rule["type"]: rule for rule in observed}
    if len(rules) != len(observed):
        drift("duplicate rule types")
    if set(rules) != set(expected["required_rule_types"]):
        drift("required rule inventory drift")
    if target != "branch":
        return

    def compare_fields(rule_type, fields):
        params = rules.get(rule_type, {}).get("parameters")
        if not isinstance(params, dict):
            drift(f"{rule_type} parameters missing or malformed")
            return None
        for field, kind in fields.items():
            if (type(expected.get(field)) is not kind or
                    type(params.get(field)) is not kind or params[field] != expected[field]):
                drift(f"{rule_type}.{field} drift or missing field")
        return params

    compare_fields("pull_request", _REVIEW_FIELDS)
    status = compare_fields("required_status_checks", _STATUS_FIELDS)
    if status is None:
        return
    live = status.get("required_status_checks")
    if not isinstance(live, list) or any(
            not isinstance(entry, dict) or not isinstance(entry.get("context"), str)
            or not entry["context"] for entry in live):
        drift("required checks missing or malformed")
        return
    declared = {entry["context"]: entry["integration_id"]
                for entry in policy["required_status_checks"]}
    actual = {entry["context"]: entry.get("integration_id") for entry in live}
    if len(actual) != len(live):
        drift("duplicate required check context")
    for context in sorted(declared.keys() - actual.keys()):
        findings.add("RULESET_CHECK_MISSING", where, f"required context {context!r} absent")
    for context in sorted(actual.keys() - declared.keys()):
        findings.add("RULESET_CHECK_STALE", where, f"unexpected required context {context!r}")
    for context in declared.keys() & actual.keys():
        if type(actual[context]) is not int or actual[context] != declared[context]:
            drift(f"required check {context!r} integration_id drift or missing binding")



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))
    parser.add_argument("--live", action="store_true",
                        help="also read the live GitHub configuration through `gh`")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY",
                                                         "luceat-lux-vestra/crossinput"))
    parser.add_argument("--allow-live-skip", action="store_true",
                        help="treat unreachable live readbacks as reported-but-non-fatal")
    args = parser.parse_args()

    policy_path = os.path.join(args.root, ".github", "hardening-policy.json")
    try:
        with open(policy_path, "r", encoding="utf-8") as handle:
            policy = json.load(handle)
    except (OSError, json.JSONDecodeError) as error:
        print(f"AUDIT ABORTED: cannot read {policy_path}: {error}", file=sys.stderr)
        return 2

    workflows = load_workflows(args.root)
    findings = Findings()

    check_workflow_lifecycle(args.root, findings)
    check_required_gates(workflows, policy, findings)
    check_staged_gates(workflows, policy, findings)
    check_docs_only_fast_path(workflows, findings)
    check_action_pins(workflows, findings)
    check_permissions(workflows, policy, findings)
    check_trust_boundaries(workflows, policy, findings)
    check_runner_policy(args.root, workflows, policy, findings)
    check_java_lts_resolver(args.root, findings)
    check_hygiene(workflows, findings)
    check_labels(args.root, findings)
    check_issue_labeler_safety(args.root, workflows, findings)
    check_codeql_authority(args.root, workflows, policy, findings)
    check_codeql_pr_runtime_contract(workflows, findings)
    check_android_seed_contract(workflows, findings)
    check_android_dependency_submission_contract(workflows, findings)
    check_manual_live_readback_policy(policy, findings)
    check_ruleset_policy(policy, findings)
    check_hardening_audit_lifecycle(args.root, workflows, findings)
    check_release_provenance(args.root, workflows, policy, findings)
    check_release_codeql_security(args.root, workflows, policy, findings)
    if args.live and not findings.fatal:
        if args.repo != policy.get("repository_full_name"):
            findings.add("RULESET_POLICY", "repository", "live repository differs from policy owner")
        else:
            check_live(args.repo, policy, findings)

    if not findings.items:
        print(f"hardening policy OK: {len(workflows)} workflow(s), "
              f"{len(policy['required_status_checks'])} required context(s)")
        return 0

    for code, where, message in findings.items:
        print(f"{code}: {where}: {message}")

    skipped = sum(1 for code, _, _ in findings.items if code == "SKIPPED")
    manual = sum(1 for code, _, _ in findings.items if code == "MANUAL_UNVERIFIED")
    if findings.fatal:
        print(
            f"\n{len(findings.fatal)} hardening finding(s), "
            f"{skipped} unexpected skipped readback(s), "
            f"{manual} manual-unverified readback(s)",
            file=sys.stderr,
        )
        return 1
    if skipped and not args.allow_live_skip:
        print(f"\n{skipped} unexpected live readback(s) could not be performed", file=sys.stderr)
        return 1
    if manual:
        print(
            f"\n{manual} admin-only live readback(s) remain MANUAL_UNVERIFIED; "
            "this run does not claim those controls as live-proven."
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
