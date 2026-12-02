# isort: off
import base64
import hashlib
import json
import time
from typing import Any
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from orgos_api.config import settings

# isort: on

SANDBOX_ISSUER = "orgos-api"
SANDBOX_AUDIENCE = "orgos-sandbox-executor"
SANDBOX_PERMISSION = "sandbox.execute"


class SandboxIdentityError(ValueError):
    """Raised when a Sandbox invocation cannot be safely authorized."""


def _decode_key(value: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as exc:
        raise SandboxIdentityError("Sandbox signing key is malformed.") from exc


def _canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def sandbox_input_hash(code: str) -> str:
    return hashlib.sha256(_canonical_json({"code": code})).hexdigest()


def create_sandbox_envelope(
    actor: dict[str, Any],
    call: Any,
    code: str,
    revocation_generation: int,
) -> tuple[dict[str, Any], dict[str, Any]]:
    encoded_key = settings.sandbox_signing_private_key
    if not encoded_key:
        raise SandboxIdentityError("Sandbox invocation signing is not configured.")
    raw_key = _decode_key(encoded_key)
    if len(raw_key) != 32:
        raise SandboxIdentityError("Sandbox Ed25519 private key must contain 32 bytes.")
    delegation = actor.get("delegation")
    parent_delegation_id = delegation.get("jti") if isinstance(delegation, dict) else None
    if not isinstance(parent_delegation_id, str) or not parent_delegation_id:
        raise SandboxIdentityError("A verified parent Worker delegation is required.")
    if not isinstance(revocation_generation, int) or isinstance(revocation_generation, bool):
        raise SandboxIdentityError("A valid identity revocation generation is required.")

    now = int(time.time())
    invocation_id = str(uuid4())
    payload = {
        "iss": SANDBOX_ISSUER,
        "aud": SANDBOX_AUDIENCE,
        "sub": actor["sub"],
        "principal_issuer": actor.get("iss", "orgos"),
        "actor_type": actor["actor_type"],
        "organization_id": str(call.organization_id),
        "agent_id": str(call.agent_id),
        "run_id": str(call.run_id),
        "tool_call_id": str(call.id),
        "tool_code": call.tool_code,
        "tool_version": call.tool_version,
        "effective_permissions": [SANDBOX_PERMISSION],
        "invocation_id": invocation_id,
        "nonce": str(uuid4()),
        "iat": now,
        "exp": now + min(max(settings.sandbox_invocation_ttl_seconds, 1), 60),
        "parent_delegation_id": parent_delegation_id,
        "revocation_generation": revocation_generation,
        "audit_correlation_id": invocation_id,
        "input_hash": sandbox_input_hash(code),
    }
    signature = Ed25519PrivateKey.from_private_bytes(raw_key).sign(_canonical_json(payload))
    envelope = {
        "payload": payload,
        "signature": base64.urlsafe_b64encode(signature).decode().rstrip("="),
    }
    return envelope, payload


def verify_sandbox_response(response: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(response, dict) or not isinstance(payload, dict):
        raise SandboxIdentityError("Sandbox response is malformed.")
    if (
        response.get("invocation_id") != payload.get("invocation_id")
        or response.get("input_hash") != payload.get("input_hash")
        or not isinstance(response.get("result"), dict)
    ):
        raise SandboxIdentityError("Sandbox response correlation failed.")
    return response["result"]
