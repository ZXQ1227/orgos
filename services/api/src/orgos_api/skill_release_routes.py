from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.dependencies import get_session
from orgos_api.evolution_autopilot import (
    get_capabilities_evolution_summary,
    one_click_enable_skill_candidate,
)
from orgos_api.services import require_organization
from orgos_api.skill_release_governance_models import SkillReleaseChannel
from orgos_api.skill_release_governance_service import (
    approve_release_publication,
    create_release_grant,
    deprecate_skill_release,
    get_release_lifecycle_state,
    list_release_grants,
    list_release_lifecycle_events,
    publish_skill_release,
    revoke_release_grant,
    revoke_skill_release,
)
from orgos_api.skill_release_schemas import (
    SkillReleaseApprovalCreate,
    SkillReleaseApprovalRead,
    SkillReleaseChannelRead,
    SkillReleaseGrantCreate,
    SkillReleaseGrantRead,
    SkillReleaseLifecycleCommand,
    SkillReleaseLifecycleCommandResult,
    SkillReleaseLifecycleEventRead,
    SkillReleasePrepare,
    SkillReleasePublish,
    SkillReleasePublishResult,
    SkillReleaseRead,
)
from orgos_api.skill_release_service import (
    get_skill_release,
    list_skill_releases,
    prepare_skill_release,
)

router = APIRouter(tags=["capability-evolution"])


class OneClickEnableRequest(BaseModel):
    channel: str = Field(
        default="stable",
        min_length=1,
        max_length=40,
        pattern=r"^[a-zA-Z0-9][a-zA-Z0-9._-]*$",
    )
    comment: str | None = Field(default=None, max_length=2000)


