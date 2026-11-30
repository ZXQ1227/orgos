import pytest
from orgos_api.tool_runtime import _calculate


def test_calculator_supports_bounded_arithmetic() -> None:
    assert _calculate("(12 + 8) * 2") == 40
    assert _calculate("-5 + 2.5") == -2.5


@pytest.mark.parametrize(
    "expression",
    [
        "__import__('os').system('id')",
        "open('/etc/passwd').read()",
        "[x for x in range(10)]",
        "2 ** 99",
    ],
)
def test_calculator_rejects_non_arithmetic_or_excessive_expressions(expression: str) -> None:
    with pytest.raises((ValueError, SyntaxError)):
        _calculate(expression)


def test_calculator_rejects_division_by_zero() -> None:
    with pytest.raises(ZeroDivisionError):
        _calculate("1 / 0")


from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

from orgos_api.tool_runtime import resume_parent_after_tool_call


@pytest.mark.asyncio
async def test_resume_parent_appends_provider_tool_result_once() -> None:
    call_id = uuid4()
    run_id = uuid4()
    organization_id = uuid4()
    provider_call_id = "call_provider_123"
    call = SimpleNamespace(
        id=call_id,
        run_id=run_id,
        organization_id=organization_id,
        status="completed",
        result_json={"value": 42},
        error_code=None,
        error_message=None,
    )
    parent = SimpleNamespace(
        id=run_id,
        status="awaiting_tool_result",
        cancel_requested_at=None,
        attempt_count=1,
        next_attempt_at=None,
        lease_owner="worker",
        lease_expires_at="lease",
    )
    linked = SimpleNamespace(payload={
        "tool_call_id": str(call_id),
        "provider_call_id": provider_call_id,
    })
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, linked, None]),
        add=AsyncMock(),
        commit=AsyncMock(),
    )

    resumed = await resume_parent_after_tool_call(session, call_id)

    assert resumed is True
    assert parent.status == "queued"
    assert parent.next_attempt_at is None
    assert parent.lease_owner is None
    assert parent.lease_expires_at is None
    messages = [
        item.payload["message"]
        for item in session.add.call_args_list
        if getattr(item.args[0], "event_type", None) == "provider.message"
    ]
    assert messages == [{
        "role": "tool",
        "tool_call_id": provider_call_id,
        "content": '{"value": 42}',
    }]
    session.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_resume_parent_does_not_duplicate_existing_tool_result() -> None:
    call_id = uuid4()
    call = SimpleNamespace(
        id=call_id,
        run_id=uuid4(),
        organization_id=uuid4(),
        status="completed",
    )
    parent = SimpleNamespace(
        status="awaiting_tool_result",
        cancel_requested_at=None,
        next_attempt_at=None,
        lease_owner=None,
        lease_expires_at=None,
    )
    linked = SimpleNamespace(payload={
        "tool_call_id": str(call_id),
        "provider_call_id": "call_provider_123",
    })
    session = SimpleNamespace(
        scalar=AsyncMock(side_effect=[call, parent, linked, uuid4()]),
        add=AsyncMock(),
        commit=AsyncMock(),
    )

    resumed = await resume_parent_after_tool_call(session, call_id)

    assert resumed is True
    assert parent.status == "queued"
    assert not any(
        getattr(item.args[0], "event_type", None) == "provider.message"
        for item in session.add.call_args_list
    )
    session.commit.assert_awaited_once()
