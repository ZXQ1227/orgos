import copy
import json
import re
from collections.abc import Iterable
from uuid import UUID

from jsonschema import Draft202012Validator, SchemaError
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession

from orgos_api.config import settings
from orgos_api.execution_provider import ProviderTool
from orgos_api.models import AgentInstance, AgentToolGrant, ToolDefinition

SUPPORTED_TOOL_EXECUTORS = {
    "calculator": "in_process",
    "python_sandbox": "isolated_container",
}
FUNCTION_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
MAX_TOOL_DESCRIPTION_CHARS = 1024
MAX_TOOL_SCHEMA_BYTES = 16_000
MAX_PROVIDER_TOOLS = 20
SUPPORTED_PROVIDERS = frozenset({"openai", "openai-compatible"})


class AgentToolDiscoveryError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def project_provider_tools(definitions: Iterable[ToolDefinition]) -> tuple[ProviderTool, ...]:
    """Project already-authorized registry definitions into provider function schemas."""
    projected: list[ProviderTool] = []
    for definition in sorted(definitions, key=lambda item: item.code):
        if (
            not definition.enabled
            or SUPPORTED_TOOL_EXECUTORS.get(definition.code) != definition.execution_mode
        ):
            continue
        if not FUNCTION_NAME_PATTERN.fullmatch(definition.code):
            raise AgentToolDiscoveryError("invalid_tool_function_name", "Invalid provider function name.")
        if not isinstance(definition.description, str) or not definition.description.strip():
            raise AgentToolDiscoveryError("invalid_tool_description", "Tool description is empty.")
        if len(definition.description) > MAX_TOOL_DESCRIPTION_CHARS:
            raise AgentToolDiscoveryError("tool_description_too_long", "Tool description exceeds 1024 chars.")
        schema = definition.input_schema
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise AgentToolDiscoveryError("invalid_tool_schema", "Tool schema must be an object schema.")
        try:
            Draft202012Validator.check_schema(schema)
            encoded = json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        except (SchemaError, TypeError, ValueError) as exc:
            raise AgentToolDiscoveryError(
                "invalid_tool_schema", "Tool schema is invalid JSON Schema."
            ) from exc
        if len(encoded) > MAX_TOOL_SCHEMA_BYTES:
            raise AgentToolDiscoveryError("tool_schema_too_large", "Tool schema exceeds 16 KB.")
        projected.append(ProviderTool(definition.code, definition.description, copy.deepcopy(schema)))
    if len(projected) > MAX_PROVIDER_TOOLS:
        raise AgentToolDiscoveryError(
            "too_many_provider_tools", f"Agent has more than {MAX_PROVIDER_TOOLS} provider-visible tools."
        )
    return tuple(projected)


async def discover_agent_provider_tools(
    session: AsyncSession, organization_id: UUID, agent_id: UUID
) -> tuple[ProviderTool, ...]:
    """Return enabled, compatible tools explicitly granted to this Agent in this organization."""
    agent = await session.scalar(select(AgentInstance).where(
        AgentInstance.id == agent_id, AgentInstance.organization_id == organization_id
    ))
    if agent is None:
        raise AgentToolDiscoveryError("agent_not_found", "Agent does not exist in this organization.")
    if agent.provider not in SUPPORTED_PROVIDERS:
        raise AgentToolDiscoveryError(
            "provider_tool_calling_unsupported",
            "The configured Agent provider does not support function calling.",
        )
    rows = await session.scalars(
        select(ToolDefinition)
        .join(AgentToolGrant, and_(
            AgentToolGrant.tool_code == ToolDefinition.code,
            AgentToolGrant.organization_id == organization_id,
            AgentToolGrant.agent_id == agent_id,
            AgentToolGrant.enabled.is_(True),
        ))
        .where(ToolDefinition.enabled.is_(True))
        .order_by(ToolDefinition.code)
    )
    definitions = rows.all()
    if not settings.sandbox_python_enabled:
        definitions = [item for item in definitions if item.code != "python_sandbox"]
    return project_provider_tools(definitions)