@router.get("/api/v1/organizations/{organization_id}/capabilities/summary")
async def get_capabilities_summary(
    organization_id: UUID,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await require_organization(session, organization_id)
    return await get_capabilities_evolution_summary(session, organization_id)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/one-click-enable"
)
async def post_one_click_enable_candidate(
    organization_id: UUID,
    candidate_id: UUID,
    data: OneClickEnableRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await require_organization(session, organization_id)
    req = data or OneClickEnableRequest()
    return await one_click_enable_skill_candidate(
        session,
        organization_id,
        candidate_id,
        channel=req.channel,
        comment=req.comment,
    )


@router.post(
    (
        "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/"
        "evaluations/{evaluation_id}/release/prepare"
    ),
    response_model=SkillReleaseRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_prepare_skill_release(
    organization_id: UUID, candidate_id: UUID, evaluation_id: UUID,
    data: SkillReleasePrepare, session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await prepare_skill_release(session, organization_id, candidate_id, evaluation_id, data)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/releases",
    response_model=list[SkillReleaseRead],
)
async def get_skill_release_history(
    organization_id: UUID, candidate_id: UUID,
    limit: int = Query(default=50, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    releases = await list_skill_releases(session, organization_id, candidate_id, limit)
    result = []
    for release in releases:
        state = await get_release_lifecycle_state(session, organization_id, release.id)
        result.append(SkillReleaseRead.model_validate(release).model_copy(update={"lifecycle_state": state}))
    return result


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/releases/{release_id}",
    response_model=SkillReleaseRead,
)
async def get_skill_release_metadata(
    organization_id: UUID, candidate_id: UUID, release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    release = await get_skill_release(session, organization_id, candidate_id, release_id)
    state = await get_release_lifecycle_state(session, organization_id, release_id)
    return SkillReleaseRead.model_validate(release).model_copy(update={"lifecycle_state": state})


@router.get(
    "/api/v1/organizations/{organization_id}/skill-candidates/{candidate_id}/releases/{release_id}/artifact",
)
async def download_skill_release_artifact(
    organization_id: UUID, candidate_id: UUID, release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    from fastapi import Response
    await require_organization(session, organization_id)
    release = await get_skill_release(session, organization_id, candidate_id, release_id)
    return Response(
        content=release.package_bytes, media_type="application/zip",
        headers={
            "Content-Disposition": (
                f'attachment; filename="skill-{release.skill_id}-{release.release_version}.zip"'
            ),
            "ETag": f'"{release.package_hash}"',
            "X-Content-SHA256": release.package_hash,
            "Cache-Control": "private, no-store",
        },
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants",
    response_model=SkillReleaseGrantRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_skill_release_grant(
    organization_id: UUID, release_id: UUID, data: SkillReleaseGrantCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await create_release_grant(session, organization_id, release_id, data)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants",
    response_model=list[SkillReleaseGrantRead],
)
async def get_skill_release_grants(
    organization_id: UUID, release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await list_release_grants(session, organization_id, release_id)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/governance/grants/{grant_id}/revoke",
    response_model=SkillReleaseGrantRead,
)
async def post_revoke_skill_release_grant(
    organization_id: UUID, release_id: UUID, grant_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await revoke_release_grant(session, organization_id, release_id, grant_id)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/publication-approvals",
    response_model=SkillReleaseApprovalRead,
    status_code=status.HTTP_201_CREATED,
)
async def post_skill_release_publication_approval(
    organization_id: UUID, release_id: UUID, data: SkillReleaseApprovalCreate,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await approve_release_publication(session, organization_id, release_id, data)


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/publish",
    response_model=SkillReleasePublishResult,
)
async def post_publish_skill_release(
    organization_id: UUID, release_id: UUID, data: SkillReleasePublish,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    event, channel = await publish_skill_release(session, organization_id, release_id, data)
    current_state = (
        await get_release_lifecycle_state(session, organization_id, channel.current_release_id)
        if channel.current_release_id is not None
        else None
    )
    return SkillReleasePublishResult(
        event_id=event.id, release_id=event.release_id, release_hash=event.release_hash,
        event_type="published",
        channel=SkillReleaseChannelRead.model_validate(channel).model_copy(
            update={"current_release_lifecycle_state": current_state}
        ),
        approval_id=event.approval_id,
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/deprecate",
    response_model=SkillReleaseLifecycleCommandResult,
)
async def post_deprecate_skill_release(
    organization_id: UUID, release_id: UUID, data: SkillReleaseLifecycleCommand,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    event, channels = await deprecate_skill_release(session, organization_id, release_id, data)
    return SkillReleaseLifecycleCommandResult(
        event_id=event.id, release_id=release_id,
        lifecycle_state="deprecated", affected_channels=channels,
    )


@router.post(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/revoke",
    response_model=SkillReleaseLifecycleCommandResult,
)
async def post_revoke_skill_release(
    organization_id: UUID, release_id: UUID, data: SkillReleaseLifecycleCommand,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    event, channels = await revoke_skill_release(session, organization_id, release_id, data)
    return SkillReleaseLifecycleCommandResult(
        event_id=event.id, release_id=release_id,
        lifecycle_state="revoked", affected_channels=channels,
    )


@router.get(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/channels/{channel}",
    response_model=SkillReleaseChannelRead,
)
async def get_skill_release_channel(
    organization_id: UUID, release_id: UUID, channel: str,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    release = await get_release_for_channel(session, organization_id, release_id)
    row = await session.scalar(
        select(SkillReleaseChannel).where(
            SkillReleaseChannel.organization_id == organization_id,
            SkillReleaseChannel.skill_id == release.skill_id,
            SkillReleaseChannel.channel == channel,
        )
    )
    if row is None:
        from fastapi import HTTPException
        raise HTTPException(404, "Release Channel not found.")
    state = None
    if row.current_release_id is not None:
        state = await get_release_lifecycle_state(session, organization_id, row.current_release_id)
    return SkillReleaseChannelRead.model_validate(row).model_copy(
        update={"current_release_lifecycle_state": state}
    )


async def get_release_for_channel(session: AsyncSession, organization_id: UUID, release_id: UUID):
    from orgos_api.skill_release_governance_service import _require_release
    return await _require_release(session, organization_id, release_id, for_update=False)


@router.get(
    "/api/v1/organizations/{organization_id}/skill-releases/{release_id}/lifecycle",
    response_model=list[SkillReleaseLifecycleEventRead],
)
async def get_skill_release_lifecycle(
    organization_id: UUID, release_id: UUID,
    session: AsyncSession = Depends(get_session),
):
    await require_organization(session, organization_id)
    return await list_release_lifecycle_events(session, organization_id, release_id)
