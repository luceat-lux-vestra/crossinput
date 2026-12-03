# Crash-Recoverable Agent Work

This document defines repository-operation recovery after an agent session, connection, harness, or process interruption in `luceat-lux-vestra/crossinput`.

[EG-AI-001](agent-execution-policy.md) owns generic execution and CI observation; this document owns durable recovery. CrossInput's accepted ADRs, [device operating boundaries](device-agent-policy.md), protocol, testing, hardening and release policies own their specific gates.

## Authority

For execution recovery, distinguish normative authority from descriptive facts.
User authorization, applicable repository policy and enforceable obligations
bound permitted actions; live GitHub state establishes what actually happened.
Neither can substitute for the other. For descriptive recovery, prefer current
GitHub execution state over the owning Issue checkpoint, portfolio/project
metadata, and session/conversation memory, in that order. Reconcile apparent
conflicts before dependent mutation.

GitHub is authoritative for Issues, refs, commit SHAs, pull requests, checks/workflows, reviews/threads, merge state, and default branches. Portfolio rows and checkpoints are coordination hints, not substitutes for fresh target-repository reads.

## Durable checkpoint

For recoverable work, maintain one mutable owning-Issue comment marked:

```text
<!-- agent-resume-checkpoint:v1 -->
```

Use the following semantic fields for each work item. Markdown or structured
YAML is acceptable if the same information is explicit and unambiguous;
when a repository has a machine consumer, use its documented encoding. This
YAML is illustrative, not a second mandatory serialization format:

```yaml
schema: agent-resume/v1
repository: luceat-lux-vestra/crossinput
work_item: <issue-number>
work_unit: <stable-logical-id>
phase: <current lifecycle phase or documented repository-specific extension>
status: <current work state and per-obligation evidence judgments>
completed: <concise verified outcomes or links>
blockers: <specific outstanding obligations and owners, or none>
branch: <branch-or-null>
pr: <pr-number-or-null>
expected:
  branch_head: <sha-or-null>
  pr_head: <sha-or-null>
  base: <actual target branch or null>
  base_head: <observed base SHA or null>
last_verified:
  at: <timestamp>
  authority: github
next_safe_work_unit: <scope, evidence obligations and stop condition>
last_mutation:
  kind: <operation-or-none>
  outcome: verified | unknown | none
stop_condition: <governance-policy stop condition>
```

The semantic minimum is owner/work item, current unit/phase, relevant refs and
exact provenance, verified outcomes, present evidence status/blockers, last
mutation and authoritative read-back when relevant, next safe unit and STOP
condition. Use `PASS`, `FAIL`, `PENDING`, `UNVERIFIED`, `BLOCKED`, `NOT STARTED`
per obligation; `N/A` requires explicit scoped justification and is not PASS.
Use EG-AI-001's distinct adoption lifecycle for rollout reporting. A local
work item without GitHub uses the same semantic minimum in its durable local
authority, with nonapplicable GitHub fields omitted or null.

Do not commit the mutable checkpoint into a production branch. The checkpoint may summarize the **current** CI or portfolio judgment needed to resume safely, but it is never an authoritative mirror of those systems. Fresh-read GitHub and relevant local authorities before any decision that depends on them.

Checkpoint updates must not move the production PR HEAD. Deliberately stale checkpoints are test-only.

Do not intentionally leave checkpoints stale during normal work. Staleness is a recovery condition caused by interruption, lost response, concurrent movement, or failed checkpoint write.

### Rolling-checkpoint comment discipline

For each persistent owning work item, maintain **one canonical mutable rolling-checkpoint comment** when durable recovery is required, across all its work units. The marker `<!-- agent-resume-checkpoint:v1 -->` identifies that canonical comment.

The rolling checkpoint is a **latest-state snapshot, not an append-only log**.
Each edit replaces obsolete or superseded state. Keep completed work only as
concise results needed to understand the current situation; keep the current
state, blockers, next safe work unit, and stop condition. Do not retain old
`Step N`, prior CI snapshots, superseded HEAD states, or turn-by-turn progress
merely for chronology. Use Git commits, PR history, Issue events, review records,
and other independently durable evidence for history.

Before writing any checkpoint or progress status to an Issue:

1. fresh-read the Issue comments;
2. locate the canonical marker or reconcile an existing unmarked checkpoint for the same owning work item into the single canonical record;
3. if exactly one canonical checkpoint exists, **edit that comment in place**;
4. if none exists, create exactly one marked checkpoint only when the work unit actually needs a durable resume record;
5. if multiple checkpoint comments already exist, **do not create another**. Reconcile the existing duplicates first and select one canonical mutable checkpoint.

The following are checkpoint state and **must not create a new top-level Issue comment**: session/turn handoff, plan/status snapshot, phase change, candidate HEAD, CI progress/result summary, next safe work unit, merge-readiness state, housekeeping status, or any `Durable checkpoint` / `Rolling Checkpoint` equivalent. Update the canonical rolling checkpoint instead, replacing stale content rather than appending another historical section.

