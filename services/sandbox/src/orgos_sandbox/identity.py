"""Independent verification and durable one-time nonce consumption for Sandbox calls."""
# isort: off
import base64
import hashlib
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# isort: on

ISSUER = "orgos-api"
AUDIENCE = "orgos-sandbox-executor"
PERMISSIONS = ["sandbox.execute"]
MAX_ENVELOPE_TTL_SECONDS = 120
STATE_PATH = os.getenv(
    "SANDBOX_REPLAY_DB_PATH", "/var/lib/orgos-sandbox/replay.sqlite3"
)


class SandboxIdentityError(ValueError):
    """Raised when an invocation envelope is not trusted or has already been used."""


def _canonical_json(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()


def input_digest(code: str) -> str:
    return hashlib.sha256(_canonical_json({"code": code})).hexdigest()


def _decode_signature(value: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except (ValueError, TypeError) as exc:
        raise SandboxIdentityError("Sandbox invocation signature is malformed.") from exc


def _public_key() -> Ed25519PublicKey:
    encoded = os.getenv("SANDBOX_SIGNING_PUBLIC_KEY", "")
    if not encoded:
        raise SandboxIdentityError("Sandbox public verification key is not configured.")
    try:
        raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
        if len(raw) != 32:
            raise ValueError("wrong Ed25519 key length")
        return Ed25519PublicKey.from_public_bytes(raw)
    except (ValueError, TypeError) as exc:
        raise SandboxIdentityError("Sandbox public verification key is invalid.") from exc


def _consume_nonce(invocation_id: str, nonce: str, expires_at: int) -> None:
    state = Path(STATE_PATH)
    if not state.parent.is_dir():
        raise SandboxIdentityError("Sandbox replay state is unavailable.")
    connection = sqlite3.connect(state, timeout=5, isolation_level=None)
    try:
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS consumed_invocations (
                invocation_id TEXT PRIMARY KEY,
                nonce TEXT NOT NULL UNIQUE,
                expires_at INTEGER NOT NULL,
                consumed_at INTEGER NOT NULL
            )
            """
        )
        connection.execute("BEGIN IMMEDIATE")
        now = int(time.time())
        connection.execute(
            "DELETE FROM consumed_invocations WHERE expires_at < ?", (now,)
        )
        connection.execute(
            """
            INSERT INTO consumed_invocations
                (invocation_id, nonce, expires_at, consumed_at)
            VALUES (?, ?, ?, ?)
            """,
            (invocation_id, nonce, expires_at, now),
        )
        connection.execute("COMMIT")
    except sqlite3.IntegrityError as exc:
        connection.execute("ROLLBACK")
        raise SandboxIdentityError("Sandbox invocation was already consumed.") from exc
    except sqlite3.Error as exc:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise SandboxIdentityError("Sandbox replay protection is unavailable.") from exc
    finally:
        connection.close()


def verify_and_consume_invocation(
    envelope: dict[str, Any], code: str
) -> dict[str, Any]:
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
        raise SandboxIdentityError("Sandbox invocation envelope is malformed.")
    payload = envelope["payload"]
    signature = envelope["signature"]
    if not isinstance(payload, dict) or not isinstance(signature, str):
        raise SandboxIdentityError("Sandbox invocation envelope is malformed.")

    public_key = _public_key()
    signature_bytes = _decode_signature(signature)
    try:
        public_key.verify(signature_bytes, _canonical_json(payload))
    except InvalidSignature as exc:
        raise SandboxIdentityError("Sandbox invocation signature is invalid.") from exc

    now = int(time.time())
    required_strings = (
        "sub", "principal_issuer", "actor_type", "organization_id", "agent_id", "run_id",
        "tool_call_id", "tool_code", "tool_version", "invocation_id",
        "nonce", "parent_delegation_id", "audit_correlation_id", "input_hash",
    )
    if (
        payload.get("iss") != ISSUER
        or payload.get("aud") != AUDIENCE
        or any(not isinstance(payload.get(key), str) or not payload[key] for key in required_strings)
        or payload.get("actor_type") not in {"human", "service"}
        or payload.get("tool_code") != "python_sandbox"
        or payload.get("effective_permissions") != PERMISSIONS
        or not isinstance(payload.get("iat"), int)
        or isinstance(payload.get("iat"), bool)
        or not isinstance(payload.get("exp"), int)
        or isinstance(payload.get("exp"), bool)
        or not isinstance(payload.get("revocation_generation"), int)
        or isinstance(payload.get("revocation_generation"), bool)
        or payload["revocation_generation"] < 0
        or payload["iat"] > now + 5
        or payload["exp"] <= now
        or payload["exp"] <= payload["iat"]
        or payload["exp"] - payload["iat"] > MAX_ENVELOPE_TTL_SECONDS
        or payload["input_hash"] != input_digest(code)
        or payload["invocation_id"] != payload["audit_correlation_id"]
    ):
        raise SandboxIdentityError("Sandbox invocation claims are invalid or out of scope.")
    try:
        for key in (
            "organization_id", "agent_id", "run_id", "tool_call_id",
            "invocation_id", "nonce",
        ):
            UUID(payload[key])
    except (ValueError, TypeError) as exc:
        raise SandboxIdentityError("Sandbox invocation identifiers are invalid.") from exc

    _consume_nonce(payload["invocation_id"], payload["nonce"], payload["exp"])
    return payload


def evaluation_input_digest(payload: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical_json(payload)).hexdigest()


def verify_and_consume_evaluation(
    envelope: dict[str, Any], evaluation_payload: dict[str, Any]
) -> dict[str, Any]:
    """Verify a one-shot, narrowly scoped Candidate Evaluation Sandbox invocation."""
    if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
        raise SandboxIdentityError("Candidate Evaluation envelope is malformed.")
    claims = envelope["payload"]
    signature = envelope["signature"]
    if not isinstance(claims, dict) or not isinstance(signature, str):
        raise SandboxIdentityError("Candidate Evaluation envelope is malformed.")
    try:
        _public_key().verify(_decode_signature(signature), _canonical_json(claims))
    except InvalidSignature as exc:
        raise SandboxIdentityError("Candidate Evaluation signature is invalid.") from exc

    now = int(time.time())
    required = {
        "iss", "aud", "sub", "organization_id", "evaluation_id", "candidate_id",
        "candidate_revision", "candidate_content_hash", "suite_version", "suite_hash",
        "invocation_id", "nonce", "iat", "exp", "input_hash", "permissions",
        "network_access", "side_effects",
    }
    required_strings = (
        "iss", "aud", "sub", "organization_id", "evaluation_id", "candidate_id",
        "candidate_content_hash", "suite_version", "suite_hash", "invocation_id",
        "nonce", "input_hash",
    )
    if (
        set(claims) != required
        or claims.get("iss") != ISSUER
        or claims.get("aud") != "orgos-candidate-evaluator"
        or claims.get("sub") != "system:candidate-evaluation-worker"
        or claims.get("permissions") != []
        or claims.get("network_access") is not False
        or claims.get("side_effects") is not False
        or any(not isinstance(claims.get(key), str) or not claims[key] for key in required_strings)
        or not isinstance(claims.get("candidate_revision"), int)
        or isinstance(claims.get("candidate_revision"), bool)
        or claims["candidate_revision"] < 1
        or len(claims["candidate_content_hash"]) != 64
        or any(char not in "0123456789abcdef" for char in claims["candidate_content_hash"])
        or len(claims["input_hash"]) != 64
        or any(char not in "0123456789abcdef" for char in claims["input_hash"])
        or len(claims["suite_hash"]) != 64
        or any(char not in "0123456789abcdef" for char in claims["suite_hash"])
        or not isinstance(claims.get("iat"), int)
        or isinstance(claims.get("iat"), bool)
        or not isinstance(claims.get("exp"), int)
        or isinstance(claims.get("exp"), bool)
        or claims["iat"] > now + 5
        or claims["exp"] <= now
        or claims["exp"] <= claims["iat"]
        or claims["exp"] - claims["iat"] > MAX_ENVELOPE_TTL_SECONDS
        or claims["input_hash"] != evaluation_input_digest(evaluation_payload)
        or not isinstance(evaluation_payload, dict)
        or set(evaluation_payload) != {"proposal", "suite"}
    ):
        raise SandboxIdentityError("Candidate Evaluation claims or payload are invalid.")
    try:
        for key in ("organization_id", "evaluation_id", "candidate_id", "invocation_id", "nonce"):
            UUID(claims[key])
    except (ValueError, TypeError) as exc:
        raise SandboxIdentityError("Candidate Evaluation identifiers are invalid.") from exc
    _consume_nonce(claims["invocation_id"], claims["nonce"], claims["exp"])
    return claims
