import ast
import base64
import hashlib
import hmac
import json
import time
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from orgos_api import main as main_module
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
        "POST",
        "/api/v1/organizations/abc/tasks/task/execution-runs/run/delegation/revoke",
    ) == "execution.manage"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/tool-recovery/cases"
    ) == "tool.recovery.read"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/tool-recovery/cases/id/evidence"
    ) == "tool.recovery.evidence"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/tool-recovery/cases/id/resolve"
    ) == "tool.recovery.resolve"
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
        "POST", "/api/v1/organizations/abc/candidate-policies"
    ) == "experience.policy.manage"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/candidate-policies/id/approval"
    ) == "experience.policy.manage"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/candidate-policies/id/disable"
    ) == "experience.policy.manage"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/candidate-policies/id/decisions"
    ) == "org.read"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/skill-candidates"
    ) == "org.read"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/skill-candidates/id"
    ) == "org.read"
    assert permission_for_request(
        "POST",
        "/api/v1/organizations/abc/skill-candidates/id/evaluations/eval/release/prepare",
    ) == "experience.candidate.release"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/skill-candidates/id/releases"
    ) == "org.read"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/governance/grants"
    ) == "skill_release.governance.manage"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/governance/grants/grant/revoke"
    ) == "skill_release.governance.manage"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/publication-approvals"
    ) == "skill_release.approve"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/publish"
    ) == "skill_release.publish"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/deprecate"
    ) == "skill_release.deprecate"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/skill-releases/release/revoke"
    ) == "skill_release.revoke"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/skill-releases/release/channels/stable"
    ) == "org.read"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/experiences/id/candidates"
    ) == "experience.candidate.create"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/experiences/id/assessments"
    ) == "org.write"
    assert permission_for_request(
        "GET", "/api/v1/organizations/abc/experiences/id/assessments"
    ) == "org.read"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/experiences/id/decision"
    ) == "org.write"
    assert permission_for_request(
        "POST", "/api/v1/organizations/abc/experiences/id/archive"
    ) == "org.write"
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

            missing_execution_manage = _token(secret, {
                "iss": "orgos", "aud": "orgos-api", "sub": "user:alice",
                "exp": int(time.time()) + 300, "org_ids": [organization_id],
                "agent_ids": ["*"], "permissions": ["execution.approve"],
            })
            response = client.post(
                f"/api/v1/organizations/{organization_id}/tasks/{uuid4()}/"
                f"execution-runs/{uuid4()}/delegation/revoke",
                headers={"Authorization": f"Bearer {missing_execution_manage}"},
                json={"reason": "Not authorized to revoke"},
            )
            assert response.status_code == 403

            missing_policy_governance = _token(secret, {
                "iss": "orgos", "aud": "orgos-api", "sub": "user:alice",
                "exp": int(time.time()) + 300, "org_ids": [organization_id],
                "agent_ids": ["*"], "permissions": ["org.write"],
            })
            response = client.post(
                f"/api/v1/organizations/{organization_id}/candidate-policies",
                headers={"Authorization": f"Bearer {missing_policy_governance}"},
                json={
                    "version": "candidate-v1",
                    "min_occurrences": 3,
                    "min_score": 80,
                    "allowed_scoring_policy_versions": ["ce1-quality-v1"],
                },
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


def test_every_business_api_router_uses_the_central_authorization_dependency() -> None:
    tree = ast.parse(Path(main_module.__file__).read_text())
    include_calls = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "include_router"
        and node.args
        and isinstance(node.args[0], ast.Name)
    ]
    router_names = {node.args[0].id for node in include_calls}
    assert router_names == {
        "health_router",
        "api_router",
        "planning_router",
        "operations_router",
        "dispatch_router",
        "execution_router",
        "experience_router",
        "experience_candidate_read_router",
        "experience_candidate_policy_router",
        "runtime_router",
        "tool_router",
        "recovery_router",
        "identity_revocation_router",
        "global_identity_revocation_router",
        "memory_router",
        "candidate_evaluation_router",
        "candidate_review_router",
        "skill_release_router",
    }
    for call in include_calls:
        if call.args[0].id == "health_router":
            continue
        dependencies = next(
            (keyword.value for keyword in call.keywords if keyword.arg == "dependencies"),
            None,
        )
        assert isinstance(dependencies, ast.List)
        assert any(
            isinstance(item, ast.Call)
            and isinstance(item.func, ast.Name)
            and item.func.id == "Depends"
            and item.args
            and isinstance(item.args[0], ast.Name)
            and item.args[0].id == "authorize_api_request"
            for item in dependencies.elts
        ), f"{call.args[0].id} is missing central API authorization"
