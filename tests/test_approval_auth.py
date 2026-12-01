import base64
import hashlib
import hmac
import json
import time

import pytest
from fastapi import HTTPException
from orgos_api.approval_auth import get_approval_actor
from orgos_api.config import settings


def _segment(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _token(secret: str, claims: dict, algorithm: str = "HS256") -> str:
    header = _segment({"alg": algorithm, "typ": "JWT"})
    payload = _segment(claims)
    signed = f"{header}.{payload}".encode()
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).decode().rstrip("=")
    return f"{header}.{payload}.{encoded_signature}"


@pytest.mark.asyncio
async def test_approval_actor_accepts_valid_scoped_token(monkeypatch) -> None:
    monkeypatch.setattr(settings, "approval_token_secret", "test-approval-secret-for-unit-tests-32chars")
    claims = {
        "iss": "orgos",
        "aud": "orgos-api",
        "sub": "user:alice",
        "exp": int(time.time()) + 300,
        "org_ids": ["org-1"],
        "agent_ids": ["agent-1"],
        "permissions": ["tool.approve", "tool.approve.high"],
    }

    token = _token("test-approval-secret-for-unit-tests-32chars", claims)
    actor = await get_approval_actor(f"Bearer {token}")

    assert actor["sub"] == "user:alice"
    assert actor["org_ids"] == ["org-1"]
    assert "tool.approve.high" in actor["permissions"]


@pytest.mark.asyncio
async def test_approval_actor_rejects_invalid_signature(monkeypatch) -> None:
    monkeypatch.setattr(settings, "approval_token_secret", "test-approval-secret-for-unit-tests-32chars")
    claims = {
        "iss": "orgos",
        "aud": "orgos-api",
        "sub": "user:alice",
        "exp": int(time.time()) + 300,
        "org_ids": ["org-1"],
        "agent_ids": ["*"],
        "permissions": ["tool.approve"],
    }

    with pytest.raises(HTTPException) as error:
        await get_approval_actor(f"Bearer {_token('wrong-approval-secret-for-unit-tests-32chars', claims)}")

    assert error.value.status_code == 401


@pytest.mark.asyncio
async def test_approval_actor_fails_closed_when_secret_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(settings, "approval_token_secret", None)

    with pytest.raises(HTTPException) as error:
        await get_approval_actor("Bearer token")

    assert error.value.status_code == 503
