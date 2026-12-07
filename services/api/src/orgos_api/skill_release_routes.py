"""Skill Release creation and immutable artifact read APIs."""

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.services import require_organization
from orgos_api.skill_release_schemas import SkillReleaseCreate, SkillReleaseRead
from orgos_api.skill_release_service import (
    create_skill_release,
    get_skill_release,
    list_skill_releases,
)

router = APIRouter(tags=["capability-evolution"])


@router.post(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/releases"
    ),
    response_model=SkillReleaseRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_skill_release(
    organization_id: UUID,
    candidate_id: UUID,
    data: SkillReleaseCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_skill_release(session, organization_id, candidate_id, data)


@router.get(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/releases"
    ),
    response_model=list[SkillReleaseRead],
)
async def get_skill_release_history(
    organization_id: UUID,
    candidate_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await list_skill_releases(session, organization_id, candidate_id)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}",
    response_model=SkillReleaseRead,
)
async def get_skill_release_detail(
    organization_id: UUID,
    release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await get_skill_release(session, organization_id, release_id)
