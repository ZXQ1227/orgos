from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import pytest
from orgos_api.config import settings
from orgos_api.worker_identity import (
    WorkerDelegationError,
    WorkerDelegationRevoked,
    create_worker_delegation,
    verify_worker_delegation,
    verify_worker_delegation_provenance,
)


@pytest.fixture
def delegation_secret(monkeypatch: pytest.MonkeyPatch) -> str:
    secret = "worker-delegation-test-secret-at-least-32-bytes"
    monkeypatch.setattr(settings, "api_access_token_secret", secret)
    monkeypatch.setattr(settings, "approval_token_secret", None)
    return secret


def test_delegation_is_bound_to_one_run_org_and_agent(
    delegation_secret: str,
) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "actor_type": "human",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["tool.invoke", "org.write"],
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )

    actor = verify_worker_delegation(run)

    assert actor["sub"] == "user:alice"
    assert actor["org_ids"] == [str(organization_id)]
    assert actor["agent_ids"] == [str(agent_id)]
    assert actor["permissions"] == ["org.write", "tool.invoke"]
    assert actor["delegation"]["run_id"] == str(run_id)


def test_delegation_rejects_tampered_payload(delegation_secret: str) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {"sub": "user:alice", "org_ids": ["*"], "agent_ids": ["*"], "permissions": ["org.read"]},
        run_id,
        organization_id,
        agent_id,
    )
    payload["permissions"] = ["*"]
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )

    with pytest.raises(WorkerDelegationError, match="signature"):
        verify_worker_delegation(run)


def test_delegation_rejects_a_different_run_scope(delegation_secret: str) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {"sub": "user:alice", "org_ids": ["*"], "agent_ids": ["*"], "permissions": ["org.read"]},
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=uuid4(),
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )

    with pytest.raises(WorkerDelegationError, match="out of scope"):
        verify_worker_delegation(run)


def test_delegation_rejects_expired_context(
    delegation_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import orgos_api.worker_identity as worker_identity

    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {"sub": "user:alice", "org_ids": ["*"], "agent_ids": ["*"], "permissions": ["org.read"]},
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )
    monkeypatch.setattr(worker_identity.time, "time", lambda: payload["exp"] + 1)

    with pytest.raises(WorkerDelegationError, match="expired"):
        verify_worker_delegation(run)


def test_delegation_requires_a_configured_signing_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "api_access_token_secret", None)
    monkeypatch.setattr(settings, "approval_token_secret", None)

    with pytest.raises(WorkerDelegationError, match="not configured"):
        create_worker_delegation(
            {"sub": "user:alice", "org_ids": ["*"], "agent_ids": ["*"], "permissions": ["org.read"]},
            uuid4(),
            uuid4(),
            uuid4(),
        )



def test_delegation_rejects_principal_outside_run_organization(
    delegation_secret: str,
) -> None:
    with pytest.raises(WorkerDelegationError, match="cannot be delegated"):
        create_worker_delegation(
            {
                "sub": "user:alice",
                "org_ids": [str(uuid4())],
                "agent_ids": ["*"],
                "permissions": ["org.read"],
            },
            uuid4(),
            uuid4(),
            uuid4(),
        )


def test_delegation_does_not_outlive_source_access_token(
    delegation_secret: str,
) -> None:
    import orgos_api.worker_identity as worker_identity

    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    now = int(worker_identity.time.time())
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["org.read"],
            "exp": now + 120,
        },
        run_id,
        organization_id,
        agent_id,
    )
    assert payload["exp"] == now + 120
    assert signature



def test_delegation_rejects_a_revoked_run_before_signature_use(
    delegation_secret: str,
) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["tool.invoke"],
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
        delegation_revoked_at=datetime.now(UTC),
    )

    with pytest.raises(WorkerDelegationRevoked, match="revoked"):
        verify_worker_delegation(run)


def test_worker_delegation_preserves_source_token_and_session_ids(
    delegation_secret: str,
) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["org.write"],
            "jti": "source-token-123",
            "sid": "source-session-456",
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )

    actor = verify_worker_delegation(run)

    assert actor["jti"] == "source-token-123"
    assert actor["sid"] == "source-session-456"
    assert actor["delegation"]["jti"] == payload["jti"]


def test_wildcard_source_permissions_are_attenuated_for_worker(
    delegation_secret: str,
) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:root",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["*"],
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )

    actor = verify_worker_delegation(run)

    assert actor["permissions"] == ["org.read", "org.write", "tool.invoke"]



def test_historical_provenance_accepts_expired_but_validly_signed_delegation(
    delegation_secret: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    import orgos_api.worker_identity as worker_identity

    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "actor_type": "human",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["org.read"],
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
    )
    monkeypatch.setattr(worker_identity.time, "time", lambda: payload["exp"] + 3600)

    actor = verify_worker_delegation_provenance(run)

    assert actor["sub"] == "user:alice"
    assert actor["actor_type"] == "human"
    with pytest.raises(WorkerDelegationError, match="expired"):
        verify_worker_delegation(run)


def test_historical_provenance_rejects_revoked_delegation(
    delegation_secret: str,
) -> None:
    run_id, organization_id, agent_id = uuid4(), uuid4(), uuid4()
    payload, signature = create_worker_delegation(
        {
            "sub": "user:alice",
            "org_ids": ["*"],
            "agent_ids": ["*"],
            "permissions": ["org.read"],
        },
        run_id,
        organization_id,
        agent_id,
    )
    run = SimpleNamespace(
        id=run_id,
        organization_id=organization_id,
        agent_id=agent_id,
        delegation_payload=payload,
        delegation_signature=signature,
        delegation_revoked_at=datetime.now(UTC),
    )

    with pytest.raises(WorkerDelegationRevoked, match="revoked"):
        verify_worker_delegation_provenance(run)
