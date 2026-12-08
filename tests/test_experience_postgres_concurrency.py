"""Real PostgreSQL concurrency coverage for Experience job claiming."""
import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import HTTPException
from orgos_api import experience_assessment_service as assessment_service
from orgos_api.api_authorization import current_actor_context
from orgos_api.config import settings
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_fingerprint import (
    FINGERPRINT_VERSION,
    canonical_sha256,
    fingerprint_v2,
    normalize_pattern_v2,
)
from orgos_api.experience_schemas import SkillCandidateCreate
from orgos_api.experience_service import (
    _finalize_job_with_fencing,
    claim_extraction_job,
    create_extraction_job,
    process_extraction_job,
)
from orgos_api.identity_revocation import assert_identity_active, revoke_identity
from orgos_api.memory_service import (
    _active_user_binding,
    _canonical_content,
    revoke_experience_owner_binding,
    revoke_memory_grant,
    search_memories,
    verify_memory_evidence,
)
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    AgentRunEvent,
    AuditEvent,
    Experience,
    ExperienceAssessment,
    ExperienceEvidenceRef,
    ExperienceExtractionJob,
    ExperienceOccurrence,
    ExperienceOwnerBinding,
    IdentityRevocation,
    IdentitySubjectLock,
    MemoryAccessGrant,
    MemoryEvidenceRef,
    MemoryRecord,
    Organization,
    Role,
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidatePolicy,
    SkillCandidatePolicyDecision,
    SkillCandidateRevision,
    Task,
)
from orgos_api.worker_identity import create_worker_delegation
from sqlalchemy import delete, func, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


async def _seed_jobs(session_factory, count: int = 2):
    organization_id = uuid4()
    role_id = uuid4()
    agent_id = uuid4()
    task_id = uuid4()
    run_ids = [uuid4() for _ in range(count)]
    job_ids = [uuid4() for _ in range(count)]

    async with session_factory() as session:
        session.add(
            Organization(
                id=organization_id,
                name="CEE concurrency",
                slug=f"cee-{organization_id.hex}",
            )
        )
        # Flush each parent before inserting dependent rows. These fixtures
        # intentionally avoid ORM relationships, so make FK ordering explicit.
        await session.flush()
        session.add(Role(
            id=role_id,
            organization_id=organization_id,
            name="Test role",
            code=f"cee-{organization_id.hex}",
            responsibility="Test-only role",
            authority_scope=[],
            risk_ceiling="low",
        ))
        await session.flush()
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
        await session.flush()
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
async def test_postgres_v2_canonical_identity_is_unique_without_merging_v1(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=3, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=4)

    def experience_for(job: ExperienceExtractionJob, fingerprint_version: int) -> Experience:
        return Experience(
            organization_id=organization_id,
            extraction_job_id=job.id,
            source_run_id=job.source_run_id,
            source_agent_id=job.source_agent_id,
            owner_issuer=job.owner_issuer,
            owner_subject_id=job.owner_subject_id,
            owner_actor_type=job.owner_actor_type,
            experience_type="execution_pattern",
            title="Canonical identity test",
            summary="Same owner-scoped pattern",
            details_json={"outcome": "completed"},
            confidence=0.8,
            fingerprint="c" * 64,
            fingerprint_version=fingerprint_version,
            content_hash="d" * 64,
            extractor_version=job.extractor_version,
        )

    try:
        async with session_factory() as session:
            jobs = [
                await session.get(ExperienceExtractionJob, job_id)
                for job_id in job_ids
            ]
            assert all(job is not None for job in jobs)

            # Legacy v1 rows may contain duplicate patterns across Runs. They
            # remain separate and must not be merged by the v2 migration.
            session.add_all([
                experience_for(jobs[0], 1),
                experience_for(jobs[1], 1),
            ])
            await session.flush()

            session.add(experience_for(jobs[2], 2))
            await session.flush()

            # The v2 partial unique index is the cross-Run concurrency
            # boundary for the complete owner/Agent/type/fingerprint tuple.
            session.add(experience_for(jobs[3], 2))
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceAssessment).where(
                    ExperienceAssessment.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_concurrent_extraction_requests_are_idempotent(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]
    subject_id = f"cee-idempotency-{uuid4().hex}"
    idempotency_key = f"cee-request-{uuid4().hex}"
    monkeypatch.setattr(
        settings,
        "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )
    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            run = await setup.get(AgentRun, job.source_run_id)
            assert run is not None
            task_id = run.task_id
            agent_id = job.source_agent_id
            setup.add(ExperienceOwnerBinding(
                organization_id=organization_id,
                owner_issuer="orgos",
                owner_subject_id=subject_id,
                user_agent_id=agent_id,
                status="active",
                adopt_legacy_experiences=False,
                version=1,
                created_by=subject_id,
            ))
            payload, signature = create_worker_delegation(
                {
                    "iss": "orgos",
                    "sub": subject_id,
                    "actor_type": "human",
                    "org_ids": [str(organization_id)],
                    "agent_ids": [str(job.source_agent_id)],
                    "permissions": ["org.read", "org.write", "tool.invoke"],
                },
                run.id,
                organization_id,
                job.source_agent_id,
            )
            run.delegation_payload = payload
            run.delegation_signature = signature
            await setup.delete(job)
            await setup.commit()

        async def submit_request() -> object:
            token = current_actor_context.set({
                "iss": "orgos",
                "sub": subject_id,
                "actor_type": "human",
                "org_ids": [str(organization_id)],
                "agent_ids": [str(agent_id)],
                "permissions": ["org.read", "org.write", "tool.invoke"],
            })
            try:
                async with session_factory() as session:
                    return await create_extraction_job(
                        session,
                        organization_id,
                        task_id,
                        run.id,
                        idempotency_key,
                    )
            finally:
                current_actor_context.reset(token)

        first, second = await asyncio.gather(submit_request(), submit_request())
        assert first.id == second.id
        assert first.owner_model == "user_agent"
        assert first.owner_agent_id == agent_id

        token = current_actor_context.set({
            "iss": "orgos",
            "sub": subject_id,
            "actor_type": "human",
            "org_ids": [str(organization_id)],
            "agent_ids": [str(agent_id)],
            "permissions": ["org.read", "org.write", "tool.invoke"],
        })
        try:
            async with session_factory() as conflict_session:
                with pytest.raises(HTTPException) as conflict:
                    await create_extraction_job(
                        conflict_session,
                        organization_id,
                        task_id,
                        run.id,
                        f"different-{uuid4().hex}",
                    )
                assert conflict.value.status_code == 409
        finally:
            current_actor_context.reset(token)

        async with session_factory() as verify:
            jobs = await verify.scalars(
                select(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id,
                    ExperienceExtractionJob.source_run_id == run.id,
                )
            )
            persisted_jobs = list(jobs.all())
            assert len(persisted_jobs) == 1
            assert persisted_jobs[0].id == first.id
            assert persisted_jobs[0].idempotency_key == idempotency_key
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.run_id == run.id,
                    AgentRunEvent.event_type == "experience.extraction_requested",
                )
            ) == 1
            assert await verify.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.organization_id == organization_id,
                    AuditEvent.action == "experience.extraction.requested",
                )
            ) == 1
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(ExperienceOwnerBinding).where(
                    ExperienceOwnerBinding.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.execute(
                delete(IdentityRevocation).where(
                    IdentityRevocation.issuer == "orgos",
                    IdentityRevocation.subject_id == subject_id,
                )
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == "orgos",
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()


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


@pytest.mark.asyncio
async def test_postgres_experience_evidence_event_and_job_commit_atomically(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)

    try:
        async with session_factory() as session:
            job = await session.get(ExperienceExtractionJob, job_ids[0])
            assert job is not None
            experience = Experience(
                organization_id=organization_id,
                extraction_job_id=job.id,
                source_run_id=job.source_run_id,
                source_agent_id=job.source_agent_id,
                owner_issuer=job.owner_issuer,
                owner_subject_id=job.owner_subject_id,
                owner_actor_type="human",
                experience_type="execution_pattern",
                title="Atomicity test",
                summary="Must roll back as a unit",
                details_json={"pattern": "test"},
                confidence=0.9,
                status="pending_review",
                fingerprint="a" * 64,
                content_hash="b" * 64,
                extractor_version=job.extractor_version,
            )
            session.add(experience)
            await session.flush()
            occurrence = ExperienceOccurrence(
                organization_id=organization_id,
                experience_id=experience.id,
                extraction_job_id=job.id,
                source_run_id=job.source_run_id,
                source_agent_id=job.source_agent_id,
                fingerprint=experience.fingerprint,
                observed_at=datetime.now(UTC),
            )
            session.add(occurrence)
            await session.flush()
            session.add(ExperienceEvidenceRef(
                organization_id=organization_id,
                experience_id=experience.id,
                occurrence_id=occurrence.id,
                source_type="not_allowed",
                source_id=job.source_run_id,
                source_hash="c" * 64,
            ))
            session.add(AgentRunEvent(
                organization_id=organization_id,
                run_id=job.source_run_id,
                event_type="experience.record_created",
                payload={"experience_id": str(experience.id)},
            ))
            job.status = "completed"

            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_ids[0])
            assert persisted_job is not None
            assert persisted_job.status == "queued"
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_ids[0]
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.record_created",
                )
            ) == 0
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


