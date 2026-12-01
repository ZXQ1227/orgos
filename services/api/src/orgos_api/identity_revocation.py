"""Authoritative database-backed identity revocation checks."""
import hashlib
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.models import IdentityRevocation


def identifier_digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


async def assert_identity_active(\n    actor: dict[str, Any], session: AsyncSession, organization_id=None\n) -> None:
    """Reject revoked subjects, service principals, sessions, and token IDs.

    Missing jti/sid claims mean token/session-specific revocation is unavailable for
    that credential; subject-wide revocation remains enforceable. Issuers should
    provide stable jti and sid claims to enable the narrower revocation scopes.
    """
    issuer = actor.get("iss", "orgos")
    subject = actor.get("sub")
    if not isinstance(subject, str) or not subject:
        raise HTTPException(401, "Identity subject is invalid.")

    conditions = [
        (
            IdentityRevocation.revocation_type == "subject",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash.is_(None),
        )
    ]
    if actor.get("actor_type") == "service":
        conditions.append((
            IdentityRevocation.revocation_type == "service_principal",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash.is_(None),
        ))
    sid = actor.get("sid")
    if isinstance(sid, str) and sid:
        conditions.append((
            IdentityRevocation.revocation_type == "session",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash == identifier_digest(sid),
        ))
    jti = actor.get("jti")
    if isinstance(jti, str) and jti:
        conditions.append((
            IdentityRevocation.revocation_type == "token",
            IdentityRevocation.subject_id == subject,
            IdentityRevocation.identifier_hash == identifier_digest(jti),
        ))

    from sqlalchemy import and_, or_

    revoked = await session.scalar(
        select(IdentityRevocation.id).where(
            IdentityRevocation.issuer == issuer,
            or_(*(and_(*condition) for condition in conditions)),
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
    organization_id,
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
    await session.flush()
    return record
