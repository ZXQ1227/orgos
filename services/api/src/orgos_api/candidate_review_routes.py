from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.candidate_evaluation_service import get_candidate_evaluation
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.candidate_review_schemas import (
    CandidateEvaluationReportRead,
    CandidateEvaluationReviewCreate,
    CandidateEvaluationReviewRead,
)
from orgos_api.candidate_review_service import (
    create_evaluation_review,
    get_or_create_evaluation_report,
)
from orgos_api.dependencies import get_session
from orgos_api.services import require_organization

router = APIRouter(tags=["capability-evolution"])


@router.post(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/evaluations/{evaluation_id}/report"
    ),
    response_model=CandidateEvaluationReportRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_candidate_evaluation_report(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await get_or_create_evaluation_report(
        session, organization_id, candidate_id, evaluation_id
    )


@router.get(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/evaluations/{evaluation_id}/report"
    ),
    response_model=CandidateEvaluationReportRead,
)
async def get_candidate_evaluation_report(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    report = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.organization_id == organization_id,
            SkillCandidateEvaluationReport.candidate_id == candidate_id,
            SkillCandidateEvaluationReport.evaluation_id == evaluation_id,
        )
    )
    if report is None:
        return await get_or_create_evaluation_report(
            session, organization_id, candidate_id, evaluation_id
        )
    # Re-check owner/delegate visibility on every read, not only when the snapshot was created.
    await get_candidate_evaluation(session, organization_id, candidate_id, evaluation_id)
    return report


@router.post(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/evaluations/{evaluation_id}/review"
    ),
    response_model=CandidateEvaluationReviewRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_candidate_evaluation_review(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    data: CandidateEvaluationReviewCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_evaluation_review(
        session, organization_id, candidate_id, evaluation_id, data
    )


@router.get(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/evaluations/{evaluation_id}/review"
    ),
    response_model=CandidateEvaluationReviewRead | None,
)
async def get_candidate_evaluation_review(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    from orgos_api.candidate_evaluation_service import get_candidate_evaluation
    await get_candidate_evaluation(session, organization_id, candidate_id, evaluation_id)
    return await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate_id,
            SkillCandidateEvaluationReview.evaluation_id == evaluation_id,
        )
    )
