# Compatibility and Release Policy

Status: **Proposed normative policy**

## 1. Independently versioned components

OrgOS tracks distinct versions:
- Desktop application;
- Runtime distribution;
- Public API;
- Runtime Contract;
- Database Schema;
- Agent/Skill package format.

A Desktop version does not imply a Runtime or Schema version. A Server deployment pins compatible service images and migration level.

## 2. Version semantics

Use SemVer where a component exposes a stable compatibility contract:
- MAJOR: breaking contract or migration requiring coordinated change.
- MINOR: backward-compatible additive capability.
- PATCH: compatible defect/security fix.

Schema revision is monotonic and migration-driven; it is not inferred from Desktop version. Runtime Contract has its own major/minor negotiation.

## 3. Compatibility declaration

Each release declares:
- supported Desktop ↔ Runtime ranges;
- Runtime ↔ API ranges;
- API ↔ Schema range;
- required and optional capabilities;
- migration source/target versions;
- backup and rollback requirements;
- deprecated behavior and removal window.

Unknown required capability or unsupported major version fails closed with an actionable error. Optional unknown capability may be ignored.

## 4. Upgrade protocol

1. Preflight current version and health.
2. Verify backup and free disk/resource requirements.
3. Check supported upgrade path.
4. Apply additive/expand migration.
5. Upgrade services in dependency order.
6. Verify readiness and invariants.
7. Complete contract transition and remove deprecated schema only in a later release.
8. On failure, stop unsafe writes and use documented restore/forward-recovery procedure.

Never automatically downgrade a database after a failed migration unless that migration explicitly guarantees safe downgrade.

## 5. Desktop and Runtime independence

Desktop updates must not silently mutate Runtime data. Runtime updates must not assume the Desktop is online. A client with an incompatible API/contract receives a clear compatibility error and cannot submit work.

## 6. Release artifacts

- macOS Desktop: signed app and DMG; public distribution requires Developer ID signing and notarization.
- Local Runtime: versioned VM image and runtime payload with integrity verification.
- Server: pinned container image digests, Compose bundle, migration package, checksums/signatures.
- Dev Kit: source and reproducible development instructions.

Floating production image tags are prohibited. Release manifests record exact image digests and SBOM/provenance when available.
