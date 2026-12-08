# P3.5.2-B Deprecation and Revocation

## Goal

Add a governed lifecycle boundary for immutable Skill Release packages after publication. Deprecation and revocation are represented by append-only lifecycle events. The prepared package row, package bytes, manifest, attestation, and source provenance remain immutable.

This slice does not install Skills into Agents and does not add Runtime discovery, pinning, execution, Tool invocation, or external side effects.

## Effective lifecycle state

```text
prepared --publish--> published --deprecate--> deprecated --revoke--> revoked
    |                       |                         |
    +-----------------------+-------------------------+
                            revoke
```

The state is resolved from the latest lifecycle transition event, not from `skill_releases.status`. The latter remains the immutable artifact's preparation status for compatibility with the P3.5.1 registry and its database guard.

- `prepared`: artifact exists but has not been published.
- `published`: at least one Channel publication event exists.
- `deprecated`: no longer eligible for new publication; existing Channel pointers remain for an explicit compatibility window. Consumers must check effective lifecycle state before accepting it.
- `revoked`: terminal. All Channel pointers referencing the Release are withdrawn and all Release-scoped grants are revoked.

A deprecated Release is not silently removed from existing Channels. Revocation is the hard stop.

## Commands and permissions

| Command | Token permission | Required active Release grant | Allowed source state |
| --- | --- | --- | --- |
| Deprecate | `skill_release.deprecate` | `manage_skill_release_lifecycle` | `published` |
| Revoke | `skill_release.revoke` | `revoke_skill_release` | `prepared`, `published`, `deprecated` |

Both commands require a verified human principal and a reason, expected state, and idempotency key. The Release preparer, Skill owner, and Candidate reviewer cannot perform the lifecycle transition.

Lifecycle and revocation grants may be issued while a Release is prepared, published, or deprecated so that deprecation never removes the path to emergency revocation. A publish grant may be issued while the Release is prepared or published (for promotion to additional Channels), never after deprecation or revocation. No new grants may be issued after revocation. Idempotent grant retries return the original grant record even after the lifecycle state changes.

## API

- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/deprecate`
- `POST /api/v1/organizations/{organization_id}/skill-releases/{release_id}/revoke`

Request:

```json
{
  "expected_state": "published",
  "reason": "A successor Release replaces this version.",
  "idempotency_key": "deprecate-release-0001"
}
```

For revocation, `expected_state` may be `prepared`, `published`, or `deprecated`.

Release detail/history responses expose `lifecycle_state`. Channel reads expose `current_release_lifecycle_state` for a non-empty pointer, so a deprecated current version is distinguishable without mutating the Channel pointer. After revocation the pointer is empty and the field is `null`.

## Deprecation propagation

Deprecation is one atomic database transaction:

1. Append a `deprecated` lifecycle event.
2. Invalidate every unconsumed publication approval for the Release.
3. Revoke active `publish_skill_release` grants.
4. Preserve lifecycle-management and emergency-revocation grants so an operator can still complete governance actions.
5. Write an audit event.

Existing Channel pointers remain unchanged. The lifecycle event is the authoritative signal that a Channel's current Release is deprecated. Any future Runtime discovery/installation resolver must reject it for new adoption and must surface the deprecation state to existing consumers.

## Revocation propagation

Revocation is one atomic database transaction:

1. Append the primary `revoked` lifecycle event.
2. Lock every Channel currently pointing at the Release.
3. Append one matching `revoked` event per affected Channel, with the expected and resulting Channel versions.
4. Flush those events before updating the Channel projection, satisfying the database event-bound trigger.
5. Clear every affected Channel pointer and increment each Channel version exactly once.
6. Invalidate all unconsumed publication approvals.
7. Revoke every active Release-scoped governance grant.
8. Write an audit event.

No replacement Release is selected automatically. A later publication must use its own approval and the new Channel version. This avoids turning revocation into an implicit rollback.

## Approval invalidation

A publication approval can transition exactly once from pending to either consumed or invalidated. These states are mutually exclusive. Invalidation records timestamp, actor identity, and reason; the database trigger prevents subsequent consumption or mutation.

## Idempotency and concurrency

- Lifecycle commands are bound to Release ID, package hash, expected state, reason, and human actor.
- A reused key with a different request is rejected.
- The Release row is locked before resolving and transitioning lifecycle state.
- Channel rows are locked in deterministic channel-name order.
- Channel projection updates are event-bound and version-incrementing.
- Grant revocation and approval invalidation happen in the same transaction as the lifecycle event.

## Boundaries and limitations

There is no Runtime consumer in this slice. Therefore, "propagation" means durable governance state, approval invalidation, grant revocation, and Channel pointer withdrawal. It does not claim that already-running or installed Agent processes are actively stopped. That requires the later installation/discovery and Runtime integration phases.

Package bytes remain available for authorized audit/history reads after deprecation or revocation; lifecycle state controls eligibility, not evidence retention.
