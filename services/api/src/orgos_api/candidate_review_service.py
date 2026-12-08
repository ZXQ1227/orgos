"""Deterministic Evaluation reports and separately governed human decisions."""
from __future__ import annotations

from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.candidate_evaluation_service import _visible_candidate_query
from orgos_api.candidate_evaluation_suite import digest
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.candidate_review_schemas import CandidateEvaluationReviewCreate
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_service import _verify_candidate_source
from orgos_api.models import (
    AuditEvent,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidateEvaluationCheck,
    SkillCandidateReviewGrant,
    SkillCandidateRevision,
)


def _human_identity() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Final Candidate review is restricted to human principals.")
    issuer, subject = actor.get("iss", "orgos"), actor.get("sub", "")
    if not issuer or not subject:
        raise HTTPException(403, "A verified human reviewer is required.")
    return issuer, subject


def _json_diff(before, after, path="$"):
    if isinstance(before, dict) and isinstance(after, dict):
        changes = []
        for key in sorted(set(before) | set(after)):
            child = f"{path}.{key}"
            if key not in before:
                changes.append({"path": child, "change": "added", "after": after[key]})
            elif key not in after:
                changes.append({"path": child, "change": "removed", "before": before[key]})
            else:
                changes.extend(_json_diff(before[key], after[key], child))
        return changes
    if isinstance(before, list) and isinstance(after, list):
        changes = []
        for index in range(max(len(before), len(after))):
            child = f"{path}[{index}]"
            if index >= len(before):
                changes.append({"path": child, "change": "added", "after": after[index]})
            elif index >= len(after):
                changes.append({"path": child, "change": "removed", "before": before[index]})
            else:
                changes.extend(_json_diff(before[index], after[index], child))
        return changes
    if before != after:
        return [{"path": path, "change": "changed", "before": before, "after": after}]
    return []


def _verify_report_integrity(
    evaluation: SkillCandidateEvaluation, report: SkillCandidateEvaluationReport
) -> SkillCandidateEvaluationReport:
    if (
        report.evaluation_result_hash != evaluation.result_hash
        or report.revision_id != evaluation.revision_id
        or report.candidate_content_hash != evaluation.candidate_content_hash
        or digest(report.report_json) != report.report_hash
    ):
        raise HTTPException(503, "Persisted Evaluation Report integrity verification failed.")
    return report


async def get_evaluation_report(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, evaluation_id: UUID
) -> SkillCandidateEvaluationReport:
    """Pure read-only lookup for a materialized Evaluation Report (never mutates DB)."""
    candidate = await session.scalar(_visible_candidate_query(organization_id, candidate_id))
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.id == evaluation_id,
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate_id,
        )
    )
    if evaluation is None:
        raise HTTPException(404, "Candidate Evaluation not found.")
    if evaluation.status not in {"passed", "failed", "inconclusive", "invalidated"}:
        raise HTTPException(409, "Evaluation report is available only after a terminal result.")
    existing = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.evaluation_id == evaluation.id,
            SkillCandidateEvaluationReport.organization_id == organization_id,
        )
    )
    if existing is None:
        raise HTTPException(404, "Evaluation report has not been generated yet.")
    return _verify_report_integrity(evaluation, existing)


