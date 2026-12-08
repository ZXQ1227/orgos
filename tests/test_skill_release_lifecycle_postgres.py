"""Real PostgreSQL verification for Skill Release lifecycle governance.

These tests intentionally use the Alembic-managed test database. They exercise
migration-installed triggers and the same service commands used by the API.
"""
from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

import pytest
from conftest import reset_test_schema
from fastapi import HTTPException
from orgos_api.api_authorization import current_actor_context
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.models import (
    AgentInstance,
    AgentRun,
    Experience,
    ExperienceAssessment,
    ExperienceExtractionJob,
    Organization,
    Role,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidateRevision,
    Task,
)
from orgos_api.skill_release_governance_models import (
    SkillReleaseChannel,
    SkillReleaseGovernanceGrant,
    SkillReleaseLifecycleEvent,
    SkillReleasePublicationApproval,
)
from orgos_api.skill_release_governance_service import (
    deprecate_skill_release,
    publish_skill_release,
    revoke_skill_release,
)
from orgos_api.skill_release_models import Skill, SkillRelease
from orgos_api.skill_release_schemas import (
    SkillReleaseLifecycleCommand,
    SkillReleasePublish,
)
from sqlalchemy import create_engine, delete, select, update
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


def _actor(subject: str) -> dict:
    return {
        "iss": "orgos",
        "sub": subject,
        "actor_type": "human",
        "org_ids": ["*"],
        "permissions": ["*"],
    }


