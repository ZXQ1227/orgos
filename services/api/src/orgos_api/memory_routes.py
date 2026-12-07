from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.memory_schemas import (
    MemoryCreate, MemoryGrantCreate, MemoryLifecycleMutation,
    MemoryRead, MemorySearchResponse,
)
from orgos_api.memory_service import (
    create_memory, create_memory_grant, mutate_memory, search_memories,
)
from orgos_api.services import require_organization

router = APIRouter(tags=["memory"])


@router.post("/api/v1/organizations/{organization_id}/memories", response_model=MemoryRead, status_code=201)
async def post_memory(organization_id: UUID, data: MemoryCreate, session: AsyncSession = Depends(get_session)):
    await require_organization(session, organization_id)
    return await create_memory(session, organization_id, data)


@router.get("/api/v1/organizations/{organization_id}/memories", response_model=MemorySearchResponse)
async def get_memories(
    organization_id: UUID,
    query: str = Query(default="", max_length=500),
    agent_id: UUID | None = None,
    task_id: UUID | None = None,
    limit: int = Query(default=20, ge=1, le=50),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    rows, total = await search_memories(
        session, organization_id, query=query, agent_id=agent_id, task_id=task_id, limit=limit
    )
    items = []
    for item, score in rows:
        payload = MemoryRead.model_validate(item).model_dump()
        payload["relevance_score"] = score
        items.append(MemoryRead.model_validate(payload))
    return {"items": items, "total": total}


@router.post(
    "/api/v1/organizations/{organization_id}/memories/{memory_id}/archive",
    response_model=MemoryRead,
)
async def post_memory_archive(
    organization_id: UUID, memory_id: UUID, data: MemoryLifecycleMutation,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await mutate_memory(
        session, organization_id, memory_id, data.expected_version, data.reason, "archived"
    )


@router.post(
    "/api/v1/organizations/{organization_id}/memories/{memory_id}/revoke",
    response_model=MemoryRead,
)
async def post_memory_revoke(
    organization_id: UUID, memory_id: UUID, data: MemoryLifecycleMutation,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await mutate_memory(
        session, organization_id, memory_id, data.expected_version, data.reason, "revoked"
    )


@router.post(
    "/api/v1/organizations/{organization_id}/memories/{memory_id}/grants",
    status_code=201,
)
async def post_memory_grant(
    organization_id: UUID, memory_id: UUID, data: MemoryGrantCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    grant = await create_memory_grant(session, organization_id, memory_id, data)
    return {
        "id": grant.id, "memory_id": grant.memory_id,
        "grantee_agent_id": grant.grantee_agent_id,
        "grantee_issuer": grant.grantee_issuer,
        "grantee_subject_id": grant.grantee_subject_id,
        "expires_at": grant.expires_at, "revoked_at": grant.revoked_at,
    }
