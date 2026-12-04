[object Object]

## 13. CE-1.2.3.4 persistence and API

The assessment endpoint accepts no request body. The route first enforces organization membership and calls the existing owner/Agent-scoped Experience lookup. The service locks the Experience row, rejects a stale version/content hash, loads the verified snapshot, and calculates the assessment internally. Persistence uses the immutable assessment table and its unique target/policy constraint; repeated identical requests return the existing row. The assessor is system identity `ce1-quality-engine`.

A history endpoint returns at most 50 assessments for the same owner-authorized Experience. Neither endpoint mutates Experience review state or creates/promotes a Skill. CI #1081 passed on head `d382d579318cdf89575a7d116a9ace56f78fd6df`, including full pytest and PostgreSQL migration/integration checks.


Snapshot consistency: assessment creation holds the canonical Experience row lock and takes read locks on the bounded Occurrence, EvidenceRef, Run, Run Event, and Deliverable rows while the snapshot is verified and persisted. This prevents a source mutation from racing the assessment's verification window. The assessment itself remains an immutable point-in-time record. CI #1081 passed the assessment engine, snapshot loader, persistence, PostgreSQL immutability/concurrency, and migration round-trip coverage. The explicit assessment-route permission regression guard is added in CE-1.2.3.6; CI #1084 is pending.


The POST assessment operation is idempotent for a fixed Experience version, content hash, occurrence-set hash, assessment schema, and scoring policy. The database unique constraint is the final concurrency guard. The GET history operation is owner/Agent-scoped and caps page size at 50. API input contains no scoring or verification fields.


Evidence state semantics are explicit: a source row that no longer exists is `missing` and makes the assessment `incomplete`; a present source whose owner/run linkage or content hash no longer matches is `mismatch` and makes integrity `failed`. Unsupported source types remain a hard mismatch.
