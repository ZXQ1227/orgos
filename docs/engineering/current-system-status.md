[object Object]

## CE-1.2.3.4 assessment persistence and API (unmerged PR #30)

A system-only assessment service now locks the Experience row, checks the caller's previously authorized version/content hash, loads and verifies the bounded evidence snapshot, runs the deterministic scorer, and inserts an immutable assessment with a database uniqueness guard. A repeated request resolves to the same policy/version/snapshot row. POST and bounded GET history endpoints are added behind the existing organization, human-owner, and Agent-scope checks.

The API accepts no score, evidence status, policy version, or assessor identity from the client. Assessments are system-attributed to `ce1-quality-engine`. This remains diagnostic and does not change Experience review status or create/promote Skills. Tests are authored, not executed.


The latest CE-1.2.3.4 slice also holds the Experience row while evaluating, then takes read locks on the bounded occurrence/evidence/source rows so the stored assessment represents a coherent verified snapshot. The route has no client-supplied assessment payload. CI and runtime database validation are still pending.


Assessment endpoints are now present on the PR branch: POST creates or returns the immutable system assessment for the current snapshot; GET returns a bounded history (maximum 50). Both require organization membership plus the existing owner and Agent-scoped Experience lookup. The service uses a row lock and unique target/policy constraint for race-safe idempotency. No client score, policy, evidence status, or assessor is accepted.


Evidence verification distinguishes missing source rows (incomplete assessment) from present-but-mutated or mislinked sources (failed integrity). Unsupported evidence source types remain hard failures.
