[object Object]

## 13. CE-1.2.3.4 persistence and API

The assessment endpoint accepts no request body. The route first enforces organization membership and calls the existing owner/Agent-scoped Experience lookup. The service locks the Experience row, rejects a stale version/content hash, loads the verified snapshot, and calculates the assessment internally. Persistence uses the immutable assessment table and its unique target/policy constraint; repeated identical requests return the existing row. The assessor is system identity `ce1-quality-engine`.

A history endpoint returns at most 50 assessments for the same owner-authorized Experience. Neither endpoint mutates Experience review state or creates/promotes a Skill. Tests are authored and remain unexecuted.
