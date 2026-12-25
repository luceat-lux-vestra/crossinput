# CrossInput — Agent bootstrap

## Shared policy reference

The common policy authority is EG-AI-001. For owner-authorized agent work governed by that policy, the approved runtime must resolve and load the verified shared policy revision and applicable shared contracts before consequential work, preserving the selected revision for that work unit. Re-resolve the current authority for a new authorized work unit. If required loading or provenance cannot be verified, stop the governed work rather than infer a policy.

This is a stable policy reference, not a copy of the shared policy. Public contributors prepare contributions under [CONTRIBUTING.md](CONTRIBUTING.md) and the local target rules below; review-only tools assess those target contracts. Neither is the owner-authorized execution runtime or gains authority over its checkpoints, managed branch mutations, final merge or release decisions. No private access is required or granted to contribute or review; governed maintainer actions require the approved shared-policy load.

## Repository-local authorities

- [Device and product operating boundaries](docs/engineering/device-agent-policy.md), [product](docs/product.md), [architecture](docs/architecture.md), [ADR-0017](docs/adr/ADR-0017-architecture-leap-midpoint-rebaseline.md), [protocol](protocol/protocol.md), and [testing](docs/testing.md)
- [Repository hardening policy](.github/hardening-policy.json), [dependency lifecycle](.github/dependency-update-policy.json), [CodeQL](docs/ci-codeql-policy.md), and [release provenance](docs/release-provenance.md) as applicable

CrossInput is DeX-first, Android-capable, device-local, with macOS as the current host. Accepted ADR-0017 and the product, protocol and testing contracts own architecture, routing, lifecycle, physical proof, safety and privacy. Never trap the pointer, log input payloads, infer target-specific routing, or substitute CI for required real-device evidence. No product expansion or release authority is inferred from a governance task. Preserve target safety, verified device behavior and local native gates; resolve conflicts with the owner. Use English for repository artifacts; Korean is allowed in user chat.
