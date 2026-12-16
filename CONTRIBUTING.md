# Contributing to Ampersand

## Before you start

1. Read [AGENTS.md](AGENTS.md) — PRs violating the hard rules are rejected.
2. Check the current program, backlog, and evidence gates in [docs/roadmap.md](docs/roadmap.md).
3. Read the relevant docs (docs/, protocol/) before starting work.

## Work rules

- **PR merge is forbidden without**: on-device (or explicitly specified procedure) verification records, or decisions made without docs/adr/.
- Protocol changes must update `protocol/protocol.md` + `protocol/fixtures/` golden fixtures together.
- Copying upstream code requires updating `THIRD_PARTY_NOTICES.md`.

## CI scope

Pull requests use a fail-closed two-tier validation classifier (`scripts/classify_ci_scope.py`):

- **Documentation-only PRs** (`README.md`, `CONTRIBUTING.md`, `AGENTS.md`, or Markdown under `docs/**` only): skip macOS/Android runtime builds, while documentation, evidence/tooling, and PR dependency validation remain active.
- **Component-scoped Fast PRs**: PRs touching only `android/**` run Android + shared tooling/docs/dependency checks and skip macOS builds; PRs touching only `apps/macos/**` run macOS build/test + shared tooling/docs/dependency checks and skip Android builds. Both skip the release packaging + `macos-15` cross-version compatibility smoke by default.
- **Full qualification** (`push` to `main`, `workflow_dispatch`, non-draft PRs labeled `run-full-e2e`, or any fail-closed fallback when scope cannot be proved): runs both runtime jobs, macOS release packaging/smoke, and `macOS 15 Packaged App Compatibility`.

The required `Merge Gate` aggregates eight internal component jobs (`Validation scope`, `macOS App Build + Test`, `macOS 15 Packaged App Compatibility`, `Android Helper Build + Test`, `Documentation Validation`, `Evidence & Tooling Validation`, `Dependency submission PR validation`, and `Dependency Review`) and requires every applicable component to pass while failing closed on unexpected skips or failures. Protocol, workflow, tooling, source, and build files are never treated as documentation-only.

## GitHub Actions lifecycle

Research and temporary workflows should stay off the protected default branch
where practical. If an exceptional ephemeral workflow is checked in under
`.github/workflows`, filenames beginning with `research-`, `temporary-`,
`tmp-`, or `experiment-` must include non-empty `# lifecycle-owner:` and
`# lifecycle-retire:` header comments.

Historical Actions runs/artifacts are not automatically evidence. Preserve them when a concrete issue, PR, R2A campaign, security/release decision, benchmark, or migration record consumes them as immutable proof. Orphaned temporary/research/one-off history with no such consumer may be deleted after exact workflow-ID/path/run-count validation; never delete evidence-bearing history solely for sidebar cosmetics. Old run history is not a reason to keep or recreate obsolete workflow source.

## PR checklist

- [ ] build + lint + related tests pass
- [ ] verification records attached (on-device logs, screen captures, or a reproducible command list)
- [ ] write an ADR in `docs/adr/` for any decisions
- [ ] docs updated (README / docs / protocol)

## Issue templates

- See [.github/ISSUE_TEMPLATE/](.github/ISSUE_TEMPLATE/).
