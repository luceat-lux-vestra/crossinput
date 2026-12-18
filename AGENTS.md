# CrossInput — Agent bootstrap

Read the repository-local authorities before work:

- [Execution and engineering integrity (EG-AI-001 v2)](docs/engineering/agent-execution-policy.md) — 3-layer model (Layer 1 + Layer 3; no local Layer 2 contract adopted), authorization, bounded work units, review isolation, replacement-first design, native CI observation, and anti-hardcoding — and [recovery](docs/engineering/agent-recovery.md)
- [Device and product operating boundaries](docs/engineering/device-agent-policy.md), [product](docs/product.md), [architecture](docs/architecture.md), [ADR-0017](docs/adr/ADR-0017-architecture-leap-midpoint-rebaseline.md), [protocol](protocol/protocol.md), and [testing](docs/testing.md)
- [Repository hardening policy](.github/hardening-policy.json), [dependency lifecycle](.github/dependency-update-policy.json), [CodeQL](docs/ci-codeql-policy.md), and [release provenance](docs/release-provenance.md) as applicable

CrossInput is DeX-first, Android-capable, device-local, with macOS as the
current host. Accepted ADR-0017 and the product, protocol and testing contracts
own architecture, routing, lifecycle, physical proof, safety and privacy.
Never trap the pointer, log input payloads, infer target-specific routing,
or substitute CI for required real-device evidence. No product expansion
or release authority is inferred from a governance task.

EG-AI-001 owns generic execution; recovery owns durable execution state.
Domain gates constrain both. Reconcile conflicts before dependent mutation.
Use English for repository artifacts; Korean is allowed in user chat.
No central runtime dependency or authorization inferred from a checkpoint.
