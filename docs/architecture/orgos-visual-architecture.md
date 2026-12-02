# OrgOS Visual Architecture

This page provides two complementary views of OrgOS:

1. **System architecture** — the runtime boundaries and major components.
2. **Work lifecycle** — how a goal moves through planning, governed execution, review, and recovery.

These diagrams describe the merged `main` baseline. They intentionally distinguish implemented runtime paths from experimental or incomplete boundaries.

## 1. System architecture

```mermaid
flowchart TB
    H["Human Operator"] --> UI["OrgOS Operator Console<br/>Next.js"]
    UI <--> API["Business API<br/>FastAPI · signed bearer auth<br/>organization + route authorization"]

    subgraph DOMAIN["Organization & Work Domain"]
      ORG["Organization / Department / Role"]
      AG["Agent Registry & Capabilities"]
      GOAL["Goals · Tasks · Dependencies"]
      PLAN["Planning · Approval · Dispatch"]
      ORG --> AG
      GOAL --> PLAN
      AG --> PLAN
    end

    API <--> DOMAIN

    subgraph RUNTIME["Execution Control Plane"]
      AR["Agent Runtime<br/>durable runs · leases · events"]
      GOV["Runtime Governance<br/>pause · limits · budgets · approvals"]
      TR["Tool Runtime<br/>registry · grants · schema validation"]
      TW["Dedicated Tool Worker"]
      REC["Recovery & Operator Intervention<br/>evidence · idempotency · replay safeguards"]
      AR --> GOV
      AR --> TR
      TR --> TW
      TW --> REC
      REC --> AR
    end

    PLAN --> AR
    AR --> DB[("PostgreSQL<br/>authoritative business + execution state")]
    GOV <--> DB
    TR <--> DB
    TW <--> DB
    REC <--> DB

    AR <--> MODEL["Model Provider Adapter<br/>OpenAI-compatible"]
    TW --> EXEC["Registered Tool Executors"]
    EXEC --> CALC["Calculator"]
    EXEC -. "experimental · disabled by default" .-> SB["Python Sandbox<br/>constrained container · Unix socket"]

    API --> AUDIT["Audit & Runtime Events"]
    AR --> AUDIT
    TW --> AUDIT
    REC --> AUDIT
    AUDIT --> DB

    classDef human fill:#f4f4f5,stroke:#52525b,color:#18181b
    classDef domain fill:#eff6ff,stroke:#2563eb,color:#172554
    classDef runtime fill:#ecfdf5,stroke:#059669,color:#064e3b
    classDef caution fill:#fff7ed,stroke:#ea580c,color:#7c2d12
    class H,UI human
    class ORG,AG,GOAL,PLAN domain
    class AR,GOV,TR,TW,REC runtime
    class SB caution
```

### Boundary notes

- PostgreSQL is the source of truth for organization, task, execution, approval, and audit state.
- Agents and model providers do not receive direct database access or unrestricted infrastructure credentials.
- Tool calls are routed through the Tool Runtime. The current executor set is intentionally limited; do not infer browser, shell, filesystem, or arbitrary network tools.
- API authentication and organization/route authorization are enforced on the HTTP boundary. Resource-level authorization coverage remains partial.
- Worker delegation is run-scoped on the merged mainline. Global identity-provider revocation and Sandbox identity isolation remain in progress outside main.
- The Python sandbox is experimental containment, not a hardened hostile-code or production multi-tenant boundary.

## 2. Goal-to-deliverable lifecycle

```mermaid
flowchart TD
    A(["Organizational goal"]) --> B["Break down into owned tasks"]
    B --> C["Resolve dependencies & required capabilities"]
    C --> D["Plan and assign eligible Agent"]
    D --> E{"Approval required?"}
    E -- Yes --> F["Human reviews planned execution"]
    F -->|Approved| G["Create durable Agent Run"]
    F -->|Rejected| X["Return for revision / stop"]
    E -- No --> G

    G --> H["Agent receives bounded task context"]
    H --> I["Model reasons and requests a tool"]
    I --> J["Tool Runtime checks registry, Agent grant & schema"]
    J --> K{"Policy / approval gate"}
    K -- Denied --> L["Reject call and record event"]
    K -- Approval needed --> M["Human approves or rejects"]
    M -- Rejected --> L
    M -- Approved --> N["Tool Worker claims and rechecks authority"]
    K -- Allowed --> N
    N --> O["Execute registered tool"]
    O --> P["Persist result, hashes, events & audit"]
    P --> Q{"Agent task complete?"}
    Q -- No --> H
    Q -- Yes --> R["Deliverable submitted for review"]
    R --> S{"Accepted?"}
    S -- Yes --> T(["Task completed"])
    S -- No --> U["Revise / reassign / retry under policy"]
    U --> H

    N -. "timeout / crash / ambiguous side effect" .-> V["Unknown outcome"]
    V --> W["Collect evidence & operator decision"]
    W --> Y{"Safe recovery decision?"}
    Y -- Replay authorized with original idempotency context --> N
    Y -- No / unresolved --> Z["Hold for investigation"]
```

### What the lifecycle guarantees (and does not guarantee)

- Durable runs, worker leases, execution events, approvals, and deliverables are implemented.
- Tool execution rechecks relevant registry/grant and run authority at execution time.
- Recovery preserves evidence and idempotency context; ambiguous non-idempotent outcomes are not blindly replayed.
- Exactly-once external side effects are not a blanket guarantee. They depend on a concrete downstream adapter and verified downstream idempotency behavior.
- The diagram shows the control flow, not a claim that every possible failure mode or resource-level authorization edge is already closed.

## 3. Current maturity

| Capability | Mainline maturity |
|---|---|
| Organization, Agent, Goal and Task model | Implemented |
| Planning, assignment and dispatch | Implemented |
| Durable Agent Runtime | Implemented |
| Governed Tool Runtime and provider tool calling | Implemented |
| Runtime governance and operator controls | Implemented |
| Evidence-based recovery and replay safeguards | Implemented; downstream guarantees are adapter-specific |
| Signed API authentication and organization/route authorization | Enforced at HTTP boundary |
| Resource-level authorization | Partial |
| Run-scoped worker identity and revocation | Enforced on current Agent/Tool execution and recovery replay paths |
| Global identity revocation and Sandbox identity isolation | In progress; not merged into main |
| Python sandbox | Experimental; disabled by default |

For the authoritative status and deployment boundary, see [Current System Status](../engineering/current-system-status.md).

## 4. Related architecture documents

- [Agent Execution Runtime](phase-2-3-agent-execution-runtime.md)
- [Execution Console and Runtime Governance](phase-2-3-1-execution-control-plane.md)
- [Agent Tool Runtime and Sandbox](phase-2-4-agent-tool-runtime-sandbox.md)
- [Tool Calling Integration](phase-2-4-1-tool-calling-integration.md)
- [Runtime Reliability and Security](phase-2-4-2-runtime-reliability-security.md)
- [Tool Recovery and Operator Intervention](phase-2-4-3-tool-recovery-operator-intervention.md)
- [Recovery Verification and Replay Safety](phase-2-4-3-1-recovery-verification-replay-safety.md)
- [Current System Status](../engineering/current-system-status.md)
