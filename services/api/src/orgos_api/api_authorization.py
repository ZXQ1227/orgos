import re
from contextvars import ContextVar
from typing import Any
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.approval_auth import _parse_actor, require_scoped_permission
from orgos_api.dependencies import get_session
from orgos_api.identity_revocation import assert_identity_active

current_actor_context: ContextVar[dict[str, Any] | None] = ContextVar(
    "orgos_current_actor", default=None
)

_ORGANIZATION_PATH = re.compile(r"^/api/v1/organizations/([^/]+)(?:/|$)")


def permission_for_request(method: str, path: str) -> str:
    normalized = path.rstrip("/")
    verb = method.upper()
    if normalized == "/api/v1/organizations":
        return "org.create" if verb == "POST" else "org.list"
    if "/tool-calls/" in normalized and normalized.endswith("/audit-events"):
        return "tool.audit.read"
    if normalized.endswith("/audit-events"):
        return "org.audit.read"
    if "/identity-revocations" in normalized and verb == "POST":
        return "identity.revoke"
    if "/tool-recovery/" in f"{normalized}/":
        if normalized.endswith("/evidence") and verb == "POST":
            return "tool.recovery.evidence"
        if normalized.endswith("/resolve") and verb == "POST":
            return "tool.recovery.resolve"
        return "tool.recovery.read"
    if "/tool-registry/" in normalized and verb in {"PUT", "PATCH", "POST", "DELETE"}:
        return "tool.registry.manage"
    if "/tool-grants" in normalized and verb in {"POST", "PUT", "PATCH", "DELETE"}:
        return "tool.grant"
    if "/tool-calls/" in normalized and normalized.endswith("/approval"):
        return "tool.approve"
    if "/skill-releases/" in normalized:
        if normalized.endswith("/publish") and verb == "POST":
            return "skill_release.publish"
        if normalized.endswith("/publication-approvals") and verb == "POST":
            return "skill_release.approve"
        if "/governance/grants" in normalized and verb == "POST":
            return "skill_release.governance.manage"
        if normalized.endswith("/deprecate") and verb == "POST":
            return "skill_release.deprecate"
        if normalized.endswith("/revoke") and verb == "POST":
            return "skill_release.revoke"
    if "/release/prepare" in normalized and verb == "POST":
        return "experience.candidate.release"
    if "/candidate-policies" in normalized and verb in {"POST", "PUT", "PATCH", "DELETE"}:
        return "experience.policy.manage"
    if "/memories" in normalized and verb in {"POST", "PATCH", "DELETE"}:
        return "org.write"
    if "/memories" in normalized:
        return "org.read"
    if "/experiences/" in normalized and normalized.endswith("/candidates") and verb == "POST":
        return "experience.candidate.create"
    if (
        "/experience-extractions" in normalized
        and verb == "POST"
        and normalized.endswith("/experience-extractions")
    ):
        return "org.write"
    if "/experience-extractions/" in normalized:
        return "org.read"
    if "/experiences/" in normalized and normalized.endswith("/assessments"):
        return "org.write" if verb == "POST" else "org.read"
    if "/experiences/" in normalized and normalized.endswith(("/decision", "/archive")):
        return "org.write"
    if normalized.endswith("/experiences") and verb == "GET":
        return "org.read"
    if "/execution-runs/" in normalized and "/tool-calls" in normalized and verb == "POST":
        return "tool.invoke"
    if "/execution-runs/" in normalized and normalized.endswith("/approval"):
        return "execution.approve"
    if "/execution-runs/" in normalized and (
        normalized.endswith("/cancel")
        or normalized.endswith("/retry")
        or normalized.endswith("/delegation/revoke")
    ):
        return "execution.manage"
    if normalized.endswith("/runtime-policy") and verb in {"PUT", "PATCH"}:
        return "runtime.policy.manage"
    if "/dispatch/recommendations/" in normalized and normalized.endswith("/confirm"):
        return "dispatch.approve"
    if normalized.endswith("/dispatch/recommendations") and verb == "POST":
        return "dispatch.recommend"
    if "/skill-candidates/" in normalized and normalized.endswith("/one-click-enable") and verb == "POST":
        return "skill_release.publish"
    if normalized.endswith("/goals/launch") and verb == "POST":
        return "planning.write"
    if normalized.endswith("/plans") and verb == "POST":
        return "planning.write"
    if "/plans/" in normalized and normalized.endswith("/approve-and-apply"):
        return "planning.approve"
    if "/plans/" in normalized and normalized.endswith("/decision"):
        return "planning.approve"
    if "/plans/" in normalized and normalized.endswith("/apply"):
        return "planning.apply"
    if "/plans/" in normalized and (
        normalized.endswith("/revise") or normalized.endswith("/regenerate") or verb == "POST"
    ):
        return "planning.write"
    if "/tasks/" in normalized and (
        normalized.endswith("/transitions")
        or normalized.endswith("/accept")
        or normalized.endswith("/reject")
    ):
        return "task.transition"
    return "org.read" if verb in {"GET", "HEAD", "OPTIONS"} else "org.write"


async def authorize_api_request(
    request: Request, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    actor = _parse_actor(request.headers.get("authorization"))
    path = request.url.path
    match = _ORGANIZATION_PATH.match(path)
    organization_id = match.group(1) if match else None
    try:
        scoped_organization_id = UUID(organization_id) if organization_id else None
    except ValueError as exc:
        raise HTTPException(404, "Organization not found.") from exc

    # Database failure propagates and fails closed. Revocation is checked before route permissions.
    await assert_identity_active(actor, session, scoped_organization_id)
    current_actor_context.set(actor)

    if match:
        permission = permission_for_request(request.method, path)
        agent_match = re.search(r"/agents/([^/]+)(?:/|$)", path)
        agent_id = agent_match.group(1) if agent_match else None
        require_scoped_permission(actor, organization_id, permission, agent_id)
    elif path == "/api/v1/identity-revocations":
        if (
            "identity.revoke.global" not in actor["permissions"]
            and "*" not in actor["permissions"]
        ):
            raise HTTPException(403, "Actor lacks identity.revoke.global permission.")
    elif path == "/api/v1/organizations":
        permission = permission_for_request(request.method, path)
        if (
            permission not in actor["permissions"]
            and "org.admin" not in actor["permissions"]
            and "*" not in actor["permissions"]
        ):
            raise HTTPException(403, f"Actor lacks {permission} permission.")
    return actor


def current_actor_identity() -> tuple[str, str]:
    actor = current_actor_context.get()
    if actor is None:
        return "system", "system:unknown"
    return actor.get("actor_type", "human"), actor["sub"]


def current_actor_agent_ids() -> list[str] | None:
    actor = current_actor_context.get()
    if actor is None or "*" in actor["agent_ids"]:
        return None
    return actor["agent_ids"]


def require_current_agent_scope(agent_id: str) -> None:
    allowed = current_actor_agent_ids()
    if allowed is not None and agent_id not in allowed:
        raise HTTPException(403, "Actor is outside this Agent scope.")