@pytest.mark.asyncio
async def test_postgres_run_row_lock_serializes_experience_with_delegation_revocation(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    run_id = None
    try:
        async with session_factory() as lookup:
            job = await lookup.get(ExperienceExtractionJob, job_ids[0])
            assert job is not None
            run_id = job.source_run_id

        extractor = session_factory()
        revoker = session_factory()
        revoke_started = asyncio.Event()
        revoke_finished = asyncio.Event()

        async def revoke_source_run() -> None:
            revoke_started.set()
            run = await revoker.scalar(
                select(AgentRun)
                .where(
                    AgentRun.id == run_id,
                    AgentRun.organization_id == organization_id,
                )
                .with_for_update()
            )
            assert run is not None
            run.delegation_revoked_at = datetime.now(UTC)
            await revoker.commit()
            revoke_finished.set()

        try:
            # process_extraction_job acquires this Run lock only at the
            # persistence boundary, after extraction, and holds it through commit.
            await extractor.scalar(
                select(AgentRun)
                .where(
                    AgentRun.id == run_id,
                    AgentRun.organization_id == organization_id,
                )
                .with_for_update()
            )
            task = asyncio.create_task(revoke_source_run())
            await revoke_started.wait()
            with pytest.raises(TimeoutError):
                await asyncio.wait_for(revoke_finished.wait(), timeout=0.15)

            # Once the persistence transaction commits, the revoker obtains
            # the row lock and subsequent workers observe the revocation.
            await extractor.commit()
            await asyncio.wait_for(revoke_finished.wait(), timeout=2)
            await task

            async with session_factory() as verifier:
                revoked_run = await verifier.get(AgentRun, run_id)
                assert revoked_run is not None
                assert revoked_run.delegation_revoked_at is not None
        finally:
            await extractor.rollback()
            await revoker.rollback()
            await extractor.close()
            await revoker.close()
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


@pytest.mark.asyncio
async def test_postgres_identity_check_shared_lock_blocks_subject_revocation(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    issuer = "orgos"
    subject_id = f"cee-lock-{uuid4().hex}"
    request_key = f"cee-revoke-{uuid4().hex}"
    actor = {
        "iss": issuer,
        "sub": subject_id,
        "actor_type": "human",
        "jti": f"token-{uuid4().hex}",
        "sid": f"session-{uuid4().hex}",
    }
    reader = session_factory()
    revoker = session_factory()
    revoke_started = asyncio.Event()
    revoke_finished = asyncio.Event()

    async def revoke_subject() -> None:
        revoke_started.set()
        await revoke_identity(
            revoker,
            revocation_type="subject",
            issuer=issuer,
            subject_id=subject_id,
            identifier=None,
            organization_id=None,
            request_key=request_key,
            actor_type="human",
            actor_id="cee-test-admin",
            reason="PostgreSQL lock-ordering test",
        )
        await revoker.commit()
        revoke_finished.set()

    try:
        # This is the real authorization path. Its FOR SHARE lock must remain
        # held until the reader transaction ends.
        await assert_identity_active(actor, reader)
        task = asyncio.create_task(revoke_subject())
        await revoke_started.wait()
        with pytest.raises(TimeoutError):
            await asyncio.wait_for(revoke_finished.wait(), timeout=0.15)

        await reader.commit()
        await asyncio.wait_for(revoke_finished.wait(), timeout=2)
        await task

        async with session_factory() as verify:
            revocation = await verify.scalar(
                select(IdentityRevocation).where(
                    IdentityRevocation.issuer == issuer,
                    IdentityRevocation.subject_id == subject_id,
                    IdentityRevocation.request_key == request_key,
                )
            )
            assert revocation is not None
            assert await verify.scalar(
                select(IdentitySubjectLock.generation).where(
                    IdentitySubjectLock.issuer == issuer,
                    IdentitySubjectLock.subject_id == subject_id,
                )
            ) == 1
            with pytest.raises(HTTPException) as exc_info:
                await assert_identity_active(actor, verify)
            assert exc_info.value.status_code == 401
    finally:
        await reader.rollback()
        await revoker.rollback()
        await reader.close()
        await revoker.close()
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(IdentityRevocation).where(
                    IdentityRevocation.issuer == issuer,
                    IdentityRevocation.subject_id == subject_id,
                )
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == issuer,
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_exhausted_job_emits_one_failure_event_under_concurrent_claims(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]

    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            job.attempt_count = job.max_attempts
            await setup.commit()

        async def claim(worker_id: str):
            async with session_factory() as session:
                return await claim_extraction_job(session, worker_id)

        results = await asyncio.gather(
            claim("worker-exhaustion-a"),
            claim("worker-exhaustion-b"),
        )
        assert results == [None, None]

        async with session_factory() as verify:
            job = await verify.get(ExperienceExtractionJob, job_id)
            assert job is not None
            assert job.status == "failed"
            assert job.error_code == "max_attempts_exceeded"
            assert job.lease_owner is None
            assert job.lease_expires_at is None
            event_count = await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.run_id == job.source_run_id,
                    AgentRunEvent.event_type == "experience.extraction_failed",
                )
            )
            assert event_count == 1
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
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


@pytest.mark.asyncio
async def test_postgres_expired_lease_reclaim_fences_old_transaction_and_rolls_back(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]

    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            job.status = "running"
            job.attempt_count = 1
            job.lease_owner = "worker-old"
            job.lease_generation = 4
            job.lease_expires_at = await setup.scalar(
                select(func.clock_timestamp() + timedelta(seconds=0.25))
            )
            await setup.commit()

        old_worker = session_factory()
        try:
            # Read without FOR UPDATE and keep the stale worker transaction
            # open. It must not hold child-row FK locks before the replacement
            # worker has reclaimed the expired lease.
            old_job = await old_worker.scalar(
                select(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.id == job_id
                )
            )
            assert old_job is not None

            await asyncio.sleep(0.35)
            async with session_factory() as replacement:
                claim = await claim_extraction_job(replacement, "worker-new")

            assert claim == (job_id, 5)

            # Simulate a stale worker reaching persistence after takeover.
            # It may stage rows, but its final fenced transition must fail and
            # the entire bundle must roll back.
            experience = Experience(
                organization_id=organization_id,
                extraction_job_id=job_id,
                source_run_id=old_job.source_run_id,
                source_agent_id=old_job.source_agent_id,
                owner_issuer=old_job.owner_issuer,
                owner_subject_id=old_job.owner_subject_id,
                owner_actor_type="human",
                experience_type="execution_pattern",
                title="Stale worker result",
                summary="Must be rolled back after lease takeover",
                details_json={"pattern": "stale"},
                confidence=0.9,
                status="pending_review",
                fingerprint="d" * 64,
                content_hash="e" * 64,
                extractor_version=old_job.extractor_version,
            )
            old_worker.add(experience)
            await old_worker.flush()
            occurrence = ExperienceOccurrence(
                organization_id=organization_id,
                experience_id=experience.id,
                extraction_job_id=old_job.id,
                source_run_id=old_job.source_run_id,
                source_agent_id=old_job.source_agent_id,
                fingerprint=experience.fingerprint,
                observed_at=datetime.now(UTC),
            )
            old_worker.add(occurrence)
            await old_worker.flush()
            old_worker.add(ExperienceEvidenceRef(
                organization_id=organization_id,
                experience_id=experience.id,
                occurrence_id=occurrence.id,
                source_type="agent_run",
                source_id=old_job.source_run_id,
                source_hash="f" * 64,
            ))
            old_worker.add(AgentRunEvent(
                organization_id=organization_id,
                run_id=old_job.source_run_id,
                event_type="experience.record_created",
                payload={"experience_id": str(experience.id)},
            ))
            await old_worker.flush()
            finalized = await _finalize_job_with_fencing(
                old_worker, old_job, "worker-old", 4
            )
            assert finalized is False
            await old_worker.rollback()
        finally:
            await old_worker.close()

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_id)
            assert persisted_job is not None
            assert persisted_job.status == "running"
            assert persisted_job.lease_owner == "worker-new"
            assert persisted_job.lease_generation == 5
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.record_created",
                )
            ) == 0
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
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


@pytest.mark.asyncio
async def test_postgres_real_worker_allows_revocation_during_extraction_and_fails_closed(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]
    subject_id = f"cee-worker-{uuid4().hex}"
    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "approval_token_secret", None)

    extractor_started = asyncio.Event()
    release_extractor = asyncio.Event()

    async def paused_extractor(session, run, job):
        extractor_started.set()
        await release_extractor.wait()
        return [{
            "experience_type": "execution_pattern",
            "title": "Revoked result",
            "summary": "Must not survive subject revocation",
            "details_json": {
                "outcome": "completed",
                "attempt_count": 1,
                "retry_event_count": 0,
                "tool_codes": [],
                "failed_tool_event_count": 0,
                "event_types": [],
            },
            "confidence": 0.8,
            "fingerprint": "1" * 64,
            "content_hash": "2" * 64,
            "evidence": [{
                "source_type": "agent_run",
                "source_id": run.id,
                "source_event_type": None,
                "source_hash": "3" * 64,
            }],
        }]

    import orgos_api.experience_extractor as extractor_module
    monkeypatch.setattr(extractor_module, "extract_experiences", paused_extractor)

    old_session = session_factory()
    processing_task = None
    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            run = await setup.get(AgentRun, job.source_run_id)
            assert run is not None
            payload, signature = create_worker_delegation(
                {
                    "iss": "orgos",
                    "sub": subject_id,
                    "actor_type": "human",
                    "org_ids": [str(organization_id)],
                    "agent_ids": [str(job.source_agent_id)],
                    "permissions": ["org.read", "org.write", "tool.invoke"],
                },
                run.id,
                organization_id,
                job.source_agent_id,
            )
            run.delegation_payload = payload
            run.delegation_signature = signature
            job.owner_subject_id = subject_id
            job.requested_by = subject_id
            job.status = "running"
            job.attempt_count = 1
            job.lease_owner = "worker-old"
            job.lease_generation = 4
            job.lease_expires_at = await setup.scalar(
                select(func.clock_timestamp() + timedelta(seconds=30))
            )
            await setup.commit()

        processing_task = asyncio.create_task(
            process_extraction_job(old_session, job_id, "worker-old", 4)
        )
        await asyncio.wait_for(extractor_started.wait(), timeout=3)

        # Neither the source Run lock nor the subject revocation lock may be
        # held while the extractor is paused.
        async with session_factory() as run_probe:
            probe_job = await run_probe.get(ExperienceExtractionJob, job_id)
            assert probe_job is not None
            unlocked_run = await run_probe.scalar(
                select(AgentRun)
                .where(AgentRun.id == probe_job.source_run_id)
                .with_for_update(nowait=True)
            )
            assert unlocked_run is not None
            await run_probe.commit()

        async with session_factory() as revoker:
            await revoke_identity(
                revoker,
                revocation_type="subject",
                issuer="orgos",
                subject_id=subject_id,
                identifier=None,
                organization_id=None,
                request_key=f"cee-revoke-{uuid4().hex}",
                actor_type="human",
                actor_id="cee-test-admin",
                reason="Verify extraction does not hold revocation lock.",
            )
            await revoker.commit()

        # The subject revocation has committed while extraction was paused.
        # Once resumed, the real worker must reject the result at commit time.
        release_extractor.set()
        processed = await asyncio.wait_for(processing_task, timeout=3)
        assert processed is True

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_id)
            assert persisted_job is not None
            assert persisted_job.status == "failed"
            assert persisted_job.error_code == "source_identity_inactive"
            assert persisted_job.lease_owner is None
            assert persisted_job.lease_expires_at is None
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type.in_([
                        "experience.record_created",
                        "experience.extraction_completed",
                    ]),
                )
            ) == 0
            failed_events = await verify.scalars(
                select(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.extraction_failed",
                )
            )
            failures = list(failed_events.all())
            assert len(failures) == 1
            assert failures[0].payload["error_code"] == "source_identity_inactive"
    finally:
        release_extractor.set()
        if processing_task is not None and not processing_task.done():
            await processing_task
        await old_session.close()
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.execute(
                delete(IdentityRevocation).where(
                    IdentityRevocation.issuer == "orgos",
                    IdentityRevocation.subject_id == subject_id,
                )
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == "orgos",
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_real_worker_rejects_run_delegation_revoked_during_extraction(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]
    subject_id = f"cee-run-revoke-{uuid4().hex}"
    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "approval_token_secret", None)

    extractor_started = asyncio.Event()
    release_extractor = asyncio.Event()

    async def paused_extractor(session, run, job):
        extractor_started.set()
        await release_extractor.wait()
        return [{
            "experience_type": "execution_pattern",
            "title": "Revoked result",
            "summary": "Must not survive source Run delegation revocation",
            "details_json": {
                "outcome": "completed",
                "attempt_count": 1,
                "retry_event_count": 0,
                "tool_codes": [],
                "failed_tool_event_count": 0,
                "event_types": [],
            },
            "confidence": 0.8,
            "fingerprint": "1" * 64,
            "content_hash": "2" * 64,
            "evidence": [{
                "source_type": "agent_run",
                "source_id": run.id,
                "source_event_type": None,
                "source_hash": "3" * 64,
            }],
        }]

    import orgos_api.experience_extractor as extractor_module
    monkeypatch.setattr(extractor_module, "extract_experiences", paused_extractor)

    old_session = session_factory()
    processing_task = None
    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            run = await setup.get(AgentRun, job.source_run_id)
            assert run is not None
            payload, signature = create_worker_delegation(
                {
                    "iss": "orgos",
                    "sub": subject_id,
                    "actor_type": "human",
                    "org_ids": [str(organization_id)],
                    "agent_ids": [str(job.source_agent_id)],
                    "permissions": ["org.read", "org.write", "tool.invoke"],
                },
                run.id,
                organization_id,
                job.source_agent_id,
            )
            run.delegation_payload = payload
            run.delegation_signature = signature
            job.owner_subject_id = subject_id
            job.requested_by = subject_id
            job.status = "running"
            job.attempt_count = 1
            job.lease_owner = "worker-old"
            job.lease_generation = 4
            job.lease_expires_at = await setup.scalar(
                select(func.clock_timestamp() + timedelta(seconds=30))
            )
            await setup.commit()

        processing_task = asyncio.create_task(
            process_extraction_job(old_session, job_id, "worker-old", 4)
        )
        await asyncio.wait_for(extractor_started.wait(), timeout=3)

        # The source Run lock must not be
        # held while the extractor is paused.
        async with session_factory() as run_probe:
            probe_job = await run_probe.get(ExperienceExtractionJob, job_id)
            assert probe_job is not None
            unlocked_run = await run_probe.scalar(
                select(AgentRun)
                .where(AgentRun.id == probe_job.source_run_id)
                .with_for_update(nowait=True)
            )
            assert unlocked_run is not None
            await run_probe.commit()

        async with session_factory() as revoker:
            await revoker.execute(
                update(AgentRun)
                .where(
                    AgentRun.id == job.source_run_id,
                    AgentRun.organization_id == organization_id,
                )
                .values(delegation_revoked_at=func.clock_timestamp())
            )
            await revoker.commit()

        # Run delegation revocation has committed while extraction was paused.
        # Once resumed, the real worker must reject the result at commit time.
        release_extractor.set()
        processed = await asyncio.wait_for(processing_task, timeout=3)
        assert processed is True

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_id)
            assert persisted_job is not None
            assert persisted_job.status == "failed"
            assert persisted_job.error_code == "source_run_revoked"
            assert persisted_job.lease_owner is None
            assert persisted_job.lease_expires_at is None
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type.in_([
                        "experience.record_created",
                        "experience.extraction_completed",
                    ]),
                )
            ) == 0
            failed_events = await verify.scalars(
                select(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.extraction_failed",
                )
            )
            failures = list(failed_events.all())
            assert len(failures) == 1
            assert failures[0].payload["error_code"] == "source_run_revoked"
    finally:
        release_extractor.set()
        if processing_task is not None and not processing_task.done():
            await processing_task
        await old_session.close()
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()



