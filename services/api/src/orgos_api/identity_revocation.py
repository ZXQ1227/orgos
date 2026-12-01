"""Authoritative database-backed identity revocation checks."""
import hashlib
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.models import IdentityRevocation


def identifier_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def assert_identity_active(
    actor: dict[str, Any],
    session: AsyncSession,
    organization_id: UUID | None = None,
) -> None:
    """Reject revoked subjects, service principals, sessions, and token IDs.

    Missing jti/sid claims prevent credential/session-specific revocation for that
    token. Subject-wide revocation remains available; issuers should provide both.
    """
    issuer = actor.get("iss", "orgos")
    subject = actor.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(401, "Identity subject is invalid.")

    conditions = [
        and_(
            IdentityRevocation.revocation_type == "subject",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash.is_(None),
        )
    ]
    if actor.get("actor_type") == "service":
        conditions.append(and_(
            IdentityRevocation.revocation_type == "service_principal",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash.is_(None),
        ))
    sid = actor.get("sid")
    if isinstance(sid, str) and sid:
        conditions.append(and_(
            IdentityRevocation.revocation_type == "session",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash == identifier_digest(sid),
        ))
    jti = actor.get("jti")
    if isinstance(jti, str) and jti:
        conditions.append(and_(
            IdentityRevocation.revocation_type == "token",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash == identifier_digest(jti),
        ))

    scope_filter = (
        IdentityRevocation.organization_id.is_(None)
        if organization_id is None
        else or_(
            IdentityRevocation.organization_id.is_(None),
            IdentityRevocation.organization_id == organization_id,
        )
    )
    revoked = await session.scalar(
        select(IdentityRevocation.id).where(
            IdentityRevocation.issuer == issuer,
            or_(*conditions),
            scope_filter,
        ).limit(1)
    )
    if revoked is not None:
        raise HTTPException(401, "Identity has been revoked.")


async def revoke_identity(
    session: AsyncSession,
    *,
    revocation_type: str,
    issuer: str,
    subject_id: str,
    identifier: str | None,
    organization_id: UUID | None,
    request_key: str,
    actor_type: str,
    actor_id: str,
    reason: str,
) -> IdentityRevocation:
    digest = identifier_digest(identifier) if identifier is not None else None
    existing = await session.scalar(
        select(IdentityRevocation).where(IdentityRevocation.request_key == request_key)
    )
    if existing is not None:
        same_target = (
            existing.revocation_type == revocation_type
            and existing.issuer == issuer
            and existing.subject_id == subject_id
            and existing.identifier_hash == digest
            and existing.organization_id == organization_id
        )
        if not same_target:
            raise HTTPException(409, "Revocation request key was already used for another target.")
        return existing

    record = IdentityRevocation(
        revocation_type=revocation_type,
        issuer=issuer,
        subject_id=subject_id,
        identifier_hash=digest,
        organization_id=organization_id,
        request_key=request_key,
        revoked_by_type=actor_type,
        revoked_by=actor_id,
        reason=reason,
    )
    session.add(record)
    try:
        await session.flush()
    except IntegrityError:
        # Concurrent duplicate request keys race at the unique constraint.
        await session.rollback()
        existing = await session.scalar(
            select(IdentityRevocation).where(IdentityRevocation.request_key == request_key)
        )
        if existing is None:
            raise
        same_target = (
            existing.revocation_type == revocation_type
            and existing.issuer == issuer
            and existing.subject_id == subject_id
            and existing.identifier_hash == digest
            and existing.organization_id == organization_id
        )
        if not same_target:
            raise HTTPException(409, "Revocation request key was already used for another target.") from None
        return existing
    return record
