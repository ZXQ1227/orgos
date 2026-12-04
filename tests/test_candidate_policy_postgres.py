from __future__ import annotations

from uuid import uuid4

import pytest
from orgos_api.models import (
    Organization,
    SkillCandidatePolicy,
    SkillCandidatePolicyDecision,
)
from sqlalchemy import delete, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


@pytest.mark.asyncio
async def test_postgres_candidate_policy_definition_and_decisions_are_immutable(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=2, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id = uuid4()
    policy_id = uuid4()
    decision_id = uuid4()
    try:
        async with session_factory() as session:
            organization = Organization(
                id=organization_id,
                name="Candidate Policy Test",
                slug=f"candidate-policy-{organization_id.hex}",
            )
            session.add(organization)
            await session.flush()
            policy = SkillCandidatePolicy(
                id=policy_id,
                organization_id=organization_id,
                version="candidate-v1",
                status="draft",
                revision=1,
                min_occurrences=3,
                min_score=80,
                allowed_scoring_policy_versions=["ce1-quality-v1"],
                created_by_issuer="orgos",
                created_by_subject_id="policy-author",
                created_by_actor_type="human",
            )
            session.add(policy)
            await session.commit()

        async with session_factory() as session:
            policy = await session.get(SkillCandidatePolicy, policy_id)
            assert policy is not None
            policy.status = "approved"
            policy.revision = 2
            policy.approved_by_issuer = "orgos"
            policy.approved_by_subject_id = "policy-reviewer"
            policy.approved_by_actor_type = "human"
            decision = SkillCandidatePolicyDecision(
                id=decision_id,
                organization_id=organization_id,
                policy_id=policy_id,
                policy_version="candidate-v1",
                policy_revision=2,
                decision_type="approved",
                reason=None,
                actor_issuer="orgos",
                actor_subject_id="policy-reviewer",
                actor_type="human",
            )
            session.add(decision)
            await session.commit()

        async with session_factory() as mutation:
            with pytest.raises(DBAPIError, match="immutable"):
                await mutation.execute(
                    update(SkillCandidatePolicy)
                    .where(SkillCandidatePolicy.id == policy_id)
                    .values(min_score=99)
                )
                await mutation.commit()
            await mutation.rollback()

        async with session_factory() as mutation:
            with pytest.raises(DBAPIError, match="immutable"):
                await mutation.execute(
                    update(SkillCandidatePolicyDecision)
                    .where(SkillCandidatePolicyDecision.id == decision_id)
                    .values(reason="rewritten")
                )
                await mutation.commit()
            await mutation.rollback()
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()
