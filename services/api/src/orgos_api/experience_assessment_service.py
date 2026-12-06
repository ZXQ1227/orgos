"""Persistence boundary for deterministic Experience quality assessments."""
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.experience_assessment import evaluate_experience_quality
from orgos_api.experience_assessment_snapshot import load_assessment_snapshot
from orgos_api.models import Experience, ExperienceAssessment

ASSESSOR_ID = "ce1-quality-engine"


async def create_or_get_experience_assessment(
    session: AsyncSession, organization_id, experience
) -> ExperienceAssessment:
    """Lock the canonical Experience, verify its snapshot, and persist idempotently.

    The caller must pass an Experience returned by get_owned_experience(), which
    enforces the human owner and current Agent scope. The row lock serializes
    assessment creation against review/version changes and concurrent assessments.
    """
    locked = await session.scalar(
        select(Experience).where(
            Experience.id == experience.id,
            Experience.organization_id == organization_id,
        ).with_for_update().execution_options(populate_existing=True)
    )
    if locked is None:
        raise HTTPException(404, "Experience not found.")
    if locked.version != experience.version or locked.content_hash != experience.content_hash:
        raise HTTPException(409, "Experience changed before assessment could start.")

    snapshot = await load_assessment_snapshot(session, locked)
    result = evaluate_experience_quality(
        experience_version=snapshot["experience_version"],
        content_hash=snapshot["content_hash"],
        expected_outcome=snapshot["expected_outcome"],
        occurrences=snapshot["occurrences"],
        evidence=snapshot["evidence"],
    )
    values = {
        "organization_id": organization_id,
        "experience_id": locked.id,
        "experience_version": result["experience_version"],
        "content_hash": result["content_hash"],
        "occurrence_set_hash": result["occurrence_set_hash"],
        "assessment_schema_version": result["assessment_schema_version"],
        "scoring_policy_version": result["scoring_policy_version"],
        "assessment_type": result["assessment_type"],
        "assessment_hash": result["assessment_hash"],
        "score": result["score"],
        "dimension_scores_json": result["dimension_scores_json"],
        "signals_json": result["signals_json"],
        "evidence_snapshot_json": result["evidence_snapshot_json"],
        "integrity_status": result["integrity_status"],
        "assessed_by_type": "system",
        "assessed_by_id": ASSESSOR_ID,
    }
    statement = pg_insert(ExperienceAssessment).values(**values).on_conflict_do_nothing(
        constraint="uq_experience_assessments_target_policy"
    ).returning(ExperienceAssessment.id)
    await session.execute(statement)
    await session.commit()

    persisted = await session.scalar(
        select(ExperienceAssessment).where(
            ExperienceAssessment.organization_id == organization_id,
            ExperienceAssessment.experience_id == locked.id,
            ExperienceAssessment.experience_version == result["experience_version"],
            ExperienceAssessment.content_hash == result["content_hash"],
            ExperienceAssessment.occurrence_set_hash == result["occurrence_set_hash"],
            ExperienceAssessment.assessment_schema_version == result["assessment_schema_version"],
            ExperienceAssessment.scoring_policy_version == result["scoring_policy_version"],
        )
    )
    if persisted is None:
        raise RuntimeError("Assessment insert completed but the persisted row could not be read.")
    return persisted
