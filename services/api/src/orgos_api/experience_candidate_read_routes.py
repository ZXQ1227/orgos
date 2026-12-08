"""Owner-scoped read models for the Capability Evolution Workbench."""

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import (
    current_actor_agent_ids,
    current_actor_context,
    require_current_agent_scope,
)
from orgos_api.dependencies import get_session
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_schemas import SkillCandidateReviewGrantRead
from orgos_api.models import (
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidateReviewGrant,
    SkillCandidateRevision,
)
from orgos_api.services import require_organization

router = APIRouter(tags=["capability-evolution"])


class CandidateRevisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    revision: int
    schema_version: int
    proposal_json: dict
    content_hash: str
    created_at: datetime


class CandidateListItem(BaseModel):
    id: UUID
    experience_id: UUID
    assessment_id: UUID
    source_agent_id: UUID
    status: str
    candidate_policy_version: str
    current_revision: int
    created_at: datetime
    updated_at: datetime
    revision: CandidateRevisionView


class CandidateDecisionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    expected_revision: int
    decision_type: str
    reason: str | None
    actor_type: str
    created_at: datetime


class CandidateDetail(CandidateListItem):
    source_experience_version: int
    source_content_hash: str
    source_occurrence_set_hash: str
    source_assessment_hash: str
    source_assessment_schema_version: int
    source_scoring_policy_version: str
    source_integrity_status: str
    decisions: list[CandidateDecisionView]


class CandidatePage(BaseModel):
    items: list[CandidateListItem]
    total: int
    limit: int
    offset: int
    has_more: bool


def _actor_identity() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Skill Candidates are private to human principals.")
    issuer = actor.get("iss", "orgos")
    subject_id = actor.get("sub", "")
    if not issuer or not subject_id:
        raise HTTPException(403, "A verified human principal is required.")
    return issuer, subject_id


def _owner_candidate_query(organization_id: UUID):
    issuer, subject_id = _actor_identity()
    return select(SkillCandidate).where(
        SkillCandidate.organization_id == organization_id,
        SkillCandidate.owner_issuer == issuer,
        SkillCandidate.owner_subject_id == subject_id,
        SkillCandidate.owner_actor_type == "human",
    )


def _candidate_query(organization_id: UUID):
    issuer, subject_id = _actor_identity()
    delegated_review = exists(
        select(SkillCandidateReviewGrant.id).where(
            SkillCandidateReviewGrant.organization_id == SkillCandidate.organization_id,
            SkillCandidateReviewGrant.candidate_id == SkillCandidate.id,
            SkillCandidateReviewGrant.reviewer_issuer == issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == subject_id,
            SkillCandidateReviewGrant.status == "active",
        )
    )
    statement = select(SkillCandidate).where(
        SkillCandidate.organization_id == organization_id,
        or_(
            (
                (SkillCandidate.owner_issuer == issuer)
                & (SkillCandidate.owner_subject_id == subject_id)
                & (SkillCandidate.owner_actor_type == "human")
            ),
            delegated_review,
        ),
    )
    allowed_agents = current_actor_agent_ids()
    if allowed_agents is not None:
        statement = statement.where(
            SkillCandidate.source_agent_id.in_([UUID(value) for value in allowed_agents])
        )
    return statement


