import hashlib
import hmac
import json
import time
from contextlib import contextmanager
from typing import Any, Iterator
from uuid import UUID, uuid4

from orgos_api.api_authorization import current_actor_context
from orgos_api.config import settings


class WorkerDelegationError(ValueError):
    """Raised when a persisted worker delegation is missing, invalid, or expired."""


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
    if (
        not isinstance(actor.get("sub"), str)
        or not actor["sub"].strip()
        or not isinstance(permissions, list)
        or not all(isinstance(item, str) and item for item in permissions)
    ):
        raise WorkerDelegationError("The initiating principal cannot be delegated.")
    payload = {
        "iss": "orgos",
        "aud": "orgos-worker",
        "sub": actor["sub"],
        "actor_type": actor.get("actor_type", "human"),
        "org_id": str(organization_id),
        "agent_id": str(agent_id),
        "run_id": str(run_id),
        "permissions": sorted(set(permissions)),
        "iat": now,
        "exp": now + settings.worker_delegation_ttl_seconds,
        "jti": str(uuid4()),
    }
    signature = hmac.new(
        _delegation_secret(), _canonical_payload(payload), hashlib.sha256
    ).hexdigest()
    return payload, signature


def verify_worker_delegation(run: Any) -> dict[str, Any]:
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
        or payload.get("run_id") != str(run.id)
        or payload.get("org_id") != str(run.organization_id)
        or payload.get("agent_id") != str(run.agent_id)
        or not isinstance(payload.get("sub"), str)
        or not payload["sub"].strip()
        or payload.get("actor_type") not in {"human", "service"}
        or not isinstance(payload.get("permissions"), list)
        or not all(isinstance(item, str) and item for item in payload["permissions"])
        or not isinstance(payload.get("iat"), int)
        or not isinstance(payload.get("exp"), int)
        or payload["iat"] > now + 60
        or payload["exp"] <= now
        or payload["exp"] <= payload["iat"]
    ):
        raise WorkerDelegationError("Worker identity delegation is expired or out of scope.")
    return {
        "sub": payload["sub"],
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
