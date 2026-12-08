# P3.5.1 Skill Package and Immutable Registry

## Goal

Create a deterministic, content-addressed Skill package from one exact Candidate revision that has:
- a terminal `passed` Evaluation for that revision;
- an immutable Evaluation Report whose hash still verifies;
- an append-only `approved_for_release` human decision bound to that exact report and revision;
- current, verified Candidate source provenance.

This slice prepares a private Release artifact only. It does not publish, install, discover or execute a Skill.

## Domain boundary

- `Skill` is the stable identity associated with one Candidate lineage.
- `SkillRelease` is one immutable, numbered package snapshot.
- Candidate revisions, Evaluations, Reports and final human decisions remain separate source aggregates and are referenced by exact IDs and hashes.
- `AgentCapability` remains a proficiency/fit record and is not modified.
- A prepared Release is not discoverable by Runtime and grants no Tool, budget, approval or Runtime permission.

## Package v1

The deterministic ZIP contains exactly:
- `manifest.json`: canonical JSON manifest;
- `SKILL.md`: generated from the allowlisted declarative Candidate fields, with canonical frontmatter for name, description, version, Skill/Release IDs, compatibility, triggers, prerequisites, steps, failure modes, expected outputs and provenance.

No scripts, executable code, dynamic references, customer payloads or copied Experience evidence are packaged in v1. The builder rejects sensitive field names and high-confidence credential patterns; this is a bounded schema guard, not a general-purpose DLP guarantee. Candidate Tool codes are rendered as inert references and explicitly do not grant access. Package size is capped at 256 KiB. ZIP entry ordering, timestamps, permissions and compression mode are fixed so identical source snapshots produce identical bytes.

The manifest binds:
- package schema version and stable Skill / Release IDs;
- release version;
- organization and Candidate / revision IDs;
- Candidate content hash;
- Evaluation ID, result hash, suite and fixture-set hashes;
- Report ID and report hash;
- final review ID, decision and reviewer identity;
- compatibility contract and preparation identity/time.

The ZIP bytes are stored in PostgreSQL as the initial artifact-storage boundary. This deliberately keeps the MVP single-deployment and transactional. A future object-store adapter may move bytes without changing the content-addressed API contract.

An immutable audit-bound attestation stores the package hash, manifest hash, preparer identity, preparation time and corresponding audit-event ID. Its canonical SHA-256 digest is persisted with the immutable Release row. This is a database-backed integrity attestation, not a public-key signature; external distribution across trust boundaries will require a separately governed KMS/signing-key integration.

## Versioning

One Skill identity is created per Candidate lineage. Candidate revision N maps deterministically to Release version `1.(N-1).0`. One Evaluation can produce at most one Release; one Candidate revision can produce at most one Release in v1. A changed Candidate must use a new immutable revision and a new Evaluation.

## Authorization and integrity

- Every operation is organization-scoped and human-authenticated.
- Preparation is restricted to the human who created the Candidate; delegated reviewers can inspect the resulting artifact but cannot prepare it on behalf of the owner.
- Source Agent scope is checked.
- The Evaluation must be `passed`; the final review must be `approved_for_release`.
- All IDs and hashes must agree across Candidate, revision, Evaluation, Report and review.
- Candidate source provenance is revalidated immediately before package creation.
- Existing prepared packages are returned only after all persisted hashes and package bytes are re-verified.
- Cross-organization and unauthorized lookups return not-found semantics.
- Skill and package identity are immutable at the database layer. Release lifecycle status is constrained to the planned transition graph.

## API in this slice

- `POST .../evaluations/{evaluation_id}/release/prepare`: idempotently prepare a private package.
- `GET .../releases/{release_id}`: owner/delegated-reviewer metadata read.
- `GET .../releases/{release_id}/artifact`: authorized ZIP download with hash and content-disposition headers.

No publish, install, upgrade, rollback or revoke command is exposed yet. Those belong to P3.5.2 and P3.5.3.

## Explicit non-goals

- Public/organization-wide publication.
- Agent assignment or installation.
- Runtime discovery or prompt injection.
- Tool grants or script execution.
- Capability sharing or AgentCapability updates.
- External object storage or CDN.
