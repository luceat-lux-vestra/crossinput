# Security Policy

## Supported versions

v0.1.0 is the first public release; v0.1.3 is the current published field-use release. There are no LTS/stability guarantees yet.
All reports are welcome until a stable release exists.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting feature for this repository (Security → Report a vulnerability) to report security issues privately. Do not include credentials, ADB pairing information, clipboard contents, keystrokes, or other sensitive data in public issues.

- Response SLA: first response within 7 days.

## Repository controls

The machine-checkable half of these controls lives in
`.github/hardening-policy.json` and is enforced by
`scripts/check-workflow-policy.py`, which runs in the internal `Evidence & Tooling
Validation` component. Recurring repository hardening audit is retired (#307).
Inspect relevant live rulesets, CodeQL setup and Actions policy directly on
settings changes and at merge/release preflight; missing admin evidence remains
unverified (#304).

- **Required check on `main`:** `Merge Gate`. The active ruleset requires this single
  aggregate context without native strict base freshness, requires review-thread resolution, and
  allows squash-only merges. `Merge Gate` is produced by `ci.yml` and fails unless all
  seven internal components succeed: `macOS App Build + Test`, `macOS 15 Packaged App Compatibility`,
  `Android Helper Build + Test`, `Documentation Validation`, `Evidence & Tooling Validation`,
  `Dependency submission PR validation`, and `Dependency Review`.
- **Code scanning authority:** the custom `.github/workflows/codeql.yml` workflow is the
  single authority. Actions, Java/Kotlin, Python, and Swift are active on the pinned
  official action-managed bundle. CodeQL 2.27.1 restored support for the maintained
  Kotlin 2.4.20 compiler path; no external `tools:` override is permitted. GitHub's
  CodeQL *default setup* is intentionally left `not-configured`; enabling it would create
  a competing authority. The static checker validates declared authority and workflow presence; direct live CodeQL setup readback must detect an administrator enabling default setup. Missing privileged readback remains unverified.
- **Actions policy:** repository settings require full-SHA action pins, the default
  workflow token is read-only, and workflows may not approve pull requests. Write
  permissions are job-scoped and enumerated in `.github/hardening-policy.json`.
- **Releases:** `v*` tags are immutable (deletion and update blocked, no bypass). The
  release workflow builds only from the tag's exact reviewed-`main` commit, verifies
  checkout/version/packaged-app launch/signature/DMG identity, generates the checksum, attests the verified
  DMG build provenance with GitHub artifact attestations, publishes only after those
  checks, and re-verifies tag, commit and asset identity after publication. An
  inconclusive release lookup aborts rather than creating or mutating a release.

CI never satisfies the ADR-0012 physical-device evidence gate. The Evidence & Tooling
Validation CI component checks the evidence analyzers and verifiers; acceptance of a
device cycle remains a real-hardware activity tracked in issue #68.

## Security principles (linked to AGENTS.md hard rules)

- Keystrokes / clipboard / input payloads are never logged (AGENTS.md hard rule 4).
- No cloud relay, root, or Knox bypass. Device interaction remains local. Any internal Android API use must be isolated, documented, feature-detected, and fail safely (AGENTS.md hard rule 9).
- Host pointer confinement is allowed only under the accepted remote-control safety contract: exactly one valid `SuppressionLease`, idempotent local release, watchdog/emergency return, and fail-local behavior. Pointer trapping outside that bounded ownership is prohibited.