async def _seed_release(session_factory, *, published: bool = False):
    """Create a valid FK-complete synthetic Release lineage in PostgreSQL."""
    organization_id = uuid4()
    role_id, agent_id, task_id, run_id, job_id = (uuid4() for _ in range(5))
    experience_id, assessment_id = uuid4(), uuid4()
    candidate_id, revision_id, evaluation_id = uuid4(), uuid4(), uuid4()
    report_id, review_id, skill_id, release_id = (uuid4() for _ in range(4))
    owner = ("orgos", "user:release-owner")
    preparer = ("orgos", "release-preparer")
    reviewer = ("orgos", "candidate-reviewer")
    publisher = ("orgos", "release-publisher")
    approver = ("orgos", "release-approver")
    revoker = ("orgos", "emergency-revoker")
    now = datetime.now(UTC)
    source_hash = "1" * 64
    occurrence_hash = "2" * 64
    assessment_hash = "3" * 64
    candidate_hash = "4" * 64
    evaluation_hash = "5" * 64
    report_hash = "6" * 64
    package_hash = "7" * 64
    manifest_hash = "8" * 64
    attestation_hash = "9" * 64

    async with session_factory() as session:
        session.add(Organization(
            id=organization_id,
            name="Lifecycle PostgreSQL E2E",
            slug=f"release-lifecycle-{organization_id.hex}",
        ))
        await session.flush()
        session.add(Role(
            id=role_id, organization_id=organization_id,
            name="Synthetic role", code=f"release-{organization_id.hex}",
            responsibility="Test-only role", authority_scope=[], risk_ceiling="low",
        ))
        await session.flush()
        session.add(AgentInstance(
            id=agent_id, organization_id=organization_id, role_id=role_id,
            display_name="Synthetic source Agent", config={}, max_concurrency=1,
            dispatch_enabled=False,
        ))
        session.add(Task(
            id=task_id, organization_id=organization_id,
            title="Synthetic source task", description="No execution occurs",
            acceptance_criteria=[],
        ))
        await session.flush()
        session.add(AgentRun(
            id=run_id, organization_id=organization_id, task_id=task_id,
            agent_id=agent_id, status="completed", risk_level="low",
            action_hash="a" * 64, idempotency_key=f"run-{organization_id.hex}",
            delegation_payload={}, delegation_signature="synthetic-signature",
            attempt_count=1, max_attempts=1,
        ))
        session.add(ExperienceExtractionJob(
            id=job_id, organization_id=organization_id, source_run_id=run_id,
            source_agent_id=agent_id, owner_issuer=owner[0],
            owner_subject_id=owner[1], owner_actor_type="human",
            owner_model="user_agent", owner_agent_id=agent_id,
            requested_by=owner[1], extractor_version="lifecycle-e2e-v1",
            status="completed", idempotency_key=f"job-{organization_id.hex}",
            attempt_count=1, max_attempts=1, lease_generation=1,
            completed_at=now,
        ))
        await session.flush()
        session.add(Experience(
            id=experience_id, organization_id=organization_id,
            extraction_job_id=job_id, source_run_id=run_id, source_agent_id=agent_id,
            owner_issuer=owner[0], owner_subject_id=owner[1],
            owner_actor_type="human", owner_model="user_agent", owner_agent_id=agent_id,
            experience_type="execution_pattern", title="Synthetic pattern",
            summary="Synthetic provenance for Release lifecycle tests",
            details_json={"synthetic": True}, confidence=0.9, status="accepted",
            fingerprint="b" * 64, fingerprint_version=1,
            content_hash=source_hash, extractor_version="lifecycle-e2e-v1",
        ))
        await session.flush()
        session.add(ExperienceAssessment(
            id=assessment_id, organization_id=organization_id,
            experience_id=experience_id, experience_version=1,
            content_hash=source_hash, occurrence_set_hash=occurrence_hash,
            assessment_schema_version=1, scoring_policy_version="quality-v1",
            assessment_type="deterministic", assessment_hash=assessment_hash,
            score=90, dimension_scores_json={}, signals_json={},
            evidence_snapshot_json={"synthetic": True}, integrity_status="verified",
            assessed_by_type="system", assessed_by_id="lifecycle-e2e",
        ))
        await session.flush()
        candidate = SkillCandidate(
            id=candidate_id, organization_id=organization_id,
            experience_id=experience_id, assessment_id=assessment_id,
            source_agent_id=agent_id, owner_issuer=owner[0],
            owner_subject_id=owner[1], owner_actor_type="human",
            source_experience_version=1, source_content_hash=source_hash,
            source_occurrence_set_hash=occurrence_hash,
            source_assessment_hash=assessment_hash,
            source_assessment_schema_version=1,
            source_scoring_policy_version="quality-v1",
            source_integrity_status="verified", candidate_policy_version="candidate-v1",
            status="approved_for_evaluation", current_revision=1,
            created_by_issuer=preparer[0], created_by_subject_id=preparer[1],
            created_by_actor_type="human",
            idempotency_key=f"candidate-{organization_id.hex}",
            idempotency_request_hash="a" * 64,
        )
        session.add(candidate)
        session.add(SkillCandidateRevision(
            id=revision_id, organization_id=organization_id, candidate_id=candidate_id,
            revision=1, schema_version=1, proposal_json={"synthetic": True},
            content_hash=candidate_hash, created_by_issuer=preparer[0],
            created_by_subject_id=preparer[1], created_by_actor_type="human",
        ))
        await session.flush()
        session.add(SkillCandidateEvaluation(
            id=evaluation_id, organization_id=organization_id,
            candidate_id=candidate_id, revision_id=revision_id, candidate_revision=1,
            candidate_content_hash=candidate_hash, suite_version="candidate-contract-v1",
            suite_hash="c" * 64, fixture_set_hash="d" * 64, status="passed",
            idempotency_key=f"evaluation-{organization_id.hex}",
            request_hash="e" * 64, attempt_count=1, max_attempts=1,
            lease_generation=1, started_at=now, completed_at=now,
            result_json={"status": "passed", "synthetic": True},
            result_hash=evaluation_hash,
        ))
        await session.flush()
        session.add(SkillCandidateEvaluationReport(
            id=report_id, organization_id=organization_id, evaluation_id=evaluation_id,
            candidate_id=candidate_id, revision_id=revision_id, candidate_revision=1,
            candidate_content_hash=candidate_hash, evaluation_result_hash=evaluation_hash,
            report_schema_version=1, report_json={"synthetic": True},
            report_hash=report_hash,
        ))
        await session.flush()
        session.add(SkillCandidateEvaluationReview(
            id=review_id, organization_id=organization_id, evaluation_id=evaluation_id,
            report_id=report_id, candidate_id=candidate_id, revision_id=revision_id,
            candidate_revision=1, candidate_content_hash=candidate_hash,
            report_hash=report_hash, decision="approved_for_release", reason=None,
            owner_issuer=owner[0], owner_subject_id=owner[1],
            reviewer_issuer=reviewer[0], reviewer_subject_id=reviewer[1],
            idempotency_key=f"review-{organization_id.hex}", request_hash="f" * 64,
        ))
        await session.flush()
        session.add(Skill(
            id=skill_id, organization_id=organization_id, candidate_id=candidate_id,
            owner_issuer=owner[0], owner_subject_id=owner[1],
            created_by_issuer=preparer[0], created_by_subject_id=preparer[1],
        ))
        await session.flush()
        release = SkillRelease(
            id=release_id, organization_id=organization_id, skill_id=skill_id,
            candidate_id=candidate_id, revision_id=revision_id, candidate_revision=1,
            evaluation_id=evaluation_id, report_id=report_id, review_id=review_id,
            release_version="1.0.0", status="prepared", manifest_schema_version=1,
            manifest_json={"synthetic": True}, manifest_hash=manifest_hash,
            package_hash=package_hash, attestation_json={"synthetic": True},
            attestation_hash=attestation_hash, package_bytes=b"x", package_size=1,
            idempotency_key=f"release-{organization_id.hex}", request_hash="a" * 64,
            candidate_content_hash=candidate_hash, evaluation_result_hash=evaluation_hash,
            report_hash=report_hash, prepared_by_issuer=preparer[0],
            prepared_by_subject_id=preparer[1],
        )
        session.add(release)
        await session.flush()
        session.add_all([
            SkillReleaseGovernanceGrant(
                id=uuid4(), organization_id=organization_id, release_id=release_id,
                permission="publish_skill_release", grantee_issuer=publisher[0],
                grantee_subject_id=publisher[1], granted_by_issuer="orgos",
                granted_by_subject_id="grant-admin", status="active",
                idempotency_key=f"publish-grant-{organization_id.hex}",
            ),
            SkillReleaseGovernanceGrant(
                id=uuid4(), organization_id=organization_id, release_id=release_id,
                permission="revoke_skill_release", grantee_issuer=revoker[0],
                grantee_subject_id=revoker[1], granted_by_issuer="orgos",
                granted_by_subject_id="grant-admin", status="active",
                idempotency_key=f"revoke-grant-{organization_id.hex}",
            ),
            SkillReleaseGovernanceGrant(
                id=uuid4(), organization_id=organization_id, release_id=release_id,
                permission="manage_skill_release_lifecycle", grantee_issuer="orgos",
                grantee_subject_id="lifecycle-operator", granted_by_issuer="orgos",
                granted_by_subject_id="grant-admin", status="active",
                idempotency_key=f"lifecycle-grant-{organization_id.hex}",
            ),
            SkillReleasePublicationApproval(
                id=uuid4(), organization_id=organization_id, release_id=release_id,
                release_hash=package_hash, action="publish", channel="stable",
                expected_channel_version=0, target_release_id=None, reason="Synthetic approval",
                approver_issuer=approver[0], approver_subject_id=approver[1],
                expires_at=now + timedelta(minutes=10),
                idempotency_key=f"approval-{organization_id.hex}", request_hash="b" * 64,
            ),
            SkillReleaseChannel(
                id=uuid4(), organization_id=organization_id, skill_id=skill_id,
                channel="stable", current_release_id=None, version=0,
            ),
        ])
        await session.commit()

        if published:
            # Create a valid event-bound Channel pointer using the same invariant
            # enforced by migration 0046.
            event = SkillReleaseLifecycleEvent(
                id=uuid4(), organization_id=organization_id, skill_id=skill_id,
                release_id=release_id, event_type="published", from_state="prepared",
                to_state="published", release_hash=package_hash,
                channel="stable", expected_channel_version=0, resulting_channel_version=1,
                actor_issuer="orgos", actor_subject_hash="c" * 64,
                reason="Synthetic initial publication",
                idempotency_key=f"initial-publish-{organization_id.hex}",
                request_hash="d" * 64,
            )
            session.add(event)
            await session.flush()
            channel = await session.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == organization_id,
                SkillReleaseChannel.skill_id == skill_id,
                SkillReleaseChannel.channel == "stable",
            ).with_for_update())
            channel.current_release_id = release_id
            channel.version = 1
            await session.commit()

    return {
        "organization_id": organization_id,
        "release_id": release_id,
        "skill_id": skill_id,
        "publisher": publisher,
        "revoker": revoker,
        "approver": approver,
        "owner": owner,
        "preparer": preparer,
        "reviewer": reviewer,
    }


