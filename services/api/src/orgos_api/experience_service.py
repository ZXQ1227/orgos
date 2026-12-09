"""Application service for owner-scoped CE-1 experience extraction."""
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import (
    current_actor_agent_ids,
    current_actor_context,
    require_current_agent_scope,
)
from orgos_api.experience_fingerprint import (
    FINGERPRINT_VERSION,
    OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
    normalize_occurrence_observation,
    occurrence_observation_hash,
)
from orgos_api.identity_revocation import assert_identity_active
from orgos_api.models import (
    AgentRun,
    AgentRunEvent,
    AuditEvent,
    Experience,
    ExperienceEvidenceRef,
    ExperienceExtractionJob,
    ExperienceOccurrence,
    ExperienceOwnerBinding,
    Task,
)
from orgos_api.worker_identity import (
    WorkerDelegationError,
    WorkerDelegationRevoked,
    verify_worker_delegation_provenance,
)

EXTRACTOR_VERSION = "ce1-deterministic-v2"
TERMINAL_RUN_STATUSES = {"completed", "failed", "cancelled", "rejected"}




def _experience_owner_filter(model, organization_id: UUID, actor: dict):
    if actor.get("delegation") is not None or actor.get("actor_type") == "agent":
        agent_ids = [UUID(value) for value in actor.get("agent_ids", []) if value != "*"]
        if not agent_ids:
            raise HTTPException(403, "Agent scope is required for user_agent-owned Experience.")
        return and_(
            model.owner_model == "user_agent",
            model.owner_agent_id.in_(agent_ids),
            exists(select(1).where(
                ExperienceOwnerBinding.organization_id == organization_id,
                ExperienceOwnerBinding.owner_issuer == model.owner_issuer,
                ExperienceOwnerBinding.owner_subject_id == model.owner_subject_id,
                ExperienceOwnerBinding.user_agent_id == model.owner_agent_id,
                ExperienceOwnerBinding.status == "active",
            )),
        )
    issuer, subject = actor.get("iss", "orgos"), actor["sub"]
    return or_(
        and_(
            model.owner_model == "legacy_human",
            model.owner_issuer == issuer,
            model.owner_subject_id == subject,
        ),
        and_(
            model.owner_model == "user_agent",
            model.owner_issuer == issuer,
            model.owner_subject_id == subject,
        ),
    )


def _current_human() -> dict:
    actor = current_actor_context.get()
    if (
        actor is None
        or actor.get("actor_type", "human") != "human"
        or actor.get("delegation") is not None
    ):
        raise HTTPException(403, "Personal experiences require a human principal.")
    return actor


