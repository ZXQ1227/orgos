from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.api_authorization import current_actor_context, current_actor_identity
from orgos_api.approval_auth import require_scoped_permission
from orgos_api.dependencies import get_session
from orgos_api.identity_revocation import revoke_identity
from orgos_api.models import AuditEvent
from orgos_api.services import require_organization

router = APIRouter(
    prefix="/api/v1/organizations/{organization_id}/identity-revocations",
    tags=["identity-security"],
)


class IdentityRevocationCreate(BaseModel):
    revocation_type: Literal["subject", "session", "token", "service_principal"]
    subject_id: str = Field(min_length=1, max_length=200)
    issuer: str = Field(default="orgos", min_length=1, max_length=160)
    identifier: str | None = Field(default=None, min_length=1, max_length=300)
    request_key: str = Field(min_length=8, max_length=160)
    reason: str = Field(min_length=3, max_length=2000)


class IdentityRevocationRead(BaseModel):
    id: UUID
    organization_id: UUID | None
    revocation_type: str
    subject_id: str
    revoked_by: str
    revoked_by_type: str
    revoked_at: str


@router.post("", response_model=IdentityRevocationRead, status_code=201)
async def create_identity_revocation(
    organization_id: UUID,
    data: IdentityRevocationCreate,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await require_organization(session, organization_id)
    actor = current_actor_context.get()
    if actor is None:
        raise HTTPException(401, "Verified actor context is required.")
    require_scoped_permission(actor, str(organization_id), "identity.revoke")

    if data.revocation_type in {"session", "token"} and not data.identifier:
        raise HTTPException(422, "Session and token revocation require a stable sid or jti identifier.")
    if data.revocation_type in {"subject", "service_principal"} and data.identifier is not None:
        raise HTTPException(422, "Subject and service-principal revocation must not include an identifier.")

    actor_type, actor_id = current_actor_identity()
    record = await revoke_identity(
        session,
        revocation_type=data.revocation_type,
        issuer=data.issuer,
        subject_id=data.subject_id,
        identifier=data.identifier,
        organization_id=organization_id,
        request_key=data.request_key,
        actor_type=actor_type,
        actor_id=actor_id,
        reason=data.reason,
    )
    session.add(AuditEvent(
        organization_id=organization_id,
        actor_type=actor_type,
        actor_id=actor_id,
        action="identity.revoked",
        aggregate_type="identity",
        aggregate_id=record.id,
        payload={
            "revocation_type": record.revocation_type,
            "subject_id": record.subject_id,
            "issuer": record.issuer,
            "request_key": record.request_key,
            "reason": record.reason,
        },
    ))
    await session.commit()
    await session.refresh(record)
    return {
        "id": record.id,
        "organization_id": organization_id,
        "revocation_type": record.revocation_type,
        "subject_id": record.subject_id,
        "revoked_by": record.revoked_by,
        "revoked_by_type": record.revoked_by_type,
        "revoked_at": record.revoked_at.isoformat(),
    }


global_router = APIRouter(
    prefix="/api/v1/identity-revocations",
    tags=["identity-security"],
)


@global_router.post("", response_model=IdentityRevocationRead, status_code=201)
async def create_global_identity_revocation(
    data: IdentityRevocationCreate,
    session: AsyncSession = Depends(get_session),
) -> dict:
    actor = current_actor_context.get()
    if actor is None:
        raise HTTPException(401, "Verified actor context is required.")
    permissions = actor.get("permissions", [])
    if (
        "identity.revoke.global" not in permissions
        and "org.admin" not in permissions
        and "*" not in permissions
    ):
        raise HTTPException(403, "Actor lacks identity.revoke.global permission.")

    if data.revocation_type in {"session", "token"} and not data.identifier:
        raise HTTPException(422, "Session and token revocation require a stable sid or jti identifier.")
    if data.revocation_type in {"subject", "service_principal"} and data.identifier is not None:
        raise HTTPException(422, "Subject and service-principal revocation must not include an identifier.")

    actor_type, actor_id = current_actor_identity()
    record = await revoke_identity(
        session,
        revocation_type=data.revocation_type,
        issuer=data.issuer,
        subject_id=data.subject_id,
        identifier=data.identifier,
        organization_id=None,
        request_key=data.request_key,
        actor_type=actor_type,
        actor_id=actor_id,
        reason=data.reason,
    )
    # The revocation row itself is the durable global audit record because
    # AuditEvent is intentionally tenant-owned and requires an organization.
    await session.commit()
    await session.refresh(record)
    return {
        "id": record.id,
        "organization_id": None,
        "revocation_type": record.revocation_type,
        "subject_id": record.subject_id,
        "revoked_by": record.revoked_by,
        "revoked_by_type": record.revoked_by_type,
        "revoked_at": record.revoked_at.isoformat(),
    }
