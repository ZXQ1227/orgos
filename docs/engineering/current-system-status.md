[object Object]

## CE-1.2.3.4 assessment persistence and API (unmerged PR #30)

A system-only assessment service now locks the Experience row, checks the caller's previously authorized version/content hash, loads and verifies the bounded evidence snapshot, runs the deterministic scorer, and inserts an immutable assessment with a database uniqueness guard. A repeated request resolves to the same policy/version/snapshot row. POST and bounded GET history endpoints are added behind the existing organization, human-owner, and Agent-scope checks.

The API accepts no score, evidence status, policy version, or assessor identity from the client. Assessments are system-attributed to `ce1-quality-engine`. This remains diagnostic and does not change Experience review status or create/promote Skills. Tests are authored, not executed.
