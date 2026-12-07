# P3.5.2 — Skill Release Governance Lifecycle

## Status

Design contract for the next implementation slice. This document does not claim that publication, deprecation, revocation, rollback, installation, or Runtime activation is implemented.

P3.5.2 is stacked on `workbench/p3-5-1-skill-release-foundation`. P3.5.1 remains a prerequisite and must be integrated in dependency order before this stack is merged.

## 1. Boundary and invariants

P3.5.1 creates an immutable, provenance-verified Release artifact in `prepared`. P3.5.2 governs whether that artifact may be made available as an approved release.

The Release artifact itself remains immutable. Lifecycle state is represented by append-only lifecycle events and a separately versioned publication-channel projection. Do not mutate the artifact payload, package bytes, provenance, hashes, or original approval.

Hard invariants:

1. Preparing a Release never publishes, installs, activates, or executes it.
2. Publication requires a separate, explicit human decision bound to the exact Release ID and hash. P3.4's `approved_for_release` only authorizes preparation; it is not publication approval.
3. No Agent principal may publish, deprecate, revoke, or roll back a Release.
4. Publication never creates or modifies `AgentCapability`, `AgentToolGrant`, Tool permissions, Runtime discovery, or execution state.
5. Every lifecycle command is organization-scoped, resource-authorized, audited, idempotent, and guarded by an expected lifecycle/channel version.
6. Revocation is terminal for that Release. A revoked Release can never be republished or selected as a rollback target.
7. Rollback changes the channel's selected Release to an earlier eligible Release. It does not rewrite, delete, or downgrade either Release artifact.
8. Lifecycle history is append-only. A mutable current-state projection is rebuildable from the event history.

## 2. Aggregates

### 2.1 Immutable SkillRelease

Keep the P3.5.1 `SkillRelease` as the content-addressed artifact aggregate. Do not add mutable package/provenance fields to it.

### 2.2 SkillReleaseLifecycleEvent

Append-only event record:

- `id`, `organization_id`, `skill_code`, `release_id`
- `event_type`: `publication_approved`, `published`, `deprecated`, `revoked`, `rollback`
- `from_state`, `to_state`
- `release_hash` and optional `previous_release_id` / `replacement_release_id`
- `expected_channel_version`, `resulting_channel_version`
- actor issuer/subject, actor type (human only), reason, idempotency key, request hash, timestamp
- approval reference for publication and rollback events

Events must have same-organization composite foreign keys to the Release and any referenced Release. Direct update/delete is rejected by database triggers. Event payloads contain identifiers and hashes, not Skill body or secrets.

### 2.3 SkillReleaseChannel

One organization-scoped channel per stable Skill identity and channel name (initially `stable`). It is a small mutable projection:

- `organization_id`, `skill_code`, `channel`
- `current_release_id` (nullable before first publication)
- `version` (monotonically increasing)
- `updated_at`

Use an optimistic compare-and-swap update on `version`; serialize concurrent transitions on the channel row. The channel is not an authorization grant and is not yet consumed by Runtime.

## 3. Lifecycle state machine

Derived per Release from immutable events:

- `prepared`: artifact exists, no publication event.
- `published`: the Release is the currently selected channel target and is not deprecated/revoked.
- `deprecated`: no longer recommended for new adoption; existing references remain readable.
- `revoked`: terminal security/safety withdrawal. Never eligible for publication or rollback.

Allowed transitions:

| Command | From | To | Preconditions |
|---|---|---|---|
| Publish | prepared | published | Separate publication approval; current artifact hash valid; channel version matches |
| Deprecate | published | deprecated | Human reason; optional eligible replacement; channel update is explicit |
| Revoke | prepared / published / deprecated | revoked | Human reason and exact Release hash; emergency revoke does not require the creator |
| Roll back channel | published | published (prior Release selected) | Target is previously published, non-revoked and non-deprecated; separate rollback approval; channel version matches |

Deprecating or revoking the channel's current Release must atomically select an eligible replacement or clear the channel. Never leave a channel pointing at a revoked Release. If no eligible replacement exists, the channel becomes empty and the operation records that fact.

A deprecated Release is not silently reactivated. Replacing the channel pointer with an earlier release is an explicit rollback command and must emit a rollback event.

## 4. Human approval and authorization

### Publish

