"""Governed preparation and integrity verification for immutable Skill Releases."""
from __future__ import annotations

from datetime import UTC, datetime
from hashlib import sha256
from io import BytesIO
from uuid import UUID, uuid4
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, require_current_agent_scope
from orgos_api.candidate_evaluation_suite import digest
from orgos_api.candidate_review_models import (
    SkillCandidateEvaluationReport,
    SkillCandidateEvaluationReview,
)
from orgos_api.experience_candidate import canonical_candidate_proposal_hash
from orgos_api.experience_candidate_service import _verify_candidate_source
from orgos_api.models import (
    AuditEvent,
    SkillCandidate,
    SkillCandidateEvaluation,
    SkillCandidateReviewGrant,
    SkillCandidateRevision,
)
from orgos_api.skill_release_models import Skill, SkillRelease
from orgos_api.skill_release_package import (
    PACKAGE_SCHEMA_VERSION,
    build_release_package,
    canonical_json,
    sha256_hex,
    validate_candidate_for_package,
)
from orgos_api.skill_release_schemas import SkillReleasePrepare


def _human_identity() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human" or actor.get("delegation") is not None:
        raise HTTPException(403, "Skill Release preparation is restricted to human principals.")
    issuer, subject = actor.get("iss", "orgos"), actor.get("sub", "")
    if not issuer or not subject:
        raise HTTPException(403, "A verified human principal is required.")
    return issuer, subject


def _actor_hash(issuer: str, subject: str) -> str:
    return sha256(f"{issuer}\0{subject}".encode()).hexdigest()


def verify_skill_release_integrity(release: SkillRelease) -> None:
    try:
        if len(release.package_bytes) != release.package_size:
            raise ValueError("Package size mismatch.")
        if sha256_hex(release.package_bytes) != release.package_hash:
            raise ValueError("Package hash mismatch.")
        manifest_text = canonical_json(release.manifest_json)
        if sha256_hex(manifest_text.encode("utf-8")) != release.manifest_hash:
            raise ValueError("Manifest hash mismatch.")
        if (
            not isinstance(release.attestation_json, dict)
            or digest(release.attestation_json) != release.attestation_hash
            or release.attestation_json.get("release_id") != str(release.id)
            or release.attestation_json.get("package_hash") != release.package_hash
            or release.attestation_json.get("manifest_hash") != release.manifest_hash
        ):
            raise ValueError("Package attestation mismatch.")
        expected_bindings = {
            "skill_id": str(release.skill_id),
            "release_id": str(release.id),
            "release_version": release.release_version,
            "organization_id": str(release.organization_id),
            "candidate": {
                "id": str(release.candidate_id),
                "revision_id": str(release.revision_id),
                "revision": release.candidate_revision,
                "content_hash": release.candidate_content_hash,
            },
            "evaluation": {
                "id": str(release.evaluation_id),
                "result_hash": release.evaluation_result_hash,
            },
            "report": {"id": str(release.report_id), "report_hash": release.report_hash},
            "approval": {
                "review_id": str(release.review_id),
                "decision": "approved_for_release",
            },
        }
        if not isinstance(release.manifest_json, dict):
            raise ValueError("Manifest must be an object.")
        for key, expected in expected_bindings.items():
            actual = release.manifest_json.get(key)
            if isinstance(expected, dict):
                if not isinstance(actual, dict) or any(
                    actual.get(field) != value for field, value in expected.items()
                ):
                    raise ValueError(f"Manifest {key} binding mismatch.")
            elif actual != expected:
                raise ValueError(f"Manifest {key} binding mismatch.")
        with ZipFile(BytesIO(release.package_bytes), "r") as archive:
            if sorted(archive.namelist()) != ["SKILL.md", "manifest.json"]:
                raise ValueError("Unexpected package entry set.")
            if archive.testzip() is not None:
                raise ValueError("Package CRC verification failed.")
            if archive.read("manifest.json").decode("utf-8") != manifest_text:
                raise ValueError("Embedded manifest does not match persisted manifest.")
            if not archive.read("SKILL.md").strip():
                raise ValueError("Skill document is empty.")
    except (BadZipFile, UnicodeDecodeError, KeyError, OSError, ValueError) as exc:
        raise HTTPException(503, "Persisted Skill Release artifact integrity verification failed.") from exc


