import base64
import hashlib
import hmac
import json
import time
from uuid import uuid4

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from orgos_api.api_authorization import permission_for_request
from orgos_api.approval_auth import _parse_actor
from orgos_api.config import settings
from orgos_api.main import app


def _segment(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _token(secret: str, claims: dict) -> str:
    header = _segment({"alg": "HS256", "typ": "JWT"})
    payload = _segment(claims)
    signed = f"{header}.{payload}".encode()
    signature = hmac.new(secret.encode(), signed, hashlib.sha256).digest()
    return f"{header}.{payload}." + base64.urlsafe_b64encode(signature).decode().rstrip("=")


def test_route_permission_mapping_is_sensitive_by_operation() -> None:
    assert permission_for_request("GET", "/api/v1/organizations/abc/tasks") == "org.read"
    assert permission_for_request("POST", "/api/v1/organizations/abc/tasks") == "org.write"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/execution-runs/run/tool-calls"
    ) == "tool.invoke"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/execution-runs/run/approval"
    ) == "execution.approve"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/tool-recovery/cases/id/resolve"
    ) == "tool.recovery.manage"
    assert permission_for_request(
        "PUT", "/api/v1/organizations/abc/runtime-policy"
    ) == "runtime.policy.manage"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/audit-events"
    ) == "org.audit.read"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/execution-runs/run/tool-calls/call/audit-events"
    ) == "tool.audit.read"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/goals/goal/plans"
    ) == "planning.write"


def test_api_token_rejects_missing_or_wrong_audience(monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "test-api-access-token-secret-at-least-32-characters"
    monkeypatch.setattr(settings, "api_access_token_secret", secret)
    with pytest.raises(HTTPException) as missing:
        _parse_actor(None)
    assert missing.value.status_code == 401

    token = _token(secret, {
        "iss": "orgos", "aud": "another-api", "sub": "user:alice",
        "exp": int(time.time()) + 300, "org_ids": [str(uuid4())],
        "agent_ids": ["*"], "permissions": ["*"],
    })
    with pytest.raises(HTTPException) as wrong_audience:
        _parse_actor(f"Bearer {token}")
    assert wrong_audience.value.status_code == 401


def test_business_api_requires_authentication_and_health_remains_public(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api.api_authorization import authorize_api_request

    monkeypatch.setattr(
        settings, "api_access_token_secret",
        "test-api-access-token-secret-at-least-32-characters",
    )
    previous = app.dependency_overrides.pop(authorize_api_request, None)
    try:
        with TestClient(app) as client:
            assert client.get("/health/live").status_code == 200
            assert client.get("/api/v1/organizations").status_code == 401
    finally:
        if previous is not None:
            app.dependency_overrides[authorize_api_request] = previous


def test_tenant_scope_and_route_permission_are_enforced(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api.api_authorization import authorize_api_request

    secret = "test-api-access-token-secret-at-least-32-characters"
    monkeypatch.setattr(settings, "api_access_token_secret", secret)
    previous = app.dependency_overrides.pop(authorize_api_request, None)
    organization_id = str(uuid4())
    try:
        with TestClient(app) as client:
            outside_tenant = _token(secret, {
                "iss": "orgos", "aud": "orgos-api", "sub": "user:alice",
                "exp": int(time.time()) + 300, "org_ids": [str(uuid4())],
                "agent_ids": ["*"], "permissions": ["*"],
            })
            response = client.get(
                f"/api/v1/organizations/{organization_id}/tasks",
                headers={"Authorization": f"Bearer {outside_tenant}"},
            )
            assert response.status_code == 403

            missing_permission = _token(secret, {
                "iss": "orgos", "aud": "orgos-api", "sub": "user:alice",
                "exp": int(time.time()) + 300, "org_ids": [organization_id],
                "agent_ids": ["*"], "permissions": ["org.read"],
            })
            response = client.post(
                f"/api/v1/organizations/{organization_id}/tasks",
                headers={"Authorization": f"Bearer {missing_permission}"},
                json={"title": "not allowed", "description": "test"},
            )
            assert response.status_code == 403
    finally:
        if previous is not None:
            app.dependency_overrides[authorize_api_request] = previous


def test_agent_scope_is_deny_by_default_for_agent_resources() -> None:
    from orgos_api.api_authorization import current_actor_context, require_current_agent_scope

    token = current_actor_context.set({
        "sub": "user:alice",
        "actor_type": "human",
        "org_ids": [str(uuid4())],
        "agent_ids": [str(uuid4())],
        "permissions": ["org.read"],
    })
    try:
        with pytest.raises(HTTPException) as denied:
            require_current_agent_scope(str(uuid4()))
        assert denied.value.status_code == 403
    finally:
        current_actor_context.reset(token)


def test_agent_path_is_limited_to_token_agent_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from orgos_api.api_authorization import authorize_api_request

    secret = "test-api-access-token-secret-at-least-32-characters"
    monkeypatch.setattr(settings, "api_access_token_secret", secret)
    previous = app.dependency_overrides.pop(authorize_api_request, None)
    organization_id = str(uuid4())
    requested_agent_id = str(uuid4())
    try:
        token = _token(secret, {
            "iss": "orgos", "aud": "orgos-api", "sub": "user:alice",
            "exp": int(time.time()) + 300, "org_ids": [organization_id],
            "agent_ids": [str(uuid4())], "permissions": ["org.read"],
        })
        with TestClient(app) as client:
            response = client.get(
                f"/api/v1/organizations/{organization_id}/agents/{requested_agent_id}/capabilities",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 403
    finally:
        if previous is not None:
            app.dependency_overrides[authorize_api_request] = previous


def test_every_business_api_route_declares_the_central_authorization_dependency() -> None:
    from fastapi.routing import APIRoute

    from orgos_api.api_authorization import authorize_api_request

    business_routes = [
        route for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/api/v1/")
    ]
    assert business_routes
    for route in business_routes:
        assert any(
            dependency.call is authorize_api_request
            for dependency in route.dependant.dependencies
        ), f"{route.methods} {route.path} is missing central authorization"
