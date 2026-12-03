import hashlib
import hmac
import json
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any
from uuid import UUID, uuid4

from fastapi import HTTPException

from orgos_api.api_authorization import current_actor_context
from orgos_api.config import settings
from orgos_api.identity_revocation import assert_identity_active


class WorkerDelegationError(ValueError):
    """Raised when a persisted worker delegation is missing, invalid, or expired."""


class WorkerDelegationRevoked(WorkerDelegationError):
    """Raised when an operator or authorized principal revoked a run delegation."""


def _delegation_secret() -> bytes:
    secret = settings.api_access_token_secret or settings.approval_token_secret
    if not secret or len(secret) < 32:
        raise WorkerDelegationError("Worker delegation signing is not configured.")
    return secret.encode()


def _canonical_payload(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def create_worker_delegation(
    actor: dict[str, Any], run_id: UUID, organization_id: UUID, agent_id: UUID
) -> tuple[dict[str, Any], str]:
    now = int(time.time())
    permissions = actor.get("permissions")
    org_ids = actor.get("org_ids")
    agent_ids = actor.get("agent_ids")
    actor_type = actor.get("actor_type", "human")
    if (
        not isinstance(actor.get("sub"), str)
        or not actor["sub"].strip()
        or actor_type not in {"human", "service"}
        or not isinstance(permissions, list)
        or not all(isinstance(item, str) and item for item in permissions)
        or not isinstance(org_ids, list)
        or ("*" not in org_ids and str(organization_id) not in org_ids)
        or not isinstance(agent_ids, list)
        or ("*" not in agent_ids and str(agent_id) not in agent_ids)
    ):
        raise WorkerDelegationError("The initiating principal cannot be delegated.")
    effective_permissions = (
        {"org.read", "org.write", "tool.invoke"}
        if "*" in permissions or "org.admin" in permissions
        else set(permissions).intersection({"org.read", "org.write", "tool.invoke"})
    )
    payload = {
        "iss": "orgos",
        "source_iss": actor.get("iss", "orgos"),
        "aud": "orgos-worker",
        "sub": actor["sub"],
        "source_jti": actor.get("jti"),
        "source_sid": actor.get("sid"),
        "actor_type": actor_type,
        "org_id": str(organization_id),
        "agent_id": str(agent_id),
        "run_id": str(run_id),
        "permissions": sorted(effective_permissions),
        "iat": now,
        "exp": min(
            now + settings.worker_delegation_ttl_seconds,
            actor.get("exp", now + settings.worker_delegation_ttl_seconds),
        ),
        "jti": str(uuid4()),
    }
    if not isinstance(payload["source_jti"], str):
        payload.pop("source_jti")
    if not isinstance(payload["source_sid"], str):
        payload.pop("source_sid")
    signature = hmac.new(
        _delegation_secret(), _canonical_payload(payload), hashlib.sha256
    ).hexdigest()
    return payload, signature


def verify_worker_delegation_provenance(run: Any) -> dict[str, Any]:
    """Verify signed historical provenance without requiring its execution TTL to remain valid.

    This does not establish that the identity is currently active. Callers handling
    personal data must separately check current actor equality and database revocation.
    """
    if getattr(run, "delegation_revoked_at", None) is not None:
        raise WorkerDelegationRevoked("Worker identity delegation has been revoked.")
    payload = getattr(run, "delegation_payload", None)
    signature = getattr(run, "delegation_signature", None)
    if not isinstance(payload, dict) or not isinstance(signature, str):
        raise WorkerDelegationError("Execution run has no worker identity delegation.")
    expected = hmac.new(
        _delegation_secret(), _canonical_payload(payload), hashlib.sha256
    ).hexdigest()
    if not hmac.compare_digest(expected, signature):
        raise WorkerDelegationError("Worker identity delegation signature is invalid.")
    now = int(time.time())
    if (
        payload.get("iss") != "orgos"
        or payload.get("aud") != "orgos-worker"
        or not isinstance(payload.get("source_iss", "orgos"), str)
        or not payload.get("source_iss", "orgos").strip()
        or payload.get("run_id") != str(run.id)
        or payload.get("org_id") != str(run.organization_id)
        or payload.get("agent_id") != str(run.agent_id)
        or not isinstance(payload.get("sub"), str)
        or not payload["sub"].strip()
        or payload.get("actor_type") not in {"human", "service"}
        or ("source_jti" in payload and not isinstance(payload["source_jti"], str))
        or ("source_sid" in payload and not isinstance(payload["source_sid"], str))
        or not isinstance(payload.get("permissions"), list)
        or not all(isinstance(item, str) and item for item in payload["permissions"])
        or not isinstance(payload.get("iat"), int)
        or not isinstance(payload.get("exp"), int)
        or payload["iat"] > now + 60
        or payload["exp"] <= payload["iat"]
        or not isinstance(payload.get("jti"), str)
    ):
        raise WorkerDelegationError("Worker identity delegation is invalid or out of scope.")
    return {
        "iss": payload.get("source_iss", "orgos"),
        "sub": payload["sub"],
        "jti": payload.get("source_jti"),
        "sid": payload.get("source_sid"),
        "actor_type": payload["actor_type"],
        "org_ids": [payload["org_id"]],
        "agent_ids": [payload["agent_id"]],
        "permissions": payload["permissions"],
        "delegation": {
            "run_id": payload["run_id"],
            "jti": payload["jti"],
            "expires_at": payload["exp"],
        },
    }


def verify_worker_delegation(run: Any) -> dict[str, Any]:
    """Verify a delegation that is still valid for active worker execution."""
    actor = verify_worker_delegation_provenance(run)
    if actor["delegation"]["expires_at"] <= int(time.time()):
        raise WorkerDelegationError("Worker identity delegation has expired.")
    return actor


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
    delegation = actor.get("delegation")
    if delegation is None:
        return
    expires_at = delegation.get("expires_at") if isinstance(delegation, dict) else None
    if not isinstance(expires_at, int) or expires_at <= int(time.time()):
        raise WorkerDelegationError("Worker identity delegation has expired.")



async def assert_worker_identity_active(run: Any, session) -> dict[str, Any]:
    """Verify delegation and current source-principal revocation before privileged work."""
    actor = verify_worker_delegation(run)
    try:
        await assert_identity_active(actor, session, run.organization_id)
    except HTTPException as exc:
        if exc.status_code == 401:
            raise WorkerDelegationRevoked(
                "The source identity, session, or API credential was revoked."
            ) from exc
        raise
    return actor
