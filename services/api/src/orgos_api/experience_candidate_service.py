"""Transactional creation of inert, evidence-bound Skill Candidates."""

from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.candidate_review_models import SkillCandidateEvaluationReview
from orgos_api.experience_assessment import evaluate_experience_quality
from orgos_api.experience_assessment_snapshot import load_assessment_snapshot
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_policy import evaluate_candidate_eligibility
from orgos_api.experience_candidate_policy_registry import get_approved_candidate_policy
from orgos_api.experience_schemas import (
    SkillCandidateCommand,
    SkillCandidateCreate,
    SkillCandidateProposal,
    SkillCandidateRevise,
    SkillCandidateSupersede,
)
from orgos_api.models import (
    AuditEvent,
    Experience,
    ExperienceAssessment,
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidateReviewGrant,
    SkillCandidateRevision,
)


def _actor() -> tuple[str, str, str]:
    actor = current_actor_context.get() or {}
    issuer = actor.get("iss", "orgos")
    subject_id = actor.get("sub", "")
    actor_type = actor.get("actor_type", "human")
    if actor_type != "human" or actor.get("delegation") is not None or not issuer or not subject_id:
        raise HTTPException(403, "Candidate creation requires an authenticated human actor.")
    if issuer.strip() != issuer or subject_id.strip() != subject_id:
        raise HTTPException(403, "Candidate creation requires a canonical actor identity.")
    return issuer, subject_id, actor_type


def _request_hash(
    organization_id, experience_id, data: SkillCandidateCreate
) -> tuple[str, str]:
    proposal_hash = canonical_candidate_proposal_hash(
        data.proposal.model_dump(mode="json")
    )
    material = (
        f"{organization_id}\\0{experience_id}\\0{data.assessment_id}\\0"
        f"{data.candidate_policy_version}\\0{proposal_hash}"
    )
    return proposal_hash, sha256(material.encode("utf-8")).hexdigest()


async def _lock_candidate_idempotency_key(
    session: AsyncSession,
    organization_id,
    idempotency_key: str,
) -> None:
    """Serialize organization-scoped requests sharing one idempotency key.

    PostgreSQL transaction advisory locks close the gap before source-row
    locking and also protect keys reused across different Experience IDs.
    Other database backends retain the unique-constraint conflict fallback.
    """
    get_bind = getattr(session, "get_bind", None)
    if get_bind is None or get_bind().dialect.name != "postgresql":
        return
    lock_material = f"{organization_id}\\0{idempotency_key}".encode()
    lock_key = int.from_bytes(sha256(lock_material).digest()[:8], "big", signed=True)
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_key)"),
        {"lock_key": lock_key},
    )


async def _existing_idempotent_candidate(
    session: AsyncSession,
    organization_id,
    idempotency_key: str,
    request_hash: str,
    actor_issuer: str,
    actor_subject_id: str,
):
    existing = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.organization_id == organization_id,
            SkillCandidate.idempotency_key == idempotency_key,
        )
    )
    if existing is None:
        return None
    if (
        existing.idempotency_request_hash != request_hash
        or existing.created_by_issuer != actor_issuer
        or existing.created_by_subject_id != actor_subject_id
    ):
        raise HTTPException(409, "Idempotency key was already used for a different Candidate request.")
    return existing