async def create_extraction_job(
    session: AsyncSession,
    organization_id: UUID,
    task_id: UUID,
    run_id: UUID,
    idempotency_key: str,
) -> ExperienceExtractionJob:
    actor = _current_human()
    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == run_id,
            AgentRun.task_id == task_id,
            AgentRun.organization_id == organization_id,
        ).with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Execution run not found.")
    require_current_agent_scope(str(run.agent_id))
    if run.status not in TERMINAL_RUN_STATUSES:
        raise HTTPException(409, "Experience extraction requires a terminal Run outcome.")
    try:
        provenance = verify_worker_delegation_provenance(run)
    except WorkerDelegationError as exc:
        raise HTTPException(409, "Run provenance is unavailable or revoked.") from exc
    owner_issuer = actor.get("iss", "orgos")
    owner_subject_id = actor["sub"]
    if (
        provenance.get("actor_type") == "human"
        and provenance.get("sub") not in {"", "local-operator"}
        and (provenance["sub"] != owner_subject_id or provenance["iss"] != owner_issuer)
    ):
        raise HTTPException(404, "Execution run not found.")

    binding = await session.scalar(select(ExperienceOwnerBinding).where(
        ExperienceOwnerBinding.organization_id == organization_id,
        ExperienceOwnerBinding.owner_issuer == owner_issuer,
        ExperienceOwnerBinding.owner_subject_id == owner_subject_id,
        ExperienceOwnerBinding.status == "active",
    ))

    existing = await session.scalar(
        select(ExperienceExtractionJob).where(
            ExperienceExtractionJob.organization_id == organization_id,
            ExperienceExtractionJob.source_run_id == run_id,
            ExperienceExtractionJob.extractor_version == EXTRACTOR_VERSION,
        )
    )
    if existing is not None:
        if existing.idempotency_key != idempotency_key:
            raise HTTPException(409, "This Run already has an extraction job.")
        return existing

    key_owner = await session.scalar(
        select(ExperienceExtractionJob).where(
            ExperienceExtractionJob.organization_id == organization_id,
            ExperienceExtractionJob.idempotency_key == idempotency_key,
        )
    )
    if key_owner is not None:
        raise HTTPException(409, "This idempotency key is already used by another Run.")

    task = await session.scalar(
        select(Task).where(Task.id == task_id, Task.organization_id == organization_id)
    )
    if task is None:
        raise HTTPException(404, "Execution run not found.")
    now = datetime.now(UTC)
    job = ExperienceExtractionJob(
        id=uuid4(),
        organization_id=organization_id,
        source_run_id=run.id,
        source_agent_id=run.agent_id,
        owner_issuer=owner_issuer,
        owner_subject_id=owner_subject_id,
        owner_actor_type="human",
        owner_model="user_agent" if binding is not None else "legacy_human",
        owner_agent_id=binding.user_agent_id if binding is not None else None,
        requested_by=actor["sub"],
        extractor_version=EXTRACTOR_VERSION,
        idempotency_key=idempotency_key,
        status="queued",
        next_attempt_at=now,
    )
    session.add(job)
    try:
        await session.flush()
        session.add(AgentRunEvent(
            organization_id=organization_id,
            run_id=run.id,
            event_type="experience.extraction_requested",
            payload={"job_id": str(job.id), "extractor_version": EXTRACTOR_VERSION},
        ))
        session.add(AuditEvent(
            organization_id=organization_id,
            actor_type="human",
            actor_id=actor["sub"],
            action="experience.extraction.requested",
            aggregate_type="experience_extraction_job",
            aggregate_id=job.id,
            payload={"run_id": str(run.id), "agent_id": str(run.agent_id)},
        ))
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        key_owner = await session.scalar(
            select(ExperienceExtractionJob).where(
                ExperienceExtractionJob.organization_id == organization_id,
                ExperienceExtractionJob.idempotency_key == idempotency_key,
            )
        )
        if key_owner is not None:
            if key_owner.source_run_id == run_id and key_owner.extractor_version == EXTRACTOR_VERSION:
                return key_owner
            raise HTTPException(409, "This idempotency key is already used by another Run.") from exc
        existing = await session.scalar(
            select(ExperienceExtractionJob).where(
                ExperienceExtractionJob.organization_id == organization_id,
                ExperienceExtractionJob.source_run_id == run_id,
                ExperienceExtractionJob.extractor_version == EXTRACTOR_VERSION,
            )
        )
        if existing is not None:
            if existing.idempotency_key == idempotency_key:
                return existing
            raise HTTPException(409, "This Run already has an extraction job.") from exc
        raise
    await session.refresh(job)
    return job


async def enqueue_system_extraction_job(
    session: AsyncSession, run: AgentRun
) -> ExperienceExtractionJob | None:
    """
    Idempotently enqueue a deterministic ExperienceExtractionJob when a Run reaches
    a terminal state (`completed` or `failed`), without blocking task delivery.
    """
    if run.status not in TERMINAL_RUN_STATUSES or run.delegation_revoked_at is not None:
        return None
    try:
        provenance = verify_worker_delegation_provenance(run)
    except WorkerDelegationError:
        return None
    if provenance.get("actor_type") != "human":
        return None

    existing = await session.scalar(
        select(ExperienceExtractionJob).where(
            ExperienceExtractionJob.organization_id == run.organization_id,
            ExperienceExtractionJob.source_run_id == run.id,
            ExperienceExtractionJob.extractor_version == EXTRACTOR_VERSION,
        )
    )
    if existing is not None:
        return existing

    binding = await session.scalar(
        select(ExperienceOwnerBinding).where(
            ExperienceOwnerBinding.organization_id == run.organization_id,
            ExperienceOwnerBinding.owner_issuer == provenance["iss"],
            ExperienceOwnerBinding.owner_subject_id == provenance["sub"],
            ExperienceOwnerBinding.status == "active",
        )
    )
    now = datetime.now(UTC)
    job = ExperienceExtractionJob(
        id=uuid4(),
        organization_id=run.organization_id,
        source_run_id=run.id,
        source_agent_id=run.agent_id,
        owner_issuer=provenance["iss"],
        owner_subject_id=provenance["sub"],
        owner_actor_type="human",
        owner_model="user_agent" if binding is not None else "legacy_human",
        owner_agent_id=binding.user_agent_id if binding is not None else None,
        requested_by="orgos:auto-capture",
        extractor_version=EXTRACTOR_VERSION,
        idempotency_key=f"auto-extract:{run.id}",
        status="queued",
        next_attempt_at=now,
    )
    session.add(job)
    await session.flush()
    session.add(
        AgentRunEvent(
            organization_id=run.organization_id,
            run_id=run.id,
            event_type="experience.extraction_requested",
            payload={
                "job_id": str(job.id),
                "extractor_version": EXTRACTOR_VERSION,
                "trigger": "auto_capture",
            },
        )
    )
    return job