A new top-level comment is allowed only when it is **not checkpoint state** and has independent durable value, such as a user/human decision, review discussion, immutable external evidence that must retain its own permalink, or a repository-specific record explicitly required by policy. Never delete or rewrite user-authored comments, human decisions, review discussion, or immutable evidence merely to enforce the rolling-checkpoint rule.

Checkpoint scope follows work ownership: keep volatile execution state on the owning Issue. Parent/portfolio/tracker Issues may link or summarize the owning work item, but must not receive duplicate long-form checkpoint snapshots for the same state.

This rule is session-independent. A new chat, agent process, reconnect, resume, or model invocation does **not** justify a new checkpoint comment. Reuse the existing canonical comment ID across sessions and work units until the owning work item is done.

Use one designated writer. Where supported, use a lock/lease or version-checked atomic update and confirm the prior revision. On concurrent or uncertain writes, reread authority, reconcile and STOP; never use last-writer-wins or create a duplicate marker to bypass a conflict.

## Resume protocol

Before mutation:

```text
read repository-local policy
-> discover open production PRs
-> identify owning Issue/checkpoint
-> fresh-read target branch/PR/HEAD/base
-> read checks/reviews when decision-relevant
-> compare checkpoint/portfolio hints with GitHub
-> classify
-> derive exactly one safe next work unit and its stop condition
```

Classify as `MATCH`, `CHECKPOINT_STALE_BUT_RECONCILABLE`, `EXTERNAL_STATE_MISSING_RETRYABLE`, `CONFLICT`, or `UNKNOWN`.

Material `UNKNOWN`, `UNVERIFIED` or insufficient evidence blocks the dependent
governance or repository mutation; it is not a proven test `FAIL`. Record the
actual evidence status. STOP allows bounded diagnostic reads and truthful
checkpoint persistence/read-back, not another CI observation or dependent
mutation. Distinguish a successful intentional negative control from an
unexpected failure.

## Mutation protocol

A selected work unit may contain multiple material external mutations. Every
such mutation still follows:

```text
fresh precondition read
-> bounded mutation
-> authoritative read-back
-> classify postcondition
-> advance checkpoint only after verified durable postcondition
-> continue only while still inside the selected work-unit scope
```

A verified internal mutation does **not** by itself force an authorization
STOP. Continue through the coherent work unit until its declared stop
condition, or until a pending/conflicting/materially unknown/failed boundary
requires fail-closed termination of dependent actions. Bounded reconciliation
of an uncertain non-CI mutation may inspect its authoritative postcondition;
if unresolved, stop without blind replay. Checkpoint persistence and read-back
are part of stopping safely, not permission to advance the work item.

For implementation/remediation units, apply EG-AI-001's comprehensive
audit and replacement-first design. Replace or remove superseded
implementations, configuration and rules together; do not retain them merely
for compatibility. A changed desired-state contract must be authorized and
verified, not inferred from the old implementation.

If a response/session is lost, never replay a mutation only because the
checkpoint is behind. Re-read authority first.

A checkpoint never authorizes parallel work that repository policy forbids.
For cross-repository work, the target repository's live policy/state governs
execution.

## Exact-HEAD and concurrent work

Current PR HEAD is authoritative. Any HEAD movement invalidates prior HEAD-specific evidence unless target policy explicitly permits same-SHA reuse.

If another actor changes a branch, PR, base, issue ownership, or portfolio field, do not use last-write-wins reasoning. Reconcile ownership or fail closed.

## Same-HEAD evidence after base advancement

**Scope and precedence.** This is CrossInput's fail-closed decision standard for unchanged PR HEAD after base advancement. The live Protect main ruleset requires Merge Gate from GitHub Actions; native strict_required_status_checks_policy=false. Exact current-composition proof remains a repository obligation, not native latest-base enforcement. Never infer merge authority from an old check. CrossInput retains its bounded exact-SHA Fast-evidence reuse for selected ready-for-review transitions; the resolver is loaded from the trusted base and may reuse only the exact producer/claim it validates. It is not a general exemption from current-composition review.

### Classify the movement first

1. Fresh-read the owning Issue/checkpoint, PR HEAD SHA, base SHA, mergeability, required-check identities and conclusions, applicable repository rules, and relevant base/PR changes. Record old and new base SHAs and the unchanged PR HEAD.
2. **PR HEAD moved:** do not reuse prior HEAD-specific CI/review evidence as proof for the new HEAD. Validate the new exact HEAD or equivalent proof only where the target explicitly permits it.
3. **PR HEAD unchanged; base unchanged:** follow the ordinary exact-HEAD gates.
4. **PR HEAD unchanged; base advanced:** assess whether existing evidence is scoped to that immutable HEAD, an old synthetic merge commit, or a specific old base/merge-result pair. Check semantic interaction and enforcement requirements below. No automatic branch update or rerun solely because the base SHA changed.
5. **State incomplete or materially UNKNOWN:** do not authorize merge from the old evidence; refresh authoritative state and revalidate as required.

