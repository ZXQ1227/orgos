from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.experience_schemas import (
    ExperienceDecision,
    ExperienceEvidenceRead,
    ExperienceExtractionCreate,
    ExperienceExtractionJobRead,
    ExperienceRead,
)
from orgos_api.experience_service import (
    create_extraction_job,
    decide_experience,
    get_owned_experience,
    get_owned_job,
    list_owned_experiences,
)
from orgos_api.models import ExperienceEvidenceRef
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


async def _experience_read(session: AsyncSession, item) -> ExperienceRead:
    rows = await session.scalars(select(ExperienceEvidenceRef).where(
        ExperienceEvidenceRef.experience_id == item.id,
        ExperienceEvidenceRef.organization_id == item.organization_id,
    ).order_by(ExperienceEvidenceRef.created_at, ExperienceEvidenceRef.id))
    payload = ExperienceRead.model_validate(item).model_dump()
    payload["evidence"] = [
        ExperienceEvidenceRead.model_validate(row).model_dump() for row in rows.all()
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