@pytest.mark.asyncio
async def test_postgres_worker_crash_before_job_commit_rolls_back_experience_bundle(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]
    subject_id = f"cee-crash-{uuid4().hex}"
    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "approval_token_secret", None)

    async def successful_extractor(session, run, job):
        pattern = normalize_pattern_v2(
            experience_type="execution_pattern",
            outcome="completed",
            tool_codes=[],
        )
        return [{
            "experience_type": "execution_pattern",
            "title": "Uncommitted worker output",
            "summary": "All artifacts must roll back if final job commit fails",
            "details_json": {
                "outcome": "completed",
                "attempt_count": 1,
                "retry_event_count": 0,
                "tool_codes": [],
                "failed_tool_event_count": 0,
                "event_types": [],
            },
            "pattern_json": pattern,
            "confidence": 0.9,
            "fingerprint": fingerprint_v2(pattern),
            "fingerprint_version": FINGERPRINT_VERSION,
            "content_hash": canonical_sha256({
                "fingerprint_version": FINGERPRINT_VERSION,
                "pattern": pattern,
            }),
            "evidence": [{
                "source_type": "agent_run",
                "source_id": run.id,
                "source_event_type": None,
                "source_hash": canonical_sha256({
                    "source_run_id": str(run.id),
                    "action_hash": run.action_hash,
                }),
            }],
        }]

    async def crash_before_finalize(*args, **kwargs):
        raise RuntimeError("Simulated worker process crash before final commit.")

    import orgos_api.experience_extractor as extractor_module
    import orgos_api.experience_service as service_module

    monkeypatch.setattr(extractor_module, "extract_experiences", successful_extractor)
    monkeypatch.setattr(
        service_module, "_finalize_job_with_fencing", crash_before_finalize
    )

    async with session_factory() as setup:
        job = await setup.get(ExperienceExtractionJob, job_id)
        assert job is not None
        run = await setup.get(AgentRun, job.source_run_id)
        assert run is not None
        payload, signature = create_worker_delegation(
            {
                "iss": "orgos",
                "sub": subject_id,
                "actor_type": "human",
                "org_ids": [str(organization_id)],
                "agent_ids": [str(job.source_agent_id)],
                "permissions": ["org.read", "org.write", "tool.invoke"],
            },
            run.id,
            organization_id,
            job.source_agent_id,
        )
        run.delegation_payload = payload
        run.delegation_signature = signature
        job.owner_subject_id = subject_id
        job.requested_by = subject_id
        job.status = "running"
        job.attempt_count = 1
        job.lease_owner = "worker-crashed"
        job.lease_generation = 1
        job.lease_expires_at = await setup.scalar(
            select(func.clock_timestamp() + timedelta(seconds=30))
        )
        await setup.commit()

    worker_session = session_factory()
    try:
        with pytest.raises(RuntimeError, match="Simulated worker process crash"):
            await process_extraction_job(
                worker_session, job_id, "worker-crashed", 1
            )

        # A terminated process cannot run cleanup code. Rolling back the open
        # DB transaction models connection teardown after the process crash.
        await worker_session.rollback()

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_id)
            assert persisted_job is not None
            assert persisted_job.status == "running"
            assert persisted_job.lease_owner == "worker-crashed"
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type.in_([
                        "experience.record_created",
                        "experience.extraction_completed",
                    ]),
                )
            ) == 0

        # A restarted worker must reclaim the expired lease and complete the
        # same job with a higher fencing generation.
        monkeypatch.setattr(
            service_module, "_finalize_job_with_fencing", _finalize_job_with_fencing
        )
        async with session_factory() as expire:
            await expire.execute(
                update(ExperienceExtractionJob)
                .where(ExperienceExtractionJob.id == job_id)
                .values(lease_expires_at=func.clock_timestamp() - timedelta(seconds=1))
            )
            await expire.commit()

        async with session_factory() as restarted:
            claim = await claim_extraction_job(restarted, "worker-restarted")
        assert claim is not None
        reclaimed_job_id, reclaimed_generation = claim
        assert reclaimed_job_id == job_id
        assert reclaimed_generation == 2

        async with session_factory() as restarted:
            completed = await process_extraction_job(
                restarted, job_id, "worker-restarted", reclaimed_generation
            )
            assert completed is True

        async with session_factory() as verify:
            persisted_job = await verify.get(ExperienceExtractionJob, job_id)
            assert persisted_job is not None
            assert persisted_job.status == "completed"
            assert persisted_job.lease_owner is None
            assert await verify.scalar(
                select(func.count()).select_from(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            ) == 1
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            ) == 1
            assert await verify.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.extraction_completed",
                )
            ) == 1
    finally:
        await worker_session.close()
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.execute(
                delete(IdentityRevocation).where(
                    IdentityRevocation.issuer == "orgos",
                    IdentityRevocation.subject_id == subject_id,
                )
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == "orgos",
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_replacement_worker_commits_while_stale_worker_is_still_running(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=6, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    job_id = job_ids[0]
    subject_id = f"cee-takeover-{uuid4().hex}"
    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )
    monkeypatch.setattr(settings, "approval_token_secret", None)

    old_extractor_started = asyncio.Event()
    release_old_extractor = asyncio.Event()
    calls = 0

    async def controlled_extractor(session, run, job):
        nonlocal calls
        calls += 1
        if calls == 1:
            old_extractor_started.set()
            await release_old_extractor.wait()
            title = "Stale worker output"
        else:
            title = "Replacement worker output"
        pattern = normalize_pattern_v2(
            experience_type="execution_pattern",
            outcome="completed",
            tool_codes=[],
        )
        return [{
            "experience_type": "execution_pattern",
            "title": title,
            "summary": "Only the current lease owner may persist this result",
            "details_json": {
                "outcome": "completed",
                "attempt_count": 1,
                "retry_event_count": 0,
                "tool_codes": [],
                "failed_tool_event_count": 0,
                "event_types": [],
            },
            "pattern_json": pattern,
            "confidence": 0.9,
            "fingerprint": fingerprint_v2(pattern),
            "fingerprint_version": FINGERPRINT_VERSION,
            "content_hash": canonical_sha256({
                "fingerprint_version": FINGERPRINT_VERSION,
                "pattern": pattern,
            }),
            "evidence": [{
                "source_type": "agent_run",
                "source_id": run.id,
                "source_event_type": None,
                "source_hash": canonical_sha256({
                    "source_run_id": str(run.id),
                    "action_hash": run.action_hash,
                }),
            }],
        }]

    import orgos_api.experience_extractor as extractor_module
    monkeypatch.setattr(extractor_module, "extract_experiences", controlled_extractor)

    old_session = session_factory()
    old_task = None
    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_id)
            assert job is not None
            run = await setup.get(AgentRun, job.source_run_id)
            assert run is not None
            payload, signature = create_worker_delegation(
                {
                    "iss": "orgos",
                    "sub": subject_id,
                    "actor_type": "human",
                    "org_ids": [str(organization_id)],
                    "agent_ids": [str(job.source_agent_id)],
                    "permissions": ["org.read", "org.write", "tool.invoke"],
                },
                run.id,
                organization_id,
                job.source_agent_id,
            )
            run.delegation_payload = payload
            run.delegation_signature = signature
            job.owner_subject_id = subject_id
            job.requested_by = subject_id
            job.status = "running"
            job.attempt_count = 1
            job.lease_owner = "worker-old"
            job.lease_generation = 4
            job.lease_expires_at = await setup.scalar(
                select(func.clock_timestamp() + timedelta(seconds=30))
            )
            await setup.commit()

        old_task = asyncio.create_task(
            process_extraction_job(old_session, job_id, "worker-old", 4)
        )
        await asyncio.wait_for(old_extractor_started.wait(), timeout=3)

        async with session_factory() as expire:
            await expire.execute(
                update(ExperienceExtractionJob)
                .where(ExperienceExtractionJob.id == job_id)
                .values(lease_expires_at=func.clock_timestamp() - timedelta(seconds=1))
            )
            await expire.commit()

        async with session_factory() as replacement:
            claim = await claim_extraction_job(replacement, "worker-new")
        assert claim == (job_id, 5)

        async with session_factory() as new_worker:
            new_processed = await asyncio.wait_for(
                process_extraction_job(new_worker, job_id, "worker-new", 5),
                timeout=3,
            )
        assert new_processed is True

        # The replacement has committed while the original worker is still
        # blocked inside its extractor and has not yet been released.
        async with session_factory() as verify_new:
            persisted = await verify_new.get(ExperienceExtractionJob, job_id)
            assert persisted is not None
            assert persisted.status == "completed"
            assert persisted.lease_generation == 5
            records = list((await verify_new.scalars(
                select(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            )).all())
            assert len(records) == 1
            assert records[0].title == "Replacement worker output"

        release_old_extractor.set()
        old_processed = await asyncio.wait_for(old_task, timeout=3)
        assert old_processed is False

        async with session_factory() as verify_final:
            persisted = await verify_final.get(ExperienceExtractionJob, job_id)
            assert persisted is not None
            assert persisted.status == "completed"
            assert persisted.lease_generation == 5
            records = list((await verify_final.scalars(
                select(Experience).where(
                    Experience.extraction_job_id == job_id
                )
            )).all())
            assert len(records) == 1
            assert records[0].title == "Replacement worker output"
            assert await verify_final.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.record_created",
                )
            ) == 1
            assert await verify_final.scalar(
                select(func.count()).select_from(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id,
                    AgentRunEvent.event_type == "experience.extraction_completed",
                )
            ) == 1
    finally:
        release_old_extractor.set()
        if old_task is not None and not old_task.done():
            await old_task
        await old_session.close()
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.execute(
                delete(IdentityRevocation).where(
                    IdentityRevocation.issuer == "orgos",
                    IdentityRevocation.subject_id == subject_id,
                )
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == "orgos",
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()



@pytest.mark.asyncio
async def test_postgres_experience_occurrence_rejects_updates_but_allows_retention_delete(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=3, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    occurrence_id = None
    experience_id = None
    try:
        async with session_factory() as session:
            job = await session.get(ExperienceExtractionJob, job_ids[0])
            assert job is not None
            experience = Experience(
                organization_id=organization_id,
                extraction_job_id=job.id,
                source_run_id=job.source_run_id,
                source_agent_id=job.source_agent_id,
                owner_issuer=job.owner_issuer,
                owner_subject_id=job.owner_subject_id,
                owner_actor_type="human",
                experience_type="execution_pattern",
                title="Append-only test",
                summary="Occurrence updates must be rejected",
                details_json={"outcome": "completed"},
                confidence=0.8,
                status="pending_review",
                fingerprint="a" * 64,
                content_hash="b" * 64,
                extractor_version=job.extractor_version,
            )
            session.add(experience)
            await session.flush()
            occurrence = ExperienceOccurrence(
                organization_id=organization_id,
                experience_id=experience.id,
                extraction_job_id=job.id,
                source_run_id=job.source_run_id,
                source_agent_id=job.source_agent_id,
                fingerprint=experience.fingerprint,
                observation_json={},
                observation_schema_version=0,
                observation_hash=None,
                observed_at=datetime.now(UTC),
            )
            session.add(occurrence)
            await session.commit()
            occurrence_id = occurrence.id
            experience_id = experience.id

        async with session_factory() as mutation:
            persisted_count = await mutation.scalar(
                select(func.count()).select_from(ExperienceOccurrence).where(
                    ExperienceOccurrence.id == occurrence_id
                )
            )
            assert persisted_count == 1
            database_diagnostics = await mutation.execute(text(
                """
                SELECT
                    current_database() AS database_name,
                    current_user AS database_user,
                    current_schema() AS current_schema,
                    current_setting('search_path') AS search_path,
                    (SELECT version_num FROM alembic_version) AS alembic_revision,
                    to_regclass('public.experience_occurrences')::text AS occurrence_table
                """
            ))
            database_context = dict(database_diagnostics.mappings().one())
            trigger_inventory = await mutation.scalar(text(
                """
                SELECT COALESCE(
                    json_agg(json_build_object(
                        'schema', namespace.nspname,
                        'table', relation.relname,
                        'trigger', trigger.tgname,
                        'enabled', trigger.tgenabled,
                        'definition', pg_get_triggerdef(trigger.oid)
                    )),
                    '[]'::json
                )
                FROM pg_trigger AS trigger
                JOIN pg_class AS relation ON relation.oid = trigger.tgrelid
                JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
                WHERE relation.relname = 'experience_occurrences'
                  AND NOT trigger.tgisinternal
                """
            ))
            trigger_exists = await mutation.scalar(text(
                """
                SELECT EXISTS (
                    SELECT 1
                    FROM pg_trigger
                    WHERE tgname = 'trg_experience_occurrences_append_only'
                      AND NOT tgisinternal
                      AND tgrelid = to_regclass('public.experience_occurrences')
                )
                """
            ))
            assert trigger_exists is True, (
                f"Occurrence trigger missing; database={database_context}; "
                f"inventory={trigger_inventory}"
            )
            with pytest.raises(DBAPIError, match="append-only"):
                await mutation.execute(
                    update(ExperienceOccurrence)
                    .where(ExperienceOccurrence.id == occurrence_id)
                    .values(observation_json={"outcome": "tampered"})
                )
                await mutation.commit()
            await mutation.rollback()

        async with session_factory() as retention:
            await retention.execute(
                delete(Experience).where(Experience.id == experience_id)
            )
            await retention.commit()
            assert await retention.get(ExperienceOccurrence, occurrence_id) is None
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(Experience).where(Experience.organization_id == organization_id)
            )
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
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_v2_worker_upsert_preserves_occurrences_evidence_and_review_state(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent Runs converge on one pattern while retaining independent evidence."""
    from orgos_api.experience_fingerprint import (
        FINGERPRINT_VERSION,
        canonical_sha256,
        fingerprint_v2,
        normalize_pattern_v2,
    )

    engine = create_async_engine(test_database_url, pool_size=6, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=4)
    subject_id = f"cee-v2-owner-{uuid4().hex}"
    monkeypatch.setattr(
        settings,
        "api_access_token_secret",
        "worker-delegation-test-secret-at-least-32-bytes",
    )

    pattern = normalize_pattern_v2(
        experience_type="execution_pattern",
        outcome="completed",
        tool_codes=["http.fetch"],
    )
    fingerprint = fingerprint_v2(pattern)
    both_extracting = asyncio.Event()
    extraction_count = 0
    bad_job_id = job_ids[3]

    async def fake_extract(session, run, job):
        nonlocal extraction_count
        extraction_count += 1
        if extraction_count <= 2:
            if extraction_count == 2:
                both_extracting.set()
            await both_extracting.wait()
        observation = {
            "outcome": "completed",
            "attempt_count": int(run.attempt_count or 0),
            "retry_event_count": 0,
            "tool_codes": ["http.fetch"],
            "failed_tool_event_count": 0,
            "event_types": ["tool.call_completed"],
        }
        return [{
            "experience_type": "execution_pattern",
            "title": "Execution pattern: completed",
            "summary": "Observed completed with 1 distinct allowlisted tool(s).",
            "details_json": observation,
            "pattern_json": pattern,
            "fingerprint": fingerprint,
            "fingerprint_version": FINGERPRINT_VERSION,
            "content_hash": (
                "0" * 64
                if job.id == bad_job_id
                else canonical_sha256({
                    "fingerprint_version": FINGERPRINT_VERSION,
                    "pattern": pattern,
                })
            ),
            "confidence": 0.8,
            "evidence": [{
                "source_type": "agent_run",
                "source_id": run.id,
                "source_event_type": None,
                "source_hash": canonical_sha256({
                    "source_run_id": str(run.id),
                    "action_hash": run.action_hash,
                }),
            }],
        }]

    monkeypatch.setattr(
        "orgos_api.experience_extractor.extract_experiences",
        fake_extract,
    )

    try:
        async with session_factory() as setup:
            for job_id in job_ids:
                job = await setup.get(ExperienceExtractionJob, job_id)
                assert job is not None
                job.extractor_version = "ce1-deterministic-v2"
                job.owner_subject_id = subject_id
                run = await setup.get(AgentRun, job.source_run_id)
                assert run is not None
                payload, signature = create_worker_delegation(
                    {
                        "iss": "orgos",
                        "sub": subject_id,
                        "actor_type": "human",
                        "org_ids": [str(organization_id)],
                        "agent_ids": [str(job.source_agent_id)],
                        "permissions": ["org.read", "org.write", "tool.invoke"],
                    },
                    run.id,
                    organization_id,
                    job.source_agent_id,
                )
                run.delegation_payload = payload
                run.delegation_signature = signature
            first_job = await setup.get(ExperienceExtractionJob, job_ids[0])
            assert first_job is not None
            setup.add(ExperienceExtractionJob(
                organization_id=organization_id,
                source_run_id=first_job.source_run_id,
                source_agent_id=first_job.source_agent_id,
                owner_issuer=first_job.owner_issuer,
                owner_subject_id=first_job.owner_subject_id,
                owner_actor_type=first_job.owner_actor_type,
                requested_by=first_job.requested_by,
                extractor_version="ce1-deterministic-v2-replay",
                idempotency_key=f"cee-v2-replay-{uuid4().hex}",
                status="queued",
                attempt_count=0,
                max_attempts=3,
                lease_generation=0,
            ))
            await setup.commit()

        claims = []
        for index in range(5):
            async with session_factory() as claim_session:
                claim = await claim_extraction_job(claim_session, f"v2-worker-{index}")
                assert claim is not None
                claims.append(claim)

        async def process(claim):
            async with session_factory() as worker_session:
                return await process_extraction_job(
                    worker_session, claim[0], f"v2-worker-{claims.index(claim)}", claim[1]
                )

        # Both extraction tasks reach the persistence boundary together. The
        # PostgreSQL partial unique index, not an application read-before-write,
        # arbitrates the canonical Experience row.
        first_results = await asyncio.gather(process(claims[0]), process(claims[1]))
        assert first_results == [True, True]

        async with session_factory() as review:
            canonical = await review.scalar(
                select(Experience).where(
                    Experience.organization_id == organization_id,
                    Experience.fingerprint == fingerprint,
                    Experience.fingerprint_version == FINGERPRINT_VERSION,
                )
            )
            assert canonical is not None
            canonical.status = "accepted"
            canonical.title = "Human-reviewed canonical title"
            await review.commit()

        assert await process(claims[2]) is True

        # A new extraction job for the same immutable Run reuses the existing
        # occurrence only after observation and evidence hashes match.
        assert await process(claims[4]) is True

        # A conflicting canonical payload fails closed. The fenced job update,
        # occurrence, and evidence are all rolled back with the failed transaction.
        with pytest.raises(ValueError, match="content hash conflicts"):
            async with session_factory() as conflicting:
                await process_extraction_job(
                    conflicting, claims[3][0], "v2-worker-3", claims[3][1]
                )

        # A completed job cannot be replayed by the same lease generation.
        async with session_factory() as replay:
            assert await process_extraction_job(
                replay, claims[0][0], "v2-worker-0", claims[0][1]
            ) is False

        async with session_factory() as verify:
            experiences = (
                await verify.scalars(
                    select(Experience).where(
                        Experience.organization_id == organization_id,
                        Experience.fingerprint == fingerprint,
                        Experience.fingerprint_version == FINGERPRINT_VERSION,
                    )
                )
            ).all()
            assert len(experiences) == 1
            assert experiences[0].status == "accepted"
            assert experiences[0].title == "Human-reviewed canonical title"

            occurrences = (
                await verify.scalars(
                    select(ExperienceOccurrence).where(
                        ExperienceOccurrence.experience_id == experiences[0].id
                    )
                )
            ).all()
            assert len(occurrences) == 3
            assert {item.source_run_id for item in occurrences} == {
                (await verify.get(ExperienceExtractionJob, job_id)).source_run_id
                for job_id in job_ids
                if job_id != bad_job_id
            }

            evidence = (
                await verify.scalars(
                    select(ExperienceEvidenceRef).where(
                        ExperienceEvidenceRef.experience_id == experiences[0].id
                    )
                )
            ).all()
            assert len(evidence) == 3
            occurrence_by_id = {item.id: item for item in occurrences}
            assert {
                (occurrence_by_id[item.occurrence_id].source_run_id, item.source_id)
                for item in evidence
            } == {(run_id, run_id) for run_id in {
                occurrence.source_run_id for occurrence in occurrences
            }}
            assert all(
                item.source_id == occurrence_by_id[item.occurrence_id].source_run_id
                for item in evidence
            )
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id,
                    ExperienceExtractionJob.status == "completed",
                )
            ) == 4
            duplicate_job_occurrences = await verify.scalar(
                select(func.count()).select_from(ExperienceOccurrence).where(
                    ExperienceOccurrence.extraction_job_id == claims[4][0]
                )
            )
            assert duplicate_job_occurrences == 0
            failed_payload_job = await verify.get(
                ExperienceExtractionJob, claims[3][0]
            )
            assert failed_payload_job is not None
            assert failed_payload_job.status == "running"
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceOccurrence).where(
                    ExperienceOccurrence.extraction_job_id == claims[3][0]
                )
            ) == 0
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.execute(
                delete(IdentitySubjectLock).where(
                    IdentitySubjectLock.issuer == "orgos",
                    IdentitySubjectLock.subject_id == subject_id,
                )
            )
            await cleanup.commit()
        await engine.dispose()



async def _seed_assessment_target(session_factory, organization_id, job_id):
    async with session_factory() as session:
        job = await session.get(ExperienceExtractionJob, job_id)
        assert job is not None
        experience = Experience(
            organization_id=organization_id,
            extraction_job_id=job.id,
            source_run_id=job.source_run_id,
            source_agent_id=job.source_agent_id,
            owner_issuer=job.owner_issuer,
            owner_subject_id=job.owner_subject_id,
            owner_actor_type="human",
            experience_type="execution_pattern",
            title="Assessment concurrency target",
            summary="Stable canonical Experience for assessment tests",
            details_json={"outcome": "completed"},
            confidence=0.9,
            status="pending_review",
            version=1,
            fingerprint="e" * 64,
            fingerprint_version=2,
            content_hash="f" * 64,
            extractor_version=job.extractor_version,
        )
        session.add(experience)
        await session.commit()
        return experience.id


def _assessment_result():
    return {
        "experience_version": 1,
        "content_hash": "f" * 64,
        "occurrence_set_hash": "a" * 64,
        "assessment_schema_version": 1,
        "scoring_policy_version": "ce1-quality-v1",
        "assessment_type": "deterministic",
        "assessment_hash": "b" * 64,
        "score": 77,
        "dimension_scores_json": {
            "evidence_coverage": 100,
            "information_completeness": 100,
            "independent_recurrence": 20,
            "source_diversity": 25,
            "consistency": 100,
        },
        "signals_json": {"contradictions": []},
        "evidence_snapshot_json": {"occurrences": [], "evidence": []},
        "integrity_status": "verified",
    }


@pytest.mark.asyncio
async def test_postgres_assessment_creation_is_concurrent_idempotent_and_immutable(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    experience_id = await _seed_assessment_target(session_factory, organization_id, job_ids[0])
    monkeypatch.setattr(
        assessment_service,
        "load_assessment_snapshot",
        AsyncMock(return_value={
            "experience_version": 1,
            "content_hash": "f" * 64,
            "expected_outcome": "completed",
            "occurrences": [],
            "evidence": [],
        }),
    )
    monkeypatch.setattr(
        assessment_service,
        "evaluate_experience_quality",
        lambda **_: _assessment_result(),
    )

    async def assess():
        async with session_factory() as session:
            experience = await session.get(Experience, experience_id)
            assert experience is not None
            return await assessment_service.create_or_get_experience_assessment(
                session, organization_id, experience
            )

    try:
        first, second = await asyncio.gather(assess(), assess())
        assert first.id == second.id

        async with session_factory() as verify:
            assert await verify.scalar(
                select(func.count()).select_from(ExperienceAssessment).where(
                    ExperienceAssessment.organization_id == organization_id,
                    ExperienceAssessment.experience_id == experience_id,
                )
            ) == 1
            with pytest.raises(DBAPIError):
                await verify.execute(
                    update(ExperienceAssessment)
                    .where(ExperienceAssessment.id == first.id)
                    .values(score=78)
                )
            await verify.rollback()

        async with session_factory() as verify:
            persisted = await verify.get(ExperienceAssessment, first.id)
            assert persisted is not None
            assert persisted.score == 77
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceAssessment).where(
                    ExperienceAssessment.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(AgentRunEvent.organization_id == organization_id)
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


@pytest.mark.asyncio
async def test_postgres_assessment_composite_foreign_key_rejects_cross_tenant_binding(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=3, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    experience_id = await _seed_assessment_target(session_factory, organization_id, job_ids[0])
    foreign_organization_id = uuid4()

    try:
        async with session_factory() as session:
            session.add(Organization(
                id=foreign_organization_id,
                name="Foreign assessment tenant",
                slug=f"foreign-assessment-{foreign_organization_id.hex}",
            ))
            await session.flush()
            session.add(ExperienceAssessment(
                organization_id=foreign_organization_id,
                experience_id=experience_id,
                experience_version=1,
                content_hash="f" * 64,
                occurrence_set_hash="a" * 64,
                assessment_schema_version=1,
                scoring_policy_version="ce1-quality-v1",
                assessment_type="deterministic",
                assessment_hash="b" * 64,
                score=77,
                dimension_scores_json={},
                signals_json={},
                evidence_snapshot_json={},
                integrity_status="verified",
                assessed_by_type="system",
                assessed_by_id="ce1-quality-engine",
            ))
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceAssessment).where(
                    ExperienceAssessment.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(AgentRunEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(delete(Task).where(Task.organization_id == organization_id))
            await cleanup.execute(
                delete(AgentInstance).where(AgentInstance.organization_id == organization_id)
            )
            await cleanup.execute(delete(Role).where(Role.organization_id == organization_id))
            await cleanup.execute(
                delete(Organization).where(
                    Organization.id.in_([organization_id, foreign_organization_id])
                )
            )
            await cleanup.commit()
        await engine.dispose()

@pytest.mark.asyncio
async def test_postgres_skill_candidate_provenance_and_immutable_history(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url, pool_size=3, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    experience_id = await _seed_assessment_target(
        session_factory, organization_id, job_ids[0]
    )
    candidate_id = uuid4()
    revision_id = uuid4()
    decision_id = uuid4()

    try:
        async with session_factory() as session:
            job = await session.get(ExperienceExtractionJob, job_ids[0])
            assert job is not None
            assessment = ExperienceAssessment(
                organization_id=organization_id,
                experience_id=experience_id,
                experience_version=1,
                content_hash="f" * 64,
                occurrence_set_hash="a" * 64,
                assessment_schema_version=1,
                scoring_policy_version="ce1-quality-v1",
                assessment_type="deterministic",
                assessment_hash="b" * 64,
                score=77,
                dimension_scores_json={},
                signals_json={},
                evidence_snapshot_json={},
                integrity_status="verified",
                assessed_by_type="system",
                assessed_by_id="ce1-quality-engine",
            )
            session.add(assessment)
            await session.flush()

            session.add(SkillCandidate(
                id=candidate_id,
                organization_id=organization_id,
                experience_id=experience_id,
                assessment_id=assessment.id,
                source_agent_id=job.source_agent_id,
                owner_issuer=job.owner_issuer,
                owner_subject_id=job.owner_subject_id,
                owner_actor_type=job.owner_actor_type,
                source_experience_version=assessment.experience_version,
                source_content_hash=assessment.content_hash,
                source_occurrence_set_hash=assessment.occurrence_set_hash,
                source_assessment_hash=assessment.assessment_hash,
                source_assessment_schema_version=assessment.assessment_schema_version,
                source_scoring_policy_version=assessment.scoring_policy_version,
                source_integrity_status=assessment.integrity_status,
                candidate_policy_version="ce1-candidate-v1",
                status="draft",
                current_revision=1,
                created_by_issuer="orgos",
                created_by_subject_id="human:candidate-author",
                created_by_actor_type="human",
                idempotency_key=f"legacy:{candidate_id}",
                idempotency_request_hash="0" * 64,
            ))
            await session.flush()
            candidate_proposal = {"name": "Evidence summary", "steps": []}
            session.add(SkillCandidateRevision(
                id=revision_id,
                organization_id=organization_id,
                candidate_id=candidate_id,
                revision=1,
                schema_version=1,
                proposal_json=candidate_proposal,
                content_hash=canonical_candidate_proposal_hash(candidate_proposal),
                created_by_issuer="orgos",
                created_by_subject_id="human:candidate-author",
                created_by_actor_type="human",
            ))
            await session.flush()
            session.add(SkillCandidateDecision(
                id=decision_id,
                organization_id=organization_id,
                candidate_id=candidate_id,
                revision_id=revision_id,
                expected_revision=1,
                decision_type="submitted",
                reason=None,
                actor_issuer="orgos",
                actor_subject_id="human:reviewer",
                actor_type="human",
            ))
            await session.commit()

        async with session_factory() as session:
            await session.execute(
                update(SkillCandidate)
                .where(SkillCandidate.id == candidate_id)
                .values(status="in_review")
            )
            await session.commit()

        # A Decision cannot claim a different revision number than its referenced row.
        async with session_factory() as session:
            session.add(SkillCandidateDecision(
                organization_id=organization_id,
                candidate_id=candidate_id,
                revision_id=revision_id,
                expected_revision=2,
                decision_type="submitted",
                reason=None,
                actor_issuer="orgos",
                actor_subject_id="human:reviewer",
                actor_type="human",
            ))
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        # Candidate.current_revision is a deferred FK, checked at transaction commit.
        async with session_factory() as session:
            await session.execute(
                update(SkillCandidate)
                .where(SkillCandidate.id == candidate_id)
                .values(current_revision=2)
            )
            with pytest.raises(IntegrityError):
                await session.commit()
            await session.rollback()

        async with session_factory() as session:
            with pytest.raises(DBAPIError):
                await session.execute(
                    update(SkillCandidate)
                    .where(SkillCandidate.id == candidate_id)
                    .values(source_scoring_policy_version="forged-policy")
                )
            await session.rollback()

        async with session_factory() as session:
            with pytest.raises(DBAPIError):
                await session.execute(
                    update(SkillCandidateRevision)
                    .where(SkillCandidateRevision.id == revision_id)
                    .values(proposal_json={"name": "rewritten"})
                )
            await session.rollback()

        async with session_factory() as session:
            with pytest.raises(DBAPIError):
                await session.execute(
                    update(SkillCandidateDecision)
                    .where(SkillCandidateDecision.id == decision_id)
                    .values(reason="rewritten decision history")
                )
            await session.rollback()

        async with session_factory() as session:
            forged = SkillCandidate(
                organization_id=organization_id,
                experience_id=experience_id,
                assessment_id=assessment.id,
                source_agent_id=job.source_agent_id,
                owner_issuer=job.owner_issuer,
                owner_subject_id=job.owner_subject_id,
                owner_actor_type=job.owner_actor_type,
                source_experience_version=1,
                source_content_hash="f" * 64,
                source_occurrence_set_hash="a" * 64,
                source_assessment_hash="b" * 64,
                source_assessment_schema_version=1,
                source_scoring_policy_version="forged-policy",
                source_integrity_status="verified",
                candidate_policy_version="ce1-candidate-v1-forged",
                created_by_issuer="orgos",
                created_by_subject_id="human:candidate-author",
                created_by_actor_type="human",
            )
            session.add(forged)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()

async def _seed_candidate_creation_context(session_factory, organization_id, job_id):
    """Seed an accepted Experience, exact Assessment, and explicitly approved policy."""
    async with session_factory() as session:
        job = await session.get(ExperienceExtractionJob, job_id)
        assert job is not None
        experience = Experience(
            organization_id=organization_id,
            extraction_job_id=job.id,
            source_run_id=job.source_run_id,
            source_agent_id=job.source_agent_id,
            owner_issuer=job.owner_issuer,
            owner_subject_id=job.owner_subject_id,
            owner_actor_type="human",
            experience_type="execution_pattern",
            title="Candidate concurrency target",
            summary="Accepted source for Candidate creation concurrency",
            details_json={"outcome": "completed"},
            confidence=0.9,
            status="accepted",
            version=1,
            fingerprint="d" * 64,
            fingerprint_version=2,
            content_hash="f" * 64,
            extractor_version=job.extractor_version,
        )
        session.add(experience)
        await session.flush()

        assessment = ExperienceAssessment(
            organization_id=organization_id,
            experience_id=experience.id,
            experience_version=1,
            content_hash="f" * 64,
            occurrence_set_hash="a" * 64,
            assessment_schema_version=1,
            scoring_policy_version="ce1-quality-v1",
            assessment_type="deterministic",
            assessment_hash="b" * 64,
            score=77,
            dimension_scores_json={},
            signals_json={"occurrence_count": 2},
            evidence_snapshot_json={},
            integrity_status="verified",
            assessed_by_type="system",
            assessed_by_id="ce1-quality-engine",
        )
        policy = SkillCandidatePolicy(
            id=uuid4(),
            organization_id=organization_id,
            version="candidate-concurrency-v1",
            status="approved",
            revision=2,
            min_occurrences=1,
            min_score=50,
            allowed_scoring_policy_versions=["ce1-quality-v1"],
            created_by_issuer="orgos",
            created_by_subject_id="human:policy-author",
            created_by_actor_type="human",
            approved_by_issuer="orgos",
            approved_by_subject_id="human:policy-reviewer",
            approved_by_actor_type="human",
        )
        session.add_all([
            assessment,
            policy,
            SkillCandidatePolicyDecision(
                organization_id=organization_id,
                policy_id=policy.id,
                policy_version=policy.version,
                policy_revision=2,
                decision_type="approved",
                reason=None,
                actor_issuer="orgos",
                actor_subject_id="human:policy-reviewer",
                actor_type="human",
            ),
        ])
        await session.commit()
        return experience.id, assessment.id, job.source_agent_id, job.owner_subject_id


def _candidate_creation_payload(assessment_id, idempotency_key, display_name="Evidence summary"):
    return SkillCandidateCreate.model_validate({
        "assessment_id": str(assessment_id),
        "candidate_policy_version": "candidate-concurrency-v1",
        "idempotency_key": idempotency_key,
        "proposal": {
            "display_name": display_name,
            "purpose": "Summarize verified evidence for human review",
            "trigger_conditions": ["A case has verified evidence"],
            "required_inputs": [],
            "steps": [
                {"kind": "instruction", "description": "Review verified evidence"},
                {"kind": "human_review", "description": "Require human confirmation"},
            ],
            "allowed_tool_codes": [],
            "expected_output": {
                "format": "json",
                "fields": [{
                    "name": "summary",
                    "data_type": "string",
                    "required": True,
                    "description": "Evidence summary",
                }],
            },
            "failure_modes": ["Evidence is unavailable"],
            "stop_conditions": ["Evidence integrity cannot be verified"],
            "escalation_conditions": ["Conflicting evidence is found"],
            "limitations": ["Does not make enforcement decisions"],
            "excluded_scenarios": ["Unverified evidence"],
        },
    })


@pytest.mark.asyncio
async def test_postgres_concurrent_candidate_creation_is_idempotent(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent same-key requests create exactly one Candidate aggregate."""
    from orgos_api import experience_candidate_service as candidate_service

    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    experience_id, assessment_id, agent_id, owner_subject_id = (
        await _seed_candidate_creation_context(session_factory, organization_id, job_ids[0])
    )
    monkeypatch.setattr(
        candidate_service,
        "load_assessment_snapshot",
        AsyncMock(return_value={
            "experience_version": 1,
            "content_hash": "f" * 64,
            "expected_outcome": "completed",
            "occurrences": [{"id": "occurrence-1"}, {"id": "occurrence-2"}],
            "evidence": [{"id": "evidence-1", "verification_status": "verified"}],
        }),
    )
    monkeypatch.setattr(
        candidate_service,
        "evaluate_experience_quality",
        lambda **_: {
            **_assessment_result(),
            "signals_json": {"contradictions": [], "occurrence_count": 2},
        },
    )
    idempotency_key = f"candidate-{uuid4().hex}"
    data = _candidate_creation_payload(assessment_id, idempotency_key)
    actor_token = current_actor_context.set({
        "iss": "orgos",
        "sub": owner_subject_id,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": [str(agent_id)],
        "permissions": ["experience.candidate.create"],
    })

    async def submit():
        async with session_factory() as session:
            return await candidate_service.create_skill_candidate(
                session, organization_id, experience_id, data
            )

    try:
        results = await asyncio.gather(
            submit(), submit(), return_exceptions=True
        )
        errors = [result for result in results if isinstance(result, BaseException)]
        assert not errors, f"Concurrent Candidate submissions failed: {errors!r}"
        first, second = results
        assert first.id == second.id
        assert first.idempotency_key == idempotency_key
        assert first.status == "draft"

        async with session_factory() as verify:
            assert await verify.scalar(
                select(func.count()).select_from(SkillCandidate).where(
                    SkillCandidate.organization_id == organization_id,
                    SkillCandidate.idempotency_key == idempotency_key,
                )
            ) == 1
            assert await verify.scalar(
                select(func.count()).select_from(SkillCandidateRevision).where(
                    SkillCandidateRevision.candidate_id == first.id
                )
            ) == 1
            assert await verify.scalar(
                select(func.count()).select_from(SkillCandidateDecision).where(
                    SkillCandidateDecision.candidate_id == first.id
                )
            ) == 0
            assert await verify.scalar(
                select(func.count()).select_from(AuditEvent).where(
                    AuditEvent.organization_id == organization_id,
                    AuditEvent.action == "skill_candidate.created",
                    AuditEvent.aggregate_id == first.id,
                )
            ) == 1

        # A reused key with a different proposal is a conflict, not a replay.
        conflicting = _candidate_creation_payload(
            assessment_id, idempotency_key, display_name="Changed proposal"
        )
        async with session_factory() as conflict_session:
            with pytest.raises(HTTPException) as conflict:
                await candidate_service.create_skill_candidate(
                    conflict_session, organization_id, experience_id, conflicting
                )
        assert conflict.value.status_code == 409
    finally:
        current_actor_context.reset(actor_token)
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()



@pytest.mark.asyncio
async def test_postgres_memory_owner_binding_revocation_waits_for_active_writer(
    test_database_url: str,
) -> None:
    """Binding revocation serializes behind a Memory write authorization lock."""
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, _ = await _seed_jobs(session_factory, count=1)
    async with session_factory() as seed:
        agent = await seed.scalar(
            select(AgentInstance).where(
                AgentInstance.organization_id == organization_id
            )
        )
        assert agent is not None
        subject = f"human:memory-lock-{uuid4().hex}"
        seed.add(ExperienceOwnerBinding(
            organization_id=organization_id,
            owner_issuer="orgos",
            owner_subject_id=subject,
            user_agent_id=agent.id,
            status="active",
            adopt_legacy_experiences=False,
            version=1,
            created_by=subject,
        ))
        await seed.commit()

    actor = {
        "iss": "orgos",
        "sub": subject,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": [str(agent.id)],
        "permissions": ["org.read", "org.write"],
    }
    actor_token = current_actor_context.set(actor)
    writer_has_lock = asyncio.Event()
    release_writer = asyncio.Event()
    revocation_started = asyncio.Event()

    async def hold_writer_lock() -> None:
        async with session_factory() as writer:
            async with writer.begin():
                binding = await _active_user_binding(
                    writer, organization_id, actor, agent.id
                )
                assert binding is not None
                writer_has_lock.set()
                await release_writer.wait()

    async def revoke_binding() -> None:
        await writer_has_lock.wait()
        async with session_factory() as revoker:
            async with revoker.begin():
                revocation_started.set()
                await revoke_experience_owner_binding(
                    revoker, organization_id, expected_version=1,
                    reason="PostgreSQL concurrency test",
                )

    writer_task = asyncio.create_task(hold_writer_lock())
    revoke_task = asyncio.create_task(revoke_binding())
    try:
        await asyncio.wait_for(writer_has_lock.wait(), timeout=5)
        await asyncio.wait_for(revocation_started.wait(), timeout=5)
        await asyncio.sleep(0.1)
        assert not revoke_task.done(), (
            "Binding revocation must wait while a Memory writer holds the row lock"
        )
        release_writer.set()
        await asyncio.wait_for(writer_task, timeout=5)
        await asyncio.wait_for(revoke_task, timeout=5)

        async with session_factory() as verify:
            binding = await verify.scalar(
                select(ExperienceOwnerBinding).where(
                    ExperienceOwnerBinding.organization_id == organization_id,
                    ExperienceOwnerBinding.owner_issuer == "orgos",
                    ExperienceOwnerBinding.owner_subject_id == subject,
                )
            )
            assert binding is not None
            assert binding.status == "revoked"
            assert binding.version == 2
    finally:
        release_writer.set()
        for task in (writer_task, revoke_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(writer_task, revoke_task, return_exceptions=True)
        current_actor_context.reset(actor_token)
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(ExperienceOwnerBinding).where(
                    ExperienceOwnerBinding.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_memory_grant_revocation_removes_record_from_subsequent_reads(
    test_database_url: str,
) -> None:
    """A committed grant revocation is reflected by the next authorized SQL read."""
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, _ = await _seed_jobs(session_factory, count=1)
    memory_id, grant_id = uuid4(), uuid4()
    owner_subject = f"human:memory-owner-{uuid4().hex}"
    grantee_subject = f"human:memory-grantee-{uuid4().hex}"
    async with session_factory() as setup:
        agent = await setup.scalar(
            select(AgentInstance).where(
                AgentInstance.organization_id == organization_id
            )
        )
        assert agent is not None
        content = {
            "facts": ["authorized memory retrieval"],
            "preferences": [],
            "constraints": [],
            "tags": ["grant-test"],
        }
        _, content_hash = _canonical_content(
            content, title="Grant visibility", summary="Visible only while granted"
        )
        setup.add(MemoryRecord(
            id=memory_id,
            organization_id=organization_id,
            scope="org_shared",
            owner_agent_id=agent.id,
            owner_issuer="orgos",
            owner_subject_id=owner_subject,
            memory_type="workflow",
            title="Grant visibility",
            summary="Visible only while granted",
            content_json=content,
            content_hash=content_hash,
            status="active",
            version=1,
            created_by_type="human",
            created_by_id=owner_subject,
        ))
        await setup.flush()
        setup.add(MemoryAccessGrant(
            id=grant_id,
            organization_id=organization_id,
            memory_id=memory_id,
            grantee_issuer="orgos",
            grantee_subject_id=grantee_subject,
            granted_by_issuer="orgos",
            granted_by_subject_id=owner_subject,
        ))
        await setup.commit()

    grantee = {
        "iss": "orgos",
        "sub": grantee_subject,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": [],
        "permissions": ["org.read"],
    }
    owner = {
        "iss": "orgos",
        "sub": owner_subject,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": [str(agent.id)],
        "permissions": ["org.read", "org.write"],
    }
    try:
        grantee_token = current_actor_context.set(grantee)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="authorized memory", limit=10
                )
                assert [item.id for item, _ in visible] == [memory_id]
        finally:
            current_actor_context.reset(grantee_token)

        owner_token = current_actor_context.set(owner)
        try:
            async with session_factory() as revoker:
                await revoke_memory_grant(
                    revoker, organization_id, memory_id, grant_id,
                    "PostgreSQL read consistency test",
                )
                await revoker.commit()
        finally:
            current_actor_context.reset(owner_token)

        grantee_token = current_actor_context.set(grantee)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="authorized memory", limit=10
                )
                assert visible == []
        finally:
            current_actor_context.reset(grantee_token)
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(MemoryAccessGrant).where(
                    MemoryAccessGrant.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(MemoryRecord).where(
                    MemoryRecord.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()

@pytest.mark.asyncio
async def test_postgres_agent_memory_visibility_ends_after_owner_binding_revocation(
    test_database_url: str,
) -> None:
    """An Agent loses user-private Memory visibility after its owner binding is revoked."""
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, _ = await _seed_jobs(session_factory, count=1)
    memory_id = uuid4()
    owner_subject = f"human:memory-binding-{uuid4().hex}"

    try:
        async with session_factory() as setup:
            agent = await setup.scalar(
                select(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            assert agent is not None
            setup.add(ExperienceOwnerBinding(
                organization_id=organization_id,
                owner_issuer="orgos",
                owner_subject_id=owner_subject,
                user_agent_id=agent.id,
                status="active",
                adopt_legacy_experiences=False,
                version=1,
                created_by=owner_subject,
            ))
            content = {
                "facts": ["visible while the owner binding is active"],
                "preferences": [],
                "constraints": [],
                "tags": ["binding-revocation"],
            }
            _, content_hash = _canonical_content(
                content, title="Bound memory", summary="Agent access follows the binding"
            )
            setup.add(MemoryRecord(
                id=memory_id,
                organization_id=organization_id,
                scope="user_private",
                owner_agent_id=agent.id,
                owner_issuer="orgos",
                owner_subject_id=owner_subject,
                memory_type="preference",
                title="Bound memory",
                summary="Agent access follows the binding",
                content_json=content,
                content_hash=content_hash,
                status="active",
                version=1,
                created_by_type="human",
                created_by_id=owner_subject,
            ))
            await setup.commit()

        agent_actor = {
            "iss": "orgos",
            "sub": f"agent:{agent.id}",
            "actor_type": "agent",
            "org_ids": [str(organization_id)],
            "agent_ids": [str(agent.id)],
            "permissions": ["org.read"],
        }
        agent_token = current_actor_context.set(agent_actor)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="owner binding", limit=10
                )
                assert [item.id for item, _ in visible] == [memory_id]
        finally:
            current_actor_context.reset(agent_token)

        owner_actor = {
            "iss": "orgos",
            "sub": owner_subject,
            "actor_type": "human",
            "org_ids": [str(organization_id)],
            "agent_ids": [str(agent.id)],
            "permissions": ["org.read", "org.write"],
        }
        owner_token = current_actor_context.set(owner_actor)
        try:
            async with session_factory() as revoker:
                binding = await revoke_experience_owner_binding(
                    revoker,
                    organization_id,
                    expected_version=1,
                    reason="PostgreSQL Memory authorization test",
                )
                assert binding.status == "revoked"
                await revoker.commit()
        finally:
            current_actor_context.reset(owner_token)

        agent_token = current_actor_context.set(agent_actor)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="owner binding", limit=10
                )
                assert visible == []
        finally:
            current_actor_context.reset(agent_token)
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(MemoryAccessGrant).where(
                    MemoryAccessGrant.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(MemoryRecord).where(
                    MemoryRecord.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceOwnerBinding).where(
                    ExperienceOwnerBinding.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()

@pytest.mark.asyncio
async def test_postgres_memory_grant_expiry_removes_record_from_subsequent_reads(
    test_database_url: str,
) -> None:
    """A grant that expires between reads is no longer an authorization path."""
    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, _ = await _seed_jobs(session_factory, count=1)
    memory_id, grant_id = uuid4(), uuid4()
    owner_subject = f"human:expiry-owner-{uuid4().hex}"
    grantee_subject = f"human:expiry-grantee-{uuid4().hex}"

    try:
        async with session_factory() as setup:
            agent = await setup.scalar(
                select(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            assert agent is not None
            content = {
                "facts": ["grant expiry must be enforced at read time"],
                "preferences": [],
                "constraints": [],
                "tags": ["grant-expiry"],
            }
            _, content_hash = _canonical_content(
                content, title="Expiring grant", summary="Visible only before expiry"
            )
            setup.add(MemoryRecord(
                id=memory_id,
                organization_id=organization_id,
                scope="org_shared",
                owner_agent_id=agent.id,
                owner_issuer="orgos",
                owner_subject_id=owner_subject,
                memory_type="workflow",
                title="Expiring grant",
                summary="Visible only before expiry",
                content_json=content,
                content_hash=content_hash,
                status="active",
                version=1,
                created_by_type="human",
                created_by_id=owner_subject,
            ))
            await setup.flush()
            setup.add(MemoryAccessGrant(
                id=grant_id,
                organization_id=organization_id,
                memory_id=memory_id,
                grantee_issuer="orgos",
                grantee_subject_id=grantee_subject,
                granted_by_issuer="orgos",
                granted_by_subject_id=owner_subject,
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            ))
            await setup.commit()

        grantee = {
            "iss": "orgos",
            "sub": grantee_subject,
            "actor_type": "human",
            "org_ids": [str(organization_id)],
            "agent_ids": [],
            "permissions": ["org.read"],
        }
        token = current_actor_context.set(grantee)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="grant expiry", limit=10
                )
                assert [item.id for item, _ in visible] == [memory_id]
        finally:
            current_actor_context.reset(token)

        async with session_factory() as expire:
            grant = await expire.get(MemoryAccessGrant, grant_id)
            assert grant is not None
            grant.expires_at = datetime.now(UTC) - timedelta(seconds=1)
            await expire.commit()

        token = current_actor_context.set(grantee)
        try:
            async with session_factory() as reader:
                visible, _ = await search_memories(
                    reader, organization_id, query="grant expiry", limit=10
                )
                assert visible == []
        finally:
            current_actor_context.reset(token)
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(MemoryAccessGrant).where(
                    MemoryAccessGrant.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(MemoryRecord).where(
                    MemoryRecord.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()

@pytest.mark.asyncio
async def test_postgres_memory_evidence_source_mutation_fails_runtime_context_closed(
    test_database_url: str,
) -> None:
    """A changed AgentRun evidence hash blocks Memory from entering Runtime Context."""
    from orgos_api.memory_context import build_memory_context

    engine = create_async_engine(test_database_url, pool_size=4, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    memory_id = uuid4()

    try:
        async with session_factory() as setup:
            job = await setup.get(ExperienceExtractionJob, job_ids[0])
            assert job is not None
            source_run = await setup.get(AgentRun, job.source_run_id)
            assert source_run is not None
            content = {
                "facts": ["Use the verified source action only"],
                "preferences": [],
                "constraints": [],
                "tags": ["evidence-integrity"],
            }
            _, content_hash = _canonical_content(
                content,
                title="Evidence-backed memory",
                summary="This memory depends on an immutable source hash",
            )
            setup.add(MemoryRecord(
                id=memory_id,
                organization_id=organization_id,
                scope="agent_private",
                owner_agent_id=source_run.agent_id,
                memory_type="workflow",
                title="Evidence-backed memory",
                summary="This memory depends on an immutable source hash",
                content_json=content,
                content_hash=content_hash,
                status="active",
                version=1,
                created_by_type="agent",
                created_by_id=str(source_run.agent_id),
            ))
            await setup.flush()
            setup.add(MemoryEvidenceRef(
                organization_id=organization_id,
                memory_id=memory_id,
                source_type="agent_run",
                source_id=str(source_run.id),
                source_hash=source_run.action_hash,
            ))
            await setup.commit()

        actor = {
            "iss": "orgos",
            "sub": f"agent:{source_run.agent_id}",
            "actor_type": "agent",
            "org_ids": [str(organization_id)],
            "agent_ids": [str(source_run.agent_id)],
            "permissions": ["org.read"],
        }
        token = current_actor_context.set(actor)
        try:
            async with session_factory() as reader:
                memory = await reader.get(MemoryRecord, memory_id)
                assert memory is not None
                refs = await verify_memory_evidence(reader, memory)
                assert len(refs) == 1

            async with session_factory() as mutate_source:
                source = await mutate_source.get(AgentRun, source_run.id)
                assert source is not None
                source.action_hash = "b" * 64
                await mutate_source.commit()

            async with session_factory() as runtime:
                run = await runtime.get(AgentRun, source_run.id)
                assert run is not None
                with pytest.raises(HTTPException) as exc:
                    await build_memory_context(
                        runtime,
                        run,
                        {
                            "title": "Evidence-backed memory",
                            "description": "Use the verified source action only",
                            "acceptance_criteria": [],
                        },
                    )
                assert exc.value.status_code == 409
                retrieved_events = await runtime.scalar(
                    select(func.count(AuditEvent.id)).where(
                        AuditEvent.organization_id == organization_id,
                        AuditEvent.action == "memory.context_retrieved",
                        AuditEvent.aggregate_id == memory_id,
                    )
                )
                assert retrieved_events == 0
        finally:
            current_actor_context.reset(token)
    finally:
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(MemoryEvidenceRef).where(
                    MemoryEvidenceRef.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(MemoryAccessGrant).where(
                    MemoryAccessGrant.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(MemoryRecord).where(
                    MemoryRecord.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(ExperienceExtractionJob).where(
                    ExperienceExtractionJob.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AgentRunEvent).where(
                    AgentRunEvent.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(AuditEvent).where(AuditEvent.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentRun).where(AgentRun.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Task).where(Task.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(AgentInstance).where(
                    AgentInstance.organization_id == organization_id
                )
            )
            await cleanup.execute(
                delete(Role).where(Role.organization_id == organization_id)
            )
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()



@pytest.mark.asyncio
async def test_postgres_candidate_evaluation_idempotency_recovery_fencing_and_immutability(
    test_database_url: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api import experience_candidate_service as candidate_service
    from orgos_api.candidate_evaluation_schemas import CandidateEvaluationCreate
    from orgos_api.candidate_evaluation_service import (
        _lease_owned,
        _persist_result,
        _retry_or_finish,
        claim_candidate_evaluation,
        create_candidate_evaluation,
    )
    from orgos_api.candidate_evaluation_suite import (
        SUITE_DEFINITION,
        build_evaluation_projection,
        build_synthetic_fixtures,
        digest,
        evaluate_candidate_payload,
    )
    from orgos_api.models import SkillCandidateEvaluation, SkillCandidateEvaluationCheck

    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    organization_id, job_ids = await _seed_jobs(session_factory, count=1)
    experience_id, assessment_id, agent_id, owner_subject_id = (
        await _seed_candidate_creation_context(session_factory, organization_id, job_ids[0])
    )
    monkeypatch.setattr(
        candidate_service,
        "load_assessment_snapshot",
        AsyncMock(return_value={
            "experience_version": 1,
            "content_hash": "f" * 64,
            "expected_outcome": "completed",
            "occurrences": [{"id": "occurrence-1"}, {"id": "occurrence-2"}],
            "evidence": [{"id": "evidence-1", "verification_status": "verified"}],
        }),
    )
    monkeypatch.setattr(
        candidate_service,
        "evaluate_experience_quality",
        lambda **_: {
            **_assessment_result(),
            "signals_json": {"contradictions": [], "occurrence_count": 2},
        },
    )
    actor_token = current_actor_context.set({
        "iss": "orgos",
        "sub": owner_subject_id,
        "actor_type": "human",
        "org_ids": [str(organization_id)],
        "agent_ids": [str(agent_id)],
        "permissions": ["experience.candidate.create"],
    })
    candidate_id = None
    evaluation_id = None
    try:
        async with session_factory() as session:
            candidate = await candidate_service.create_skill_candidate(
                session,
                organization_id,
                experience_id,
                _candidate_creation_payload(
                    assessment_id, f"candidate-evaluation-{uuid4().hex}"
                ),
            )
            candidate_id = candidate.id
            revision = await session.scalar(
                select(SkillCandidateRevision).where(
                    SkillCandidateRevision.organization_id == organization_id,
                    SkillCandidateRevision.candidate_id == candidate.id,
                    SkillCandidateRevision.revision == 1,
                )
            )
            assert revision is not None
            session.add(SkillCandidateDecision(
                organization_id=organization_id,
                candidate_id=candidate.id,
                revision_id=revision.id,
                expected_revision=1,
                decision_type="approved_for_evaluation",
                reason="Approved for isolated synthetic evaluation.",
                actor_issuer="orgos",
                actor_subject_id="human:reviewer",
                actor_type="human",
            ))
            await session.execute(
                update(SkillCandidate)
                .where(SkillCandidate.id == candidate.id)
                .values(status="approved_for_evaluation")
            )
            await session.commit()

        request = CandidateEvaluationCreate(
            idempotency_key=f"candidate-evaluation-{uuid4().hex}",
            expected_revision=1,
        )

        async def queue_evaluation():
            async with session_factory() as session:
                return await create_candidate_evaluation(
                    session, organization_id, candidate_id, request
                )

        first, replay = await asyncio.gather(queue_evaluation(), queue_evaluation())
        assert first.id == replay.id
        evaluation_id = first.id
        assert first.status == "queued"
        assert first.suite_version == "candidate-contract-v1"

        async def claim(worker_name):
            async with session_factory() as session:
                return worker_name, await claim_candidate_evaluation(session, worker_name)

        concurrent_claims = await asyncio.gather(
            claim("candidate-worker-a"),
            claim("candidate-worker-b"),
        )
        claimed = [(worker, value) for worker, value in concurrent_claims if value is not None]
        assert len(claimed) == 1
        first_worker, (claimed_id, first_generation) = claimed[0]
        assert claimed_id == evaluation_id

        async with session_factory() as session:
            await session.execute(
                update(SkillCandidateEvaluation)
                .where(SkillCandidateEvaluation.id == evaluation_id)
                .values(lease_expires_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await session.commit()

        async with session_factory() as session:
            recovered = await claim_candidate_evaluation(session, "candidate-worker-recovered")
        assert recovered == (evaluation_id, first_generation + 1)

        async with session_factory() as session:
            stale = await _lease_owned(
                session, evaluation_id, first_worker, first_generation
            )
            assert stale is None
            await session.rollback()

        await _retry_or_finish(
            session_factory,
            evaluation_id,
            "candidate-worker-recovered",
            first_generation + 1,
            "sandbox_transient_failure",
        )
        async with session_factory() as session:
            retry_wait = await session.get(SkillCandidateEvaluation, evaluation_id)
            assert retry_wait is not None
            assert retry_wait.status == "retry_wait"
            assert retry_wait.lease_owner is None
            await session.execute(
                update(SkillCandidateEvaluation)
                .where(SkillCandidateEvaluation.id == evaluation_id)
                .values(next_attempt_at=datetime.now(UTC) - timedelta(seconds=1))
            )
            await session.commit()

        async with session_factory() as session:
            final_claim = await claim_candidate_evaluation(session, "candidate-worker-final")
        assert final_claim == (evaluation_id, first_generation + 2)

        async with session_factory() as session:
            revision = await session.scalar(
                select(SkillCandidateRevision).where(
                    SkillCandidateRevision.organization_id == organization_id,
                    SkillCandidateRevision.candidate_id == candidate_id,
                    SkillCandidateRevision.revision == 1,
                )
            )
            assert revision is not None
            projection = build_evaluation_projection(revision.proposal_json)
            evaluation_result = evaluate_candidate_payload({
                "proposal": projection,
                "suite": SUITE_DEFINITION,
            })
            assert evaluation_result["status"] == "passed"
            assert evaluation_result["fixture_set_hash"] == digest(
                build_synthetic_fixtures(projection)
            )

        await _persist_result(
            session_factory,
            evaluation_id,
            "candidate-worker-final",
            final_claim[1],
            evaluation_result,
        )

        async with session_factory() as verify:
            persisted = await verify.get(SkillCandidateEvaluation, evaluation_id)
            assert persisted is not None
            assert persisted.status == "passed"
            assert persisted.attempt_count == 3
            assert persisted.result_hash
            assert await verify.scalar(
                select(func.count()).select_from(SkillCandidateEvaluationCheck).where(
                    SkillCandidateEvaluationCheck.evaluation_id == evaluation_id
                )
            ) == len(SUITE_DEFINITION["mandatory_checks"])
            with pytest.raises(DBAPIError):
                await verify.execute(
                    update(SkillCandidateEvaluation)
                    .where(SkillCandidateEvaluation.id == evaluation_id)
                    .values(result_json={"status": "rewritten"})
                )
            await verify.rollback()

        async with session_factory() as verify:
            check = await verify.scalar(
                select(SkillCandidateEvaluationCheck).where(
                    SkillCandidateEvaluationCheck.evaluation_id == evaluation_id
                )
            )
            assert check is not None
            with pytest.raises(DBAPIError):
                await verify.execute(
                    update(SkillCandidateEvaluationCheck)
                    .where(SkillCandidateEvaluationCheck.id == check.id)
                    .values(status="failed")
                )
            await verify.rollback()

        from orgos_api.candidate_review_models import (
            SkillCandidateEvaluationReport,
            SkillCandidateEvaluationReview,
        )
        from orgos_api.candidate_review_schemas import CandidateEvaluationReviewCreate
        from orgos_api.candidate_review_service import (
            create_evaluation_review,
            get_or_create_evaluation_report,
        )
        from orgos_api.models import SkillCandidateReviewGrant

        async with session_factory() as report_session:
            report = await get_or_create_evaluation_report(
                report_session, organization_id, candidate_id, evaluation_id
            )
        assert report.report_hash
        assert report.report_json["source_provenance"]["experience_version"] == 1
        assert report.report_json["revision_diff"]["target_revision"] == 1
        async with session_factory() as report_replay_session:
            report_replay = await get_or_create_evaluation_report(
                report_replay_session, organization_id, candidate_id, evaluation_id
            )
        assert report_replay.id == report.id

        reviewer_subject_id = f"human:final-reviewer-{uuid4().hex}"
        async with session_factory() as grant_session:
            grant_session.add(SkillCandidateReviewGrant(
                organization_id=organization_id,
                candidate_id=candidate_id,
                owner_issuer="orgos",
                owner_subject_id=owner_subject_id,
                reviewer_issuer="orgos",
                reviewer_subject_id=reviewer_subject_id,
                status="active",
            ))
            await grant_session.commit()

        reviewer_token = current_actor_context.set({
            "iss": "orgos",
            "sub": reviewer_subject_id,
            "actor_type": "human",
            "org_ids": [str(organization_id)],
            "agent_ids": [str(agent_id)],
            "permissions": ["experience.candidate.read"],
        })
        try:
            review_request = CandidateEvaluationReviewCreate(
                decision="approved_for_release",
                expected_revision=1,
                expected_report_hash=report.report_hash,
                idempotency_key=f"candidate-final-review-{uuid4().hex}",
            )
            async with session_factory() as review_session:
                decision = await create_evaluation_review(
                    review_session,
                    organization_id,
                    candidate_id,
                    evaluation_id,
                    review_request,
                )
            async with session_factory() as review_replay_session:
                decision_replay = await create_evaluation_review(
                    review_replay_session,
                    organization_id,
                    candidate_id,
                    evaluation_id,
                    review_request,
                )
            assert decision_replay.id == decision.id
            assert decision.decision == "approved_for_release"
            assert decision.report_hash == report.report_hash
            async with session_factory() as verify:
                with pytest.raises(DBAPIError):
                    await verify.execute(
                        update(SkillCandidateEvaluationReport)
                        .where(SkillCandidateEvaluationReport.id == report.id)
                        .values(report_json={"tampered": True})
                    )
                await verify.rollback()
                with pytest.raises(DBAPIError):
                    await verify.execute(
                        update(SkillCandidateEvaluationReview)
                        .where(SkillCandidateEvaluationReview.id == decision.id)
                        .values(decision="rejected")
                    )
                await verify.rollback()
        finally:
            current_actor_context.reset(reviewer_token)

        from orgos_api.skill_release_models import SkillRelease
        from orgos_api.skill_release_schemas import SkillReleasePrepare
        from orgos_api.skill_release_service import (
            list_skill_releases,
            prepare_skill_release,
            verify_skill_release_integrity,
        )

        release_request = SkillReleasePrepare(
            expected_revision=1,
            expected_report_hash=report.report_hash,
            idempotency_key=f"skill-release-prepare-{uuid4().hex}",
        )
        async with session_factory() as release_session:
            prepared_release = await prepare_skill_release(
                release_session,
                organization_id,
                candidate_id,
                evaluation_id,
                release_request,
            )
        async with session_factory() as release_replay_session:
            release_replay = await prepare_skill_release(
                release_replay_session,
                organization_id,
                candidate_id,
                evaluation_id,
                release_request,
            )
        assert release_replay.id == prepared_release.id
        async with session_factory() as history_session:
            history = await list_skill_releases(
                history_session, organization_id, candidate_id
            )
        assert [item.id for item in history] == [prepared_release.id]
        assert prepared_release.status == "prepared"
        assert prepared_release.release_version == "1.0.0"
        assert prepared_release.package_hash
        assert prepared_release.attestation_hash
        assert prepared_release.attestation_json["method"] == "orgos.audit-bound-digest.v1"
        assert prepared_release.manifest_json["approval"]["decision"] == "approved_for_release"
        assert prepared_release.manifest_json["execution_policy"]["tool_grants"] == "none"
        verify_skill_release_integrity(prepared_release)
        async with session_factory() as verify:
            with pytest.raises(DBAPIError):
                await verify.execute(
                    update(SkillRelease)
                    .where(SkillRelease.id == prepared_release.id)
                    .values(package_bytes=b"tampered")
                )
            await verify.rollback()
            with pytest.raises(DBAPIError):
                await verify.execute(
                    update(SkillRelease)
                    .where(SkillRelease.id == prepared_release.id)
                    .values(status="published")
                )
            await verify.rollback()
            persisted_candidate = await verify.get(SkillCandidate, candidate_id)
            assert persisted_candidate is not None
            assert persisted_candidate.status == "approved_for_evaluation"

        async with session_factory() as owner_session:
            with pytest.raises(HTTPException) as blocked:
                await create_candidate_evaluation(
                    owner_session,
                    organization_id,
                    candidate_id,
                    CandidateEvaluationCreate(
                        idempotency_key=f"candidate-evaluation-after-final-{uuid4().hex}",
                        expected_revision=1,
                    ),
                )
            assert blocked.value.status_code == 409
    finally:
        current_actor_context.reset(actor_token)
        async with session_factory() as cleanup:
            await cleanup.execute(
                delete(Organization).where(Organization.id == organization_id)
            )
            await cleanup.commit()
        await engine.dispose()
