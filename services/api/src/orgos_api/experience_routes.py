from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.experience_extractor import _canonical_hash
from orgos_api.experience_schemas import (
    ExperienceArchive,
    ExperienceDecision,
    ExperienceEvidenceRead,
    ExperienceExtractionCreate,
    ExperienceExtractionJobRead,
    ExperienceRead,
)
from orgos_api.experience_service import (
    archive_experience,
    create_extraction_job,
    decide_experience,
    get_owned_experience,
    get_owned_job,
    list_owned_experiences,
)
from orgos_api.models import (
    AgentRun,
    AgentRunDeliverable,
    AgentRunEvent,
    ExperienceEvidenceRef,
    ExperienceOccurrence,
)
from orgos_api.services import require_organization

router = APIRouter(tags=["capability-evolution"])


@router.post(
    "/api/v1/organizations/{organization_id}/tasks/{task_id}/execution-runs/{run_id}/experience-extractions",
    response_model=ExperienceExtractionJobRead,
    status_code=201,
)
async def post_experience_extraction(
    organization_id: UUID,
    task_id: UUID,
    run_id: UUID,
    data: ExperienceExtractionCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_extraction_job(
        session, organization_id, task_id, run_id, data.idempotency_key
    )


@router.get(
    "/api/v1/organizations/{organization_id}/experience-extractions/{job_id}",
    response_model=ExperienceExtractionJobRead,
)
async def get_experience_extraction(
    organization_id: UUID, job_id: UUID, session: AsyncSession = Depends(get_session)
):
    await require_organization(session, organization_id)
    return await get_owned_job(session, organization_id, job_id)


async def _verify_evidence_reference(
    session: AsyncSession, item, evidence: ExperienceEvidenceRef
) -> bool:
    """Verify evidence against the exact Run occurrence that owns the reference."""
    if evidence.source_type not in {
        "agent_run",
        "agent_run_event",
        "agent_run_deliverable",
    }:
        return False

    occurrence = await session.scalar(
        select(ExperienceOccurrence).where(
            ExperienceOccurrence.id == evidence.occurrence_id,
            ExperienceOccurrence.organization_id == item.organization_id,
            ExperienceOccurrence.experience_id == item.id,
        )
    )
    if (
        occurrence is None
        or occurrence.organization_id != item.organization_id
        or occurrence.experience_id != item.id
    ):
        return False

    run = await session.scalar(
        select(AgentRun).where(
            AgentRun.id == occurrence.source_run_id,
            AgentRun.organization_id == occurrence.organization_id,
            AgentRun.agent_id == occurrence.source_agent_id,
        )
    )
    if run is None:
        return False

    if evidence.source_type == "agent_run":
        if evidence.source_id != run.id or evidence.source_event_type is not None:
            return False
        current_hash = _canonical_hash({
            "run_id": str(run.id),
            "status": run.status,
            "attempt_count": run.attempt_count,
            "action_hash": run.action_hash,
        })
        return current_hash == evidence.source_hash

    if evidence.source_type == "agent_run_event":
        source = await session.scalar(select(AgentRunEvent).where(
            AgentRunEvent.id == evidence.source_id,
            AgentRunEvent.organization_id == occurrence.organization_id,
            AgentRunEvent.run_id == occurrence.source_run_id,
            AgentRunEvent.event_type == evidence.source_event_type,
        ))
        if source is None:
            return False
        current_hash = _canonical_hash({
            "event_type": source.event_type,
            "occurred_at": source.occurred_at.isoformat() if source.occurred_at else None,
            "payload": source.payload or {},
        })
        return current_hash == evidence.source_hash

    if evidence.source_event_type != "deliverable.reference":
        return False
    source = await session.scalar(select(AgentRunDeliverable).where(
        AgentRunDeliverable.id == evidence.source_id,
        AgentRunDeliverable.organization_id == occurrence.organization_id,
        AgentRunDeliverable.run_id == occurrence.source_run_id,
    ))
    return source is not None and source.content_hash == evidence.source_hash


async def _experience_read(session: AsyncSession, item) -> ExperienceRead:
    rows = await session.scalars(select(ExperienceEvidenceRef).where(
        ExperienceEvidenceRef.experience_id == item.id,
        ExperienceEvidenceRef.organization_id == item.organization_id,
    ).order_by(ExperienceEvidenceRef.created_at, ExperienceEvidenceRef.id))
    evidence_rows = list(rows.all())
    for evidence in evidence_rows:
        if not await _verify_evidence_reference(session, item, evidence):
            # Fail closed: never present a reference as verified when its source
            # is missing, outside this Run, or no longer matches the recorded hash.
            raise HTTPException(409, "Experience evidence is unavailable or has changed.")
    payload = ExperienceRead.model_validate(item).model_dump()
    payload["evidence"] = [
        ExperienceEvidenceRead.model_validate(row).model_dump() for row in evidence_rows
    ]
    return ExperienceRead.model_validate(payload)


@router.get(
    "/api/v1/organizations/{organization_id}/experiences",
    response_model=list[ExperienceRead],
)
async def get_experiences(
    organization_id: UUID,
    agent_id: UUID | None = None,
    status: str | None = Query(default=None, pattern="^(pending_review|accepted|rejected|archived)$"),
    experience_type: str | None = Query(
        default=None,
        pattern="^(execution_pattern|tool_usage_pattern|failure_pattern|decision_pattern)$",
    ),
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    items = await list_owned_experiences(
        session, organization_id, agent_id=agent_id, status=status,
        experience_type=experience_type, limit=limit,
    )
    return [await _experience_read(session, item) for item in items]


@router.get(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}",
    response_model=ExperienceRead,
)
async def get_experience(
    organization_id: UUID, experience_id: UUID, session: AsyncSession = Depends(get_session)
):
    await require_organization(session, organization_id)
    item = await get_owned_experience(session, organization_id, experience_id)
    return await _experience_read(session, item)


@router.post(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}/decision",
    response_model=ExperienceRead,
)
async def post_experience_decision(
    organization_id: UUID,
    experience_id: UUID,
    data: ExperienceDecision,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    item = await decide_experience(
        session, organization_id, experience_id, data.decision,
        data.reason, data.expected_version,
    )
    return await _experience_read(session, item)


@router.post(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}/archive",
    response_model=ExperienceRead,
)
async def post_experience_archive(
    organization_id: UUID,
    experience_id: UUID,
    data: ExperienceArchive,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    item = await archive_experience(
        session, organization_id, experience_id, data.reason, data.expected_version
    )
    return await _experience_read(session, item)