async def get_owned_job(
    session: AsyncSession, organization_id: UUID, job_id: UUID
) -> ExperienceExtractionJob:
    actor = _current_human()
    job = await session.scalar(select(ExperienceExtractionJob).where(
        ExperienceExtractionJob.id == job_id,
        ExperienceExtractionJob.organization_id == organization_id,
        _experience_owner_filter(ExperienceExtractionJob, organization_id, actor),
    ))
    if job is None:
        raise HTTPException(404, "Experience extraction job not found.")
    require_current_agent_scope(str(job.source_agent_id))
    return job


async def list_owned_experiences(
    session: AsyncSession,
    organization_id: UUID,
    *,
    agent_id: UUID | None = None,
    status: str | None = None,
    experience_type: str | None = None,
    limit: int = 50,
) -> list[Experience]:
    actor = _current_human()
    query = select(Experience).where(
        Experience.organization_id == organization_id,
        _experience_owner_filter(Experience, organization_id, actor),
    )
    allowed_agent_ids = current_actor_agent_ids()
    if allowed_agent_ids is not None:
        query = query.where(Experience.source_agent_id.in_(allowed_agent_ids))
    if agent_id is not None:
        require_current_agent_scope(str(agent_id))
        query = query.where(Experience.source_agent_id == agent_id)
    if status is not None:
        query = query.where(Experience.status == status)
    if experience_type is not None:
        query = query.where(Experience.experience_type == experience_type)
    rows = await session.scalars(query.order_by(Experience.created_at.desc()).limit(limit))
    return list(rows.all())


async def get_owned_experience(
    session: AsyncSession, organization_id: UUID, experience_id: UUID
) -> Experience:
    actor = _current_human()
    item = await session.scalar(select(Experience).where(
        Experience.id == experience_id,
        Experience.organization_id == organization_id,
        _experience_owner_filter(Experience, organization_id, actor),
    ))
    if item is None:
        raise HTTPException(404, "Experience not found.")
    require_current_agent_scope(str(item.source_agent_id))
    return item


async def decide_experience(
    session: AsyncSession,
    organization_id: UUID,
    experience_id: UUID,
    decision: str,
    reason: str | None,
    expected_version: int,
) -> Experience:
    actor = _current_human()
    item = await session.scalar(select(Experience).where(
        Experience.id == experience_id,
        Experience.organization_id == organization_id,
        _experience_owner_filter(Experience, organization_id, actor),
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Experience not found.")
    require_current_agent_scope(str(item.source_agent_id))
    if item.version != expected_version:
        raise HTTPException(409, "Experience version conflict.")
    if item.status != "pending_review":
        raise HTTPException(409, "Only pending experiences can be reviewed.")
    normalized_reason = (reason or "").strip()
    if decision == "reject" and not normalized_reason:
        raise HTTPException(422, "A rejection reason is required.")
    item.status = "accepted" if decision == "accept" else "rejected"
    item.version += 1
    item.updated_at = datetime.now(UTC)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor["sub"],
        action=f"experience.{item.status}",
        aggregate_type="experience",
        aggregate_id=item.id,
        payload={"reason": normalized_reason or None, "version": item.version},
    ))
    await session.commit()
    await session.refresh(item)
    return item