### Conditions for reusing evidence

Reuse prior CI evidence for merge judgment **only if every condition is demonstrated**, not merely assumed:

- The current PR HEAD SHA is identical to the SHA that the successful, completed, required checks actually validated; no relevant HEAD movement or replacement occurred.
- All currently required checks/reviews and their expected provenance are satisfied under the target repository's current rules. A passing check on a stale synthetic merge SHA is **not** automatically an exact-HEAD check, and HEAD-scoped success does not prove a new merge result.
- GitHub's current mergeability is resolved and confirms no actual merge conflict; temporary `UNKNOWN`/pending computations may receive a bounded non-CI reconciliation read when needed; if unresolved, STOP rather than treating them as permanent conflict or permission to merge.
- Review of the base delta against the PR delta establishes **no material semantic interaction** affecting the proof: source, tests, configuration, transitive dependencies, toolchain, generated artifacts, APIs, runtime behavior and other contracts are considered. Different filenames or a green badge alone are insufficient.
- No policy or gate requires up-to-date branch state, fresh merge-result validation, a merge queue, or checks tied to the newly composed tree. The actual GitHub merge action must still pass all enforced rules at execution time.
- The evidence being reused is appropriate for the precise claim: HEAD-only tests can support unchanged-HEAD claims, but prior `pull_request` synthetic-merge runs (including `refs/pull/*/merge`) may prove only the **old** base+HEAD composition. Do not relabel their result as proof of the new composition.

If all conditions hold, the agent may use the existing evidence in its merge-ready assessment without mechanically updating/rebasing the branch or rerunning CI. This is **permission to consider evidence**, not permission to bypass mandatory checks or skip the recorded merge judgment and post-mutation read-back within the authorized final review/merge unit.

### Mandatory revalidation triggers

Revalidate the new HEAD and/or current synthetic merge result as required whenever:

- PR HEAD changes, including branch update/rebase, conflict resolution, regeneration or a bot push;
- base and PR touch overlapping source/config/generated files, or their semantics interact despite distinct paths;
- manifest/lockfile/transitive dependency, feature graph, compiler/toolchain, workflow/build configuration, code generation, test fixture, API/protocol/schema/migration, or runtime-contract changes can affect the proof;
- required evidence is merge-result/base-specific, stale or insufficient for the current composition;
- branch protection/rulesets require latest-base validation, the required-check set changed, or the target uses a merge queue that must validate a queued merge group;
- actual merge conflict exists, or material conflict/interaction/mergeability status remains `UNKNOWN` after authoritative refresh.

Do not solve the last condition by asserting independence. Refresh, analyze, or fail closed; only update/rebase and run new CI as the target's policy and evidence require.

Different filenames alone are not proof of semantic independence. Treat base
movement as materially interaction-relevant when it may affect a proof premise,
including:

- `.github/**` workflow/action/policy or CI-component/`Merge Gate` changes;
- trusted-base `scripts/resolve-fast-evidence.py` behavior;
- Swift/Android dependencies, build configuration, SDK/toolchain state, or
  generated/fixture inputs;
- protocol, release, security, CodeQL, or other evidence-producing contracts;
- architecture/ADR, device-capability, routing, lifecycle, or safety premises
  used by the claim being reused.

Same-HEAD evidence reuse never weakens CrossInput's device/safety requirements,
physical Samsung/DeX verification boundaries, protocol rules, security/release
evidence, architecture/ADR authority, review requirements, or fail-closed
handling. Automated CI remains insufficient proof for claims that repository
policy requires to be established on real hardware.

### Required audit trail and rollout boundary

At the merge-judgment checkpoint, record: PR number; unchanged HEAD; old/new base SHAs; required-check SHA/event/provenance and outcome; mergeability; inspected base and PR deltas; semantic-independence rationale; target rules; any revalidation performed; and the resulting `REUSE`, `REVALIDATE`, or `BLOCKED_UNKNOWN` decision. Avoid claiming a policy exemption on the basis of missing information.

The repository-local policy is self-contained. Central provenance is not a runtime dependency. Record adoption and verification against the exact target revision.

## Completion and privacy

A work item is complete only after required merged-main verification, linked Issue/tracker housekeeping and explicit residual ownership. Report source adoption, runtime instruction loading, mechanical enforcement and acceptance separately; transferred residual work does not become PASS or remove a campaign acceptance obligation. A work unit may intentionally include multiple verified lifecycle substeps when they form one predeclared coherent phase; it stops at that unit's declared boundary or earlier on a pending/conflicting/materially unknown/failed state. Completing one target does not authorize starting implementation in the next target unless that broader scope was explicitly selected.

Never store credentials, tokens, hidden reasoning, raw private prompts/transcripts, personal secrets, or unrelated sensitive provenance in checkpoints.
