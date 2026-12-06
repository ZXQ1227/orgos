"""Transactional creation of inert, evidence-bound Skill Candidates."""

from __future__ import annotations

from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.experience_assessment import evaluate_experience_quality
from orgos_api.experience_assessment_snapshot import load_assessment_snapshot
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_policy import evaluate_candidate_eligibility
from orgos_api.experience_candidate_policy_registry import get_approved_candidate_policy
from orgos_api.experience_schemas import SkillCandidateCreate
from orgos_api.models import (
    AuditEvent,
    Experience,
    ExperienceAssessment,
    SkillCandidate,
    SkillCandidateDecision,
    SkillCandidateRevision,
)


def _actor() -> tuple[str, str, str]:
    actor = current_actor_context.get() or {}
    issuer = actor.get("iss", "orgos")
    subject_id = actor.get("sub", "")
    actor_type = actor.get("actor_type", "human")
    if actor_type != "human" or not issuer or not subject_id:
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
    """Create Candidate + revision + submitted decision in one locked transaction.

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
            status="in_review",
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
        # current-revision FK is deferred, but the Decision must reference an
        # already-persisted Revision before it can be inserted.
        session.add(candidate)
        await session.flush()
        session.add(revision)
        await session.flush()
        session.add_all([
            SkillCandidateDecision(
                organization_id=organization_id,
                candidate_id=candidate_id,
                revision_id=revision_id,
                expected_revision=1,
                decision_type="submitted",
                reason=None,
                actor_issuer=actor_issuer,
                actor_subject_id=actor_subject_id,
                actor_type=actor_type,
            ),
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
        ])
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