async def get_or_create_evaluation_report(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, evaluation_id: UUID
) -> SkillCandidateEvaluationReport:
    candidate = await session.scalar(_visible_candidate_query(organization_id, candidate_id))
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.id == evaluation_id,
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate_id,
        ).with_for_update()
    )
    if evaluation is None:
        raise HTTPException(404, "Candidate Evaluation not found.")
    if evaluation.status not in {"passed", "failed", "inconclusive", "invalidated"}:
        raise HTTPException(409, "Evaluation report is available only after a terminal result.")
    existing = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.evaluation_id == evaluation.id,
            SkillCandidateEvaluationReport.organization_id == organization_id,
        )
    )
    if existing is not None:
        return _verify_report_integrity(evaluation, existing)

    revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.id == evaluation.revision_id,
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate_id,
        )
    )
    if (
        revision is None
        or revision.content_hash != evaluation.candidate_content_hash
        or canonical_candidate_proposal_hash(revision.proposal_json)
        != evaluation.candidate_content_hash
    ):
        raise HTTPException(409, "Evaluated Candidate revision integrity verification failed.")
    previous = None
    if evaluation.candidate_revision > 1:
        previous = await session.scalar(
            select(SkillCandidateRevision).where(
                SkillCandidateRevision.organization_id == organization_id,
                SkillCandidateRevision.candidate_id == candidate_id,
                SkillCandidateRevision.revision == evaluation.candidate_revision - 1,
            )
        )
        if (
            previous is None
            or canonical_candidate_proposal_hash(previous.proposal_json) != previous.content_hash
        ):
            raise HTTPException(409, "Previous Candidate revision integrity verification failed.")

    checks_result = await session.scalars(
        select(SkillCandidateEvaluationCheck).where(
            SkillCandidateEvaluationCheck.organization_id == organization_id,
            SkillCandidateEvaluationCheck.evaluation_id == evaluation.id,
        ).order_by(SkillCandidateEvaluationCheck.check_key)
    )
    checks = [
        {
            "key": item.check_key,
            "status": item.status,
            "diagnostic_code": item.diagnostic_code,
            "input_hash": item.input_hash,
            "output_hash": item.output_hash,
        }
        for item in checks_result.all()
    ]
    report_payload = {
        "schema_version": 1,
        "evaluation": {
            "id": str(evaluation.id),
            "status": evaluation.status,
            "result_hash": evaluation.result_hash,
            "suite_version": evaluation.suite_version,
            "suite_hash": evaluation.suite_hash,
            "fixture_set_hash": evaluation.fixture_set_hash,
            "attempt_count": evaluation.attempt_count,
            "result": evaluation.result_json,
            "created_at": evaluation.created_at.isoformat(),
            "completed_at": evaluation.completed_at.isoformat() if evaluation.completed_at else None,
        },
        "candidate": {
            "id": str(candidate.id),
            "revision_id": str(revision.id),
            "revision": revision.revision,
            "content_hash": revision.content_hash,
        },
        "source_provenance": {
            "experience_id": str(candidate.experience_id),
            "experience_version": candidate.source_experience_version,
            "experience_content_hash": candidate.source_content_hash,
            "occurrence_set_hash": candidate.source_occurrence_set_hash,
            "assessment_id": str(candidate.assessment_id),
            "assessment_hash": candidate.source_assessment_hash,
            "assessment_schema_version": candidate.source_assessment_schema_version,
            "scoring_policy_version": candidate.source_scoring_policy_version,
            "candidate_policy_version": candidate.candidate_policy_version,
        },
        "checks": checks,
        "summary": {
            "total": len(checks),
            "passed": sum(item["status"] == "passed" for item in checks),
            "failed": sum(item["status"] == "failed" for item in checks),
        },
        "revision_diff": {
            "base_revision": previous.revision if previous else None,
            "target_revision": revision.revision,
            "changes": _json_diff(previous.proposal_json, revision.proposal_json)
            if previous else [],
        },
        "limitations": [
            "Deterministic contract checks do not prove semantic quality of free-text instructions.",
            "No Candidate steps or referenced Tools were executed.",
            "No live customer data, production credentials, external connectors or side effects were used.",
        ],
    }
    report_hash = digest(report_payload)
    report = SkillCandidateEvaluationReport(
        id=uuid4(),
        organization_id=organization_id,
        evaluation_id=evaluation.id,
        candidate_id=candidate_id,
        revision_id=revision.id,
        candidate_revision=revision.revision,
        candidate_content_hash=revision.content_hash,
        evaluation_result_hash=evaluation.result_hash,
        report_schema_version=1,
        report_json=report_payload,
        report_hash=report_hash,
    )
    session.add(report)
    issuer, subject = _human_identity()
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\0{subject}".encode()).hexdigest(),
        action="skill_candidate.evaluation_report_created",
        aggregate_type="skill_candidate_evaluation_report",
        aggregate_id=report.id,
        payload={
            "evaluation_id": str(evaluation.id),
            "report_hash": report_hash,
            "candidate_revision": revision.revision,
        },
    ))
    await session.commit()
    await session.refresh(report)
    return report


