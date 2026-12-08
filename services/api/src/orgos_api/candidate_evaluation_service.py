"""Candidate Evaluation creation, authorization, worker fencing and result persistence."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import and_, exists, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.candidate_evaluation_sandbox import evaluate_in_sandbox
from orgos_api.candidate_evaluation_schemas import CandidateEvaluationCreate
from orgos_api.candidate_evaluation_suite import (
    SUITE_DEFINITION,
    SUITE_VERSION,
    build_evaluation_projection,
    build_synthetic_fixtures,
    digest,
)
from orgos_api.candidate_review_models import SkillCandidateEvaluationReview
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

LEASE_SECONDS = 45
MAX_ATTEMPTS = 3


def _human_identity() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Candidate Evaluation is restricted to human owners.")
    issuer = actor.get("iss", "orgos")
    subject = actor.get("sub", "")
    if not issuer or not subject:
        raise HTTPException(403, "A verified human owner is required.")
    return issuer, subject


def _owner_candidate_query(organization_id: UUID, candidate_id: UUID):
    issuer, subject = _human_identity()
    return select(SkillCandidate).where(
        SkillCandidate.id == candidate_id,
        SkillCandidate.organization_id == organization_id,
        SkillCandidate.owner_issuer == issuer,
        SkillCandidate.owner_subject_id == subject,
        SkillCandidate.owner_actor_type == "human",
    )


async def create_candidate_evaluation(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    data: CandidateEvaluationCreate,
) -> SkillCandidateEvaluation:
    issuer, subject = _human_identity()
    candidate = await session.scalar(
        _owner_candidate_query(organization_id, candidate_id).with_for_update()
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.organization_id == organization_id,
            SkillCandidateRevision.candidate_id == candidate.id,
            SkillCandidateRevision.revision == data.expected_revision,
        )
    )
    if revision is None:
        raise HTTPException(409, "Candidate revision is unavailable.")
    actual_hash = canonical_candidate_proposal_hash(revision.proposal_json)
    if actual_hash != revision.content_hash:
        raise HTTPException(409, "Candidate revision integrity verification failed.")

    suite_hash = digest(SUITE_DEFINITION)
    projection = build_evaluation_projection(revision.proposal_json)
    fixtures = build_synthetic_fixtures(projection)
    fixture_set_hash = digest(fixtures)
    request_hash = digest({
        "organization_id": str(organization_id),
        "candidate_id": str(candidate.id),
        "revision_id": str(revision.id),
        "candidate_revision": revision.revision,
        "candidate_content_hash": revision.content_hash,
        "suite_version": SUITE_VERSION,
        "suite_hash": suite_hash,
        "fixture_set_hash": fixture_set_hash,
    })
    existing = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate.id,
            SkillCandidateEvaluation.idempotency_key == data.idempotency_key,
        )
    )
    if existing is not None:
        if existing.request_hash != request_hash:
            raise HTTPException(409, "Evaluation idempotency key was reused for a different snapshot.")
        return existing
    if candidate.status != "approved_for_evaluation":
        raise HTTPException(409, "Candidate must be approved_for_evaluation before evaluation.")
    prior_final_review = await session.scalar(
        select(SkillCandidateEvaluationReview.id).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate.id,
            SkillCandidateEvaluationReview.candidate_revision == data.expected_revision,
        ).limit(1)
    )
    if prior_final_review is not None:
        raise HTTPException(
            409,
            "This Candidate revision already has a final human decision; create a new revision.",
        )
    if candidate.current_revision != data.expected_revision:
        raise HTTPException(409, "Candidate revision is stale.")

    try:
        await _verify_candidate_source(session, candidate)
    except HTTPException as exc:
        await session.rollback()
        if exc.status_code >= 500:
            raise HTTPException(
                503, "Candidate source integrity verification is temporarily unavailable."
            ) from exc
        raise HTTPException(409, "Candidate source is no longer eligible for evaluation.") from exc
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(409, "Candidate source is no longer eligible for evaluation.") from exc

    evaluation = SkillCandidateEvaluation(
        id=uuid4(),
        organization_id=organization_id,
        candidate_id=candidate.id,
        revision_id=revision.id,
        candidate_revision=revision.revision,
        candidate_content_hash=revision.content_hash,
        suite_version=SUITE_VERSION,
        suite_hash=suite_hash,
        fixture_set_hash=fixture_set_hash,
        status="queued",
        idempotency_key=data.idempotency_key,
        request_hash=request_hash,
        attempt_count=0,
        max_attempts=MAX_ATTEMPTS,
        lease_generation=0,
    )
    session.add(evaluation)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\\0{subject}".encode()).hexdigest(),
        action="skill_candidate.evaluation_queued",
        aggregate_type="skill_candidate_evaluation",
        aggregate_id=evaluation.id,
        payload={
            "candidate_id": str(candidate.id),
            "revision": revision.revision,
            "candidate_content_hash": revision.content_hash,
            "suite_version": SUITE_VERSION,
            "suite_hash": suite_hash,
            "fixture_set_hash": fixture_set_hash,
        },
    ))
    try:
        await session.commit()
        await session.refresh(evaluation)
        return evaluation
    except IntegrityError as exc:
        await session.rollback()
        existing = await session.scalar(
            select(SkillCandidateEvaluation).where(
                SkillCandidateEvaluation.organization_id == organization_id,
                SkillCandidateEvaluation.candidate_id == candidate_id,
                SkillCandidateEvaluation.idempotency_key == data.idempotency_key,
            )
        )
        if existing is not None and existing.request_hash == request_hash:
            return existing
        raise HTTPException(409, "Evaluation creation conflicted with another request.") from exc


def _visible_candidate_query(organization_id: UUID, candidate_id: UUID):
    issuer, subject = _human_identity()
    delegated_review = exists(
        select(SkillCandidateReviewGrant.id).where(
            SkillCandidateReviewGrant.organization_id == SkillCandidate.organization_id,
            SkillCandidateReviewGrant.candidate_id == SkillCandidate.id,
            SkillCandidateReviewGrant.reviewer_issuer == issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == subject,
            SkillCandidateReviewGrant.status == "active",
        )
    )
    return select(SkillCandidate).where(
        SkillCandidate.id == candidate_id,
        SkillCandidate.organization_id == organization_id,
        or_(
            (
                (SkillCandidate.owner_issuer == issuer)
                & (SkillCandidate.owner_subject_id == subject)
                & (SkillCandidate.owner_actor_type == "human")
            ),
            delegated_review,
        ),
    )


async def get_candidate_evaluation(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, evaluation_id: UUID
) -> SkillCandidateEvaluation:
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
    return evaluation


async def list_candidate_evaluations(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, limit: int = 20
) -> list[SkillCandidateEvaluation]:
    candidate = await session.scalar(_visible_candidate_query(organization_id, candidate_id))
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    rows = await session.scalars(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate_id,
        ).order_by(
            SkillCandidateEvaluation.created_at.desc(),
            SkillCandidateEvaluation.id.desc(),
        ).limit(limit)
    )
    return list(rows.all())


async def claim_candidate_evaluation(
    session: AsyncSession, worker_id: str
) -> tuple[UUID, int] | None:
    now = datetime.now(UTC)
    eligible = or_(
        SkillCandidateEvaluation.status == "queued",
        and_(
            SkillCandidateEvaluation.status == "retry_wait",
            or_(
                SkillCandidateEvaluation.next_attempt_at.is_(None),
                SkillCandidateEvaluation.next_attempt_at <= now,
            ),
        ),
        and_(
            SkillCandidateEvaluation.status == "running",
            SkillCandidateEvaluation.lease_expires_at <= now,
        ),
    )
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation)
        .where(eligible)
        .order_by(SkillCandidateEvaluation.created_at, SkillCandidateEvaluation.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if evaluation is None:
        return None
    if evaluation.attempt_count >= evaluation.max_attempts:
        result = {
            "status": "inconclusive",
            "reason_code": "attempt_limit_exhausted",
            "attempt_count": evaluation.attempt_count,
        }
        evaluation.status = "inconclusive"
        evaluation.result_json = result
        evaluation.result_hash = digest(result)
        evaluation.completed_at = now
        evaluation.lease_owner = None
        evaluation.lease_expires_at = None
        session.add(AuditEvent(
            organization_id=evaluation.organization_id,
            actor_type="system",
            actor_id="system:candidate-evaluation-worker",
            action="skill_candidate.evaluation_inconclusive",
            aggregate_type="skill_candidate_evaluation",
            aggregate_id=evaluation.id,
            payload={
                "reason_code": "attempt_limit_exhausted",
                "attempt_count": evaluation.attempt_count,
            },
        ))
        await session.commit()
        return None
    evaluation.status = "running"
    evaluation.lease_owner = worker_id
    evaluation.lease_generation += 1
    evaluation.lease_expires_at = now + timedelta(seconds=LEASE_SECONDS)
    evaluation.next_attempt_at = None
    evaluation.attempt_count += 1
    evaluation.started_at = evaluation.started_at or now
    await session.commit()
    return evaluation.id, evaluation.lease_generation


async def _lease_owned(
    session: AsyncSession, evaluation_id: UUID, worker_id: str, generation: int
) -> SkillCandidateEvaluation | None:
    now = datetime.now(UTC)
    return await session.scalar(
        select(SkillCandidateEvaluation)
        .where(
            SkillCandidateEvaluation.id == evaluation_id,
            SkillCandidateEvaluation.status == "running",
            SkillCandidateEvaluation.lease_owner == worker_id,
            SkillCandidateEvaluation.lease_generation == generation,
            SkillCandidateEvaluation.lease_expires_at > now,
        )
        .with_for_update()
    )


async def _terminalize(
    session: AsyncSession,
    evaluation: SkillCandidateEvaluation,
    status: str,
    result: dict,
    checks: list[dict] | None = None,
) -> None:
    now = datetime.now(UTC)
    result_snapshot = {"status": status, **result}
    evaluation.status = status
    evaluation.result_json = result_snapshot
    evaluation.result_hash = digest(result_snapshot)
    evaluation.completed_at = now
    evaluation.lease_owner = None
    evaluation.lease_expires_at = None
    for item in checks or []:
        session.add(SkillCandidateEvaluationCheck(
            organization_id=evaluation.organization_id,
            evaluation_id=evaluation.id,
            check_key=item["check_key"],
            status=item["status"],
            diagnostic_code=item["diagnostic_code"],
            input_hash=evaluation.candidate_content_hash,
            output_hash=digest(item),
        ))
    session.add(AuditEvent(
        organization_id=evaluation.organization_id,
        actor_type="system",
        actor_id="system:candidate-evaluation-worker",
        action=f"skill_candidate.evaluation_{status}",
        aggregate_type="skill_candidate_evaluation",
        aggregate_id=evaluation.id,
        payload={
            "candidate_id": str(evaluation.candidate_id),
            "revision": evaluation.candidate_revision,
            "candidate_content_hash": evaluation.candidate_content_hash,
            "suite_version": evaluation.suite_version,
            "suite_hash": evaluation.suite_hash,
            "result_hash": evaluation.result_hash,
            "attempt_count": evaluation.attempt_count,
        },
    ))
    await session.commit()


def _validate_sandbox_result(evaluation: SkillCandidateEvaluation, result: dict) -> bool:
    if (
        not isinstance(result, dict)
        or result.get("suite_version") != evaluation.suite_version
        or result.get("suite_hash") != evaluation.suite_hash
        or result.get("fixture_set_hash") != evaluation.fixture_set_hash
        or result.get("status") not in {"passed", "failed"}
    ):
        return False
    checks = result.get("checks")
    if not isinstance(checks, list) or not checks:
        return False
    seen_keys: set[str] = set()
    all_passed = True
    for item in checks:
        if not isinstance(item, dict):
            return False
        check_key = item.get("check_key")
        status = item.get("status")
        diagnostic_code = item.get("diagnostic_code")
        if (
            not isinstance(check_key, str) or not check_key.strip() or len(check_key) > 120
            or status not in {"passed", "failed"}
            or not isinstance(diagnostic_code, str)
            or not diagnostic_code.strip()
            or len(diagnostic_code) > 120
            or check_key in seen_keys
        ):
            return False
        seen_keys.add(check_key)
        if status != "passed":
            all_passed = False
    mandatory = set(SUITE_DEFINITION.get("mandatory_checks", ()))
    if not mandatory.issubset(seen_keys):
        return False
    expected_status = "passed" if all_passed else "failed"
    return result["status"] == expected_status


async def _persist_result(
    factory,
    evaluation_id: UUID,
    worker_id: str,
    generation: int,
    result: dict,
) -> None:
    source_unavailable = False
    async with factory() as session:
        evaluation = await _lease_owned(session, evaluation_id, worker_id, generation)
        if evaluation is None:
            await session.rollback()
            return
        candidate = await session.scalar(
            select(SkillCandidate).where(
                SkillCandidate.id == evaluation.candidate_id,
                SkillCandidate.organization_id == evaluation.organization_id,
            ).with_for_update()
        )
        revision = await session.scalar(
            select(SkillCandidateRevision).where(
                SkillCandidateRevision.id == evaluation.revision_id,
                SkillCandidateRevision.organization_id == evaluation.organization_id,
                SkillCandidateRevision.candidate_id == evaluation.candidate_id,
                SkillCandidateRevision.revision == evaluation.candidate_revision,
            )
        )
        if (
            candidate is None
            or revision is None
            or candidate.status != "approved_for_evaluation"
            or candidate.current_revision != evaluation.candidate_revision
            or revision.content_hash != evaluation.candidate_content_hash
            or canonical_candidate_proposal_hash(revision.proposal_json)
            != evaluation.candidate_content_hash
        ):
            await _terminalize(
                session, evaluation, "invalidated",
                {"reason_code": "candidate_revision_or_approval_drift"},
            )
            return
        try:
            await _verify_candidate_source(session, candidate)
        except HTTPException as exc:
            if exc.status_code >= 500:
                await session.rollback()
                source_unavailable = True
            else:
                await _terminalize(
                    session, evaluation, "invalidated",
                    {"reason_code": "candidate_source_integrity_drift"},
                )
                return
        except ValueError:
            await _terminalize(
                session, evaluation, "invalidated",
                {"reason_code": "candidate_source_integrity_drift"},
            )
            return
        if not source_unavailable:
            if not _validate_sandbox_result(evaluation, result):
                await _terminalize(
                    session, evaluation, "inconclusive",
                    {"reason_code": "sandbox_result_contract_mismatch"},
                )
                return
            await _terminalize(
                session,
                evaluation,
                result["status"],
                {
                    "suite_version": result["suite_version"],
                    "suite_hash": result["suite_hash"],
                    "fixture_set_hash": result["fixture_set_hash"],
                    "fixture_count": result.get("fixture_count", 0),
                    "checks": result["checks"],
                },
                result["checks"],
            )
    if source_unavailable:
        await _retry_or_finish(
            factory, evaluation_id, worker_id, generation, "source_verification_unavailable"
        )


async def _retry_or_finish(
    factory, evaluation_id: UUID, worker_id: str, generation: int, error_code: str
) -> None:
    async with factory() as session:
        evaluation = await _lease_owned(session, evaluation_id, worker_id, generation)
        if evaluation is None:
            await session.rollback()
            return
        now = datetime.now(UTC)
        if evaluation.attempt_count >= evaluation.max_attempts:
            await _terminalize(
                session,
                evaluation,
                "inconclusive",
                {"reason_code": error_code, "attempt_count": evaluation.attempt_count},
            )
            return
        evaluation.status = "retry_wait"
        evaluation.lease_owner = None
        evaluation.lease_expires_at = None
        evaluation.next_attempt_at = now + timedelta(seconds=min(2 ** evaluation.attempt_count, 30))
        session.add(AuditEvent(
            organization_id=evaluation.organization_id,
            actor_type="system",
            actor_id="system:candidate-evaluation-worker",
            action="skill_candidate.evaluation_retry_scheduled",
            aggregate_type="skill_candidate_evaluation",
            aggregate_id=evaluation.id,
            payload={"attempt_count": evaluation.attempt_count, "error_code": error_code},
        ))
        await session.commit()


async def run_candidate_evaluation(
    factory, evaluation_id: UUID, worker_id: str, generation: int
) -> None:
    source_unavailable = False
    async with factory() as session:
        evaluation = await _lease_owned(session, evaluation_id, worker_id, generation)
        if evaluation is None:
            return
        candidate = await session.scalar(
            select(SkillCandidate).where(
                SkillCandidate.id == evaluation.candidate_id,
                SkillCandidate.organization_id == evaluation.organization_id,
            )
        )
        revision = await session.scalar(
            select(SkillCandidateRevision).where(
                SkillCandidateRevision.id == evaluation.revision_id,
                SkillCandidateRevision.organization_id == evaluation.organization_id,
                SkillCandidateRevision.candidate_id == evaluation.candidate_id,
                SkillCandidateRevision.revision == evaluation.candidate_revision,
            )
        )
        if (
            candidate is None
            or revision is None
            or candidate.status != "approved_for_evaluation"
            or candidate.current_revision != evaluation.candidate_revision
            or revision.content_hash != evaluation.candidate_content_hash
            or canonical_candidate_proposal_hash(revision.proposal_json)
            != evaluation.candidate_content_hash
        ):
            await _terminalize(
                session, evaluation, "invalidated",
                {"reason_code": "candidate_revision_or_approval_drift"},
            )
            return
        try:
            await _verify_candidate_source(session, candidate)
        except HTTPException as exc:
            if exc.status_code >= 500:
                await session.rollback()
                source_unavailable = True
            else:
                await _terminalize(
                    session, evaluation, "invalidated",
                    {"reason_code": "candidate_source_integrity_drift"},
                )
                return
        except ValueError:
            await _terminalize(
                session, evaluation, "invalidated",
                {"reason_code": "candidate_source_integrity_drift"},
            )
            return
        if not source_unavailable:
            payload = {
                "proposal": build_evaluation_projection(revision.proposal_json),
                "suite": SUITE_DEFINITION,
            }
            evaluation_context = SimpleNamespace(
                id=evaluation.id,
                organization_id=evaluation.organization_id,
                candidate_id=evaluation.candidate_id,
                candidate_revision=evaluation.candidate_revision,
                candidate_content_hash=evaluation.candidate_content_hash,
                suite_version=evaluation.suite_version,
                suite_hash=evaluation.suite_hash,
            )
            await session.rollback()

    if source_unavailable:
        await _retry_or_finish(
            factory, evaluation_id, worker_id, generation, "source_verification_unavailable"
        )
        return
    try:
        result = await evaluate_in_sandbox(evaluation_context, payload)
    except Exception:
        await _retry_or_finish(
            factory, evaluation_id, worker_id, generation, "sandbox_unavailable_or_invalid"
        )
        return
    await _persist_result(factory, evaluation_id, worker_id, generation, result)
