"""Real PostgreSQL concurrency coverage for Experience job claiming."""
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from orgos_api.experience_service import claim_extraction_job
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    ExperienceExtractionJob,
    Organization,
    Role,
    Role,
    Task,
)


async def _seed_jobs(session_factory, count: int = 2):
    organization_id = uuid4()
    role_id = uuid4()
    agent_id = uuid4()
    task_id = uuid4()
    run_ids = [uuid4() for _ in range(count)]
    job_ids = [uuid4() for _ in range(count)]

    async with session_factory() as session:
        session.add(Organization(id=organization_id, name="CEE concurrency", slug=f"cee-{organization_id.hex}"))
        session.add(Role(
            id=role_id,
            organization_id=organization_id,
            name="Test role",
            code=f"cee-{organization_id.hex}",
            responsibility="Test-only role",
            authority_scope=[],
            risk_ceiling="low",
        ))
        session.add(AgentInstance(
            id=agent_id,
            organization_id=organization_id,
            role_id=role_id,
            display_name="CEE test agent",
            config={},
            max_concurrency=1,
            dispatch_enabled=True,
        ))
        session.add(Task(
            id=task_id,
            organization_id=organization_id,
            title="CEE concurrency task",
            description="Test-only task",
            acceptance_criteria=[],
        ))
        for index, run_id in enumerate(run_ids):
            session.add(AgentRun(
                id=run_id,
                organization_id=organization_id,
                task_id=task_id,
                agent_id=agent_id,
                status="completed",
                risk_level="low",
                action_hash="a" * 64,
                idempotency_key=f"cee-run-{organization_id.hex}-{index}",
                delegation_payload={},
                delegation_signature="test-signature",
            ))
            session.add(ExperienceExtractionJob(
                id=job_ids[index],
                organization_id=organization_id,
                source_run_id=run_id,
                source_agent_id=agent_id,
                owner_issuer="orgos",
                owner_subject_id="user:cee-concurrency",
                owner_actor_type="human",
                requested_by="user:cee-concurrency",
                extractor_version="cee-test-v1",
                idempotency_key=f"cee-job-{organization_id.hex}-{index}",
                status="queued",
                attempt_count=0,
                max_attempts=3,
                lease_generation=0,
                created_at=datetime.now(UTC) - timedelta(seconds=count - index),
            ))
        await session.commit()
    return organization_id, job_ids


@pytest.mark.asyncio
async def test_postgres_skip_locked_claims_a_different_job_while_first_is_locked(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory)

    try:
        async with session_factory() as first_session:
            async with first_session.begin():
                await first_session.scalar(
                    select(ExperienceExtractionJob)
                    .where(ExperienceExtractionJob.id == job_ids[0])
                    .with_for_update()
                )

                async with session_factory() as second_session:
                    second_claim = await claim_extraction_job(second_session, "worker-b")

                assert second_claim == (job_ids[1], 1)

        async with session_factory() as third_session:
            first_claim = await claim_extraction_job(third_session, "worker-c")

        assert first_claim == (job_ids[0], 1)

        async with session_factory() as verify_session:
            jobs = (
                await verify_session.scalars(
                    select(ExperienceExtractionJob)
                    .where(ExperienceExtractionJob.id.in_(job_ids))
                    .order_by(ExperienceExtractionJob.id)
                )
            ).all()
            assert {job.lease_owner for job in jobs} == {"worker-b", "worker-c"}
            assert {job.lease_generation for job in jobs} == {1}
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(delete(Task).where(Task.organization_id == organization_id))
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(delete(Organization).where(Organization.id == organization_id))
            await cleanup.commit()
        await engine.dispose()
