# isort: off
import base64
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
# isort: on

from orgos_api import sandbox_identity as api_sandbox_identity
from orgos_api.config import settings
from orgos_sandbox import identity as sandbox_identity
from orgos_sandbox.identity import SandboxIdentityError as SandboxVerifierError


def _b64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode().rstrip("=")


@pytest.fixture
def sandbox_keys(monkeypatch: pytest.MonkeyPatch, tmp_path):
    private_key = Ed25519PrivateKey.generate()
    private_bytes = private_key.private_bytes(
        serialization.Encoding.Raw,
        serialization.PrivateFormat.Raw,
        serialization.NoEncryption(),
    )
    public_bytes = private_key.public_key().public_bytes(
        serialization.Encoding.Raw,
        serialization.PublicFormat.Raw,
    )
    monkeypatch.setattr(settings, "sandbox_signing_private_key", _b64(private_bytes))
    monkeypatch.setattr(settings, "sandbox_invocation_ttl_seconds", 60)
    monkeypatch.setenv("SANDBOX_SIGNING_PUBLIC_KEY", _b64(public_bytes))
    monkeypatch.setattr(
        sandbox_identity, "STATE_PATH", str(tmp_path / "replay.sqlite3")
    )
    return private_key


def _actor() -> dict:
    return {
        "iss": "orgos",
        "sub": "user:sandbox-test",
        "actor_type": "human",
        "delegation": {"jti": str(uuid4())},
    }


def _call() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid4(),
        organization_id=uuid4(),
        agent_id=uuid4(),
        run_id=uuid4(),
        tool_code="python_sandbox",
        tool_version="1.0.0",
    )


def test_signed_invocation_is_verified_and_correlated(sandbox_keys) -> None:
    code = "print('sandbox')"
    envelope, payload = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), code, 3)

    verified = sandbox_identity.verify_and_consume_invocation(envelope, code)

    assert verified == payload
    assert verified["aud"] == "orgos-sandbox-executor"
    assert verified["effective_permissions"] == ["sandbox.execute"]
    assert verified["revocation_generation"] == 3
    assert api_sandbox_identity.verify_sandbox_response(
        {
            "invocation_id": payload["invocation_id"],
            "input_hash": payload["input_hash"],
            "result": {"exit_code": 0, "stdout": "sandbox", "stderr": "", "timed_out": False},
        },
        payload,
    )["exit_code"] == 0


def test_replayed_invocation_is_rejected_after_state_persists(sandbox_keys) -> None:
    code = "print('once')"
    envelope, _ = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), code, 0)

    sandbox_identity.verify_and_consume_invocation(envelope, code)

    with pytest.raises(SandboxVerifierError, match="already consumed"):
        sandbox_identity.verify_and_consume_invocation(envelope, code)


def test_wrong_code_input_hash_is_rejected_before_nonce_consumption(sandbox_keys) -> None:
    envelope, _ = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), "print('expected')", 0)

    with pytest.raises(SandboxVerifierError, match="claims"):
        sandbox_identity.verify_and_consume_invocation(envelope, "print('other')")


def test_tampered_audience_is_rejected(sandbox_keys) -> None:
    envelope, _ = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), "print(1)", 0)
    envelope["payload"]["aud"] = "another-service"

    with pytest.raises(SandboxVerifierError, match="signature"):
        sandbox_identity.verify_and_consume_invocation(envelope, "print(1)")


def test_response_cannot_be_rebound_to_another_invocation(sandbox_keys) -> None:
    envelope, payload = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), "print(1)", 0)

    with pytest.raises(api_sandbox_identity.SandboxIdentityError, match="correlation"):
        api_sandbox_identity.verify_sandbox_response(
            {
                "invocation_id": str(uuid4()),
                "input_hash": payload["input_hash"],
                "result": {},
            },
            payload,
        )


def test_missing_public_key_fails_closed(sandbox_keys, monkeypatch) -> None:
    monkeypatch.delenv("SANDBOX_SIGNING_PUBLIC_KEY")

    with pytest.raises(SandboxVerifierError, match="not configured"):
        sandbox_identity.verify_and_consume_invocation(
            {"payload": {}, "signature": "invalid"}, "print(1)"
        )


def test_expired_invocation_is_rejected(sandbox_keys) -> None:
    code = "print(1)"
    envelope, payload = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), code, 0)
    payload["iat"] = int(time.time()) - 120
    payload["exp"] = int(time.time()) - 1
    signature = sandbox_keys.sign(sandbox_identity._canonical_json(payload))
    envelope["signature"] = _b64(signature)

    with pytest.raises(SandboxVerifierError, match="claims"):
        sandbox_identity.verify_and_consume_invocation(envelope, code)


def test_trusted_signature_with_wrong_audience_is_rejected(sandbox_keys) -> None:
    code = "print(1)"
    envelope, payload = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), code, 0)
    payload["aud"] = "orgos-worker"
    envelope["signature"] = _b64(sandbox_keys.sign(sandbox_identity._canonical_json(payload)))

    with pytest.raises(SandboxVerifierError, match="claims"):
        sandbox_identity.verify_and_consume_invocation(envelope, code)


def test_trusted_signature_cannot_expand_sandbox_permissions(sandbox_keys) -> None:
    code = "print(1)"
    envelope, payload = api_sandbox_identity.create_sandbox_envelope(_actor(), _call(), code, 0)
    payload["effective_permissions"] = ["sandbox.execute", "org.admin"]
    envelope["signature"] = _b64(sandbox_keys.sign(sandbox_identity._canonical_json(payload)))

    with pytest.raises(SandboxVerifierError, match="claims"):
        sandbox_identity.verify_and_consume_invocation(envelope, code)