async def create_evaluation_review(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    data: CandidateEvaluationReviewCreate,
) -> SkillCandidateEvaluationReview:
    issuer, subject = _human_identity()
    # Keep lock order aligned with the Evaluation worker: Evaluation, then Candidate.
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.id == evaluation_id,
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
    existing = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.evaluation_id == evaluation_id,
        )
    )
    grant = await session.scalar(
        select(SkillCandidateReviewGrant).where(
            SkillCandidateReviewGrant.organization_id == organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate_id,
            SkillCandidateReviewGrant.reviewer_issuer == issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == subject,
            SkillCandidateReviewGrant.status == "active",
        ).with_for_update()
    )
    if grant is None:
        raise HTTPException(403, "An active, explicit review grant is required.")
    if (issuer, subject) == (candidate.owner_issuer, candidate.owner_subject_id):
        raise HTTPException(403, "Candidate owner and final reviewer must be different humans.")
    request_hash = digest({
        "decision": data.decision,
        "reason": data.reason,
        "expected_revision": data.expected_revision,
        "expected_report_hash": data.expected_report_hash,
        "reviewer_issuer": issuer,
        "reviewer_subject_id": subject,
    })
    if existing is not None:
        if (
            existing.reviewer_issuer == issuer
            and existing.reviewer_subject_id == subject
            and existing.idempotency_key == data.idempotency_key
            and existing.request_hash == request_hash
        ):
            return existing
        raise HTTPException(409, "This Evaluation already has a final human decision.")
    revision_review = await session.scalar(
        select(SkillCandidateEvaluationReview.id).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate_id,
            SkillCandidateEvaluationReview.revision_id == evaluation.revision_id,
        ).limit(1)
    )
    if revision_review is not None:
        raise HTTPException(
            409,
            "This Candidate revision already has a final human decision; create a new revision.",
        )
    if evaluation.status not in {"passed", "failed", "inconclusive"}:
        raise HTTPException(409, "This Evaluation outcome is not eligible for final review.")
    if candidate.status != "approved_for_evaluation":
        raise HTTPException(409, "Candidate is no longer in the approved-for-evaluation state.")
    if data.expected_revision != evaluation.candidate_revision:
        raise HTTPException(409, "Review revision does not match the evaluated snapshot.")
    if candidate.current_revision != evaluation.candidate_revision:
        raise HTTPException(409, "Candidate has advanced; review the latest revision instead.")
    reviewed_revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.id == evaluation.revision_id,
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate_id,
        )
    )
    if (
        reviewed_revision is None
        or reviewed_revision.content_hash != evaluation.candidate_content_hash
        or canonical_candidate_proposal_hash(reviewed_revision.proposal_json)
        != evaluation.candidate_content_hash
    ):
        raise HTTPException(409, "Evaluated Candidate revision integrity verification failed.")
    if (issuer, subject) == (
        reviewed_revision.created_by_issuer,
        reviewed_revision.created_by_subject_id,
    ):
        raise HTTPException(403, "Candidate revision author and final reviewer must be different humans.")
    report = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.organization_id == organization_id,
            SkillCandidateEvaluationReport.evaluation_id == evaluation_id,
            SkillCandidateEvaluationReport.report_hash == data.expected_report_hash,
        )
    )
    if (
        report is None
        or report.evaluation_result_hash != evaluation.result_hash
        or report.revision_id != evaluation.revision_id
        or report.candidate_content_hash != evaluation.candidate_content_hash
        or digest(report.report_json) != report.report_hash
    ):
        raise HTTPException(409, "Evaluation report snapshot is stale or unavailable.")
    try:
        await _verify_candidate_source(session, candidate)
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise HTTPException(503, "Candidate source verification is temporarily unavailable.") from exc
        raise HTTPException(409, "Candidate source is no longer eligible for final review.") from exc
    except ValueError as exc:
        raise HTTPException(409, "Candidate source is no longer eligible for final review.") from exc
    if data.decision == "approved_for_release":
        if evaluation.status != "passed":
            raise HTTPException(409, "Only a passed Evaluation can be approved for P3.5 Release preparation.")
    elif not data.reason:
        raise HTTPException(422, "A reason is required for changes_requested or rejected.")

    review = SkillCandidateEvaluationReview(
        id=uuid4(),
        organization_id=organization_id,
        evaluation_id=evaluation.id,
        report_id=report.id,
        candidate_id=candidate_id,
        revision_id=evaluation.revision_id,
        candidate_revision=evaluation.candidate_revision,
        candidate_content_hash=evaluation.candidate_content_hash,
        report_hash=report.report_hash,
        decision=data.decision,
        reason=data.reason,
        owner_issuer=candidate.owner_issuer,
        owner_subject_id=candidate.owner_subject_id,
        reviewer_issuer=issuer,
        reviewer_subject_id=subject,
        idempotency_key=data.idempotency_key,
        request_hash=request_hash,
    )
    session.add(review)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\0{subject}".encode()).hexdigest(),
        action=f"skill_candidate.evaluation_{data.decision}",
        aggregate_type="skill_candidate_evaluation_review",
        aggregate_id=review.id,
        payload={
            "candidate_id": str(candidate_id),
            "evaluation_id": str(evaluation_id),
            "report_hash": report.report_hash,
            "candidate_revision": evaluation.candidate_revision,
            "decision": data.decision,
        },
    ))
    await session.commit()
    await session.refresh(review)
    return review
