"""Governed creation of immutable Skill Release artifacts."""

from __future__ import annotations

import re
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.candidate_evaluation_suite import digest
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_service import _verify_candidate_source
from orgos_api.experience_schemas import SkillCandidateProposal
from orgos_api.models import (
    AgentInstance,
    AuditEvent,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidateReviewGrant,
    SkillCandidateRevision,
)
from orgos_api.skill_release_models import SkillRelease
from orgos_api.skill_release_schemas import SkillReleaseCreate


def _release_actor() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human":
        raise HTTPException(403, "Skill Release creation is restricted to human principals.")
    issuer, subject = actor.get("iss", "orgos"), actor.get("sub", "")
    if not issuer or not subject:
        raise HTTPException(403, "A verified human principal is required.")
    return issuer, subject


def _skill_code(display_name: str, candidate_id: UUID) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", display_name.lower()).strip("-") or "skill"
    return f"{slug[:65]}-{candidate_id.hex[:10]}"


async def create_skill_release(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillReleaseCreate,
) -> SkillRelease:
    """Create one immutable Release from an exact, currently valid approval snapshot."""
    issuer, subject = _release_actor()

    # Match the Evaluation worker and final-review lock order to avoid lock inversion.
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.id == data.evaluation_id,
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate_id,
        ).with_for_update()
    )
    if evaluation is None:
        raise HTTPException(404, "Candidate Evaluation not found.")

    candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
        ).with_for_update()
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))

    if (issuer, subject) != (candidate.owner_issuer, candidate.owner_subject_id):
        raise HTTPException(403, "Only the Candidate owner may create its Skill Release.")
    if candidate.status != "approved_for_evaluation":
        raise HTTPException(409, "Candidate is no longer eligible for Release.")
    if evaluation.status != "passed":
        raise HTTPException(409, "Only a passed Candidate Evaluation can produce a Skill Release.")
    if (
        candidate.current_revision != evaluation.candidate_revision
        or candidate.current_revision < 1
    ):
        raise HTTPException(409, "Candidate has advanced beyond the evaluated revision.")

    revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.id == evaluation.revision_id,
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate_id,
            SkillCandidateRevision.revision == evaluation.candidate_revision,
        )
    )
    if (
        revision is None
        or revision.content_hash != evaluation.candidate_content_hash
        or canonical_candidate_proposal_hash(revision.proposal_json)
        != evaluation.candidate_content_hash
    ):
        raise HTTPException(409, "Candidate revision provenance verification failed.")

    try:
        proposal = SkillCandidateProposal.model_validate(revision.proposal_json)
    except Exception as exc:
        raise HTTPException(409, "Candidate proposal no longer matches the approved Skill schema.") from exc

    review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate_id,
            SkillCandidateEvaluationReview.evaluation_id == evaluation.id,
        ).with_for_update()
    )
    if review is None or review.decision != "approved_for_release":
        raise HTTPException(409, "A separate human approved_for_release decision is required.")
    report = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.id == review.report_id,
            SkillCandidateEvaluationReport.organization_id == organization_id,
            SkillCandidateEvaluationReport.evaluation_id == evaluation.id,
        )
    )
    if review.report_hash != data.expected_report_hash:
        raise HTTPException(409, "Expected Evaluation Report hash does not match the approval.")
    if (
        report is None
        or report.id != review.report_id
        or report.report_hash != review.report_hash
        or report.evaluation_result_hash != evaluation.result_hash
        or report.revision_id != evaluation.revision_id
        or report.candidate_content_hash != evaluation.candidate_content_hash
        or digest(report.report_json) != report.report_hash
        or digest(evaluation.result_json) != evaluation.result_hash
    ):
        raise HTTPException(409, "Evaluation Report or result integrity verification failed.")
    if (
        review.revision_id != evaluation.revision_id
        or review.candidate_revision != evaluation.candidate_revision
        or review.candidate_content_hash != evaluation.candidate_content_hash
        or (review.reviewer_issuer, review.reviewer_subject_id)
        == (candidate.owner_issuer, candidate.owner_subject_id)
        or (review.reviewer_issuer, review.reviewer_subject_id)
        == (revision.created_by_issuer, revision.created_by_subject_id)
    ):
        raise HTTPException(409, "Final human approval does not match this exact Candidate revision.")

    active_grant = await session.scalar(
        select(SkillCandidateReviewGrant).where(
            SkillCandidateReviewGrant.organization_id == organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate_id,
            SkillCandidateReviewGrant.owner_issuer == candidate.owner_issuer,
            SkillCandidateReviewGrant.owner_subject_id == candidate.owner_subject_id,
            SkillCandidateReviewGrant.reviewer_issuer == review.reviewer_issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == review.reviewer_subject_id,
            SkillCandidateReviewGrant.status == "active",
        ).with_for_update()
    )
    if active_grant is None:
        raise HTTPException(409, "The approving Reviewer's delegation is no longer active.")

    agent = await session.scalar(
        select(AgentInstance).where(
            AgentInstance.id == candidate.source_agent_id,
            AgentInstance.organization_id == organization_id,
        )
    )
    if agent is None:
        raise HTTPException(409, "Candidate source Agent is no longer available.")

    try:
        await _verify_candidate_source(session, candidate)
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise HTTPException(503, "Candidate source verification is temporarily unavailable.") from exc
        raise HTTPException(409, "Candidate source is no longer eligible for Release.") from exc

    request_hash = digest({
        "candidate_id": str(candidate_id),
        "evaluation_id": str(evaluation.id),
        "expected_report_hash": data.expected_report_hash,
        "release_notes": data.release_notes,
        "creator_issuer": issuer,
        "creator_subject_id": subject,
    })
    existing = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.idempotency_key == data.idempotency_key,
        )
    )
    if existing is not None:
        if (
            existing.request_hash == request_hash
            and existing.evaluation_id == evaluation.id
            and existing.release_hash
            == digest(existing.release_payload)
        ):
            return existing
        raise HTTPException(409, "Skill Release idempotency key was reused for a different request.")

    prior_version = await session.scalar(
        select(func.max(SkillRelease.release_version)).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.candidate_id == candidate_id,
        )
    )
    release_version = (prior_version or 0) + 1
    skill_code = _skill_code(proposal.display_name, candidate_id)
    payload = {
        "schema_version": 1,
        "skill": {
            "code": skill_code,
            "display_name": proposal.display_name,
            "purpose": proposal.purpose,
            "trigger_conditions": proposal.trigger_conditions,
            "required_inputs": [
                item.model_dump(mode="json") for item in proposal.required_inputs
            ],
            "steps": [item.model_dump(mode="json") for item in proposal.steps],
            "expected_output": proposal.expected_output.model_dump(mode="json"),
            "failure_modes": proposal.failure_modes,
            "stop_conditions": proposal.stop_conditions,
            "escalation_conditions": proposal.escalation_conditions,
            "limitations": proposal.limitations,
            "excluded_scenarios": proposal.excluded_scenarios,
        },
        "tool_requirements": {
            "requested_tool_codes": sorted(proposal.allowed_tool_codes),
            "granted_tool_codes": [],
            "execution_enabled": False,
            "note": "Tool references are declarative only; Release creation grants no Tool permissions.",
        },
        "provenance": {
            "organization_id": str(organization_id),
            "candidate_id": str(candidate.id),
            "revision_id": str(revision.id),
            "candidate_revision": revision.revision,
            "candidate_content_hash": revision.content_hash,
            "source_agent_id": str(candidate.source_agent_id),
            "experience_id": str(candidate.experience_id),
            "experience_version": candidate.source_experience_version,
            "experience_content_hash": candidate.source_content_hash,
            "assessment_id": str(candidate.assessment_id),
            "assessment_hash": candidate.source_assessment_hash,
        },
        "evaluation": {
            "id": str(evaluation.id),
            "status": evaluation.status,
            "result_hash": evaluation.result_hash,
            "suite_version": evaluation.suite_version,
            "suite_hash": evaluation.suite_hash,
            "fixture_set_hash": evaluation.fixture_set_hash,
        },
        "approval": {
            "review_id": str(review.id),
            "decision": review.decision,
            "reviewer_issuer": review.reviewer_issuer,
            "reviewer_subject_id": review.reviewer_subject_id,
            "report_id": str(report.id),
            "report_hash": report.report_hash,
        },
        "release": {
            "notes": data.release_notes,
            "version": release_version,
            "release_schema_version": 1,
            "created_by_issuer": issuer,
            "created_by_subject_id": subject,
        },
    }
    release = SkillRelease(
        id=uuid4(),
        organization_id=organization_id,
        candidate_id=candidate_id,
        revision_id=revision.id,
        candidate_revision=revision.revision,
        evaluation_id=evaluation.id,
        report_id=report.id,
        review_id=review.id,
        source_agent_id=candidate.source_agent_id,
        skill_code=skill_code,
        release_version=release_version,
        candidate_content_hash=revision.content_hash,
        evaluation_result_hash=evaluation.result_hash,
        report_hash=report.report_hash,
        release_schema_version=1,
        release_payload=payload,
        release_hash=digest(payload),
        release_notes=data.release_notes,
        idempotency_key=data.idempotency_key,
        request_hash=request_hash,
        created_by_issuer=issuer,
        created_by_subject_id=subject,
    )
    session.add(release)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\0{subject}".encode()).hexdigest(),
        action="skill.release.created",
        aggregate_type="skill_release",
        aggregate_id=release.id,
        payload={
            "candidate_id": str(candidate_id),
            "candidate_revision": revision.revision,
            "evaluation_id": str(evaluation.id),
            "release_version": release_version,
            "release_hash": release.release_hash,
            "tool_grants_created": 0,
            "activation_performed": False,
        },
    ))
    await session.commit()
    await session.refresh(release)
    return release


async def get_skill_release(
    session: AsyncSession, organization_id: UUID, release_id: UUID
) -> SkillRelease:
    release = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.id == release_id,
            SkillRelease.organization_id == organization_id,
        )
    )
    if release is None:
        raise HTTPException(404, "Skill Release not found.")
    if digest(release.release_payload) != release.release_hash:
        raise HTTPException(503, "Skill Release integrity verification failed.")
    require_current_agent_scope(str(release.source_agent_id))
    return release


async def list_skill_releases(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID
) -> list[SkillRelease]:
    candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
        )
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    releases = list((await session.scalars(
        select(SkillRelease).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.candidate_id == candidate_id,
        ).order_by(SkillRelease.release_version.desc())
    )).all())
    for release in releases:
        if digest(release.release_payload) != release.release_hash:
            raise HTTPException(503, "Skill Release integrity verification failed.")
    return releases