async def prepare_skill_release(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    data: SkillReleasePrepare,
) -> SkillRelease:
    issuer, subject = _human_identity()
    evaluation = await session.scalar(
        select(SkillCandidateEvaluation).where(
            SkillCandidateEvaluation.id == evaluation_id,
            SkillCandidateEvaluation.organization_id == organization_id,
            SkillCandidateEvaluation.candidate_id == candidate_id,
        ).with_for_update()
    )
    if evaluation is None:
        raise HTTPException(404, "Skill Candidate Evaluation not found.")
    candidate = await session.scalar(
        select(SkillCandidate).where(
            SkillCandidate.id == candidate_id,
            SkillCandidate.organization_id == organization_id,
        ).with_for_update()
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    if (issuer, subject) != (
        candidate.created_by_issuer,
        candidate.created_by_subject_id,
    ) or candidate.created_by_actor_type != "human":
        raise HTTPException(403, "Only the human Candidate creator may prepare its Release package.")
    if candidate.status != "approved_for_evaluation":
        raise HTTPException(409, "Candidate is not in an eligible governed state.")
    if evaluation.status != "passed":
        raise HTTPException(409, "Only a passed Evaluation can enter Skill Release preparation.")
    if (
        data.expected_revision != evaluation.candidate_revision
        or candidate.current_revision != evaluation.candidate_revision
    ):
        raise HTTPException(409, "Candidate revision has advanced or does not match the Evaluation.")
    request_hash = digest({
        "candidate_id": str(candidate_id),
        "evaluation_id": str(evaluation_id),
        "expected_revision": data.expected_revision,
        "expected_report_hash": data.expected_report_hash,
        "preparer_issuer": issuer,
        "preparer_subject_id": subject,
    })

    existing = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.evaluation_id == evaluation_id,
        )
    )
    if existing is not None:
        if (
            existing.idempotency_key != data.idempotency_key
            or existing.request_hash != request_hash
        ):
            raise HTTPException(409, "This Evaluation already has a prepared Skill Release.")
        verify_skill_release_integrity(existing)
        return existing

    replay = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.candidate_id == candidate_id,
            SkillRelease.idempotency_key == data.idempotency_key,
        )
    )
    if replay is not None:
        if replay.request_hash != request_hash or replay.evaluation_id != evaluation_id:
            raise HTTPException(409, "Idempotency key was reused with a different Release request.")
        verify_skill_release_integrity(replay)
        return replay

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
        raise HTTPException(409, "Candidate revision content integrity verification failed.")
    if evaluation.result_json is None or digest(evaluation.result_json) != evaluation.result_hash:
        raise HTTPException(409, "Evaluation result integrity verification failed.")

    report = await session.scalar(
        select(SkillCandidateEvaluationReport).where(
            SkillCandidateEvaluationReport.organization_id == organization_id,
            SkillCandidateEvaluationReport.candidate_id == candidate_id,
            SkillCandidateEvaluationReport.evaluation_id == evaluation_id,
            SkillCandidateEvaluationReport.report_hash == data.expected_report_hash,
        )
    )
    if (
        report is None
        or report.revision_id != revision.id
        or report.candidate_content_hash != revision.content_hash
        or report.evaluation_result_hash != evaluation.result_hash
        or digest(report.report_json) != report.report_hash
    ):
        raise HTTPException(409, "Evaluation Report is missing, stale or has failed integrity verification.")
    review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.organization_id == organization_id,
            SkillCandidateEvaluationReview.candidate_id == candidate_id,
            SkillCandidateEvaluationReview.evaluation_id == evaluation_id,
        )
    )
    if (
        review is None
        or review.decision != "approved_for_release"
        or review.report_id != report.id
        or review.report_hash != report.report_hash
        or review.revision_id != revision.id
        or review.candidate_revision != revision.revision
        or review.candidate_content_hash != revision.content_hash
        or (review.owner_issuer, review.owner_subject_id)
        != (candidate.owner_issuer, candidate.owner_subject_id)
        or (review.reviewer_issuer, review.reviewer_subject_id)
        == (revision.created_by_issuer, revision.created_by_subject_id)
    ):
        raise HTTPException(409, "A valid, independent human approval for this exact revision is required.")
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
        raise HTTPException(409, "The approving reviewer's explicit grant is no longer active.")

    try:
        await _verify_candidate_source(session, candidate)
    except HTTPException as exc:
        if exc.status_code >= 500:
            raise HTTPException(503, "Candidate source verification is temporarily unavailable.") from exc
        raise HTTPException(409, "Candidate source provenance is no longer eligible for Release.") from exc

    try:
        validate_candidate_for_package(revision.proposal_json)
    except ValueError as exc:
        raise HTTPException(422, "Candidate content is not valid for Skill package schema v1.") from exc

    skill = await session.scalar(
        select(Skill).where(
            Skill.organization_id == organization_id,
            Skill.candidate_id == candidate_id,
        ).with_for_update()
    )
    if skill is None:
        skill = Skill(
            id=uuid4(),
            organization_id=organization_id,
            candidate_id=candidate_id,
            owner_issuer=candidate.owner_issuer,
            owner_subject_id=candidate.owner_subject_id,
            created_by_issuer=issuer,
            created_by_subject_id=subject,
        )
        session.add(skill)
        await session.flush()
    elif (skill.owner_issuer, skill.owner_subject_id) != (
        candidate.owner_issuer,
        candidate.owner_subject_id,
    ):
        raise HTTPException(409, "Persisted Skill owner does not match Candidate ownership.")

    release_id = uuid4()
    release_version = f"1.{revision.revision - 1}.0"
    prepared_at = datetime.now(UTC)
    try:
        manifest, manifest_hash, package_bytes, package_hash = build_release_package(
            proposal=revision.proposal_json,
            skill_id=skill.id,
            release_id=release_id,
            release_version=release_version,
            organization_id=organization_id,
            candidate_id=candidate_id,
            revision_id=revision.id,
            candidate_revision=revision.revision,
            candidate_content_hash=revision.content_hash,
            evaluation_id=evaluation.id,
            evaluation_result_hash=evaluation.result_hash,
            suite_version=evaluation.suite_version,
            suite_hash=evaluation.suite_hash,
            fixture_set_hash=evaluation.fixture_set_hash,
            report_id=report.id,
            report_hash=report.report_hash,
            review_id=review.id,
            reviewer_issuer=review.reviewer_issuer,
            reviewer_subject_id=review.reviewer_subject_id,
            prepared_by_issuer=issuer,
            prepared_by_subject_id=subject,
            prepared_at=prepared_at,
        )
    except ValueError as exc:
        raise HTTPException(
            422, "Candidate cannot be packaged under Skill package schema v1."
        ) from exc
    audit_event_id = uuid4()
    attestation = {
        "schema_version": 1,
        "method": "orgos.audit-bound-digest.v1",
        "algorithm": "sha256",
        "release_id": str(release_id),
        "package_hash": package_hash,
        "manifest_hash": manifest_hash,
        "prepared_by": {"issuer": issuer, "subject_id": subject},
        "prepared_at": prepared_at.isoformat(),
        "audit_event_id": str(audit_event_id),
    }
    attestation_hash = digest(attestation)
    release = SkillRelease(
        id=release_id,
        organization_id=organization_id,
        skill_id=skill.id,
        candidate_id=candidate_id,
        revision_id=revision.id,
        candidate_revision=revision.revision,
        evaluation_id=evaluation.id,
        report_id=report.id,
        review_id=review.id,
        release_version=release_version,
        status="prepared",
        manifest_schema_version=PACKAGE_SCHEMA_VERSION,
        manifest_json=manifest,
        manifest_hash=manifest_hash,
        package_hash=package_hash,
        attestation_json=attestation,
        attestation_hash=attestation_hash,
        package_bytes=package_bytes,
        package_size=len(package_bytes),
        idempotency_key=data.idempotency_key,
        request_hash=request_hash,
        candidate_content_hash=revision.content_hash,
        evaluation_result_hash=evaluation.result_hash,
        report_hash=report.report_hash,
        prepared_by_issuer=issuer,
        prepared_by_subject_id=subject,
    )
    session.add(release)
    session.add(AuditEvent(
        id=audit_event_id,
        organization_id=organization_id,
        actor_type="human",
        actor_id=_actor_hash(issuer, subject),
        action="skill_release.prepared",
        aggregate_type="skill_release",
        aggregate_id=release.id,
        payload={
            "skill_id": str(skill.id),
            "candidate_id": str(candidate_id),
            "candidate_revision": revision.revision,
            "evaluation_id": str(evaluation_id),
            "release_version": release_version,
            "package_hash": package_hash,
            "manifest_hash": manifest_hash,
            "attestation_hash": attestation_hash,
            "package_size": len(package_bytes),
            "status": "prepared",
        },
    ))
    await session.commit()
    await session.refresh(release)
    verify_skill_release_integrity(release)
    return release


