import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Header, HTTPException

from orgos_api.config import settings


def _decode_segment(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


async def get_approval_actor(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    if not settings.approval_token_secret or len(settings.approval_token_secret) < 32:
        raise HTTPException(
            503,
            "Approval authentication requires a signing secret of at least 32 characters.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "A signed approval bearer token is required.")
    token = authorization[7:].strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise HTTPException(401, "Malformed approval token.")
    encoded_header, encoded_payload, encoded_signature = parts
    signed = f"{encoded_header}.{encoded_payload}".encode()
    expected = hmac.new(
        settings.approval_token_secret.encode(), signed, hashlib.sha256
    ).digest()
    try:
        supplied = _decode_segment(encoded_signature)
        header = json.loads(_decode_segment(encoded_header))
        claims = json.loads(_decode_segment(encoded_payload))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(401, "Malformed approval token.") from exc
    if header.get("alg") != "HS256" or not hmac.compare_digest(expected, supplied):
        raise HTTPException(401, "Invalid approval token signature.")
    now = int(time.time())
    if not isinstance(claims.get("exp"), int) or claims["exp"] <= now:
        raise HTTPException(401, "Approval token has expired.")
    if claims.get("iss") != "orgos" or claims.get("aud") != "orgos-api":
        raise HTTPException(401, "Approval token issuer or audience is invalid.")
    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise HTTPException(401, "Approval token has no subject.")
    if not isinstance(claims.get("org_ids"), list):
        raise HTTPException(401, "Approval token has no organization scope.")
    if not isinstance(claims.get("agent_ids"), list):
        raise HTTPException(401, "Approval token has no Agent scope.")
    if not isinstance(claims.get("permissions"), list):
        raise HTTPException(401, "Approval token has no permission scope.")
    return claims


def require_scoped_permission(
    actor: dict[str, Any],
    organization_id: str,
    permission: str,
    agent_id: str | None = None,
) -> None:
    if organization_id not in actor["org_ids"]:
        raise HTTPException(403, "Actor is not a member of this organization.")
    if permission not in actor["permissions"]:
        raise HTTPException(403, f"Actor lacks {permission} permission.")
    if agent_id is not None and "*" not in actor["agent_ids"]:
        if agent_id not in actor["agent_ids"]:
            raise HTTPException(403, "Actor is outside this Agent approval scope.")
