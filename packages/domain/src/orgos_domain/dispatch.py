from dataclasses import dataclass

RISK_RANK = {"low": 0, "medium": 1, "high": 2, "critical": 3}
STRATEGY_VERSION = "capability-fit-v1"


@dataclass(frozen=True)
class Requirement:
    code: str
    min_proficiency: int = 3


@dataclass(frozen=True)
class Capability:
    code: str
    proficiency: int
    verified: bool = True
    active: bool = True


@dataclass(frozen=True)
class Candidate:
    agent_id: str
    role_id: str
    status: str
    dispatch_enabled: bool
    risk_ceiling: str
    max_concurrency: int
    active_load: int
    capabilities: tuple[Capability, ...]
    display_name: str = ""
    role_name: str = ""


@dataclass(frozen=True)
class CandidateResult:
    agent_id: str
    eligible: bool
    score: float
    reasons: tuple[str, ...]
    capability_score: float
    capacity_score: float


def evaluate_candidate(
    candidate: Candidate,
    requirements: list[Requirement] | tuple[Requirement, ...],
    *,
    required_role_id: str | None,
    task_risk: str,
) -> CandidateResult:
    requirements = tuple(requirements)
    reasons: list[str] = []
    if candidate.status not in {"configured", "active"}:
        reasons.append("agent_not_available")
    if not candidate.dispatch_enabled:
        reasons.append("dispatch_disabled")
    if required_role_id and candidate.role_id != required_role_id:
        reasons.append("role_mismatch")
    if candidate.max_concurrency < 1 or candidate.active_load >= candidate.max_concurrency:
        reasons.append("capacity_exhausted")
    if RISK_RANK.get(candidate.risk_ceiling, -1) < RISK_RANK.get(task_risk, 99):
        reasons.append("risk_ceiling_insufficient")

    capability_map = {cap.code: cap for cap in candidate.capabilities if cap.active}
    matched = 0
    proficiency_total = 0.0
    for requirement in requirements:
        cap = capability_map.get(requirement.code)
        if cap is None or not cap.verified or cap.proficiency < requirement.min_proficiency:
            reasons.append(f"missing_verified_capability:{requirement.code}")
            continue
        matched += 1
        proficiency_total += cap.proficiency / 5

    capability_score = proficiency_total / len(requirements) if requirements else 1.0
    capacity_score = (
        max(0.0, (candidate.max_concurrency - candidate.active_load) / candidate.max_concurrency)
        if candidate.max_concurrency > 0 else 0.0
    )
    eligible = not reasons
    score = round((0.8 * capability_score + 0.2 * capacity_score) * 100, 2) if eligible else 0.0
    if eligible:
        reasons.append(f"matched_capabilities:{matched}/{len(requirements)}")
        available = candidate.max_concurrency - candidate.active_load
        reasons.append(f"available_capacity:{available}/{candidate.max_concurrency}")
    return CandidateResult(
        agent_id=candidate.agent_id,
        eligible=eligible,
        score=score,
        reasons=tuple(reasons),
        capability_score=round(capability_score, 4),
        capacity_score=round(capacity_score, 4),
    )


def rank_candidates(
    candidates: list[Candidate] | tuple[Candidate, ...],
    requirements: list[Requirement] | tuple[Requirement, ...],
    *,
    required_role_id: str | None,
    task_risk: str,
) -> list[CandidateResult]:
    results = [
        evaluate_candidate(
            candidate,
            requirements,
            required_role_id=required_role_id,
            task_risk=task_risk,
        )
        for candidate in candidates
    ]
    return sorted(results, key=lambda result: (not result.eligible, -result.score, result.agent_id))
