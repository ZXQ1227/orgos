from orgos_domain.dispatch import Candidate, Capability, Requirement, rank_candidates


def candidate(
    agent_id: str,
    *,
    role: str = "role-a",
    risk: str = "medium",
    enabled: bool = True,
    status: str = "active",
    concurrency: int = 2,
    load: int = 0,
    capabilities: tuple[Capability, ...] = (),
) -> Candidate:
    return Candidate(
        agent_id=agent_id,
        role_id=role,
        status=status,
        dispatch_enabled=enabled,
        risk_ceiling=risk,
        max_concurrency=concurrency,
        active_load=load,
        capabilities=capabilities,
    )


def test_verified_capability_candidate_ranks_first() -> None:
    requirements = [Requirement("research.synthesis", 3)]
    results = rank_candidates(
        [
            candidate("b", capabilities=(Capability("research.synthesis", 4),), load=1),
            candidate("a", capabilities=(Capability("research.synthesis", 5),), load=0),
        ],
        requirements,
        required_role_id="role-a",
        task_risk="low",
    )
    assert [item.agent_id for item in results if item.eligible] == ["a", "b"]


def test_unverified_or_insufficient_capability_is_rejected() -> None:
    results = rank_candidates(
        [
            candidate("unverified", capabilities=(Capability("research.synthesis", 5, False),)),
            candidate("low", capabilities=(Capability("research.synthesis", 2),)),
        ],
        [Requirement("research.synthesis", 3)],
        required_role_id=None,
        task_risk="low",
    )
    assert all(not item.eligible for item in results)


def test_role_risk_and_capacity_are_hard_constraints() -> None:
    results = rank_candidates(
        [
            candidate("wrong-role", role="role-b", capabilities=(Capability("x", 5),)),
            candidate("risk", risk="low", capabilities=(Capability("x", 5),)),
            candidate("full", load=2, capabilities=(Capability("x", 5),)),
        ],
        [Requirement("x", 3)],
        required_role_id="role-a",
        task_risk="high",
    )
    assert all(not item.eligible for item in results)


def test_no_requirements_uses_capacity_score_and_stable_tiebreak() -> None:
    results = rank_candidates(
        [candidate("z"), candidate("a")],
        [],
        required_role_id=None,
        task_risk="low",
    )
    assert [item.agent_id for item in results] == ["a", "z"]
    assert results[0].score == 100
