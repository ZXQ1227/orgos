from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from orgos_api.tool_discovery import (
    AgentToolDiscoveryError,
    discover_agent_provider_tools,
    project_provider_tools,
)
from sqlalchemy.dialects import postgresql


def definition(
    code: str = "calculator",
    *,
    enabled: bool = True,
    execution_mode: str = "in_process",
    schema: dict | None = None,
    description: str = "Evaluate bounded arithmetic.",
) -> SimpleNamespace:
    return SimpleNamespace(
        code=code,
        enabled=enabled,
        execution_mode=execution_mode,
        input_schema=schema or {
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
            "additionalProperties": False,
        },
        description=description,
    )


def test_projection_is_stable_and_only_includes_supported_enabled_tools() -> None:
    tools = project_provider_tools([
        definition("python_sandbox", execution_mode="isolated_container"),
        definition("disabled", enabled=False),
        definition("unsupported", execution_mode="remote_shell"),
        definition("unregistered_executor"),
        definition("calculator"),
    ])

    assert [tool.name for tool in tools] == ["calculator", "python_sandbox"]
    assert tools[0].parameters["additionalProperties"] is False


def test_projection_copies_schema_instead_of_sharing_registry_mutable_state() -> None:
    source = definition()
    projected = project_provider_tools([source])
    projected[0].parameters["properties"]["expression"]["type"] = "integer"

    assert source.input_schema["properties"]["expression"]["type"] == "string"


@pytest.mark.parametrize(
    ("item", "error_code"),
    [
        (definition("bad name"), "invalid_tool_function_name"),
        (definition(description="  "), "invalid_tool_description"),
        (definition(schema={"type": "array"}), "invalid_tool_schema"),
        (
            definition(schema={"type": "object", "properties": {"x": {"type": "not-a-type"}}}),
            "invalid_tool_schema",
        ),
        (definition(description="x" * 1025), "tool_description_too_long"),
    ],
)
def test_projection_fails_closed_for_invalid_provider_definitions(item, error_code: str) -> None:
    with pytest.raises(AgentToolDiscoveryError) as exc:
        project_provider_tools([item])

    assert exc.value.code == error_code


@pytest.mark.asyncio
async def test_discovery_scopes_agent_and_grant_to_same_organization() -> None:
    organization_id = uuid4()
    agent_id = uuid4()
    result = SimpleNamespace(all=lambda: [definition()])
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace(id=agent_id, provider="openai-compatible")),
        scalars=AsyncMock(return_value=result),
    )

    tools = await discover_agent_provider_tools(session, organization_id, agent_id)

    assert [tool.name for tool in tools] == ["calculator"]
    agent_query = session.scalar.await_args.args[0]
    grant_query = session.scalars.await_args.args[0]
    agent_sql = str(agent_query.compile(dialect=postgresql.dialect()))
    grant_sql = str(grant_query.compile(dialect=postgresql.dialect()))
    assert "agent_instances.organization_id" in agent_sql
    assert "agent_instances.id" in agent_sql
    assert "agent_tool_grants.organization_id" in grant_sql
    assert "agent_tool_grants.agent_id" in grant_sql
    assert "agent_tool_grants.enabled IS true" in grant_sql
    assert "tool_definitions.enabled IS true" in grant_sql


@pytest.mark.asyncio
async def test_discovery_rejects_agent_from_another_organization() -> None:
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=None),
        scalars=AsyncMock(),
    )

    with pytest.raises(AgentToolDiscoveryError) as exc:
        await discover_agent_provider_tools(session, uuid4(), uuid4())

    assert exc.value.code == "agent_not_found"
    session.scalars.assert_not_awaited()



@pytest.mark.asyncio
async def test_discovery_rejects_provider_without_function_calling_support() -> None:
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace(id=uuid4(), provider="mock")),
        scalars=AsyncMock(),
    )

    with pytest.raises(AgentToolDiscoveryError) as exc:
        await discover_agent_provider_tools(session, uuid4(), uuid4())

    assert exc.value.code == "provider_tool_calling_unsupported"
    session.scalars.assert_not_awaited()


@pytest.mark.asyncio
async def test_discovery_hides_python_sandbox_when_server_gate_is_disabled(monkeypatch) -> None:
    monkeypatch.setattr("orgos_api.tool_discovery.settings.sandbox_python_enabled", False)
    session = SimpleNamespace(
        scalar=AsyncMock(return_value=SimpleNamespace(provider="openai-compatible")),
        scalars=AsyncMock(return_value=SimpleNamespace(
            all=lambda: [
                definition("calculator"),
                definition("python_sandbox", execution_mode="isolated_container"),
            ]
        )),
    )

    tools = await discover_agent_provider_tools(session, uuid4(), uuid4())

    assert [tool.name for tool in tools] == ["calculator"]
