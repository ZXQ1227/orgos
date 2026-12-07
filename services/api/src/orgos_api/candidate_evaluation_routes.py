from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.candidate_evaluation_schemas import (
    CandidateEvaluationCheckRead,
    CandidateEvaluationCreate,
    CandidateEvaluationDetail,
    CandidateEvaluationRead,
)
from orgos_api.candidate_evaluation_service import (
    create_candidate_evaluation,
    get_candidate_evaluation,
    list_candidate_evaluations,
)
from orgos_api.dependencies import get_session
from orgos_api.models import SkillCandidateEvaluationCheck
from orgos_api.services import require_organization

router = APIRouter(tags=["capability-evolution"])


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/evaluations",
    response_model=CandidateEvaluationRead,
    status_code=202,
)
async def post_candidate_evaluation(
    organization_id: UUID,
    candidate_id: UUID,
    data: CandidateEvaluationCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_candidate_evaluation(session, organization_id, candidate_id, data)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/evaluations",
    response_model=list[CandidateEvaluationRead],
)
async def get_candidate_evaluations(
    organization_id: UUID,
    candidate_id: UUID,
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await list_candidate_evaluations(session, organization_id, candidate_id, limit)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/evaluations/{evaluation_id}",
    response_model=CandidateEvaluationDetail,
)
async def get_candidate_evaluation_detail(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    evaluation = await get_candidate_evaluation(
        session, organization_id, candidate_id, evaluation_id
    )
    checks = await session.scalars(
        select(SkillCandidateEvaluationCheck).where(
            SkillCandidateEvaluationCheck.organization_id == organization_id,
            SkillCandidateEvaluationCheck.evaluation_id == evaluation.id,
        ).order_by(
            SkillCandidateEvaluationCheck.check_key,
            SkillCandidateEvaluationCheck.id,
        )
    )
    return CandidateEvaluationDetail(
        **CandidateEvaluationRead.model_validate(evaluation).model_dump(),
        checks=[
            CandidateEvaluationCheckRead.model_validate(item)
            for item in checks.all()
        ],
    )