@pytest.mark.asyncio
async def test_postgres_release_publish_and_revoke_are_linearizable(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api import skill_release_governance_service as service

    engine = create_async_engine(test_database_url, pool_size=5, max_overflow=0)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory)
    monkeypatch.setattr(service, "verify_skill_release_integrity", lambda _: None)
    try:
        async with factory() as lookup:
            approval = await lookup.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            assert approval is not None
            approval_id = approval.id

        async def run_publish():
            token = current_actor_context.set(_actor(seeded["publisher"][1]))
            try:
                async with factory() as session:
                    return await publish_skill_release(
                        session, seeded["organization_id"], seeded["release_id"],
                        SkillReleasePublish(
                            approval_id=approval_id, expected_channel_version=0,
                            idempotency_key="publish-race-command-0001",
                        ),
                    )
            finally:
                current_actor_context.reset(token)

        async def run_revoke():
            token = current_actor_context.set(_actor(seeded["revoker"][1]))
            try:
                async with factory() as session:
                    return await revoke_skill_release(
                        session, seeded["organization_id"], seeded["release_id"],
                        SkillReleaseLifecycleCommand(
                            expected_state="prepared",
                            reason="Concurrent emergency withdrawal test",
                            idempotency_key="revoke-race-command-0001",
                        ),
                    )
            finally:
                current_actor_context.reset(token)

        outcomes = await asyncio.gather(run_publish(), run_revoke(), return_exceptions=True)
        successes = [item for item in outcomes if not isinstance(item, BaseException)]
        failures = [item for item in outcomes if isinstance(item, BaseException)]
        assert len(successes) == 1
        assert len(failures) == 1
        assert isinstance(failures[0], HTTPException)
        assert failures[0].status_code == 409

        async with factory() as verify:
            release_state = await service.get_release_lifecycle_state(
                verify, seeded["organization_id"], seeded["release_id"]
            )
            channel = await verify.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"],
                SkillReleaseChannel.skill_id == seeded["skill_id"],
                SkillReleaseChannel.channel == "stable",
            ))
            grants = list((await verify.scalars(select(SkillReleaseGovernanceGrant).where(
                SkillReleaseGovernanceGrant.organization_id == seeded["organization_id"]
            ))).all())
            approval = await verify.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            assert channel is not None and approval is not None
            if release_state == "revoked":
                assert channel.current_release_id is None
                assert channel.version == 0
                assert approval.invalidated_at is not None
                assert all(grant.status == "revoked" for grant in grants)
            else:
                assert release_state == "published"
                assert channel.current_release_id == seeded["release_id"]
                assert channel.version == 1
                assert approval.consumed_at is not None
                assert approval.invalidated_at is None
                assert any(
                    grant.permission == "revoke_skill_release" and grant.status == "active"
                    for grant in grants
                )
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_deprecation_invalidates_approval_and_withdraws_only_publish_grant(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api import skill_release_governance_service as service

    engine = create_async_engine(test_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory, published=True)
    monkeypatch.setattr(service, "verify_skill_release_integrity", lambda _: None)
    try:
        token = current_actor_context.set(_actor("lifecycle-operator"))
        try:
            async with factory() as session:
                event, affected_channels = await deprecate_skill_release(
                    session, seeded["organization_id"], seeded["release_id"],
                    SkillReleaseLifecycleCommand(
                        expected_state="published",
                        reason="A successor replaces this release.",
                        idempotency_key="postgres-deprecate-command-0001",
                    ),
                )
        finally:
            current_actor_context.reset(token)

        assert event.event_type == "deprecated"
        assert affected_channels == []
        async with factory() as verify:
            state = await service.get_release_lifecycle_state(
                verify, seeded["organization_id"], seeded["release_id"]
            )
            channel = await verify.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            approval = await verify.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            grants = list((await verify.scalars(select(SkillReleaseGovernanceGrant).where(
                SkillReleaseGovernanceGrant.organization_id == seeded["organization_id"]
            ))).all())
            assert state == "deprecated"
            assert channel is not None and channel.current_release_id == seeded["release_id"]
            assert channel.version == 1
            assert approval is not None and approval.invalidated_at is not None
            statuses = {grant.permission: grant.status for grant in grants}
            assert statuses["publish_skill_release"] == "revoked"
            assert statuses["revoke_skill_release"] == "active"
            assert statuses["manage_skill_release_lifecycle"] == "active"
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_revocation_transaction_rolls_back_all_propagation_on_event_conflict(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api import skill_release_governance_service as service

    engine = create_async_engine(test_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory, published=True)
    monkeypatch.setattr(service, "verify_skill_release_integrity", lambda _: None)
    command_key = "postgres-revoke-atomic-rollback-0001"
    channel_key = (
        "channel-revoke:"
        + sha256(command_key.encode()).hexdigest()[:32]
        + ":"
        + sha256(b"stable").hexdigest()[:16]
    )
    try:
        async with factory() as setup:
            setup.add(SkillReleaseLifecycleEvent(
                id=uuid4(), organization_id=seeded["organization_id"],
                skill_id=seeded["skill_id"], release_id=seeded["release_id"],
                event_type="publication_approved", from_state="prepared",
                to_state="prepared", release_hash="7" * 64,
                channel="stable", expected_channel_version=1, resulting_channel_version=1,
                actor_issuer="orgos", actor_subject_hash="e" * 64,
                reason="Synthetic idempotency collision fixture",
                idempotency_key=channel_key, request_hash="f" * 64,
            ))
            await setup.commit()

        token = current_actor_context.set(_actor(seeded["revoker"][1]))
        try:
            async with factory() as session:
                with pytest.raises(IntegrityError):
                    await revoke_skill_release(
                        session, seeded["organization_id"], seeded["release_id"],
                        SkillReleaseLifecycleCommand(
                            expected_state="published",
                            reason="Force a late transaction conflict.",
                            idempotency_key=command_key,
                        ),
                    )
                await session.rollback()
        finally:
            current_actor_context.reset(token)

        async with factory() as verify:
            state = await service.get_release_lifecycle_state(
                verify, seeded["organization_id"], seeded["release_id"]
            )
            channel = await verify.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            approval = await verify.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            grants = list((await verify.scalars(select(SkillReleaseGovernanceGrant).where(
                SkillReleaseGovernanceGrant.organization_id == seeded["organization_id"]
            ))).all())
            assert state == "published"
            assert channel is not None and channel.current_release_id == seeded["release_id"]
            assert channel.version == 1
            assert approval is not None and approval.invalidated_at is None
            assert all(grant.status == "active" for grant in grants)
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_release_channel_projection_requires_matching_event(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    engine = create_async_engine(test_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory)
    try:
        async with factory() as session:
            channel = await session.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            assert channel is not None
            channel.current_release_id = seeded["release_id"]
            channel.version = 1
            with pytest.raises(DBAPIError, match="matching lifecycle event"):
                await session.flush()
            await session.rollback()

        async with factory() as session:
            channel = await session.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            assert channel is not None
            session.add(SkillReleaseLifecycleEvent(
                id=uuid4(), organization_id=seeded["organization_id"],
                skill_id=seeded["skill_id"], release_id=seeded["release_id"],
                event_type="published", from_state="prepared", to_state="published",
                release_hash="7" * 64, channel="stable",
                expected_channel_version=0, resulting_channel_version=1,
                actor_issuer="orgos", actor_subject_hash="c" * 64,
                reason="Trigger verification",
                idempotency_key="trigger-event-command-0001", request_hash="d" * 64,
            ))
            await session.flush()
            channel.current_release_id = seeded["release_id"]
            channel.version = 1
            await session.commit()

        async with factory() as session:
            channel = await session.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            assert channel is not None
            with pytest.raises(DBAPIError, match="matching lifecycle event"):
                await session.execute(update(SkillReleaseChannel).where(
                    SkillReleaseChannel.id == channel.id
                ).values(channel="renamed-channel", version=2, current_release_id=None))
                await session.commit()
            await session.rollback()

        async with factory() as session:
            channel = await session.scalar(select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == seeded["organization_id"]
            ))
            assert channel is not None
            with pytest.raises(DBAPIError, match="matching lifecycle event"):
                await session.execute(delete(SkillReleaseChannel).where(
                    SkillReleaseChannel.id == channel.id
                ))
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_grant_and_approval_triggers_enforce_one_way_transitions(
    test_database_url: str,
) -> None:
    engine = create_async_engine(test_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory)
    try:
        async with factory() as session:
            grant = await session.scalar(select(SkillReleaseGovernanceGrant).where(
                SkillReleaseGovernanceGrant.organization_id == seeded["organization_id"],
                SkillReleaseGovernanceGrant.permission == "publish_skill_release",
            ))
            assert grant is not None
            with pytest.raises(DBAPIError, match="one-way revocation"):
                await session.execute(update(SkillReleaseGovernanceGrant).where(
                    SkillReleaseGovernanceGrant.id == grant.id
                ).values(permission="revoke_skill_release"))
                await session.commit()
            await session.rollback()

        async with factory() as session:
            grant = await session.scalar(select(SkillReleaseGovernanceGrant).where(
                SkillReleaseGovernanceGrant.organization_id == seeded["organization_id"],
                SkillReleaseGovernanceGrant.permission == "publish_skill_release",
            ))
            assert grant is not None
            grant.status = "revoked"
            grant.revoked_at = datetime.now(UTC)
            grant.revoked_by_issuer = "orgos"
            grant.revoked_by_subject_id = "postgres-test"
            await session.commit()

        async with factory() as session:
            approval = await session.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            assert approval is not None
            approval.invalidated_at = datetime.now(UTC)
            approval.invalidated_by_issuer = "orgos"
            approval.invalidated_by_subject_id = "postgres-test"
            approval.invalidation_reason = "PostgreSQL one-way transition test"
            await session.commit()

        async with factory() as session:
            approval = await session.scalar(select(SkillReleasePublicationApproval).where(
                SkillReleasePublicationApproval.organization_id == seeded["organization_id"]
            ))
            assert approval is not None
            with pytest.raises(DBAPIError, match="immutable except one-time"):
                await session.execute(update(SkillReleasePublicationApproval).where(
                    SkillReleasePublicationApproval.id == approval.id
                ).values(invalidation_reason="rewritten"))
                await session.commit()
            await session.rollback()
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()


@pytest.mark.asyncio
async def test_postgres_sequence_no_prevents_earlier_timestamp_revocation_resurrection(
    test_database_url: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """B2: Effective state follows monotonic sequence_no even if revoked has earlier created_at."""
    from orgos_api import skill_release_governance_service as service

    engine = create_async_engine(test_database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    seeded = await _seed_release(factory)
    monkeypatch.setattr(service, "verify_skill_release_integrity", lambda _: None)
    try:
        later = datetime.now(UTC) + timedelta(minutes=5)
        earlier = datetime.now(UTC) - timedelta(minutes=5)
        async with factory() as session:
            session.add(SkillReleaseLifecycleEvent(
                id=uuid4(), organization_id=seeded["organization_id"],
                skill_id=seeded["skill_id"], release_id=seeded["release_id"],
                event_type="published", from_state="prepared", to_state="published",
                release_hash="7" * 64, channel="stable",
                expected_channel_version=0, resulting_channel_version=1,
                actor_issuer="orgos", actor_subject_hash="c" * 64,
                reason="Published first with later txn timestamp",
                idempotency_key="seq-test-publish-0001", request_hash="1" * 64,
                created_at=later,
            ))
            await session.flush()
            session.add(SkillReleaseLifecycleEvent(
                id=uuid4(), organization_id=seeded["organization_id"],
                skill_id=seeded["skill_id"], release_id=seeded["release_id"],
                event_type="revoked", from_state="published", to_state="revoked",
                release_hash="7" * 64, channel="all",
                expected_channel_version=0, resulting_channel_version=0,
                actor_issuer="orgos", actor_subject_hash="d" * 64,
                reason="Revoked second with earlier txn timestamp",
                idempotency_key="seq-test-revoke-0001", request_hash="2" * 64,
                created_at=earlier,
            ))
            await session.commit()

        async with factory() as session:
            state = await service.get_release_lifecycle_state(
                session, seeded["organization_id"], seeded["release_id"]
            )
            assert state == "revoked"
            events = await service.list_release_lifecycle_events(
                session, seeded["organization_id"], seeded["release_id"]
            )
            assert [event.event_type for event in events] == ["published", "revoked"]
            assert events[1].sequence_no > events[0].sequence_no
    finally:
        await engine.dispose()
        sync_engine = create_engine(test_database_url)
        try:
            reset_test_schema(sync_engine)
        finally:
            sync_engine.dispose()
