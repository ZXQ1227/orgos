"""Append-only Skill Release governance and channel projections."""
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKeyConstraint,
    Identity,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from orgos_api.models import Base


class SkillReleaseGovernanceGrant(Base):
    """Explicit, named human permission for one Skill Release lifecycle action."""

    __tablename__ = "skill_release_governance_grants"
    __table_args__ = (
        CheckConstraint(
            "permission IN ('publish_skill_release', 'manage_skill_release_lifecycle', "
            "'revoke_skill_release')",
            name="ck_skill_release_governance_grants_permission",
        ),
        CheckConstraint(
            "(status = 'active' AND revoked_at IS NULL AND revoked_by_issuer IS NULL "
            "AND revoked_by_subject_id IS NULL) OR "
            "(status = 'revoked' AND revoked_at IS NOT NULL "
            "AND revoked_by_issuer IS NOT NULL AND revoked_by_subject_id IS NOT NULL)",
            name="ck_skill_release_governance_grants_revocation",
        ),
        CheckConstraint(
            "length(idempotency_key) BETWEEN 8 AND 160",
            name="ck_skill_release_governance_grants_idempotency",
        ),
        CheckConstraint(
            "length(trim(granted_by_issuer)) > 0 AND length(trim(granted_by_subject_id)) > 0 "
            "AND length(trim(grantee_issuer)) > 0 AND length(trim(grantee_subject_id)) > 0 "
            "AND (granted_by_issuer <> grantee_issuer OR granted_by_subject_id <> grantee_subject_id)",
            name="ck_skill_release_governance_grants_distinct_humans",
        ),
        ForeignKeyConstraint(
            ["release_id", "organization_id"],
            ["skill_releases.id", "skill_releases.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_release_governance_grants_release",
        ),
        ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE",
            name="fk_skill_release_governance_grants_org",
        ),
        UniqueConstraint(
            "organization_id", "idempotency_key",
            name="uq_skill_release_governance_grants_idempotency",
        ),
        Index(
            "ix_skill_release_governance_grants_active",
            "organization_id", "release_id", "permission", "grantee_issuer",
            "grantee_subject_id", "status",
        ),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    permission: Mapped[str] = mapped_column(String(48), nullable=False)
    grantee_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    grantee_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    granted_by_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    granted_by_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    status: Mapped[str] = mapped_column(String(16), default="active", server_default="active", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_by_issuer: Mapped[str | None] = mapped_column(String(120))
    revoked_by_subject_id: Mapped[str | None] = mapped_column(String(200))
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)


class SkillReleasePublicationApproval(Base):
    """Single-use human approval bound to an exact Release and channel version."""

    __tablename__ = "skill_release_publication_approvals"
    __table_args__ = (
        CheckConstraint("action IN ('publish', 'rollback')", name="ck_skill_release_approvals_action"),
        CheckConstraint("length(release_hash) = 64 AND length(idempotency_key) BETWEEN 8 AND 160",
                        name="ck_skill_release_approvals_hash_key"),
        CheckConstraint("length(request_hash) = 64", name="ck_skill_release_approvals_request_hash"),
        CheckConstraint(
            "(consumed_at IS NULL AND consumed_by_issuer IS NULL AND consumed_by_subject_id IS NULL) "
            "OR (consumed_at IS NOT NULL AND consumed_by_issuer IS NOT NULL "
            "AND consumed_by_subject_id IS NOT NULL "
            "AND length(trim(consumed_by_issuer)) > 0 "
            "AND length(trim(consumed_by_subject_id)) > 0)",
            name="ck_skill_release_approvals_consumption_identity",
        ),
        CheckConstraint("expires_at > created_at", name="ck_skill_release_approvals_expiry"),
        CheckConstraint(
            "(consumed_at IS NULL AND consumed_by_issuer IS NULL AND consumed_by_subject_id IS NULL "
            "AND invalidated_at IS NULL AND invalidated_by_issuer IS NULL "
            "AND invalidated_by_subject_id IS NULL AND invalidation_reason IS NULL) OR "
            "(consumed_at IS NOT NULL AND consumed_by_issuer IS NOT NULL "
            "AND consumed_by_subject_id IS NOT NULL AND invalidated_at IS NULL "
            "AND invalidated_by_issuer IS NULL AND invalidated_by_subject_id IS NULL "
            "AND invalidation_reason IS NULL) OR "
            "(consumed_at IS NULL AND consumed_by_issuer IS NULL AND consumed_by_subject_id IS NULL "
            "AND invalidated_at IS NOT NULL AND invalidated_by_issuer IS NOT NULL "
            "AND invalidated_by_subject_id IS NOT NULL AND length(trim(invalidated_by_issuer)) > 0 "
            "AND length(trim(invalidated_by_subject_id)) > 0 AND invalidation_reason IS NOT NULL "
            "AND length(trim(invalidation_reason)) > 0)",
            name="ck_skill_release_approvals_consumption_or_invalidation",
        ),
        ForeignKeyConstraint(
            ["release_id", "organization_id"],
            ["skill_releases.id", "skill_releases.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_approvals_release",
        ),
        ForeignKeyConstraint(
            ["target_release_id", "organization_id"],
            ["skill_releases.id", "skill_releases.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_approvals_target_release",
        ),
        ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE",
            name="fk_skill_release_approvals_org",
        ),
        UniqueConstraint("organization_id", "idempotency_key", name="uq_skill_release_approvals_idempotency"),
        UniqueConstraint("id", "organization_id", name="uq_skill_release_approvals_id_org"),
        Index("ix_skill_release_approvals_scope", "organization_id", "release_id", "action", "consumed_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    channel: Mapped[str] = mapped_column(
        String(40), nullable=False, default="stable", server_default="stable"
    )
    expected_channel_version: Mapped[int] = mapped_column(Integer, nullable=False)
    target_release_id: Mapped[UUID | None] = mapped_column(Uuid)
    reason: Mapped[str | None] = mapped_column(Text)
    approver_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    approver_subject_id: Mapped[str] = mapped_column(String(200), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    consumed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consumed_by_issuer: Mapped[str | None] = mapped_column(String(120))
    consumed_by_subject_id: Mapped[str | None] = mapped_column(String(200))
    invalidated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    invalidated_by_issuer: Mapped[str | None] = mapped_column(String(120))
    invalidated_by_subject_id: Mapped[str | None] = mapped_column(String(200))
    invalidation_reason: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class SkillReleaseChannel(Base):
    """Mutable, rebuildable pointer to the currently selected Release."""

    __tablename__ = "skill_release_channels"
    __table_args__ = (
        CheckConstraint("length(trim(channel)) BETWEEN 1 AND 40 AND version >= 0",
                        name="ck_skill_release_channels_name_version"),
        ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            ondelete="CASCADE",
            name="fk_skill_release_channels_skill",
        ),
        ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE",
            name="fk_skill_release_channels_org",
        ),
        ForeignKeyConstraint(
            ["current_release_id", "organization_id", "skill_id"],
            ["skill_releases.id", "skill_releases.organization_id", "skill_releases.skill_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_channels_current_release",
        ),
        UniqueConstraint("organization_id", "skill_id", "channel", name="uq_skill_release_channels_scope"),
        UniqueConstraint("id", "organization_id", name="uq_skill_release_channels_id_org"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    skill_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    channel: Mapped[str] = mapped_column(
        String(40), nullable=False, default="stable", server_default="stable"
    )
    current_release_id: Mapped[UUID | None] = mapped_column(Uuid)
    version: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class SkillReleaseLifecycleEvent(Base):
    """Append-only event log; never stores Skill content or secrets."""

    __tablename__ = "skill_release_lifecycle_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('publication_approved', 'published', 'deprecated', 'revoked', 'rollback')",
            name="ck_skill_release_lifecycle_events_type",
        ),
        CheckConstraint("resulting_channel_version >= expected_channel_version",
                        name="ck_skill_release_lifecycle_events_channel_version"),
        ForeignKeyConstraint(
            ["skill_id", "organization_id"],
            ["skills.id", "skills.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_lifecycle_events_skill",
        ),
        ForeignKeyConstraint(
            ["organization_id"], ["organizations.id"], ondelete="CASCADE",
            name="fk_skill_release_lifecycle_events_org",
        ),
        ForeignKeyConstraint(
            ["release_id", "organization_id", "skill_id"],
            ["skill_releases.id", "skill_releases.organization_id", "skill_releases.skill_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_lifecycle_events_release",
        ),
        ForeignKeyConstraint(
            ["previous_release_id", "organization_id", "skill_id"],
            ["skill_releases.id", "skill_releases.organization_id", "skill_releases.skill_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_lifecycle_events_previous_release",
        ),
        ForeignKeyConstraint(
            ["replacement_release_id", "organization_id", "skill_id"],
            ["skill_releases.id", "skill_releases.organization_id", "skill_releases.skill_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_lifecycle_events_replacement_release",
        ),
        ForeignKeyConstraint(
            ["approval_id", "organization_id"],
            ["skill_release_publication_approvals.id", "skill_release_publication_approvals.organization_id"],
            ondelete="RESTRICT",
            name="fk_skill_release_lifecycle_events_approval",
        ),
        UniqueConstraint(
            "organization_id", "idempotency_key",
            name="uq_skill_release_lifecycle_events_idempotency",
        ),
        Index("ix_skill_release_lifecycle_events_history", "organization_id", "release_id", "created_at"),
        Index("ix_skill_release_lifecycle_events_order", "organization_id", "release_id", "sequence_no"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    sequence_no: Mapped[int] = mapped_column(BigInteger, Identity(always=False), nullable=False)
    organization_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    skill_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    release_id: Mapped[UUID] = mapped_column(Uuid, nullable=False)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    from_state: Mapped[str | None] = mapped_column(String(24))
    to_state: Mapped[str] = mapped_column(String(24), nullable=False)
    release_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    previous_release_id: Mapped[UUID | None] = mapped_column(Uuid)
    replacement_release_id: Mapped[UUID | None] = mapped_column(Uuid)
    channel: Mapped[str] = mapped_column(
        String(40), nullable=False, default="stable", server_default="stable"
    )
    expected_channel_version: Mapped[int] = mapped_column(Integer, nullable=False)
    resulting_channel_version: Mapped[int] = mapped_column(Integer, nullable=False)
    actor_issuer: Mapped[str] = mapped_column(String(120), nullable=False)
    actor_subject_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text)
    approval_id: Mapped[UUID | None] = mapped_column(Uuid)
    idempotency_key: Mapped[str] = mapped_column(String(160), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