async def get_skill_release(
    session: AsyncSession, organization_id: UUID, candidate_id: UUID, release_id: UUID
) -> SkillRelease:
    release = await session.scalar(
        select(SkillRelease).where(
            SkillRelease.id == release_id,
            SkillRelease.organization_id == organization_id,
            SkillRelease.candidate_id == candidate_id,
        )
    )
    if release is None:
        raise HTTPException(404, "Skill Release not found.")
    from orgos_api.candidate_evaluation_service import get_candidate_evaluation

    await get_candidate_evaluation(
        session, organization_id, candidate_id, release.evaluation_id
    )
    verify_skill_release_integrity(release)
    return release


async def list_skill_releases(
    session: AsyncSession,
    organization_id: UUID,
    candidate_id: UUID,
    limit: int = 50,
) -> list[SkillRelease]:
    from orgos_api.candidate_evaluation_service import _visible_candidate_query

    candidate = await session.scalar(
        _visible_candidate_query(organization_id, candidate_id)
    )
    if candidate is None:
        raise HTTPException(404, "Skill Candidate not found.")
    require_current_agent_scope(str(candidate.source_agent_id))
    rows = await session.scalars(
        select(SkillRelease)
        .where(
            SkillRelease.organization_id == organization_id,
            SkillRelease.candidate_id == candidate_id,
        )
        .order_by(
            SkillRelease.candidate_revision.desc(),
            SkillRelease.created_at.desc(),
        )
        .limit(max(1, min(limit, 100)))
    )
    releases = list(rows.all())
    for release in releases:
        verify_skill_release_integrity(release)
    return releases
