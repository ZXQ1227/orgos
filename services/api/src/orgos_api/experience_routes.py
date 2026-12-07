from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.experience_assessment_service import create_or_get_experience_assessment
from orgos_api.experience_assessment_snapshot import _verify_evidence_reference
from orgos_api.experience_candidate_service import (
    create_skill_candidate,
    revise_skill_candidate,
    submit_skill_candidate,
    withdraw_skill_candidate,
    review_skill_candidate,
    supersede_skill_candidate,
    grant_candidate_reviewer,
    revoke_candidate_reviewer,
)
from orgos_api.experience_schemas import (
    ExperienceArchive,
    ExperienceAssessmentRead,
    ExperienceDecision,
    ExperienceEvidenceRead,
    ExperienceExtractionCreate,
    ExperienceExtractionJobRead,
    ExperienceRead,
    SkillCandidateCreate,
    SkillCandidateRead,
    SkillCandidateCommand,
    SkillCandidateReview,
    SkillCandidateRevise,
    SkillCandidateSupersede,
    SkillCandidateReviewGrantCreate,
    SkillCandidateReviewGrantRead,
)
from orgos_api.experience_service import (
    archive_experience,
    create_extraction_job,
    decide_experience,
    get_owned_experience,
    get_owned_job,
    list_owned_experiences,
)
from orgos_api.models import ExperienceAssessment, ExperienceEvidenceRef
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


@router.post(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}/assessments",
    response_model=ExperienceAssessmentRead,
)
async def post_experience_assessment(
    organization_id: UUID,
    experience_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    item = await get_owned_experience(session, organization_id, experience_id)
    try:
        return await create_or_get_experience_assessment(session, organization_id, item)
    except ValueError as exc:
        raise HTTPException(409, f"Experience snapshot cannot be assessed: {exc}") from exc


@router.get(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}/assessments",
    response_model=list[ExperienceAssessmentRead],
)
async def get_experience_assessments(
    organization_id: UUID,
    experience_id: UUID,
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    item = await get_owned_experience(session, organization_id, experience_id)
    rows = await session.scalars(
        select(ExperienceAssessment).where(
            ExperienceAssessment.organization_id == organization_id,
            ExperienceAssessment.experience_id == item.id,
        ).order_by(
            ExperienceAssessment.assessed_at.desc(),
            ExperienceAssessment.id.desc(),
        ).limit(limit)
    )
    return list(rows.all())



@router.post(
    "/api/v1/organizations/{organization_id}/experiences/{experience_id}/candidates",
    response_model=SkillCandidateRead,
    status_code=201,
)
async def post_skill_candidate(
    organization_id: UUID,
    experience_id: UUID,
    data: SkillCandidateCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_skill_candidate(
        session, organization_id, experience_id, data
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/revise",
    response_model=SkillCandidateRead,
)
async def post_skill_candidate_revision(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateRevise,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await revise_skill_candidate(session, organization_id, candidate_id, data)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/submit",
    response_model=SkillCandidateRead,
)
async def post_skill_candidate_submit(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateCommand,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await submit_skill_candidate(session, organization_id, candidate_id, data)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/withdraw",
    response_model=SkillCandidateRead,
)
async def post_skill_candidate_withdraw(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateCommand,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await withdraw_skill_candidate(session, organization_id, candidate_id, data)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/review",
    response_model=SkillCandidateRead,
)
async def post_skill_candidate_review(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateReview,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await review_skill_candidate(
        session, organization_id, candidate_id, data, data.decision
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/supersede",
    response_model=SkillCandidateRead,
)
async def post_skill_candidate_supersede(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateSupersede,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await supersede_skill_candidate(session, organization_id, candidate_id, data)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/review-grants",
    response_model=SkillCandidateReviewGrantRead,
    status_code=201,
)
async def post_skill_candidate_review_grant(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillCandidateReviewGrantCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await grant_candidate_reviewer(
        session, organization_id, candidate_id,
        data.reviewer_issuer, data.reviewer_subject_id,
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/review-grants/{grant_id}/revoke",
    response_model=SkillCandidateReviewGrantRead,
)
async def post_skill_candidate_review_grant_revoke(
    organization_id: UUID,
    candidate_id: UUID,
    grant_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await revoke_candidate_reviewer(
        session, organization_id, candidate_id, grant_id
    )
