import re
from contextvars import ContextVar
from typing import Any

from fastapi import HTTPException, Request

from orgos_api.approval_auth import _parse_actor, require_scoped_permission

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
    if "/tool-recovery/" in f"{normalized}/":
        return "tool.recovery.manage"
    if "/tool-registry/" in normalized and verb in {"PUT", "PATCH", "POST", "DELETE"}:
        return "tool.registry.manage"
    if "/tool-grants" in normalized and verb in {"POST", "PUT", "PATCH", "DELETE"}:
        return "tool.grant"
    if "/tool-calls/" in normalized and normalized.endswith("/approval"):
        return "tool.approve"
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
    if normalized.endswith("/plans") and verb == "POST":
        return "planning.write"
    if "/plans/" in normalized and normalized.endswith("/decision"):
        return "planning.approve"
    if "/plans/" in normalized and normalized.endswith("/apply"):
        return "planning.apply"
    if "/plans/" in normalized and (
        normalized.endswith("/revise") or verb == "POST"
    ):
        return "planning.write"
    if "/tasks/" in normalized and normalized.endswith("/transitions"):
        return "task.transition"
    return "org.read" if verb in {"GET", "HEAD", "OPTIONS"} else "org.write"


async def authorize_api_request(request: Request) -> dict[str, Any]:
    actor = _parse_actor(request.headers.get("authorization"))
    current_actor_context.set(actor)
    path = request.url.path
    match = _ORGANIZATION_PATH.match(path)
    if match:
        organization_id = match.group(1)
        permission = permission_for_request(request.method, path)
        agent_match = re.search(r"/agents/([^/]+)(?:/|$)", path)
        agent_id = agent_match.group(1) if agent_match else None
        require_scoped_permission(actor, organization_id, permission, agent_id)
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