async def archive_experience(
    session: AsyncSession,
    organization_id: UUID,
    experience_id: UUID,
    reason: str,
    expected_version: int,
) -> Experience:
    """Archive a reviewed Experience without deleting its evidence or history."""
    actor = _current_human()
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise HTTPException(422, "An archive reason is required.")
    item = await session.scalar(select(Experience).where(
        Experience.id == experience_id,
        Experience.organization_id == organization_id,
        _experience_owner_filter(Experience, organization_id, actor),
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Experience not found.")
    require_current_agent_scope(str(item.source_agent_id))
    if item.version != expected_version:
        raise HTTPException(409, "Experience version conflict.")
    if item.status not in {"accepted", "rejected"}:
        raise HTTPException(409, "Only reviewed experiences can be archived.")
    previous_status = item.status
    item.status = "archived"
    item.version += 1
    item.updated_at = datetime.now(UTC)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=actor["sub"],
        action="experience.archived",
        aggregate_type="experience",
        aggregate_id=item.id,
        payload={
            "reason": normalized_reason,
            "previous_status": previous_status,
            "version": item.version,
        },
    ))
    await session.commit()
    await session.refresh(item)
    return item


async def _finalize_job_with_fencing(
    session: AsyncSession,
    job: ExperienceExtractionJob,
    worker_id: str,
    lease_generation: int,
) -> bool:
    """Atomically finalize only while this worker still owns a live lease."""
    result = await session.execute(
        update(ExperienceExtractionJob)
        .where(
            ExperienceExtractionJob.id == job.id,
            ExperienceExtractionJob.status == "running",
            ExperienceExtractionJob.lease_owner == worker_id,
            ExperienceExtractionJob.lease_generation == lease_generation,
            ExperienceExtractionJob.lease_expires_at.is_not(None),
            ExperienceExtractionJob.lease_expires_at > func.clock_timestamp(),
        )
        .values(
            status="completed",
            completed_at=func.clock_timestamp(),
            lease_owner=None,
            lease_expires_at=None,
            updated_at=func.clock_timestamp(),
        )
        .returning(ExperienceExtractionJob.id)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none() is not None


async def _finalize_job_failure_with_fencing(
    session: AsyncSession,
    job: ExperienceExtractionJob,
    worker_id: str,
    lease_generation: int,
    *,
    status: str,
    error_code: str,
    error_message: str,
    next_attempt_at: datetime | None = None,
) -> bool:
    """Atomically fail or reschedule a job only while this worker owns its lease."""
    if status not in {"failed", "queued"}:
        raise ValueError("Invalid extraction failure transition.")
    values = {
        "status": status,
        "error_code": error_code,
        "error_message": error_message,
        "lease_owner": None,
        "lease_expires_at": None,
        "completed_at": func.clock_timestamp() if status == "failed" else None,
        "next_attempt_at": next_attempt_at,
        "updated_at": func.clock_timestamp(),
    }
    result = await session.execute(
        update(ExperienceExtractionJob)
        .where(
            ExperienceExtractionJob.id == job.id,
            ExperienceExtractionJob.status == "running",
            ExperienceExtractionJob.lease_owner == worker_id,
            ExperienceExtractionJob.lease_generation == lease_generation,
            ExperienceExtractionJob.lease_expires_at.is_not(None),
            ExperienceExtractionJob.lease_expires_at > func.clock_timestamp(),
        )
        .values(**values)
        .returning(ExperienceExtractionJob.id)
        .execution_options(synchronize_session=False)
    )
    return result.scalar_one_or_none() is not None



async def _owns_live_lease(
    session: AsyncSession,
    job_id: UUID,
    worker_id: str,
    lease_generation: int,
) -> bool:
    """Check lease ownership against PostgreSQL wall-clock time."""
    return await session.scalar(
        select(ExperienceExtractionJob.id).where(
            ExperienceExtractionJob.id == job_id,
            ExperienceExtractionJob.status == "running",
            ExperienceExtractionJob.lease_owner == worker_id,
            ExperienceExtractionJob.lease_generation == lease_generation,
            ExperienceExtractionJob.lease_expires_at.is_not(None),
            ExperienceExtractionJob.lease_expires_at > func.clock_timestamp(),
        )
    ) is not None


async def process_extraction_job(
    session: AsyncSession, job_id: UUID, worker_id: str, lease_generation: int
) -> bool:
    # Do not hold the Job row lock during extraction. A replacement Worker
    # must be able to reclaim an expired lease while this transaction is open;
    # the final conditional UPDATE is the commit-time fencing boundary.
    job = await session.scalar(select(ExperienceExtractionJob).where(
        ExperienceExtractionJob.id == job_id
    ))
    if (
        job is None or job.status != "running" or job.lease_owner != worker_id
        or job.lease_generation != lease_generation
    ):
        return False
    if not await _owns_live_lease(session, job_id, worker_id, lease_generation):
        return False
    # Revocation is rechecked under a short Run lock immediately before commit.
    # Read source metadata without holding the Run lock across extraction.
    # The Run row is locked again at the commit boundary before persisting output.
    run = await session.scalar(select(AgentRun).where(
        AgentRun.id == job.source_run_id,
        AgentRun.organization_id == job.organization_id,
        AgentRun.agent_id == job.source_agent_id,
    ))
    if run is None or run.status not in TERMINAL_RUN_STATUSES or run.delegation_revoked_at is not None:
        finalized = await _finalize_job_failure_with_fencing(
            session,
            job,
            worker_id,
            lease_generation,
            status="failed",
            error_code="source_unavailable",
            error_message="The source Run is unavailable or revoked.",
        )
        if not finalized:
            await session.rollback()
            return False
        session.add(AgentRunEvent(
            organization_id=job.organization_id,
            run_id=job.source_run_id,
            event_type="experience.extraction_failed",
            payload={"job_id": str(job.id), "error_code": "source_unavailable"},
        ))
        session.add(AuditEvent(
            organization_id=job.organization_id,
            actor_type="service",
            actor_id=worker_id,
            action="experience.extraction.failed",
            aggregate_type="experience_extraction_job",
            aggregate_id=job.id,
            payload={
                "run_id": str(job.source_run_id),
                "error_code": "source_unavailable",
                "attempt_count": job.attempt_count,
            },
        ))
        await session.commit()
        return True
    try:
        provenance = verify_worker_delegation_provenance(run)
        if (
            provenance["actor_type"] != "human"
            or provenance["iss"] != job.owner_issuer
            or provenance["sub"] != job.owner_subject_id
        ):
            raise WorkerDelegationError("Source owner mismatch.")
        from orgos_api.experience_extractor import extract_experiences
        records = await extract_experiences(session, run, job)

        # Reacquire the source Run lock only at the commit boundary. This lets
        # Run revocation complete while deterministic extraction is in progress.
        run = await session.scalar(
            select(AgentRun)
            .where(
                AgentRun.id == job.source_run_id,
                AgentRun.organization_id == job.organization_id,
                AgentRun.agent_id == job.source_agent_id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if run is None or run.status not in TERMINAL_RUN_STATUSES:
            raise WorkerDelegationRevoked("Source Run is no longer available.")
        if run.delegation_revoked_at is not None:
            raise WorkerDelegationRevoked("Source Run delegation was revoked.")

        # Identity revocation is likewise checked at the commit boundary, so
        # its shared subject lock is held only for the short persistence phase.
        await assert_identity_active(provenance, session, job.organization_id)
        if job.owner_model == "user_agent":
            binding = await session.scalar(select(ExperienceOwnerBinding).where(
                ExperienceOwnerBinding.organization_id == job.organization_id,
                ExperienceOwnerBinding.owner_issuer == job.owner_issuer,
                ExperienceOwnerBinding.owner_subject_id == job.owner_subject_id,
            ).with_for_update())
            if (
                binding is None
                or binding.status != "active"
                or binding.user_agent_id != job.owner_agent_id
            ):
                raise WorkerDelegationRevoked("The user_agent ownership binding was revoked or changed.")
        elif job.owner_model != "legacy_human" or job.owner_agent_id is not None:
            raise WorkerDelegationError("Extraction job has an invalid owner model.")
        if not await _owns_live_lease(session, job_id, worker_id, lease_generation):
            raise RuntimeError("Experience extraction lease expired before commit.")
    except Exception as exc:
        await session.rollback()
        # Re-read without locking; the conditional failure transition below
        # decides whether this worker still owns the lease.
        job = await session.scalar(select(ExperienceExtractionJob).where(
            ExperienceExtractionJob.id == job_id
        ))
        if (
            job is None or job.status != "running" or job.lease_owner != worker_id
            or job.lease_generation != lease_generation
        ):
            return False
        if not await _owns_live_lease(session, job_id, worker_id, lease_generation):
            return False
        permanent_failure = isinstance(
            exc, (WorkerDelegationError, WorkerDelegationRevoked)
        ) or (isinstance(exc, HTTPException) and exc.status_code in {401, 403})
        error_code = (
            "source_identity_inactive"
            if isinstance(exc, HTTPException) and exc.status_code in {401, 403}
            else "source_run_revoked"
            if isinstance(exc, WorkerDelegationRevoked)
            else "source_provenance_invalid"
            if isinstance(exc, WorkerDelegationError)
            else "experience_extraction_failed"
        )
        terminal_failure = permanent_failure or job.attempt_count >= job.max_attempts
        retry_db_now = await session.scalar(select(func.clock_timestamp()))
        next_attempt_at = None if terminal_failure else retry_db_now + timedelta(
            seconds=min(300, 2 ** job.attempt_count * 5)
        )
        finalized = await _finalize_job_failure_with_fencing(
            session,
            job,
            worker_id,
            lease_generation,
            status="failed" if terminal_failure else "queued",
            error_code=error_code,
            error_message=type(exc).__name__,
            next_attempt_at=next_attempt_at,
        )
        if not finalized:
            await session.rollback()
            return False
        event_type = (
            "experience.extraction_failed"
            if terminal_failure
            else "experience.extraction_retry_scheduled"
        )
        session.add(AgentRunEvent(
            organization_id=job.organization_id,
            run_id=job.source_run_id,
            event_type=event_type,
            payload={"job_id": str(job.id), "error_code": error_code},
        ))
        if terminal_failure:
            session.add(AuditEvent(
                organization_id=job.organization_id,
                actor_type="service",
                actor_id=worker_id,
                action="experience.extraction.failed",
                aggregate_type="experience_extraction_job",
                aggregate_id=job.id,
                payload={
                    "run_id": str(job.source_run_id),
                    "error_code": error_code,
                    "attempt_count": job.attempt_count,
                },
            ))
        await session.commit()
        return True

    # Acquire the fenced Job transition before inserting child rows. The
    # conditional UPDATE locks the Job row while the short persistence
    # transaction writes Experiences and evidence, preventing FK key-share
    # locks from making an expired lease appear unavailable to SKIP LOCKED.
    # The status update and all output rows still commit or roll back together.
    if not await _finalize_job_with_fencing(
        session, job, worker_id, lease_generation
    ):
        await session.rollback()
        return False

    created_experience_ids: list[str] = []
    for record in records:
        if record.get("fingerprint_version") != FINGERPRINT_VERSION:
            raise ValueError("Extractor returned an unsupported fingerprint version.")
        pattern = record["pattern_json"]
        insert_experience = pg_insert(Experience).values(
            organization_id=job.organization_id,
            extraction_job_id=job.id,
            source_run_id=run.id,
            source_agent_id=job.source_agent_id,
            owner_issuer=job.owner_issuer,
            owner_subject_id=job.owner_subject_id,
            owner_actor_type=job.owner_actor_type,
            owner_model=job.owner_model,
            owner_agent_id=job.owner_agent_id,
            experience_type=record["experience_type"],
            title=record["title"],
            summary=record["summary"],
            details_json=pattern,
            confidence=record["confidence"],
            status="pending_review",
            fingerprint=record["fingerprint"],
            fingerprint_version=FINGERPRINT_VERSION,
            content_hash=record["content_hash"],
            extractor_version=job.extractor_version,
            version=1,
        ).on_conflict_do_nothing(
            index_elements=[
                Experience.organization_id,
                Experience.owner_model,
                Experience.owner_issuer,
                Experience.owner_subject_id,
                Experience.owner_actor_type,
                Experience.source_agent_id,
                Experience.experience_type,
                Experience.fingerprint_version,
                Experience.fingerprint,
            ],
            index_where=text("fingerprint_version = 2"),
        ).returning(Experience.id)
        inserted_id = await session.scalar(insert_experience)
        is_new_experience = inserted_id is not None
        experience = await session.scalar(
            select(Experience).where(
                Experience.organization_id == job.organization_id,
                Experience.owner_model == job.owner_model,
                Experience.owner_agent_id == job.owner_agent_id,
                Experience.owner_issuer == job.owner_issuer,
                Experience.owner_subject_id == job.owner_subject_id,
                Experience.owner_actor_type == job.owner_actor_type,
                Experience.source_agent_id == job.source_agent_id,
                Experience.experience_type == record["experience_type"],
                Experience.fingerprint_version == FINGERPRINT_VERSION,
                Experience.fingerprint == record["fingerprint"],
            ).with_for_update()
        )
        if experience is None:
            raise RuntimeError("Canonical Experience disappeared after upsert.")
        if experience.content_hash != record["content_hash"]:
            raise ValueError("Canonical Experience content hash conflicts with the v2 fingerprint.")
        # Existing title, summary, status, version, and review decisions are
        # deliberately immutable during observation ingestion.
        observation = normalize_occurrence_observation(record["details_json"])
        observation_hash = occurrence_observation_hash(
            observation,
            schema_version=OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
        )
        insert_occurrence = pg_insert(ExperienceOccurrence).values(
            organization_id=job.organization_id,
            experience_id=experience.id,
            extraction_job_id=job.id,
            source_run_id=run.id,
            source_agent_id=job.source_agent_id,
            fingerprint=record["fingerprint"],
            fingerprint_version=FINGERPRINT_VERSION,
            observation_json=observation,
            observation_schema_version=OCCURRENCE_OBSERVATION_SCHEMA_VERSION,
            observation_hash=observation_hash,
            observed_at=run.completed_at or datetime.now(UTC),
        ).on_conflict_do_nothing().returning(ExperienceOccurrence.id)
        occurrence_id = await session.scalar(insert_occurrence)
        is_new_occurrence = occurrence_id is not None
        if occurrence_id is None:
            # A different extractor job may revisit the same immutable Run.
            # Treat that as idempotent only when the exact observation matches.
            existing_occurrence = await session.scalar(
                select(ExperienceOccurrence).where(
                    ExperienceOccurrence.experience_id == experience.id,
                    ExperienceOccurrence.source_run_id == run.id,
                ).with_for_update()
            )
            if existing_occurrence is None:
                raise ValueError("Occurrence idempotency conflict has no matching Run occurrence.")
            if (
                existing_occurrence.fingerprint != record["fingerprint"]
                or existing_occurrence.fingerprint_version != FINGERPRINT_VERSION
                or existing_occurrence.observation_schema_version
                != OCCURRENCE_OBSERVATION_SCHEMA_VERSION
                or existing_occurrence.observation_hash != observation_hash
            ):
                raise ValueError("Existing Run occurrence conflicts with the v2 observation.")
            occurrence_id = existing_occurrence.id

        created_experience_ids.append(str(experience.id))
        for ref in record["evidence"]:
            insert_evidence = pg_insert(ExperienceEvidenceRef).values(
                organization_id=job.organization_id,
                experience_id=experience.id,
                occurrence_id=occurrence_id,
                **ref,
            ).on_conflict_do_nothing()
            await session.execute(insert_evidence)
            existing_evidence = await session.scalar(
                select(ExperienceEvidenceRef).where(
                    ExperienceEvidenceRef.occurrence_id == occurrence_id,
                    ExperienceEvidenceRef.source_type == ref["source_type"],
                    ExperienceEvidenceRef.source_id == ref["source_id"],
                )
            )
            if existing_evidence is None or (
                existing_evidence.organization_id != job.organization_id
                or existing_evidence.experience_id != experience.id
                or existing_evidence.source_hash != ref["source_hash"]
                or existing_evidence.source_event_type != ref.get("source_event_type")
            ):
                raise ValueError("Existing occurrence evidence conflicts with the source record.")

        if is_new_occurrence:
            session.add(AgentRunEvent(
                organization_id=job.organization_id,
                run_id=run.id,
                event_type="experience.record_created" if is_new_experience else "experience.record_observed",
                payload={
                    "experience_id": str(experience.id),
                    "experience_type": experience.experience_type,
                    "occurrence_id": str(occurrence_id),
                    "fingerprint_version": FINGERPRINT_VERSION,
                },
            ))
    session.add(AgentRunEvent(
        organization_id=job.organization_id,
        run_id=run.id,
        event_type="experience.extraction_completed",
        payload={"job_id": str(job.id), "record_count": len(records)},
    ))
    session.add(AuditEvent(
        organization_id=job.organization_id,
        actor_type="service",
        actor_id=worker_id,
        action="experience.extraction.completed",
        aggregate_type="experience_extraction_job",
        aggregate_id=job.id,
        payload={
            "run_id": str(run.id),
            "experience_ids": created_experience_ids,
            "record_count": len(records),
            "extractor_version": job.extractor_version,
        },
    ))
    await session.commit()

    # Best-effort deterministic quality assessment for freshly extracted/observed
    # experiences so review-time capability panels show verified scores immediately.
    if created_experience_ids:
        try:
            from orgos_api.experience_assessment_service import create_or_get_experience_assessment

            unique_ids = list(dict.fromkeys(created_experience_ids))
            for exp_id_str in unique_ids:
                exp = await session.scalar(
                    select(Experience).where(
                        Experience.id == UUID(exp_id_str),
                        Experience.organization_id == job.organization_id,
                    )
                )
                if exp is not None:
                    await create_or_get_experience_assessment(session, job.organization_id, exp)
        except Exception:
            await session.rollback()
    return True


async def claim_extraction_job(session: AsyncSession, worker_id: str, lease_seconds: int = 120):
    job = await session.scalar(select(ExperienceExtractionJob).where(
        (
            (ExperienceExtractionJob.status == "queued")
            & (
                (ExperienceExtractionJob.next_attempt_at.is_(None))
                | (ExperienceExtractionJob.next_attempt_at <= func.clock_timestamp())
            )
        )
        | (
            (ExperienceExtractionJob.status == "running")
            & (
                ExperienceExtractionJob.lease_expires_at.is_(None)
                | (ExperienceExtractionJob.lease_expires_at <= func.clock_timestamp())
            )
        )
    ).order_by(ExperienceExtractionJob.created_at).with_for_update(skip_locked=True).limit(1))
    if job is None:
        return None
    db_now = await session.scalar(select(func.clock_timestamp()))
    if job.attempt_count >= job.max_attempts:
        exhausted = await session.execute(
            update(ExperienceExtractionJob)
            .where(
                ExperienceExtractionJob.id == job.id,
                ExperienceExtractionJob.attempt_count >= ExperienceExtractionJob.max_attempts,
                (
                    (ExperienceExtractionJob.status == "queued")
                    | (
                        (ExperienceExtractionJob.status == "running")
                        & (
                            ExperienceExtractionJob.lease_expires_at.is_(None)
                            | (ExperienceExtractionJob.lease_expires_at <= func.clock_timestamp())
                        )
                    )
                ),
            )
            .values(
                status="failed",
                error_code="max_attempts_exceeded",
                error_message="The extraction job exhausted its retry budget.",
                completed_at=func.clock_timestamp(),
                lease_owner=None,
                lease_expires_at=None,
                updated_at=func.clock_timestamp(),
            )
            .returning(ExperienceExtractionJob.id)
            .execution_options(synchronize_session=False)
        )
        if exhausted.scalar_one_or_none() is not None:
            session.add(AgentRunEvent(
                organization_id=job.organization_id,
                run_id=job.source_run_id,
                event_type="experience.extraction_failed",
                payload={"job_id": str(job.id), "error_code": "max_attempts_exceeded"},
            ))
            session.add(AuditEvent(
                organization_id=job.organization_id,
                actor_type="service",
                actor_id=worker_id,
                action="experience.extraction.failed",
                aggregate_type="experience_extraction_job",
                aggregate_id=job.id,
                payload={
                    "run_id": str(job.source_run_id),
                    "error_code": "max_attempts_exceeded",
                    "attempt_count": job.attempt_count,
                    "max_attempts": job.max_attempts,
                },
            ))
            await session.commit()
        else:
            await session.rollback()
        return None
    job.status = "running"
    job.attempt_count += 1
    job.lease_owner = worker_id
    job.lease_generation += 1
    job.lease_expires_at = db_now + timedelta(seconds=lease_seconds)
    job.started_at = job.started_at or db_now
    session.add(AgentRunEvent(
        organization_id=job.organization_id,
        run_id=job.source_run_id,
        event_type="experience.extraction_started",
        payload={"job_id": str(job.id), "lease_generation": job.lease_generation},
    ))
    await session.commit()
    return job.id, job.lease_generation
