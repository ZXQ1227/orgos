# P3.5.2-A Governed Skill Release API

P3.5.2-A adds human-authorized publication commands for immutable Skill Release artifacts. It does not install Skills into Agents, expose Runtime discovery, pin Runtime versions, execute Skill content, invoke Tools, or create external side effects.

## Governance sequence

1. A governance manager grants `publish_skill_release` to two distinct human principals for the prepared Release.
2. The designated approver creates a short-lived publication approval bound to the exact package SHA-256, Channel name, and expected Channel version.
3. A different designated publisher consumes that approval and advances the Channel pointer.
4. The API exposes the Channel projection and append-only lifecycle history for audit.

The approver, publisher, Release preparer, Skill owner, and Candidate reviewer must be distinct where applicable. A principal cannot grant itself Release authority.

## API permissions

| Operation | Signed API token permission | Additional Release-scoped check |
| --- | --- | --- |
| Create/revoke governance grant | `skill_release.governance.manage` | Grantor or organization administrator may revoke |
| Create publication approval | `skill_release.approve` | Active `publish_skill_release` grant |
| Publish | `skill_release.publish` | Active `publish_skill_release` grant and independent publisher |
| Read grants, Channel, lifecycle history | `org.read` | Organization membership |

All commands require a verified human principal and organization-scoped API access. Service principals cannot issue grants, approve, or publish.

## Endpoints

- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants`
- `GET /api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants`
- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants/{grant_id}/revoke`
- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/publication-approvals`
- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/publish`
- `GET /api/v1/organizations/{organization_id}/skill-releases/{release_id}/channels/{channel}`
- `GET /api/v1/organizations/{organization_id}/skill-releases/{release_id}/lifecycle`

Existing Candidate-scoped Release preparation, metadata, history and artifact download endpoints remain available.

## Request examples

Create a grant:

```json
{
  "permission": "publish_skill_release",
  "grantee_issuer": "orgos",
  "grantee_subject_id": "user:release-approver",
  "idempotency_key": "grant-approver-0001"
}
```

Create a publication approval:

```json
{
  "action": "publish",
  "channel": "stable",
  "expected_channel_version": 0,
  "reason": "Release passed evaluation and independent review",
  "expires_in_seconds": 900,
  "idempotency_key": "approve-release-0001"
}
```

Publish using the returned approval ID:

```json
{
  "approval_id": "00000000-0000-0000-0000-000000000000",
  "expected_channel_version": 0,
  "idempotency_key": "publish-release-0001"
}
```

The example approval ID is illustrative; clients must use the ID returned by the approval endpoint.

## Invariants

- Release package bytes, manifest, attestation, and prepared artifact row are immutable.
- Publication is represented by an append-only `published` lifecycle event and a versioned Channel pointer. The Release row's `status` is not rewritten to claim publication.
- Approval is single-use, expires after 60–3600 seconds, and is bound to the exact Release hash and expected Channel version.
- The Channel version advances exactly once per publication and the database requires a matching lifecycle event before accepting the projection update.
- Grant identity and scope are immutable. The only permitted grant update is one-way revocation.
- Lifecycle events are append-only. Approval records are immutable except one-time consumption.
- Idempotency keys are organization-scoped; reusing a key with a different request is rejected.
- Cross-organization and cross-Skill references are constrained by composite foreign keys.

## Deliberate non-goals

P3.5.2-A does not implement deprecation, revocation of a published Release, rollback, Agent installation/discovery, Runtime release pinning, or Skill execution. Those remain later governed lifecycle/runtime slices.
