import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Header, HTTPException

from orgos_api.config import settings


def _decode_segment(value: str) -> bytes:
    try:
        padded = value + "=" * (-len(value) % 4)
        return base64.b64decode(padded, altchars=b"-_", validate=True)
    except (ValueError, TypeError) as exc:
        raise ValueError("Invalid base64url segment") from exc


def _token_secret() -> str | None:
    # APPROVAL_TOKEN_SECRET remains a compatibility fallback for existing identity issuers.
    return settings.api_access_token_secret or settings.approval_token_secret


def _parse_actor(authorization: str | None) -> dict[str, Any]:
    secret = _token_secret()
    if not secret or len(secret) < 32:
        raise HTTPException(
            503,
            "API authentication is not configured. Set API_ACCESS_TOKEN_SECRET.",
        )
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401, "A signed OrgOS API bearer token is required.")
    token = authorization[7:].strip()
    parts = token.split(".")
    if len(parts) != 3 or any(not part for part in parts):
        raise HTTPException(401, "Malformed API access token.")
    encoded_header, encoded_payload, encoded_signature = parts
    signed = f"{encoded_header}.{encoded_payload}".encode()
    expected = hmac.new(secret.encode(), signed, hashlib.sha256).digest()
    try:
        supplied = _decode_segment(encoded_signature)
        header = json.loads(_decode_segment(encoded_header))
        claims = json.loads(_decode_segment(encoded_payload))
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(401, "Malformed API access token.") from exc
    if not isinstance(header, dict) or not isinstance(claims, dict):
        raise HTTPException(401, "Malformed API access token.")
    if header.get("alg") != "HS256" or not hmac.compare_digest(expected, supplied):
        raise HTTPException(401, "Invalid API access token signature.")
    now = int(time.time())
    if not isinstance(claims.get("exp"), int) or claims["exp"] <= now:
        raise HTTPException(401, "API access token has expired.")
    if claims.get("iss") != "orgos" or claims.get("aud") != "orgos-api":
        raise HTTPException(401, "API access token issuer or audience is invalid.")
    if not isinstance(claims.get("sub"), str) or not claims["sub"].strip():
        raise HTTPException(401, "API access token has no subject.")
    if not isinstance(claims.get("org_ids"), list) or not all(
        isinstance(value, str) and value for value in claims["org_ids"]
    ):
        raise HTTPException(401, "API access token has invalid organization scope.")
    if not isinstance(claims.get("agent_ids"), list) or not all(
        isinstance(value, str) and value for value in claims["agent_ids"]
    ):
        raise HTTPException(401, "API access token has invalid Agent scope.")
    if not isinstance(claims.get("permissions"), list) or not all(
        isinstance(value, str) and value for value in claims["permissions"]
    ):
        raise HTTPException(401, "API access token has invalid permissions.")
    if "iat" in claims and (
        not isinstance(claims["iat"], int) or claims["iat"] > now + 60
    ):
        raise HTTPException(401, "API access token issued-at claim is invalid.")
    if "nbf" in claims and (
        not isinstance(claims["nbf"], int) or claims["nbf"] > now
    ):
        raise HTTPException(401, "API access token is not yet valid.")
    for claim_name in ("jti", "sid"):
        if claim_name in claims and (
            not isinstance(claims[claim_name], str) or not claims[claim_name].strip()
        ):
            raise HTTPException(401, f"API access token {claim_name} claim is invalid.")
    if claims.get("actor_type", "human") not in {"human", "service"}:
        raise HTTPException(401, "API access token actor type is invalid.")
    return claims


async def get_current_actor(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    return _parse_actor(authorization)


async def get_approval_actor(
    authorization: str | None = Header(default=None),
) -> dict[str, Any]:
    # The same verified principal token is used by route policy and privileged Tool actions.
    return _parse_actor(authorization)


def require_scoped_permission(
    actor: dict[str, Any],
    organization_id: str,
    permission: str,
    agent_id: str | None = None,
) -> None:
    org_ids = actor["org_ids"]
    permissions = actor["permissions"]
    if "*" not in org_ids and organization_id not in org_ids:
        raise HTTPException(403, "Actor is not a member of this organization.")
    if "*" not in permissions and "org.admin" not in permissions and permission not in permissions:
        raise HTTPException(403, f"Actor lacks {permission} permission.")
    if agent_id is not None and "*" not in actor["agent_ids"]:
        if agent_id not in actor["agent_ids"]:
            raise HTTPException(403, "Actor is outside this Agent scope.")
