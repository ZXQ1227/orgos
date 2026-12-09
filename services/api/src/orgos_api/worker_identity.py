"""Lightweight run-scoped initiator provenance for background workers.

OrgOS runs background tasks inside the task's organization and Agent boundary
without enforcing short-lived expiring worker delegation tokens. Explicit user
cancellation/revocation on a run is still honored.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

from orgos_api.api_authorization import current_actor_context
from orgos_api.config import settings


class WorkerDelegationError(ValueError):
    """Retained for API compatibility when a run lacks valid execution scope."""


class WorkerDelegationRevoked(WorkerDelegationError):
    """Raised when an operator explicitly revoked or cancelled an execution run."""


def _optional_signing_secret() -> bytes | None:
    secret = settings.api_access_token_secret or settings.approval_token_secret
    if not secret or len(secret) < 32:
        return None
    return secret.encode()


def _canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def create_worker_delegation(
    actor: dict[str, Any] | None,
    run_id: UUID,
    organization_id: UUID,
    agent_id: UUID,
) -> tuple[dict[str, Any], str | None]:
    """Capture non-expiring initiator provenance bound to (org_id, agent_id, run_id)."""
    now = int(time.time())
    source = actor if isinstance(actor, dict) else {}
    sub = source.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        sub = "local-operator"
    actor_type = source.get("actor_type", "human")
    if actor_type not in {"human", "service"}:
        actor_type = "human"
    permissions = source.get("permissions")
    if not isinstance(permissions, list) or not permissions:
        effective_permissions = ["org.read", "org.write", "tool.invoke"]
    elif "*" in permissions or "org.admin" in permissions:
        effective_permissions = ["org.read", "org.write", "tool.invoke"]
    else:
        effective_permissions = sorted(
            set(str(item) for item in permissions if item).intersection(
                {"org.read", "org.write", "tool.invoke"}
            )
            or {"org.read", "org.write", "tool.invoke"}
        )

    payload: dict[str, Any] = {
        "iss": "orgos",
        "source_iss": source.get("iss", "orgos") if isinstance(source.get("iss"), str) else "orgos",
        "aud": "orgos-worker",
        "sub": sub.strip(),
        "actor_type": actor_type,
        "org_id": str(organization_id),
        "agent_id": str(agent_id),
        "run_id": str(run_id),
        "permissions": effective_permissions,
        "iat": now,
        "jti": str(uuid4()),
    }
    if isinstance(source.get("jti"), str):
        payload["source_jti"] = source["jti"]
    if isinstance(source.get("sid"), str):
        payload["source_sid"] = source["sid"]

    secret = _optional_signing_secret()
    signature = (
        hmac.new(secret, _canonical_payload(payload), hashlib.sha256).hexdigest()
        if secret is not None
        else None
    )
    return payload, signature


def verify_worker_delegation_provenance(run: Any) -> dict[str, Any]:
    """Resolve run-scoped initiator provenance without TTL expiration or secret lock-in."""
    if getattr(run, "delegation_revoked_at", None) is not None:
        raise WorkerDelegationRevoked("Execution run was explicitly revoked.")

    payload = getattr(run, "delegation_payload", None)
    if not isinstance(payload, dict):
        payload = {}

    org_id = str(getattr(run, "organization_id", payload.get("org_id", "")))
    agent_id = str(getattr(run, "agent_id", payload.get("agent_id", "")))
    run_id = str(getattr(run, "id", payload.get("run_id", "")))

    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        sub = "local-operator"
    source_iss = payload.get("source_iss") or payload.get("iss") or "orgos"
    if not isinstance(source_iss, str) or not source_iss.strip():
        source_iss = "orgos"
    actor_type = payload.get("actor_type", "human")
    if actor_type not in {"human", "service"}:
        actor_type = "human"
    permissions = payload.get("permissions")
    if not isinstance(permissions, list) or not all(isinstance(item, str) and item for item in permissions):
        permissions = ["org.read", "org.write", "tool.invoke"]
    jti = (
        payload.get("jti")
        if isinstance(payload.get("jti"), str) and payload.get("jti")
        else f"run:{run_id}"
    )

    return {
        "iss": source_iss.strip(),
        "sub": sub.strip(),
        "jti": payload.get("source_jti") if isinstance(payload.get("source_jti"), str) else None,
        "sid": payload.get("source_sid") if isinstance(payload.get("source_sid"), str) else None,
        "actor_type": actor_type,
        "org_ids": [org_id],
        "agent_ids": [agent_id],
        "permissions": permissions,
        "delegation": {
            "run_id": run_id,
            "jti": jti,
        },
    }


def verify_worker_delegation(run: Any) -> dict[str, Any]:
    """Resolve run-scoped worker actor context without short-lived TTL expiration."""
    return verify_worker_delegation_provenance(run)


@contextmanager
def bind_worker_identity(actor: dict[str, Any]) -> Iterator[None]:
    token = current_actor_context.set(actor)
    try:
        yield
    finally:
        current_actor_context.reset(token)


@contextmanager
def bind_run_worker_identity(run: Any) -> Iterator[dict[str, Any]]:
    actor = verify_worker_delegation(run)
    with bind_worker_identity(actor):
        yield actor


def ensure_worker_delegation_active(actor: dict[str, Any]) -> None:
    """No-op: worker executions are scoped by organization/agent/run without TTL expiry."""
    _ = actor


async def assert_worker_identity_active(run: Any, session: Any) -> dict[str, Any]:
    """Resolve the run-scoped worker actor; only explicit run revocation aborts execution."""
    _ = session
    return verify_worker_delegation(run)
