"""Signed client for the isolated Candidate Evaluation Sandbox."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from typing import Any
from uuid import uuid4

import httpx
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from orgos_api.config import settings

AUDIENCE = "orgos-candidate-evaluator"


def _canonical(value: dict[str, Any]) -> bytes:
    return json.dumps(
        value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")


def _digest(value: dict[str, Any]) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _private_key() -> Ed25519PrivateKey:
    encoded = settings.sandbox_signing_private_key
    if not encoded:
        raise RuntimeError("Candidate Evaluation Sandbox signing is not configured.")
    raw = base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
    if len(raw) != 32:
        raise RuntimeError("Candidate Evaluation Sandbox key must be 32 bytes.")
    return Ed25519PrivateKey.from_private_bytes(raw)


def create_evaluation_envelope(
    evaluation: Any,
    payload: dict[str, Any],
) -> dict[str, Any]:
    now = int(time.time())
    invocation_id = str(uuid4())
    claims = {
        "iss": "orgos-api",
        "aud": AUDIENCE,
        "sub": "system:candidate-evaluation-worker",
        "organization_id": str(evaluation.organization_id),
        "evaluation_id": str(evaluation.id),
        "candidate_id": str(evaluation.candidate_id),
        "candidate_revision": evaluation.candidate_revision,
        "candidate_content_hash": evaluation.candidate_content_hash,
        "suite_version": evaluation.suite_version,
        "suite_hash": evaluation.suite_hash,
        "invocation_id": invocation_id,
        "nonce": str(uuid4()),
        "iat": now,
        "exp": now + 60,
        "input_hash": _digest(payload),
        "permissions": [],
        "network_access": False,
        "side_effects": False,
    }
    signature = _private_key().sign(_canonical(claims))
    return {
        "payload": claims,
        "signature": base64.urlsafe_b64encode(signature).decode("ascii").rstrip("="),
    }


async def evaluate_in_sandbox(
    evaluation: Any,
    payload: dict[str, Any],
) -> dict[str, Any]:
    envelope = create_evaluation_envelope(evaluation, payload)
    transport = httpx.AsyncHTTPTransport(uds=settings.sandbox_socket_path)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="http://orgos-sandbox",
        timeout=10.0,
    ) as client:
        response = await client.post(
            "/evaluate",
            json={"payload": payload, "envelope": envelope},
        )
        response.raise_for_status()
        body = response.json()
    claims = envelope["payload"]
    if (
        not isinstance(body, dict)
        or body.get("invocation_id") != claims["invocation_id"]
        or body.get("input_hash") != claims["input_hash"]
        or not isinstance(body.get("result"), dict)
    ):
        raise RuntimeError("Candidate Evaluation Sandbox response correlation failed.")
    return body["result"]