async def create_skill_candidate(
    session: AsyncSession,
    organization_id,
    experience_id,
    data: SkillCandidateCreate,
) -> SkillCandidate:
    """Create a draft Candidate + immutable revision in one locked transaction.

    The operation re-verifies the current occurrence/evidence snapshot and exact
    persisted Assessment, locks the explicitly named approved policy, and binds
    all source hashes and owner identities into the Candidate row.
    """
    actor_issuer, actor_subject_id, actor_type = _actor()
    proposal = data.proposal.model_dump(mode="json")
    proposal_hash, request_hash = _request_hash(organization_id, experience_id, data)

    await _lock_candidate_idempotency_key(
        session, organization_id, data.idempotency_key
    )
    existing = await _existing_idempotent_candidate(
        session, organization_id, data.idempotency_key, request_hash,
        actor_issuer, actor_subject_id,
    )
    if existing is not None:
        return existing

    try:
        experience = await session.scalar(
            select(Experience)
            .where(
                Experience.id == experience_id,
                Experience.organization_id == organization_id,
                Experience.owner_issuer == actor_issuer,
                Experience.owner_subject_id == actor_subject_id,
                Experience.owner_actor_type == "human",
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if experience is None:
            raise HTTPException(404, "Experience not found.")
        require_current_agent_scope(str(experience.source_agent_id))
        if experience.status != "accepted":
            raise HTTPException(409, "Only accepted Experiences can produce Candidates.")

        # A concurrent request may have passed the initial idempotency lookup
        # before waiting on this Experience row lock. Re-check after acquiring
        # the lock so it replays the committed Candidate instead of colliding
        # with the source-snapshot uniqueness constraint.
        existing = await _existing_idempotent_candidate(
            session, organization_id, data.idempotency_key, request_hash,
            actor_issuer, actor_subject_id,
        )
        if existing is not None:
            return existing

        policy = await get_approved_candidate_policy(
            session, organization_id, data.candidate_policy_version
        )
        if policy is None:
            raise HTTPException(
                409,
                {"code": "candidate_policy_unavailable", "reason": "Policy is not approved or is disabled."},
            )

        assessment = await session.scalar(
            select(ExperienceAssessment)
            .where(
                ExperienceAssessment.id == data.assessment_id,
                ExperienceAssessment.organization_id == organization_id,
                ExperienceAssessment.experience_id == experience.id,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if assessment is None:
            raise HTTPException(404, "Assessment not found.")

        snapshot = await load_assessment_snapshot(session, experience)
        recomputed = evaluate_experience_quality(
            experience_version=snapshot["experience_version"],
            content_hash=snapshot["content_hash"],
            expected_outcome=snapshot["expected_outcome"],
            occurrences=snapshot["occurrences"],
            evidence=snapshot["evidence"],
            scoring_policy_version=assessment.scoring_policy_version,
        )
        if (
            assessment.experience_version != experience.version
            or assessment.content_hash != experience.content_hash
            or assessment.assessment_schema_version != recomputed["assessment_schema_version"]
            or assessment.scoring_policy_version != recomputed["scoring_policy_version"]
            or assessment.assessment_type != recomputed["assessment_type"]
            or assessment.occurrence_set_hash != recomputed["occurrence_set_hash"]
            or assessment.assessment_hash != recomputed["assessment_hash"]
            or assessment.score != recomputed["score"]
            or assessment.integrity_status != recomputed["integrity_status"]
        ):
            raise HTTPException(409, "Assessment is stale or no longer matches verified source evidence.")

        decision = evaluate_candidate_eligibility(
            policy,
            organization_id=organization_id,
            owner_issuer=experience.owner_issuer,
            owner_subject_id=experience.owner_subject_id,
            owner_actor_type=experience.owner_actor_type,
            actor_issuer=actor_issuer,
            actor_subject_id=actor_subject_id,
            actor_type=actor_type,
            experience_status=experience.status,
            experience_version=experience.version,
            experience_content_hash=experience.content_hash,
            assessment_organization_id=assessment.organization_id,
            assessment_experience_version=assessment.experience_version,
            assessment_content_hash=assessment.content_hash,
            assessment_hash=assessment.assessment_hash,
            assessment_occurrence_set_hash=assessment.occurrence_set_hash,
            current_occurrence_set_hash=recomputed["occurrence_set_hash"],
            occurrence_count=recomputed["signals_json"]["occurrence_count"],
            assessment_score=assessment.score,
            assessment_integrity_status=assessment.integrity_status,
            assessment_type=assessment.assessment_type,
            scoring_policy_version=assessment.scoring_policy_version,
        )
        if not decision.eligible:
            raise HTTPException(
                409,
                {"code": "candidate_ineligible", "policy_version": decision.policy_version,
                 "reason_codes": list(decision.reason_codes)},
            )

        candidate_id = uuid4()
        revision_id = uuid4()
        candidate = SkillCandidate(
            id=candidate_id,
            organization_id=organization_id,
            experience_id=experience.id,
            assessment_id=assessment.id,
            source_agent_id=experience.source_agent_id,
            owner_issuer=experience.owner_issuer,
            owner_subject_id=experience.owner_subject_id,
            owner_actor_type=experience.owner_actor_type,
            source_experience_version=experience.version,
            source_content_hash=experience.content_hash,
            source_occurrence_set_hash=assessment.occurrence_set_hash,
            source_assessment_hash=assessment.assessment_hash,
            source_assessment_schema_version=assessment.assessment_schema_version,
            source_scoring_policy_version=assessment.scoring_policy_version,
            source_integrity_status=assessment.integrity_status,
            candidate_policy_version=policy.version,
            status="draft",
            current_revision=1,
            created_by_issuer=actor_issuer,
            created_by_subject_id=actor_subject_id,
            created_by_actor_type="human",
            idempotency_key=data.idempotency_key,
            idempotency_request_hash=request_hash,
        )
        revision = SkillCandidateRevision(
            id=revision_id,
            organization_id=organization_id,
            candidate_id=candidate_id,
            revision=1,
            schema_version=1,
            proposal_json=proposal,
            content_hash=proposal_hash,
            created_by_issuer=actor_issuer,
            created_by_subject_id=actor_subject_id,
            created_by_actor_type="human",
        )
        # Flush the aggregate in FK dependency order. The Candidate's
        # current-revision FK is deferred until the initial Revision is inserted.
        session.add(candidate)
        await session.flush()
        session.add(revision)
        await session.flush()
        session.add(
            AuditEvent(
                organization_id=organization_id,
                actor_type="human",
                actor_id=sha256(f"{actor_issuer}\\0{actor_subject_id}".encode()).hexdigest(),
                action="skill_candidate.created",
                aggregate_type="skill_candidate",
                aggregate_id=candidate_id,
                payload={
                    "experience_id": str(experience.id),
                    "assessment_id": str(assessment.id),
                    "candidate_policy_version": policy.version,
                    "source_experience_version": experience.version,
                    "source_assessment_hash": assessment.assessment_hash,
                    "source_occurrence_set_hash": assessment.occurrence_set_hash,
                    "proposal_hash": proposal_hash,
                },
            ),
        )
        await session.flush()
        await session.commit()
        await session.refresh(candidate)
        return candidate
    except HTTPException:
        await session.rollback()
        raise
    except IntegrityError as exc:
        await session.rollback()
        replay = await _existing_idempotent_candidate(
            session, organization_id, data.idempotency_key, request_hash,
            actor_issuer, actor_subject_id,
        )
        if replay is not None:
            return replay
        raise HTTPException(
            409,
            "Candidate already exists for this source snapshot and policy, "
            "or the request conflicted with concurrent creation.",
        ) from exc
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(409, f"Candidate source snapshot could not be verified: {exc}") from exc


def _command_hash(command_type: str, data, extra: str = "") -> str:
    material = (
        f"{command_type}\\0{data.expected_revision}\\0{data.idempotency_key}\\0"
        f"{(data.reason or '').strip()}\\0{extra}"
    )
    return sha256(material.encode("utf-8")).hexdigest()


async def _locked_candidate(session: AsyncSession, organization_id, candidate_id):
    actor_issuer, actor_subject_id, actor_type = _actor()
    candidate = await session.scalar(
        select(SkillCandidate)
        .where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
            SkillCandidate.owner_issuer == actor_issuer,
            SkillCandidate.owner_subject_id == actor_subject_id,
            SkillCandidate.owner_actor_type == "human",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    return candidate, actor_issuer, actor_subject_id, actor_type


async def _locked_candidate_for_review(session: AsyncSession, organization_id, candidate_id):
    actor_issuer, actor_subject_id, actor_type = _actor()
    candidate = await session.scalar(
        select(SkillCandidate)
        .where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    if (actor_issuer, actor_subject_id) == (
        candidate.created_by_issuer, candidate.created_by_subject_id
    ):
        raise HTTPException(403, "Candidate author cannot review or approve their own Candidate.")
    return candidate, actor_issuer, actor_subject_id, actor_type


async def _require_active_review_grant(
    session: AsyncSession, candidate, actor_issuer: str, actor_subject_id: str
) -> None:
    grant = await session.scalar(
        select(SkillCandidateReviewGrant)
        .where(
            SkillCandidateReviewGrant.organization_id == candidate.organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate.id,
            SkillCandidateReviewGrant.owner_issuer == candidate.owner_issuer,
            SkillCandidateReviewGrant.owner_subject_id == candidate.owner_subject_id,
            SkillCandidateReviewGrant.reviewer_issuer == actor_issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == actor_subject_id,
            SkillCandidateReviewGrant.status == "active",
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if grant is None:
        raise HTTPException(403, "This human reviewer has no active owner-issued review delegation.")


async def _command_replay(
    session: AsyncSession, candidate, key: str, request_hash: str,
    actor_issuer: str, actor_subject_id: str,
):
    existing = await session.scalar(
        select(SkillCandidateDecision).where(
            SkillCandidateDecision.organization_id == candidate.organization_id,
            SkillCandidateDecision.candidate_id == candidate.id,
            SkillCandidateDecision.command_idempotency_key == key,
        )
    )
    if existing is None:
        return None
    if (
        existing.command_request_hash != request_hash
        or existing.actor_issuer != actor_issuer
        or existing.actor_subject_id != actor_subject_id
    ):
        raise HTTPException(409, "Candidate command idempotency key was reused with a different request.")
    return candidate


async def _verify_candidate_source(session: AsyncSession, candidate) -> None:
    experience = await session.scalar(
        select(Experience)
        .where(
            Experience.id == candidate.experience_id,
            Experience.organization_id == candidate.organization_id,
            Experience.owner_issuer == candidate.owner_issuer,
            Experience.owner_subject_id == candidate.owner_subject_id,
            Experience.owner_actor_type == "human",
            Experience.source_agent_id == candidate.source_agent_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if experience is None or experience.status != "accepted":
        raise HTTPException(409, "Candidate source Experience is no longer accepted.")
    if (
        experience.version != candidate.source_experience_version
        or experience.content_hash != candidate.source_content_hash
    ):
        raise HTTPException(409, "Candidate source Experience has changed.")
    assessment = await session.scalar(
        select(ExperienceAssessment)
        .where(
            ExperienceAssessment.id == candidate.assessment_id,
            ExperienceAssessment.organization_id == candidate.organization_id,
            ExperienceAssessment.experience_id == candidate.experience_id,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if assessment is None:
        raise HTTPException(409, "Candidate source Assessment is unavailable.")
    snapshot = await load_assessment_snapshot(session, experience)
    recomputed = evaluate_experience_quality(
        experience_version=snapshot["experience_version"],
        content_hash=snapshot["content_hash"],
        expected_outcome=snapshot["expected_outcome"],
        occurrences=snapshot["occurrences"],
        evidence=snapshot["evidence"],
        scoring_policy_version=assessment.scoring_policy_version,
    )
    if (
        assessment.experience_version != candidate.source_experience_version
        or assessment.content_hash != candidate.source_content_hash
        or assessment.occurrence_set_hash != candidate.source_occurrence_set_hash
        or assessment.assessment_hash != candidate.source_assessment_hash
        or assessment.assessment_schema_version != candidate.source_assessment_schema_version
        or assessment.scoring_policy_version != candidate.source_scoring_policy_version
        or assessment.integrity_status != "verified"
        or recomputed["occurrence_set_hash"] != candidate.source_occurrence_set_hash
        or recomputed["assessment_hash"] != candidate.source_assessment_hash
        or recomputed["integrity_status"] != "verified"
    ):
        raise HTTPException(409, "Candidate source Assessment or Evidence integrity has changed.")
    policy = await get_approved_candidate_policy(
        session, candidate.organization_id, candidate.candidate_policy_version
    )
    if policy is None:
        raise HTTPException(409, "Candidate policy is no longer approved.")
    eligibility = evaluate_candidate_eligibility(
        policy,
        organization_id=candidate.organization_id,
        owner_issuer=candidate.owner_issuer,
        owner_subject_id=candidate.owner_subject_id,
        owner_actor_type=candidate.owner_actor_type,
        actor_issuer=candidate.owner_issuer,
        actor_subject_id=candidate.owner_subject_id,
        actor_type=candidate.owner_actor_type,
        experience_status=experience.status,
        experience_version=experience.version,
        experience_content_hash=experience.content_hash,
        assessment_organization_id=assessment.organization_id,
        assessment_experience_version=assessment.experience_version,
        assessment_content_hash=assessment.content_hash,
        assessment_hash=assessment.assessment_hash,
        assessment_occurrence_set_hash=assessment.occurrence_set_hash,
        current_occurrence_set_hash=recomputed["occurrence_set_hash"],
        occurrence_count=recomputed["signals_json"]["occurrence_count"],
        assessment_score=assessment.score,
        assessment_integrity_status=assessment.integrity_status,
        assessment_type=assessment.assessment_type,
        scoring_policy_version=assessment.scoring_policy_version,
    )
    if not eligibility.eligible:
        raise HTTPException(409, "Candidate no longer satisfies its approved eligibility policy.")


async def _record_command(
    session: AsyncSession, candidate, actor, command_type: str,
    key: str, request_hash: str, reason: str | None,
) -> None:
    revision = await session.scalar(
        select(SkillCandidateRevision).where(
            SkillCandidateRevision.organization_id == candidate.organization_id,
            SkillCandidateRevision.candidate_id == candidate.id,
            SkillCandidateRevision.revision == candidate.current_revision,
        )
    )
    if revision is None:
        raise HTTPException(409, "Candidate current revision is unavailable.")
    session.add_all([
        SkillCandidateDecision(
            organization_id=candidate.organization_id,
            candidate_id=candidate.id,
            revision_id=revision.id,
            expected_revision=candidate.current_revision,
            decision_type=command_type,
            reason=reason,
            actor_issuer=actor[0],
            actor_subject_id=actor[1],
            actor_type=actor[2],
            command_idempotency_key=key,
            command_request_hash=request_hash,
        ),
        AuditEvent(
            organization_id=candidate.organization_id,
            actor_type="human",
            actor_id=sha256(f"{actor[0]}\\0{actor[1]}".encode()).hexdigest(),
            action=f"skill_candidate.{command_type}",
            aggregate_type="skill_candidate",
            aggregate_id=candidate.id,
            payload={
                "revision": candidate.current_revision,
                "status": candidate.status,
                "request_hash": request_hash,
                "reason": reason,
            },
        ),
    ])
    await session.commit()
    await session.refresh(candidate)


async def revise_skill_candidate(
    session: AsyncSession, organization_id, candidate_id, data: SkillCandidateRevise
) -> SkillCandidate:
    candidate, issuer, subject, actor_type = await _locked_candidate(
        session, organization_id, candidate_id
    )
    proposal = data.proposal.model_dump(mode="json")
    proposal_hash = canonical_candidate_proposal_hash(proposal)
    request_hash = _command_hash("revised", data, proposal_hash)
    replay = await _command_replay(
        session, candidate, data.idempotency_key, request_hash, issuer, subject
    )
    if replay is not None:
        return replay
    if candidate.current_revision != data.expected_revision:
        raise HTTPException(409, "Candidate revision is stale.")
    prior_final_review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate.id,
            SkillCandidateEvaluationReview.candidate_revision == candidate.current_revision,
            SkillCandidateEvaluationReview.decision.in_({"changes_requested", "rejected"}),
        ).limit(1)
    )
    review_allows_revision = (
        candidate.status == "approved_for_evaluation" and prior_final_review is not None
    )
    if candidate.status not in {"draft", "rejected"} and not review_allows_revision:
        raise HTTPException(
            409,
            "Only draft/rejected Candidates or revisions with a final changes-requested/rejected "
            "decision can be revised.",
        )
    try:
        await _verify_candidate_source(session, candidate)
        next_revision = candidate.current_revision + 1
        revision = SkillCandidateRevision(
            organization_id=organization_id,
            candidate_id=candidate.id,
            revision=next_revision,
            schema_version=1,
            proposal_json=proposal,
            content_hash=proposal_hash,
            created_by_issuer=issuer,
            created_by_subject_id=subject,
            created_by_actor_type=actor_type,
        )
        session.add(revision)
        await session.flush()
        candidate.current_revision = next_revision
        candidate.status = "draft"
        await _record_command(
            session, candidate, (issuer, subject, actor_type), "revised",
            data.idempotency_key, request_hash, data.reason,
        )
        return candidate
    except HTTPException:
        await session.rollback()
        raise
    except (ValueError, IntegrityError) as exc:
        await session.rollback()
        raise HTTPException(409, f"Candidate revision could not be committed: {exc}") from exc


async def submit_skill_candidate(
    session: AsyncSession, organization_id, candidate_id, data: SkillCandidateCommand
) -> SkillCandidate:
    candidate, issuer, subject, actor_type = await _locked_candidate(
        session, organization_id, candidate_id
    )
    request_hash = _command_hash("submitted", data)
    replay = await _command_replay(
        session, candidate, data.idempotency_key, request_hash, issuer, subject
    )
    if replay is not None:
        return replay
    if candidate.current_revision != data.expected_revision or candidate.status != "draft":
        raise HTTPException(409, "Only the current draft revision can be submitted.")
    try:
        revision = await session.scalar(
            select(SkillCandidateRevision).where(
                SkillCandidateRevision.organization_id == organization_id,
                SkillCandidateRevision.candidate_id == candidate.id,
                SkillCandidateRevision.revision == candidate.current_revision,
            )
        )
        if (
            revision is None
            or canonical_candidate_proposal_hash(revision.proposal_json) != revision.content_hash
        ):
            raise HTTPException(409, "Candidate revision integrity verification failed.")
        SkillCandidateProposal.model_validate(revision.proposal_json)
        await _verify_candidate_source(session, candidate)
        candidate.status = "in_review"
        await _record_command(
            session, candidate, (issuer, subject, actor_type), "submitted",
            data.idempotency_key, request_hash, data.reason,
        )
        return candidate
    except HTTPException:
        await session.rollback()
        raise
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(409, f"Candidate cannot be submitted: {exc}") from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Candidate submission conflicted with another command.") from exc


async def withdraw_skill_candidate(
    session: AsyncSession, organization_id, candidate_id, data: SkillCandidateCommand
) -> SkillCandidate:
    candidate, issuer, subject, actor_type = await _locked_candidate(
        session, organization_id, candidate_id
    )
    request_hash = _command_hash("withdrawn", data)
    replay = await _command_replay(
        session, candidate, data.idempotency_key, request_hash, issuer, subject
    )
    if replay is not None:
        return replay
    if candidate.current_revision != data.expected_revision:
        raise HTTPException(409, "Candidate revision is stale.")
    if candidate.status not in {"in_review", "approved_for_evaluation"}:
        raise HTTPException(409, "Only submitted Candidates can be withdrawn.")
    candidate.status = "withdrawn"
    try:
        await _record_command(
            session, candidate, (issuer, subject, actor_type), "withdrawn",
            data.idempotency_key, request_hash, data.reason,
        )
        return candidate
    except (HTTPException, IntegrityError) as exc:
        await session.rollback()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(409, "Candidate withdrawal conflicted with another command.") from exc


async def review_skill_candidate(
    session: AsyncSession, organization_id, candidate_id, data: SkillCandidateCommand,
    decision: str,
) -> SkillCandidate:
    if decision not in {"approve_for_evaluation", "reject"}:
        raise ValueError("Unsupported Candidate review decision.")
    candidate, issuer, subject, actor_type = await _locked_candidate_for_review(
        session, organization_id, candidate_id
    )
    await _require_active_review_grant(session, candidate, issuer, subject)
    request_hash = _command_hash(decision, data)
    replay = await _command_replay(
        session, candidate, data.idempotency_key, request_hash, issuer, subject
    )
    if replay is not None:
        return replay
    if candidate.current_revision != data.expected_revision:
        raise HTTPException(409, "Candidate revision is stale.")
    if decision == "reject" and not (data.reason or "").strip():
        raise HTTPException(422, "A rejection reason is required.")
    if candidate.status != "in_review":
        raise HTTPException(409, "Only Candidates in review can receive a review decision.")
    try:
        await _verify_candidate_source(session, candidate)
        candidate.status = (
            "approved_for_evaluation" if decision == "approve_for_evaluation" else "rejected"
        )
        decision_type = (
            "approved_for_evaluation" if decision == "approve_for_evaluation" else "rejected"
        )
        await _record_command(
            session, candidate, (issuer, subject, actor_type), decision_type,
            data.idempotency_key, request_hash, data.reason,
        )
        return candidate
    except HTTPException:
        await session.rollback()
        raise
    except ValueError as exc:
        await session.rollback()
        raise HTTPException(409, f"Candidate source could not be verified: {exc}") from exc
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(409, "Candidate review conflicted with another command.") from exc


async def supersede_skill_candidate(
    session: AsyncSession, organization_id, candidate_id, data: SkillCandidateSupersede
) -> SkillCandidate:
    issuer, subject, actor_type = _actor()
    if data.successor_candidate_id == candidate_id:
        raise HTTPException(409, "Successor Candidate must belong to the same owner and source Agent.")
    # Lock both candidates in canonical UUID order to prevent AB/BA deadlocks.
    locked_rows = (
        await session.scalars(
            select(SkillCandidate)
            .where(
                SkillCandidate.organization_id == organization_id,
                SkillCandidate.id.in_([candidate_id, data.successor_candidate_id]),
                SkillCandidate.owner_issuer == issuer,
                SkillCandidate.owner_subject_id == subject,
                SkillCandidate.owner_actor_type == "human",
            )
            .order_by(SkillCandidate.id.asc())
            .with_for_update()
        )
    ).all()
    by_id = {row.id: row for row in locked_rows}
    candidate = by_id.get(candidate_id)
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    request_hash = _command_hash("superseded", data, str(data.successor_candidate_id))
    replay = await _command_replay(
        session, candidate, data.idempotency_key, request_hash, issuer, subject
    )
    if replay is not None:
        return replay
    if candidate.current_revision != data.expected_revision:
        raise HTTPException(409, "Candidate revision is stale.")
    if candidate.status not in {"draft", "rejected", "in_review", "approved_for_evaluation"}:
        raise HTTPException(409, "Candidate cannot be superseded from its current state.")
    successor = by_id.get(data.successor_candidate_id)
    if (
        successor is None or successor.id == candidate.id
        or successor.source_agent_id != candidate.source_agent_id
        or successor.status not in {"draft", "in_review", "approved_for_evaluation"}
    ):
        raise HTTPException(409, "Successor Candidate must belong to the same owner and source Agent.")
    if not (data.reason or "").strip():
        raise HTTPException(422, "A supersede reason is required.")
    try:
        await _verify_candidate_source(session, successor)
        candidate.status = "superseded"
        candidate.superseded_by_candidate_id = successor.id
        await _record_command(
            session, candidate, (issuer, subject, actor_type), "superseded",
            data.idempotency_key, request_hash, data.reason,
        )
        return candidate
    except (HTTPException, IntegrityError, ValueError) as exc:
        await session.rollback()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(
            409,
            "Candidate supersede conflicted with an invalid source or concurrent command.",
        ) from exc


async def grant_candidate_reviewer(
    session: AsyncSession, organization_id, candidate_id, reviewer_issuer: str,
    reviewer_subject_id: str,
) -> SkillCandidateReviewGrant:
    candidate, issuer, subject, _ = await _locked_candidate(
        session, organization_id, candidate_id
    )
    if (issuer, subject) == (reviewer_issuer, reviewer_subject_id):
        raise HTTPException(422, "Candidate author cannot delegate review to themselves.")
    existing = await session.scalar(
        select(SkillCandidateReviewGrant).where(
            SkillCandidateReviewGrant.organization_id == organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate.id,
            SkillCandidateReviewGrant.reviewer_issuer == reviewer_issuer,
            SkillCandidateReviewGrant.reviewer_subject_id == reviewer_subject_id,
            SkillCandidateReviewGrant.status == "active",
        )
    )
    if existing is not None:
        return existing
    grant = SkillCandidateReviewGrant(
        organization_id=organization_id,
        candidate_id=candidate.id,
        owner_issuer=issuer,
        owner_subject_id=subject,
        reviewer_issuer=reviewer_issuer,
        reviewer_subject_id=reviewer_subject_id,
        status="active",
    )
    session.add(grant)
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\\0{subject}".encode()).hexdigest(),
        action="skill_candidate.reviewer_granted",
        aggregate_type="skill_candidate",
        aggregate_id=candidate.id,
        payload={"reviewer_issuer": reviewer_issuer, "reviewer_subject_id": reviewer_subject_id},
    ))
    await session.commit()
    await session.refresh(grant)
    return grant


async def revoke_candidate_reviewer(
    session: AsyncSession, organization_id, candidate_id, grant_id
) -> SkillCandidateReviewGrant:
    candidate, issuer, subject, _ = await _locked_candidate(
        session, organization_id, candidate_id
    )
    grant = await session.scalar(
        select(SkillCandidateReviewGrant)
        .where(
            SkillCandidateReviewGrant.id == grant_id,
            SkillCandidateReviewGrant.organization_id == organization_id,
            SkillCandidateReviewGrant.candidate_id == candidate.id,
            SkillCandidateReviewGrant.owner_issuer == issuer,
            SkillCandidateReviewGrant.owner_subject_id == subject,
        )
        .with_for_update()
    )
    if grant is None:
        raise HTTPException(404, "Reviewer delegation not found.")
    if grant.status == "revoked":
        return grant
    grant.status = "revoked"
    grant.revoked_at = datetime.now(UTC)
    grant.revoked_by_issuer = issuer
    grant.revoked_by_subject_id = subject
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type="human",
        actor_id=sha256(f"{issuer}\\0{subject}".encode()).hexdigest(),
        action="skill_candidate.reviewer_revoked",
        aggregate_type="skill_candidate",
        aggregate_id=candidate.id,
        payload={"grant_id": str(grant.id)},
    ))
    await session.commit()
    await session.refresh(grant)
    return grant
