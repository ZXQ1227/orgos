"""Human-authorized Skill Release grants, approvals and publication commands.

Publication updates only the versioned Channel projection and append-only lifecycle
history. Release package bytes, provenance and the prepared status remain immutable.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context
from orgos_api.candidate_evaluation_suite import digest
from orgos_api.candidate_review_models import SkillCandidateEvaluationReview
from orgos_api.models import AuditEvent
from orgos_api.skill_release_governance_models import (
    SkillReleaseChannel,
    SkillReleaseGovernanceGrant,
    SkillReleaseLifecycleEvent,
    SkillReleasePublicationApproval,
)
from orgos_api.skill_release_models import Skill, SkillRelease
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleaseGrantCreate,
    SkillReleasePublish,
)
from orgos_api.skill_release_service import verify_skill_release_integrity


def _human() -> tuple[str, str]:
    actor = current_actor_context.get() or {}
    if actor.get("actor_type", "human") != "human":
        raise HTTPException(403, "Skill Release governance is restricted to human principals.")
    issuer, subject = actor.get("iss", "orgos"), actor.get("sub", "")
    if not issuer or not subject:
        raise HTTPException(403, "A verified human principal is required.")
    return issuer, subject


def _actor_hash(issuer: str, subject: str) -> str:
    return sha256(f"{issuer}\0{subject}".encode()).hexdigest()


def _release_query(organization_id: UUID, release_id: UUID):
    return select(SkillRelease).where(
        SkillRelease.id == release_id,
        SkillRelease.organization_id == organization_id,
    )


async def _require_release(
    session: AsyncSession, organization_id: UUID, release_id: UUID
) -> SkillRelease:
    release = await session.scalar(_release_query(organization_id, release_id).with_for_update())
    if release is None:
        raise HTTPException(404, "Skill Release not found.")
    verify_skill_release_integrity(release)
    return release


async def _require_grant(
    session: AsyncSession,
    organization_id: UUID,
    release_id: UUID,
    permission: str,
    issuer: str,
    subject: str,
) -> SkillReleaseGovernanceGrant:
    grant = await session.scalar(
        select(SkillReleaseGovernanceGrant).where(
            SkillReleaseGovernanceGrant.organization_id == organization_id,
            SkillReleaseGovernanceGrant.release_id == release_id,
            SkillReleaseGovernanceGrant.permission == permission,
            SkillReleaseGovernanceGrant.grantee_issuer == issuer,
            SkillReleaseGovernanceGrant.grantee_subject_id == subject,
            SkillReleaseGovernanceGrant.status == "active",
        ).with_for_update()
    )
    if grant is None:
        raise HTTPException(403, f"An active {permission} grant is required for this Release.")
    return grant


async def create_release_grant(
    session: AsyncSession, organization_id: UUID, release_id: UUID, data: SkillReleaseGrantCreate
) -> SkillReleaseGovernanceGrant:
    issuer, subject = _human()
    release = await _require_release(session, organization_id, release_id)
    if release.status != "prepared":
        raise HTTPException(409, "Governance grants can only be issued for a prepared Release.")
    if (issuer, subject) == (data.grantee_issuer, data.grantee_subject_id):
        raise HTTPException(403, "A principal cannot grant itself Release authority.")
    existing = await session.scalar(
        select(SkillReleaseGovernanceGrant).where(
            SkillReleaseGovernanceGrant.organization_id == organization_id,
            SkillReleaseGovernanceGrant.idempotency_key == data.idempotency_key,
        )
    )
    if existing is not None:
        if (
            existing.release_id != release_id or existing.permission != data.permission
            or existing.grantee_issuer != data.grantee_issuer
            or existing.grantee_subject_id != data.grantee_subject_id
            or (existing.granted_by_issuer, existing.granted_by_subject_id) != (issuer, subject)
        ):
            raise HTTPException(409, "Grant idempotency key was reused with a different request.")
        return existing
    active = await session.scalar(
        select(SkillReleaseGovernanceGrant).where(
            SkillReleaseGovernanceGrant.organization_id == organization_id,
            SkillReleaseGovernanceGrant.release_id == release_id,
            SkillReleaseGovernanceGrant.permission == data.permission,
            SkillReleaseGovernanceGrant.grantee_issuer == data.grantee_issuer,
            SkillReleaseGovernanceGrant.grantee_subject_id == data.grantee_subject_id,
            SkillReleaseGovernanceGrant.status == "active",
        )
    )
    if active is not None:
        raise HTTPException(409, "An active grant already exists for this principal and permission.")
    grant = SkillReleaseGovernanceGrant(
        id=uuid4(), organization_id=organization_id, release_id=release_id,
        permission=data.permission, grantee_issuer=data.grantee_issuer,
        grantee_subject_id=data.grantee_subject_id, granted_by_issuer=issuer,
        granted_by_subject_id=subject, status="active", idempotency_key=data.idempotency_key,
    )
    session.add(grant)
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id=_actor_hash(issuer, subject),
        action="skill_release.governance_grant_created", aggregate_type="skill_release_governance_grant",
        aggregate_id=grant.id, payload={"release_id": str(release_id), "permission": data.permission,
        "grantee_issuer": data.grantee_issuer,
            "grantee_subject_hash": _actor_hash(data.grantee_issuer, data.grantee_subject_id),
        },
    ))
    await session.commit()
    await session.refresh(grant)
    return grant


async def revoke_release_grant(
    session: AsyncSession, organization_id: UUID, release_id: UUID, grant_id: UUID
) -> SkillReleaseGovernanceGrant:
    issuer, subject = _human()
    grant = await session.scalar(
        select(SkillReleaseGovernanceGrant).where(
            SkillReleaseGovernanceGrant.id == grant_id,
            SkillReleaseGovernanceGrant.organization_id == organization_id,
            SkillReleaseGovernanceGrant.release_id == release_id,
        ).with_for_update()
    )
    if grant is None:
        raise HTTPException(404, "Skill Release governance grant not found.")
    actor = current_actor_context.get() or {}
    is_grantor = (grant.granted_by_issuer, grant.granted_by_subject_id) == (issuer, subject)
    if (
        not is_grantor
        and "org.admin" not in actor.get("permissions", [])
        and "*" not in actor.get("permissions", [])
    ):
        raise HTTPException(403, "Only the grantor or an organization administrator may revoke this grant.")
    if grant.status == "revoked":
        return grant
    grant.status = "revoked"
    grant.revoked_at = datetime.now(UTC)
    grant.revoked_by_issuer = issuer
    grant.revoked_by_subject_id = subject
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id=_actor_hash(issuer, subject),
        action="skill_release.governance_grant_revoked", aggregate_type="skill_release_governance_grant",
        aggregate_id=grant.id, payload={"release_id": str(release_id), "permission": grant.permission},
    ))
    await session.commit()
    await session.refresh(grant)
    return grant


async def _ensure_channel(
    session: AsyncSession, organization_id: UUID, skill_id: UUID, channel: str
) -> SkillReleaseChannel:
    await session.execute(
        pg_insert(SkillReleaseChannel).values(
            id=uuid4(), organization_id=organization_id, skill_id=skill_id,
            channel=channel, current_release_id=None, version=0,
        ).on_conflict_do_nothing(
            index_elements=["organization_id", "skill_id", "channel"]
        )
    )
    row = await session.scalar(
        select(SkillReleaseChannel).where(
            SkillReleaseChannel.organization_id == organization_id,
            SkillReleaseChannel.skill_id == skill_id,
            SkillReleaseChannel.channel == channel,
        ).with_for_update()
    )
    if row is None:
        raise HTTPException(503, "Release Channel could not be initialized.")
    return row


async def approve_release_publication(
    session: AsyncSession, organization_id: UUID, release_id: UUID,
    data: SkillReleaseApprovalCreate,
) -> SkillReleasePublicationApproval:
    issuer, subject = _human()
    release = await _require_release(session, organization_id, release_id)
    request_hash = digest({
        "release_id": str(release_id), "release_hash": release.package_hash,
        "action": data.action, "channel": data.channel,
        "expected_channel_version": data.expected_channel_version,
        "reason": data.reason, "expires_in_seconds": data.expires_in_seconds,
        "approver_issuer": issuer, "approver_subject_id": subject,
    })
    existing = await session.scalar(
        select(SkillReleasePublicationApproval).where(
            SkillReleasePublicationApproval.organization_id == organization_id,
            SkillReleasePublicationApproval.idempotency_key == data.idempotency_key,
        )
    )
    if existing is not None:
        if (
            existing.release_id != release_id or existing.release_hash != release.package_hash
            or existing.action != data.action or existing.channel != data.channel
            or existing.expected_channel_version != data.expected_channel_version
            or existing.approver_issuer != issuer or existing.approver_subject_id != subject
            or existing.reason != data.reason or existing.request_hash != request_hash
        ):
            raise HTTPException(409, "Approval idempotency key was reused with a different request.")
        return existing

    if release.status != "prepared":
        raise HTTPException(409, "Only a prepared Release can be approved for publication.")
    review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.id == release.review_id,
            SkillCandidateEvaluationReview.organization_id == organization_id,
        )
    )
    if review is None:
        raise HTTPException(503, "Release review provenance is unavailable.")
    skill = await session.scalar(
        select(Skill).where(
            Skill.id == release.skill_id,
            Skill.organization_id == organization_id,
        )
    )
    if skill is None:
        raise HTTPException(503, "Skill ownership record is unavailable.")
    if (issuer, subject) in {
        (release.prepared_by_issuer, release.prepared_by_subject_id),
        (review.reviewer_issuer, review.reviewer_subject_id),
        (skill.owner_issuer, skill.owner_subject_id),
    }:
        raise HTTPException(403, "Preparer, Candidate reviewer or Skill owner cannot approve publication.")
    await _require_grant(
        session, organization_id, release_id, "publish_skill_release", issuer, subject
    )
    channel = await _ensure_channel(session, organization_id, release.skill_id, data.channel)
    if channel.version != data.expected_channel_version:
        raise HTTPException(409, "Release Channel version changed; refresh before approving.")
    approval = SkillReleasePublicationApproval(
        id=uuid4(), organization_id=organization_id, release_id=release_id,
        release_hash=release.package_hash, action="publish", channel=data.channel,
        expected_channel_version=data.expected_channel_version, target_release_id=None,
        reason=data.reason, approver_issuer=issuer, approver_subject_id=subject,
        expires_at=datetime.now(UTC) + timedelta(seconds=data.expires_in_seconds),
        idempotency_key=data.idempotency_key, request_hash=request_hash,
    )
    session.add(approval)
    event = SkillReleaseLifecycleEvent(
        id=uuid4(), organization_id=organization_id, skill_id=release.skill_id,
        release_id=release_id, event_type="publication_approved", from_state="prepared",
        to_state="prepared", release_hash=release.package_hash,
        channel=data.channel, expected_channel_version=channel.version,
        resulting_channel_version=channel.version, actor_issuer=issuer,
        actor_subject_hash=_actor_hash(issuer, subject), reason=data.reason,
        approval_id=approval.id, idempotency_key=f"approval:{approval.id}",
        request_hash=request_hash,
    )
    session.add(event)
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id=_actor_hash(issuer, subject),
        action="skill_release.publication_approved", aggregate_type="skill_release_publication_approval",
        aggregate_id=approval.id,
        payload={"release_id": str(release_id), "release_hash": release.package_hash,
        "channel": data.channel, "expected_channel_version": channel.version},
    ))
    await session.commit()
    await session.refresh(approval)
    return approval


async def publish_skill_release(
    session: AsyncSession, organization_id: UUID, release_id: UUID,
    data: SkillReleasePublish,
) -> tuple[SkillReleaseLifecycleEvent, SkillReleaseChannel]:
    issuer, subject = _human()
    request_hash = digest({
        "release_id": str(release_id), "approval_id": str(data.approval_id),
        "expected_channel_version": data.expected_channel_version,
        "publisher_issuer": issuer, "publisher_subject_id": subject,
    })
    release = await _require_release(session, organization_id, release_id)
    replay = await session.scalar(
        select(SkillReleaseLifecycleEvent).where(
            SkillReleaseLifecycleEvent.organization_id == organization_id,
            SkillReleaseLifecycleEvent.idempotency_key == data.idempotency_key,
        )
    )
    if replay is not None:
        if (
            replay.request_hash != request_hash
            or replay.event_type != "published"
            or replay.release_id != release_id
        ):
            raise HTTPException(409, "Publish idempotency key was reused with a different request.")
        channel = await session.scalar(
            select(SkillReleaseChannel).where(
                SkillReleaseChannel.organization_id == organization_id,
                SkillReleaseChannel.skill_id == replay.skill_id,
                SkillReleaseChannel.channel == replay.channel,
            )
        )
        if channel is None:
            raise HTTPException(503, "Published Channel projection is missing.")
        return replay, channel

    if release.status != "prepared":
        raise HTTPException(409, "Release is not in the prepared state.")
    await _require_grant(
        session, organization_id, release_id, "publish_skill_release", issuer, subject
    )
    approval = await session.scalar(
        select(SkillReleasePublicationApproval).where(
            SkillReleasePublicationApproval.id == data.approval_id,
            SkillReleasePublicationApproval.organization_id == organization_id,
            SkillReleasePublicationApproval.release_id == release_id,
            SkillReleasePublicationApproval.action == "publish",
        ).with_for_update()
    )
    if approval is None:
        raise HTTPException(404, "Publication approval not found.")
    skill = await session.scalar(
        select(Skill).where(
            Skill.id == release.skill_id,
            Skill.organization_id == organization_id,
        )
    )
    review = await session.scalar(
        select(SkillCandidateEvaluationReview).where(
            SkillCandidateEvaluationReview.id == release.review_id,
            SkillCandidateEvaluationReview.organization_id == organization_id,
        )
    )
    if skill is None or review is None:
        raise HTTPException(503, "Release ownership or review provenance is unavailable.")
    if (approval.approver_issuer, approval.approver_subject_id) in {
        (issuer, subject),
        (release.prepared_by_issuer, release.prepared_by_subject_id),
        (skill.owner_issuer, skill.owner_subject_id),
        (review.reviewer_issuer, review.reviewer_subject_id),
    }:
        raise HTTPException(
            403,
            "Publisher must be independent from approver, preparer, owner and Candidate reviewer.",
        )
    if approval.consumed_at is not None:
        raise HTTPException(409, "Publication approval has already been consumed.")
    if approval.expires_at <= datetime.now(UTC):
        raise HTTPException(409, "Publication approval has expired.")
    if approval.release_hash != release.package_hash:
        raise HTTPException(409, "Publication approval is not bound to this exact Release hash.")
    channel = await _ensure_channel(session, organization_id, release.skill_id, approval.channel)
    if (
        channel.version != data.expected_channel_version
        or channel.version != approval.expected_channel_version
    ):
        raise HTTPException(409, "Release Channel version changed after approval; obtain a new approval.")
    if channel.current_release_id == release.id:
        raise HTTPException(409, "This Release is already current on the requested Channel.")

    now = datetime.now(UTC)
    approval.consumed_at = now
    approval.consumed_by_issuer = issuer
    approval.consumed_by_subject_id = subject
    previous_release_id = channel.current_release_id
    event = SkillReleaseLifecycleEvent(
        id=uuid4(), organization_id=organization_id, skill_id=release.skill_id,
        release_id=release_id, event_type="published",
        from_state="prepared", to_state="published", release_hash=release.package_hash,
        previous_release_id=previous_release_id, channel=approval.channel,
        expected_channel_version=channel.version, resulting_channel_version=channel.version + 1,
        actor_issuer=issuer, actor_subject_hash=_actor_hash(issuer, subject),
        reason=approval.reason, approval_id=approval.id,
        idempotency_key=data.idempotency_key, request_hash=request_hash,
    )
    session.add(event)
    await session.flush()
    channel.current_release_id = release.id
    channel.version += 1
    channel.updated_at = now
    session.add(AuditEvent(
        organization_id=organization_id, actor_type="human", actor_id=_actor_hash(issuer, subject),
        action="skill_release.published", aggregate_type="skill_release",
        aggregate_id=release.id, payload={"skill_id": str(release.skill_id),
        "release_hash": release.package_hash, "channel": approval.channel,
        "channel_version": channel.version,
            "previous_release_id": str(previous_release_id) if previous_release_id else None,
        "approval_id": str(approval.id)},
    ))
    await session.commit()
    await session.refresh(channel)
    return event, channel


async def list_release_grants(
    session: AsyncSession, organization_id: UUID, release_id: UUID
) -> list[SkillReleaseGovernanceGrant]:
    await _require_release(session, organization_id, release_id)
    rows = await session.scalars(
        select(SkillReleaseGovernanceGrant).where(
            SkillReleaseGovernanceGrant.organization_id == organization_id,
            SkillReleaseGovernanceGrant.release_id == release_id,
        ).order_by(SkillReleaseGovernanceGrant.created_at.desc())
    )
    return list(rows.all())


async def list_release_lifecycle_events(
    session: AsyncSession, organization_id: UUID, release_id: UUID
) -> list[SkillReleaseLifecycleEvent]:
    await _require_release(session, organization_id, release_id)
    rows = await session.scalars(
        select(SkillReleaseLifecycleEvent).where(
            SkillReleaseLifecycleEvent.organization_id == organization_id,
            SkillReleaseLifecycleEvent.release_id == release_id,
        ).order_by(SkillReleaseLifecycleEvent.created_at.asc(), SkillReleaseLifecycleEvent.id.asc())
    )
    return list(rows.all())
