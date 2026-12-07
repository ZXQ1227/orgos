from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.services import require_organization
from orgos_api.skill_release_schemas import SkillReleasePrepare, SkillReleaseRead
from orgos_api.skill_release_service import (
    get_skill_release,
    list_skill_releases,
    prepare_skill_release,
)

router = APIRouter(tags=["capability-evolution"])


@router.post(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/evaluations/{evaluation_id}/release/prepare"
    ),
    response_model=SkillReleaseRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_prepare_skill_release(
    organization_id: UUID,
    candidate_id: UUID,
    evaluation_id: UUID,
    data: SkillReleasePrepare,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await prepare_skill_release(
        session, organization_id, candidate_id, evaluation_id, data
    )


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
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await list_skill_releases(session, organization_id, candidate_id, limit)


@router.get(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/releases/{release_id}"
    ),
    response_model=SkillReleaseRead,
)
async def get_skill_release_metadata(
    organization_id: UUID,
    candidate_id: UUID,
    release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await get_skill_release(session, organization_id, candidate_id, release_id)


@router.get(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/"
        "{candidate_id}/releases/{release_id}/artifact"
    ),
    response_class=Response,
)
async def download_skill_release_artifact(
    organization_id: UUID,
    candidate_id: UUID,
    release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    release = await get_skill_release(session, organization_id, candidate_id, release_id)
    return Response(
        content=release.package_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="skill-{release.skill_id}-{release.release_version}.zip"'
            ),
            "ETag": f'"{release.package_hash}"',
            "X-Content-SHA256": release.package_hash,
            "Cache-Control": "private, no-store",
        },
    )
