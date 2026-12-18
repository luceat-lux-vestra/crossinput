# Portable AI-Assisted Software Engineering Execution Governance

- **Policy ID:** EG-AI-001 (v2)
- **Owner:** CrossInput #314 (prior adoption: #302)
- **Adoption provenance:** `engineering-governance/main@c55f012c7590814df2a90dd1f431ae3b889caba7` (EG PR #63 + #64; provenance only, no external runtime dependency).
- **Authority:** This repository-local policy governs execution in CrossInput (`luceat-lux-vestra/crossinput`).

This policy establishes a portable, tool-agnostic execution governance baseline for AI-assisted software engineering across ChatGPT, OMP, local language models, IDE coding agents, scripted agents, and their delegates. Its requirements govern observable agent behavior and verifiable state transitions, not merely prompt phrasing or a specific client interface.

## 1. Three-layer governance architecture, authority, and precedence

To prevent tool churn or repository-specific details from destabilizing core engineering invariants, execution governance is separated into three layers:

| Layer | Authority | Change cadence | Scope |
| --- | --- | --- | --- |
| Layer 1: Core Governance | EG-AI-001 (this policy) | Low (normative invariants) | Authorization boundaries, bounded execution units, single-writer and review isolation, durable checkpoints, native CI observation, anti-hardcoding, replacement-first engineering, adoption rules |
| Layer 2: Operational Contracts | Separate operational lifecycle and review-provider contracts *(optional; not currently adopted in CrossInput)* | Medium (when a local contract is adopted) | Optional detailed lifecycle stage mappings, active review-provider pools, trigger/quota controls, finding-consolidation templates, empirical evaluation metrics; when absent, Layer 1 and Layer 3 govern execution alone with zero cross-repository runtime dependency |
| Layer 3: Target Contracts | CrossInput `AGENTS.md`, [device operating boundaries](device-agent-policy.md), accepted ADRs (including [ADR-0017](../adr/ADR-0017-architecture-leap-midpoint-rebaseline.md)), [architecture](../architecture.md), [product](../product.md), [protocol](../../protocol/protocol.md), [testing](../testing.md), [hardening policy](../../.github/hardening-policy.json), [dependency lifecycle](../../.github/dependency-update-policy.json), [CodeQL](../ci-codeql-policy.md), [release provenance](../release-provenance.md), and native CI | Repository-owned | Product semantics, domain invariants, pointer fail-local safety, privacy, real-device and Samsung DeX proof gates, project-owned test scopes, runtime loading configuration, live branch/merge protections |

### Precedence and ownership rules

1. **Explicit authorization required:** An agent may act only within the current user's explicit authorization and the active repository's accepted contracts, security boundaries, and live enforcement rules. Never infer mutation permission from an Issue, portfolio registry, prior session, subagent instruction, or central policy alone.
2. **Authoritative reconciliation before action:** Before any consequential operation, reconcile live state directly—owning Issue, current refs, open PRs, active native checks, working tree, accepted ADRs, and local repository instructions. Prior checkpoints, chat summaries, or memory are never authoritative proof of current state.
3. **Desired-state precedence:** Existing code, configuration, or policy is observed state—not a veto against an authorized target design. Preserve actual security, correctness, and explicitly required external obligations; replace superseded rules and implementations rather than layering around them.
4. **State does not grant permission:** User authorization and enforceable obligations determine what may be done; live repository state establishes only what has happened. An Issue, checkpoint, CI result, or mutable ref cannot override authorization or normative policy.
5. **Non-overlapping domain ownership:**
   - EG-AI-001 owns the shared execution lifecycle, authorization boundaries, review-isolation invariants, and evidence discipline.
   - Optional repository-local Layer 2 operational contracts may operationalize lifecycle stage mappings, review-provider lineups, trigger/quota controls, and empirical validation criteria without weakening Layer 1 invariants. CrossInput currently adopts no repository-local Layer 2 contract: until one is added and linked from `AGENTS.md`, Layer 1 and Layer 3 govern execution alone (with reviewer boundaries, trigger control, and finding consolidation following Sections 2–3 and CrossInput's local Layer 3 contracts) with zero cross-repository runtime dependency.
   - [Agent recovery](agent-recovery.md) owns GitHub-specific crash-recovery mechanics, canonical checkpoint protocol, concurrent-mutation safety, and the [same-HEAD evidence policy](agent-recovery.md#same-head-evidence-after-base-advancement).
   - [Device operating boundaries](device-agent-policy.md), accepted ADRs (including [ADR-0017](../adr/ADR-0017-architecture-leap-midpoint-rebaseline.md)), [architecture](../architecture.md), [product](../product.md), [protocol](../../protocol/protocol.md), [testing](../testing.md), [hardening policy](../../.github/hardening-policy.json), [dependency lifecycle](../../.github/dependency-update-policy.json), [CodeQL](../ci-codeql-policy.md), and [release provenance](../release-provenance.md) own their respective desired state, proof gates, CI routes, test scope, and live merge/release enforcement. Real-device evidence, pointer fail-local safety, privacy, accepted architecture, and release gates constrain generic execution.
   - Do not duplicate external authorities here; reconcile any procedural contradiction with its owner before dependent work.

## 2. Bounded execution units and quality-first discipline

A **work item** is a persistent feature, defect, refactor, or Issue spanning one or more sessions. A **work unit** is one coherent, bounded execution phase with an explicit objective, scope, evidence boundary, and STOP condition. An **authorization cycle** is one human request to proceed (or a separately approved bounded automated invocation).

1. **One authorization cycle = one bounded work unit:** Each authorization permits **exactly one** selected work unit. Size units as coherent engineering phases—not single API calls, single file edits, or single review comments.
2. **Canonical coarse-grained execution units:** Unless evidence boundaries, authority limits, or explicit user instructions require another shape, organize software engineering work (including repository rollouts) into four coarse-grained units aligned with the execution lifecycle:
   - **Audit & Consolidated Build:** Reconcile contracts, architecture, and impact surface; establish the complete in-scope finding or requirement set; implement one logically complete candidate; run comprehensive local verification before remote publication.
   - **Publication & Independent Review:** Publish or update the PR; perform one bounded observation of applicable native CI checks; invoke selected independent advisory reviewers without triggering premature final-gate execution.
   - **Root-Cause Consolidation & Candidate Freeze:** Deduplicate and cluster findings across CI and advisory reviewers; audit adjacent surfaces for sibling defects; apply all justified in-scope fixes in one consolidated batch; freeze the candidate HEAD and observe acceptance native CI once.
   - **Final Quality Gate, Merge & Post-Merge Verification:** Verify the mandatory final quality gate and live merge preconditions on the frozen candidate; execute merge when satisfied; perform authoritative post-merge `main` verification, target closure, and coordination updates. Do not begin an unrelated work item in the same unit without explicit authorization.
   - *Unit boundary flexibility:* Small, low-risk changes may combine adjacent units when explicitly authorized, but must never cross a `PENDING`, `FAIL`, or `UNVERIFIED` mandatory evidence boundary.
3. **Audit before edit (anti-micro-loop rule):** Never intentionally operate as "find one issue -> patch -> push -> run CI/review -> find the next issue." Inspect broadly before implementing, and expand remediation analysis across the full related surface before producing a revised candidate.
4. **No authorization multiplication:** Planning, internal tool calls, local checks, advisor/reviewer outputs, retries, and subagent recursion never mint new authorization. A multi-agent supervisor remains bound to the single authorized unit.
5. **Post-mutation read-back and fail-closed STOP:** A work unit may span multiple local or remote mutations, provided each consequential mutation performs precondition reconciliation and authoritative post-mutation read-back. Never cross a `PENDING`, conflicting, materially `UNVERIFIED`, or `FAIL` evidence boundary merely to finish a larger unit. `STOP` prohibits dependent mutations, remediation, merge, release, or starting a new unit; it permits only bounded read-only diagnosis, evidence preservation, and the checkpoint update needed to halt safely. A planned negative control demonstrating expected rejection is not an unexpected failure.
6. **Quality-first invariant:** Optimizations to latency, token usage, push count, runner work, or review quota are valid only when they preserve defect containment, architectural integrity, and verification rigor.

## 3. Multi-provider review boundaries and single-writer integrity

Layer 1 defines structural invariants for AI-assisted and automated review. Specific provider lineups, priority tiers, and invocation mechanics reside outside Layer 1 (in optional repository-local Layer 2 operational contracts, or under repository-owned controls when no Layer 2 contract is adopted) so tools may be added, evaluated, or retired without amending Layer 1 core policy.

1. **Three-tier review separation:**
   - **Local Incremental Verification:** Fast, pre-push self-verification and local incremental review to catch defects before remote CI or external quota expenditure.
   - **Independent Parallel Advisory Review:** Selected independent reviewers operating in parallel on a coherent candidate to surface distinct defect classes before candidate freeze.
   - **Mandatory Final Quality Gate:** A single authoritative full review executed on the frozen, acceptance-verified candidate prior to merge (any scoped exception must follow CrossInput's accepted contract and explicit owner decision, with applicable substitute review, native checks, and live merge rules, recording any omitted full review under Section 4.4 as `UNVERIFIED` or scoped `N/A` with explicit exception rationale and substitute evidence, never `PASS`). Avoid consuming final-gate capacity on unconverged intermediate commits.
2. **Read-only advisory and single-writer enforcement:** During advisory review, external review tools and bots must operate strictly read-only (comments, status feedback, or structured findings only). Automated branch writes, auto-commits, auto-rebases, or auto-merges by review providers are prohibited unless explicitly isolated and authorized. Only the designated single-writer execution agent may mutate the working branch.
3. **Trigger and stale-review isolation:** Prevent overlapping triggers, duplicate automated runs, and command collisions across providers. Whenever the candidate HEAD advances, treat unfinished advisory runs and any prior-HEAD advisory outputs whose affected files or underlying evidence changed as `STALE` (`UNVERIFIED` until re-verified against the current candidate). When CrossInput's accepted Layer 3 contract permits targeted verification, do not blindly invalidate unaffected findings solely on SHA movement; otherwise, treat all prior-HEAD advisory outputs as `STALE` until re-verified.
4. **Structured finding consolidation:** Advisory feedback is unverified input, not an automatic edit order. Before modifying code, normalize, deduplicate, and classify findings by validity, root cause, and scope—remediating root-cause defects (after auditing adjacent code for siblings) and localized defects together in one batch, rejecting disputed or false-positive findings with explicit technical rationale (no code change), and deferring out-of-scope improvements to a separate work item without expanding the authorized unit. When a repository-local Layer 2 operational contract is adopted, its operational classification labels apply; until then, enforce this baseline directly.

## 4. Durable rolling checkpoint and state reconciliation

Apply the repository-local [agent recovery contract](agent-recovery.md) alongside these invariants:

1. **Single authoritative snapshot:**
   - For GitHub-tracked work, maintain **one canonical mutable checkpoint comment** on the owning Issue using the HTML comment marker `<!-- agent-resume-checkpoint:v1 -->`. Update it in place.
   - For local-only work without a GitHub Issue, maintain one repository-appropriate durable, access-controlled state record outside mutable production history (discovered or configured, never assumed from a fixed machine path). Never maintain competing GitHub and local authorities for the same work item.
2. **Snapshot, not append-only log:** Replace or delete superseded state on update. Follow the minimum semantic checkpoint fields in [agent recovery](agent-recovery.md) (including owning work item, current unit and phase, relevant branch/base/candidate refs and exact provenance, concise verified outcomes, current obligation statuses, active blockers, last mutation and authoritative read-back when relevant, **next safe work unit**, and explicit `STOP` condition). Historical audit trails belong in Git commits, PRs, Issue timelines, and review records—never rewrite or delete human decisions or immutable evidence.
3. **Single checkpoint writer:** Each owning work item has one designated checkpoint writer. Delegates may propose updates but must not concurrently overwrite the checkpoint. Protect concurrent environments with locking/leasing or version-checked compare-and-swap and atomic persistence; on conflict or uncertain write, re-read authoritative state, reconcile, and `STOP` rather than using last-writer-wins.
4. **Standardized evidence vocabulary:** Classify each current obligation strictly as `PASS`, `FAIL`, `PENDING`, `UNVERIFIED`, `BLOCKED`, or `NOT STARTED` (`N/A` requires an explicit scoped justification—naming the specific obligation, why it does not apply to the changed surface or approved exception, and any applicable substitute evidence—and is never `PASS`).
   - `PASS` requires affirmative, current evidence for the exact claim.
   - `PENDING` is neither pass nor failure; `UNVERIFIED` is never success.
   - An owner-approved omitted or skipped final full review under Section 3.1 is recorded as `UNVERIFIED` (or scoped `N/A` with explicit exception rationale and substitute evidence), never `PASS`.
   - `STALE` is a review-provenance label for prior-HEAD advisory outputs invalidated under Section 3.3 (affected outputs when CrossInput's accepted Layer 3 contract permits targeted verification; otherwise all prior-HEAD outputs); stale findings count as `UNVERIFIED` until re-verified.
   - Materially unknown or insufficient evidence is **fail-closed** for consequential mutations or merges.
5. **Mandatory resume protocol:** On every resume, read authoritative repository/Issue/PR state, compare against the checkpoint, classify any mismatch or uncertainty under [agent recovery](agent-recovery.md), and derive one safe next unit. Advance the checkpoint only after post-mutation read-back succeeds.

## 5. Native CI observation and honest evidence (EG #52 aligned)

1. **Project-owned native checks:** Validation readiness is determined by CrossInput's native CI checks (`Merge Gate` and its component jobs, including the narrow syntactic docs-only path vs. full validation rules defined in [device operating boundaries](device-agent-policy.md), [hardening policy](../../.github/hardening-policy.json), and [CodeQL policy](../ci-codeql-policy.md)), relevant review, live merge requirements, and required real-device verification under [testing](../testing.md). Mandatory cross-repository exact-HEAD composition certificates, replay attestations, or blanket revalidation are retired and must not be reintroduced.
2. **Single bounded observation (no CI polling):** Observe applicable native checks and merge requirements once per observation step; query additional endpoints only to resolve a specific material uncertainty.
   - If checks are queued or running, record `PENDING` and `STOP`.
   - If required checks are missing or provenance cannot be confirmed, record `UNVERIFIED` or `BLOCKED` and `STOP`.
   - Waiting loops, repeated status polling, implicit retries, speculative passes, and automatic wait-to-green behaviors are prohibited.
   - A later user-authorized observation or merge-precondition unit may take one new authoritative snapshot; this does not permit repeated polling within a single unit.
3. **Failure handling:** On `FAIL`, capture the complete observed failure set and `STOP` (unless consolidated remediation was explicitly included in the current authorized unit with known preconditions). Do not patch a single failing check and re-observe CI in isolation.
4. **No evidence laundering:**
   - Never rerun a failing job to conceal an intermittent or genuine failure.
   - Never relabel an outdated, superseded, or skipped check as a fresh execution; unchanged PR HEAD after base advancement remains governed by the conditional [same-HEAD evidence policy](agent-recovery.md#same-head-evidence-after-base-advancement).
   - Never bypass live branch rules, disable required gates, weaken tests, or substitute automated CI for required real-device Samsung/DeX proof to force green. If a gate is obsolete, replace it through an authorized, reconciled design change.

## 6. No hardcoding, fake success, or verification bypasses

Product code, build/dependency configs, CI/CD pipelines, generators, automation, and test harnesses must derive mutable or environment-dependent facts from their designated authoritative source, explicit contract, discovery, configuration, or validated input. Establish one owner per mutable fact; moving a literal into another file or renaming it as a constant does not resolve hardcoding.

### Prohibited shortcuts

- Embedding machine-specific paths, hostnames, endpoints, ports, credentials, keys, tenant/resource IDs, transient process IDs, mutable Git refs, runtime-dependent values, or fixed device-dependent assumptions (such as hardcoding display ID 2 or assuming unverified target routing) as universal production assumptions.
- Special-casing a fixture, environment, version, user, or CI invocation to fabricate success or skip real execution; placebo integrations, swallowed errors, or synthetic pass outputs presented as real verification.
- Test oracles derived solely from the implementation's own output, or weakening assertions, provenance, or fail-closed checks to hide an implementation defect.
- Unexplained magic numbers or silent fallbacks to arbitrary values when mandatory configuration or authoritative data is absent.

### Legitimate values and secret hygiene

- Protocol constants, accepted domain invariants, stable route templates, intentional dependency/security pins, documented safe defaults, reproducible test fixtures, golden outputs, and evidenced external compatibility cases are permitted when clearly named, scoped, justified, and tested. Dependency/version choices remain subject to CrossInput's [dependency update policy](../../.github/dependency-update-policy.json) and its explicit support and reproducibility obligations.
- When mandatory input is missing, report a precise failure or unsupported state.
- Never commit secrets, credentials, keystrokes, clipboard payloads, or raw input report payloads to source code, policies, checkpoints, test logs, or PR descriptions; inject secrets exclusively through approved secret stores or runtime configuration.

## 7. Replacement-first engineering

1. **Contract-first design:** Establish the authorized desired-state contract before designing changes. Existing code, configuration, policies, ADRs, tests, and compatibility declarations are audit inputs—not protected legacy implementations.
2. **Direct replacement and removal:** Prefer one canonical implementation, configuration, and policy authority. Remove or consolidate obsolete and conflicting structures directly rather than adding compatibility adapters, dual authorities, parallel policies, fallback paths, or speculative migration shims merely because legacy code exists.
3. **Atomic surface migration:** Update affected callers, configuration, dependencies, tests, and documentation in the same coherent candidate. Replace tests asserting superseded behavior with tests verifying the authorized contract, retaining independent negative and regression controls.
4. **Evidence-backed exceptions only:** Any genuine temporary transition or external compatibility constraint requires explicit evidence, bounded scope, a named owner, and a concrete removal condition.
5. **Scoped discipline:** Never delete unrelated user work, rewrite historical records, mutate unauthorized upstream/third-party surfaces, or drop genuine security, durability, concurrency, or external obligations simply to simplify implementation—satisfy those obligations through the correct new design. Mocks and fixtures are valid only as clearly labeled test instruments, never substitutes for production behavior or physical verification claims. Before adding CI shards or job fan-out for latency, measure the critical path and duplicated setup, compare unsharded or reuse-based alternatives, and justify the net benefit with equivalent proof scope. For CrossInput, keep required macOS host, Android helper, protocol fixture, pointer fail-local safety, and real-device Samsung/DeX evidence independent under [device operating boundaries](device-agent-policy.md) and [ADR-0017](../adr/ADR-0017-architecture-leap-midpoint-rebaseline.md).

## 8. Self-contained adoption, runtime loading, and enforcement

1. **Repository-owned adoption:** Each target repository adopts this policy through its own separately authorized Issue/PR lifecycle. Never propagate changes across repositories automatically from a static name list, stale portfolio snapshot, or central merge event. Never blanket-mutate vendored, forked, archived, temporary, or upstream-owned repositories.
2. **Self-contained local instructions:** Keep root `AGENTS.md` concise by replacing redundant, obsolete, or conflicting instructions rather than layering this text on top. Embed applicable mandatory rules directly in repository-local instructions or canonical local policy files so execution never depends on network or cross-repo access to `engineering-governance` (an external reference link is optional provenance only).
3. **Verified runtime loading:** Do not assume an agent or subagent automatically loads `AGENTS.md` or inherits parent context. For OMP, IDE agents, local LLMs, and multi-agent runtimes, explicitly verify installed version behavior, instruction-file precedence, `RULES.md` bridge mechanics where applicable, and subagent inheritance before claiming coverage.
4. **Mechanical and analytical enforcement:** Prefer native repository protections and narrowly scoped verifiable checks for objective invariants (checkpoint schema, secret scanning, contract tests, native CI gates), paired with independent review and negative testing for semantic risks that linters cannot detect.
5. **Separated lifecycle and evidence tracking:** Track target adoption lifecycle status (`NOT STARTED`, `IN PROGRESS`, `SOURCE ADOPTED`, `ACCEPTED`) separately from individual verification obligation checks (classified under the Section 4.4 evidence vocabulary):
   - `NOT STARTED`: no target adoption work begun.
   - `IN PROGRESS`: audit, implementation candidate, or open PR active.
   - `SOURCE ADOPTED`: target policy merged and independently read back (a draft or green PR is not adoption).
   - `ACCEPTED`: source adoption, runtime instruction loading, live enforcement, and all required target obligations independently verified.
   - Record gaps, blockers, and residual owners explicitly—transferring a residual gap to a follow-up Issue is not a waiver. Where a required mechanism is absent or cannot be verified, report the specific gap and owner rather than claiming acceptance or silently weakening live settings. When a new central policy revision supersedes an earlier one, reconcile the delta explicitly rather than claiming automatic adoption.
