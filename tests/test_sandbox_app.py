# isort: off
import pytest
from fastapi import HTTPException
# isort: on

from orgos_sandbox.app import ExecuteRequest, execute


@pytest.mark.asyncio
async def test_invalid_identity_is_rejected_before_user_process_starts(monkeypatch):
    from orgos_sandbox import app as sandbox_app

    monkeypatch.delenv("SANDBOX_SIGNING_PUBLIC_KEY", raising=False)
    process_started = False

    async def forbidden_process(*args, **kwargs):
        nonlocal process_started
        process_started = True
        raise AssertionError("untrusted code must never start")

    monkeypatch.setattr(sandbox_app.asyncio, "create_subprocess_exec", forbidden_process)

    with pytest.raises(HTTPException) as exc:
        await execute(ExecuteRequest(code="print('not run')", envelope={
            "payload": {},
            "signature": "invalid",
        }))

    assert exc.value.status_code == 401
    assert process_started is False