- The Release creator requests publication.
- A different active human reviewer with an explicit, named `publish_skill_release` delegation approves the exact `release_id + release_hash + channel + expected_channel_version`.
- The approver must differ from the Release creator and the Candidate revision author.
- Approval is single-use, expires, and is invalidated by Release hash mismatch, revocation, changed channel version, or grant revocation.
- Publication command rechecks the approval and delegation under transaction locks immediately before changing the channel.

### Deprecate

- Human principal with explicit `manage_skill_release_lifecycle` authority.
- Required reason; optional replacement must be same organization and same Skill identity, currently published and non-revoked.
- If the target is current, channel replacement/clear and event insertion are atomic.

### Revoke

- Human principal with explicit `revoke_skill_release` authority.
- Required reason and exact Release hash.
- Revocation is terminal and may be performed regardless of whether the Release is current, prepared, or deprecated.
- If current, atomically replace or clear the channel.
- Do not let an Agent revoke itself or a Release through an Agent-supplied request.

### Rollback

- Separate human approval bound to the exact target Release, current channel Release, channel version, and reason.
- Target must have a prior `published` event and must not be revoked or deprecated.
- The rollback actor and approver must be distinct; approval is single-use.
- Channel pointer update and rollback event commit in one transaction.

## 5. API command contract

Proposed organization-scoped endpoints:

- `POST /skill-releases/{release_id}/publication-approvals`
- `POST /skill-releases/{release_id}/publish`
- `POST /skill-releases/{release_id}/deprecate`
- `POST /skill-releases/{release_id}/revoke`
- `POST /skills/{skill_code}/channels/{channel}/rollback`
- `GET /skill-releases/{release_id}/lifecycle`
- `GET /skills/{skill_code}/channels/{channel}`

Every mutation requires:

- `expected_release_hash` where applicable
- `expected_channel_version` for channel-changing commands
- canonical idempotency key
- bounded reason
- approval ID for publish/rollback

Use `409` for stale versions, conflicting channel state, consumed/revoked approval, and illegal transitions. Use `403` for actor/delegation violations. Use `404` for cross-organization or inaccessible resources without leaking their existence.

## 6. Transaction and concurrency rules

- Lock in a single documented order: Release row, channel row, approval/delegation rows, then append event and update channel projection.
- Recheck actor identity, organization, exact Release hash, lifecycle state, approval status/expiry/revocation, and channel version inside the transaction.
- Persist command receipt/idempotency and event in the same transaction as the channel projection update.
- Unique constraints prevent duplicate publication/rollback command consumption.
- Concurrent publish/rollback/deprecate/revoke operations must produce one valid winner; losers receive a conflict and cannot overwrite a newer channel version.
- Never perform network calls, Tool calls, Agent dispatch, or external side effects inside lifecycle transactions.

## 7. Audit and integrity

Audit actions:

- `skill.release.publication_approved`
- `skill.release.published`
- `skill.release.deprecated`
- `skill.release.revoked`
- `skill.release.rollback`

Audit payloads include organization, Skill code, Release ID/hash, prior/next channel Release IDs, channel version, reason digest or bounded reason, actor identity digest, approval ID, and idempotency receipt. Do not include Skill content or secrets.

## 8. Required tests

### Domain and API

- Legal and illegal state transitions.
- Agent principal denied for every lifecycle mutation.
- Missing/revoked/expired/wrong-scope delegation denied.
- Creator cannot approve own publication or rollback.
- Approval bound to exact Release hash/channel/version; stale approval rejected.
- Revoked Release cannot be published or rolled back to.
- Deprecated Release cannot be silently reactivated.
- Cross-organization IDs return non-disclosing 404.
- Repeated idempotent command returns the original result; key reuse with a different request returns 409.
- Required reason validation and audit event assertions.

### PostgreSQL

- Event update/delete triggers reject mutation.
- Channel compare-and-swap prevents lost updates.
- Concurrent publish vs revoke; publish vs rollback; deprecate vs publish; duplicate command race.
- Current channel never references a revoked Release.
- Failure between event insert and channel update rolls back both.
- Migration upgrade, downgrade guard (must refuse destructive loss of lifecycle history), and re-upgrade.

### Explicit non-goals

P3.5.2 does not implement Agent installation, Agent capability projection, Runtime Skill discovery, Skill execution, Tool grants, external connectors, or automatic rollout. Those belong to P3.5.3 and P3.5.4 and must consume exact immutable Release IDs/hashes.
