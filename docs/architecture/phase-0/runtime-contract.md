# Runtime Contract

Status: **Proposed normative contract**  
Applies to Local Runtime and Remote Runtime.

## 1. Definition

A Runtime is an independently addressable execution environment with its own lifecycle, deployment identity, operational health, capability set, and execution boundary. A Runtime is not an Organization and is not a Desktop process.

Every execution has exactly one owning Organization and exactly one executing Runtime:
- `organization_id`: who owns and governs the work.
- `runtime_id`: where the work is executed.
- `execution_id`: the durable execution identity within that scope.

## 2. Topology

- An Organization may bind to multiple Runtimes, such as local-development, staging, and production.
- A Runtime may host multiple Organizations, provided tenant isolation is enforced for every request, query, event, cache key, artifact, and worker claim.
- The association is represented by a Runtime Binding, not inferred from network reachability.
- A binding declares environment purpose, status, permitted capabilities, and policy constraints.
- Removing a binding prevents new work and follows an explicit drain/revoke policy for existing work.

## 3. Contract surface

The contract is logical. It does not require every operation to be a public HTTP endpoint.

| Capability | Required semantics |
|---|---|
| Identity | Authenticate client/service and resolve organization binding |
| Register / Describe | Stable Runtime ID, deployment metadata, supported contract versions |
| Health / Readiness | Distinguish process liveness from dependency readiness |
| Capabilities | Declare supported execution, tool, storage, and sandbox capabilities |
| Start / Stop | Lifecycle operations authorized for the Runtime owner/operator |
| Submit | Idempotent task/execution submission with organization scope |
| Observe | Durable state plus ordered event cursor |
| Cancel | Authorized cancellation request with terminal-state semantics |
| Recover | Evidence-based recovery, preserving execution and idempotency identity |
| Upgrade | Report current version and supported upgrade path |
| Export / Import | Explicit, scoped, validated asset/data transfer; not raw runtime cloning |

## 4. Request context

Every privileged Runtime operation must carry or resolve a verified context:

- organization ID;
- authenticated principal (human, service principal, or delegated worker);
- membership / service grant and authorization decision;
- runtime ID and binding;
- session or delegation identity;
- request/correlation ID;
- contract version;
- expiry and revocation state where applicable.

The server resolves trusted context from credentials and persisted state. Client-provided context is a selector, not proof.

## 5. Execution invariants

1. An execution belongs to one Organization and runs on one Runtime.
2. A task may be retried within the same execution according to its recovery policy; a new execution is not an implicit replay.
3. Worker claims use leases and fencing so stale workers cannot commit after losing ownership.
4. Tool execution revalidates the current grant, policy, approval, and delegation at the execution boundary.
5. Recovery revalidates current authorization and preserves the original idempotency key and evidence chain.
6. Unknown external outcomes are not automatically replayed.
7. Runtime disconnection does not imply execution cancellation.
8. Desktop shutdown does not terminate a Remote Runtime execution.
9. Runtime shutdown follows graceful drain/checkpoint policy; forced termination is treated as a crash and enters recovery.
10. A Runtime never trusts another Runtime's database writes or local process state as authorization evidence.

## 6. Transport

- Local Desktop-to-Runtime management: private Unix domain socket on macOS; equivalent OS-protected local IPC on other platforms.
- Local Workspace-to-API: loopback-only endpoint or an authenticated local bridge; no wildcard bind by default.
- Remote Desktop-to-Server: HTTPS for request/response and WSS for live events.
- Internal services: private service network and service identity; never expose database, queue, worker control, or Sandbox sockets publicly.
- Transport security does not replace application-level authorization.

## 7. Contract versioning

Every Runtime advertises:
- contract major/minor version;
- API version range;
- capability identifiers and versions;
- Runtime build/version;
- schema compatibility level.

Major versions may break compatibility. Minor versions add backward-compatible optional behavior. Patch versions fix defects without changing the contract. Unknown required capabilities fail closed; optional unknown capabilities may be ignored.

## 8. Local and Remote implementations

Local and Remote implement the same logical contract but may use different supervisors and deployment backends:
- Local: Desktop-managed Runtime supervisor and managed Linux VM on macOS.
- Remote: self-hosted Linux services managed by the server deployment system.

The Runtime Contract does not expose Docker-specific concepts to the Workspace.