def _list_item(candidate: SkillCandidate, revision: SkillCandidateRevision) -> CandidateListItem:
    if canonical_candidate_proposal_hash(revision.proposal_json) != revision.content_hash:
        raise HTTPException(409, "Candidate revision integrity verification failed.")
    return CandidateListItem(
        id=candidate.id,
        experience_id=candidate.experience_id,
        assessment_id=candidate.assessment_id,
        source_agent_id=candidate.source_agent_id,
        status=candidate.status,
        candidate_policy_version=candidate.candidate_policy_version,
        current_revision=candidate.current_revision,
        created_at=candidate.created_at,
        updated_at=candidate.updated_at,
        revision=CandidateRevisionView.model_validate(revision),
    )


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates",
    response_model=CandidatePage,
)
async def list_skill_candidates(
    organization_id: UUID,
    status: str | None = Query(
        default=None,
        pattern="^(draft|in_review|approved_for_evaluation|rejected|superseded|withdrawn)$",
    ),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    statement = _candidate_query(organization_id)
    if status is not None:
        statement = statement.where(SkillCandidate.status == status)
    total = await session.scalar(
        select(func.count()).select_from(statement.subquery())
    ) or 0
    rows = await session.execute(
        select(SkillCandidate, SkillCandidateRevision)
        .join(
            SkillCandidateRevision,
            (SkillCandidateRevision.candidate_id == SkillCandidate.id)
            & (SkillCandidateRevision.organization_id == organization_id)
            & (SkillCandidateRevision.revision == SkillCandidate.current_revision),
        )
        .where(SkillCandidate.id.in_(statement.with_only_columns(SkillCandidate.id).order_by(None)))
        .order_by(SkillCandidate.created_at.desc(), SkillCandidate.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = [_list_item(candidate, revision) for candidate, revision in rows.all()]
    return CandidatePage(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=offset + len(items) < total,
    )


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}",
    response_model=CandidateDetail,
)
async def get_skill_candidate(
    organization_id: UUID,
    candidate_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    candidate = await session.scalar(
        _candidate_query(organization_id).where(SkillCandidate.id == candidate_id)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate.id,
            SkillCandidateRevision.revision == candidate.current_revision,
        )
    )
    if revision is None:
        raise HTTPException(409, "Current Skill Candidate revision is unavailable.")
    decisions = await session.scalars(
        select(SkillCandidateDecision).where(
            SkillCandidateDecision.organization_id == organization_id,
            SkillCandidateDecision.candidate_id == candidate.id,
        ).order_by(
            SkillCandidateDecision.created_at.desc(),
            SkillCandidateDecision.id.desc(),
        ).limit(50)
    )
    item = _list_item(candidate, revision)
    return CandidateDetail(
        **item.model_dump(),
        source_experience_version=candidate.source_experience_version,
        source_content_hash=candidate.source_content_hash,
        source_occurrence_set_hash=candidate.source_occurrence_set_hash,
        source_assessment_hash=candidate.source_assessment_hash,
        source_assessment_schema_version=candidate.source_assessment_schema_version,
        source_scoring_policy_version=candidate.source_scoring_policy_version,
        source_integrity_status=candidate.source_integrity_status,
        decisions=[CandidateDecisionView.model_validate(row) for row in decisions.all()],
    )


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/revisions",
    response_model=list[CandidateRevisionView],
)
async def list_skill_candidate_revisions(
    organization_id: UUID,
    candidate_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    candidate = await session.scalar(
        _candidate_query(organization_id).where(SkillCandidate.id == candidate_id)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    rows = await session.scalars(
        select(SkillCandidateRevision)
        .where(
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate.id,
        )
        .order_by(
            SkillCandidateRevision.revision.desc(),
            SkillCandidateRevision.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )
    revisions = list(rows.all())
    for revision in revisions:
        if canonical_candidate_proposal_hash(revision.proposal_json) != revision.content_hash:
            raise HTTPException(409, "Candidate revision integrity verification failed.")
    return [CandidateRevisionView.model_validate(row) for row in revisions]


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/review-grants",
    response_model=list[SkillCandidateReviewGrantRead],
)
async def list_skill_candidate_review_grants(
    organization_id: UUID,
    candidate_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    candidate = await session.scalar(
        _owner_candidate_query(organization_id).where(SkillCandidate.id == candidate_id)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    rows = await session.scalars(
        select(SkillCandidateReviewGrant)
        .where(
            SkillCandidateReviewGrant.organization_id == organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate.id,
            SkillCandidateReviewGrant.owner_issuer == candidate.owner_issuer,
            SkillCandidateReviewGrant.owner_subject_id == candidate.owner_subject_id,
        )
        .order_by(SkillCandidateReviewGrant.created_at.desc(), SkillCandidateReviewGrant.id.desc())
    )
    return [SkillCandidateReviewGrantRead.model_validate(row) for row in rows.all()]
