# P3.3 Memory Foundation: Ownership, Scope & Migration ADR

- Status: Proposed for implementation on `workbench/p3-3-memory-foundation`
- Decision owner: OrgOS product/architecture
- Supersedes: no prior ADR
- Related: CE-1 Experience Foundation, CE-1 owner decision `user_agent`

## Context

CE-1 persists Experience ownership as the verified original human delegation identity (`owner_issuer`, `owner_subject_id`, `owner_actor_type=human`) and separately records `source_agent_id`. The confirmed CE-1 target is that a user's default Experience owner is their `user_agent`. These are different concepts and must not be collapsed into one identifier.

There is no general User table. Organization membership and Agent scope are authorization inputs, not proof that an organization administrator may read a person's private learning data. Existing Experience access is intentionally restricted to the original human subject.

## Decisions

### Memory scopes

| Scope | Owner | Read boundary | Lifetime |
|---|---|---|---|
| `agent_private` | One Agent | Exact owner Agent only | Durable until archived/revoked/expired |
| `user_private` | User's bound `user_agent` plus verified human principal | Same verified issuer+subject and active binding; the bound user Agent may act only within its delegated identity | Durable, optional expiry |
| `org_shared` | Publishing Agent / human owner | Only owner or explicitly granted Agent/principal | Durable, grant expiry/revocation applies |
| `task_session` | Task execution context | Exact organization + task + authorized Agent context | Mandatory expiry; not promoted automatically |

A Memory grant authorizes read access to that Memory only. It does not create Tool grants, change Agent capabilities, or authorize execution.

### Record contract

Every Memory has organization, scope, owner references, type, bounded title/summary/content, canonical content hash, status, optimistic version, creator, timestamps and optional expiry. Evidence is stored only as source type, source identifier and source hash. Raw prompts, provider messages, tool inputs/outputs and deliverable bodies are not copied.

### Experience ownership compatibility

1. Preserve all existing Experience owner columns and their original signed delegation provenance.
2. Add an explicit per-organization human-to-`user_agent` binding. The binding is created/activated only through an authenticated, audited operation that verifies the Agent belongs to the organization and the requesting human controls the binding.
3. Do not infer a binding from `source_agent_id`, Agent membership, organization administration, or matching display names.
4. Existing Experience rows remain `legacy_human` owned. No automatic owner rewrite or read-scope expansion occurs during schema migration.
5. Historical adoption is opt-in and per binding. It must create an auditable adoption record, preserve original issuer/subject/source Agent and original hashes, and use a version-checked operation. Until then, legacy reads remain subject-only.
6. New Experience extraction may use `user_agent` ownership only after an active binding is present. If absent, extraction must remain pending/blocked rather than silently falling back to an arbitrary Agent or organization scope.
7. Revoking a binding immediately prevents user-agent mediated access. It does not erase historical provenance or transfer ownership to an administrator.

### Authorization and retrieval

- Apply organization, status, expiry, scope, identity, Agent and explicit-grant predicates in SQL before any relevance ranking.
- Do not fetch a broad tenant corpus and filter it after vector/keyword search.
- Retrieval ranking may only operate on already-authorized rows.
- Cross-organization and unauthorized object lookups return 404 where existence disclosure is possible.
- Revocation, expiry, archive and binding deactivation are checked on every read, not cached as permanent grants.

### Lifecycle

- Statuses: `active`, `revoked`, `archived`, `expired`.
- Mutations require `expected_version`; stale writes return 409.
- Expiry is enforced at read time and may be materialized to `expired` asynchronously.
- Evidence references are revalidated at access time; unavailable or hash-mismatched sources fail closed.
- Memory content is structured and bounded; no executable code, tool arguments, credential material or arbitrary provider transcript fields.

## Migration plan

- Migration 0035 creates the owner-binding, Memory, Evidence-reference and explicit-grant tables.
- Migration 0036 adds `owner_model` and `owner_agent_id` to extraction jobs and Experiences. Existing rows default to `legacy_human` with no Agent owner; newly requested extraction jobs require an active `user_agent` binding and persist `owner_model=user_agent`.
- The canonical Experience identity index includes owner mode, so legacy and user-Agent-owned records do not collide. The unique human-to-user_agent binding fixes one Agent owner per principal and organization; the Agent owner ID is persisted and foreign-key validated separately.
- Neither migration rewrites existing Experience rows or broadens their visibility.
- A later migration adds explicit Experience owner-mode metadata only when the extraction service and per-record adoption flow are ready.
- Backfill is a separate audited command with dry-run, count reconciliation, idempotency, checkpointing and rollback plan. No implicit all-tenant migration.
- Downgrade drops only new P3.3 tables; it does not mutate or delete CE-1 Experience data.

## Rollout gates

1. Owner binding lifecycle and revocation tests.
2. Memory scope CRUD and SQL authorization tests.
3. Cross-org / cross-Agent / expired / revoked / archived isolation tests.
4. Evidence source/hash verification tests.
5. Runtime retrieval integration proving authorization precedes ranking.
6. PostgreSQL migration upgrade/downgrade/re-upgrade and full CI.
7. Browser acceptance for Memory governance surfaces before leaving Draft.

## Non-goals

- No vector database dependency in this foundation slice.
- No automatic long-term memory extraction from raw chat transcripts.
- No automatic Tool grant, Skill release, or Runtime execution authority.
