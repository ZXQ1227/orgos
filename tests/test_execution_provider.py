import os

import pytest
from orgos_api.config import settings
from orgos_api.execution_provider import (
    MockProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderTool,
    build_chat_completion_request,
    parse_chat_completion,
)


def test_build_request_omits_tool_fields_when_no_tools() -> None:
    request = build_chat_completion_request("test-model", [{"role": "user", "content": "hello"}])

    assert request == {
        "model": "test-model",
        "temperature": 0.2,
        "messages": [{"role": "user", "content": "hello"}],
    }


def test_build_request_projects_tools_and_disables_parallel_calls() -> None:
    tool = ProviderTool(
        name="calculator",
        description="Evaluate bounded arithmetic.",
        parameters={
            "type": "object",
            "properties": {"expression": {"type": "string"}},
            "required": ["expression"],
            "additionalProperties": False,
        },
    )

    request = build_chat_completion_request(
        "test-model",
        [{"role": "user", "content": "calculate"}],
        [tool],
    )

    assert request["tools"] == [
        {
            "type": "function",
            "function": {
                "name": "calculator",
                "description": "Evaluate bounded arithmetic.",
                "parameters": tool.parameters,
            },
        }
    ]
    assert request["tool_choice"] == "auto"
    assert request["parallel_tool_calls"] is False


def test_parse_text_only_completion_and_usage() -> None:
    result = parse_chat_completion(
        {
            "choices": [
                {
                    "message": {"role": "assistant", "content": "Done.",},
                    "finish_reason": "stop",
                }
            ],
            "usage": {"prompt_tokens": 12, "completion_tokens": 4},
        }
    )

    assert result.content == "Done."
    assert result.tool_calls == ()
    assert result.finish_reason == "stop"
    assert result.input_tokens == 12
    assert result.output_tokens == 4


def test_parse_single_tool_call_preserves_provider_message_and_call_id() -> None:
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_123",
                "type": "function",
                "function": {"name": "calculator", "arguments": '{"expression":"2 + 2"}'},
            }
        ],
    }
    result = parse_chat_completion(
        {
            "choices": [{"message": message, "finish_reason": "tool_calls"}],
            "usage": {"prompt_tokens": 30, "completion_tokens": 8},
        }
    )

    assert result.content is None
    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].id == "call_123"
    assert result.tool_calls[0].name == "calculator"
    assert result.tool_calls[0].arguments == {"expression": "2 + 2"}
    assert result.tool_calls[0].raw_arguments == '{"expression":"2 + 2"}'
    assert result.assistant_message == message
    assert result.finish_reason == "tool_calls"


@pytest.mark.parametrize(
    ("message", "code"),
    [
        (
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "function": {"name": "calculator", "arguments": "[]"}}
                ],
            },
            "invalid_tool_arguments",
        ),
        (
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "function": {"name": "calculator", "arguments": '{"x":1,"x":2}'}}
                ],
            },
            "invalid_tool_arguments",
        ),
        (
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "function": {"name": "calculator", "arguments": "{bad"}}
                ],
            },
            "invalid_tool_arguments",
        ),
        (
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "", "function": {"name": "calculator", "arguments": "{}"}}
                ],
            },
            "invalid_tool_call_id",
        ),
        (
            {
                "role": "assistant",
                "tool_calls": [
                    {"id": "call_1", "function": {"name": "", "arguments": "{}"}}
                ],
            },
            "invalid_tool_name",
        ),
    ],
)
def test_parse_rejects_malformed_tool_calls(message: dict, code: str) -> None:
    with pytest.raises(ProviderError) as exc:
        parse_chat_completion(
            {"choices": [{"message": message, "finish_reason": "tool_calls"}]}
        )

    assert exc.value.code == code


def test_parse_rejects_parallel_tool_calls() -> None:
    calls = [
        {"id": f"call_{index}", "type": "function", "function": {"name": "calculator", "arguments": "{}"}}
        for index in range(2)
    ]

    with pytest.raises(ProviderError, match="Multiple tool calls") as exc:
        parse_chat_completion(
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": None, "tool_calls": calls},
                        "finish_reason": "tool_calls",
                    }
                ]
            }
        )

    assert exc.value.code == "parallel_tool_calls_unsupported"


@pytest.mark.parametrize(
    ("payload", "code"),
    [
        ({"choices": []}, "invalid_provider_response"),
        (
            {"choices": [{"message": {"role": "assistant", "content": ""}, "finish_reason": "stop"}]},
            "empty_output",
        ),
        (
            {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "partial"},
                        "finish_reason": "length",
                    }
                ]
            },
            "provider_output_truncated",
        ),
        (
            {
                "choices": [{"message": {"role": "assistant", "content": "ok"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": -1},
            },
            "invalid_provider_usage",
        ),
    ],
)
def test_parse_rejects_invalid_response_shapes_and_usage(payload: dict, code: str) -> None:
    with pytest.raises(ProviderError) as exc:
        parse_chat_completion(payload)

    assert exc.value.code == code


@pytest.mark.asyncio
async def test_mock_provider_is_deterministic_and_does_not_fake_tool_calls() -> None:
    provider = MockProvider()
    result = await provider.generate_turn(
        {"display_name": "Local Agent"},
        [{"role": "user", "content": "Write a short report."}],
    )

    assert result.content == "Deterministic mock turn response."
    assert result.tool_calls == ()
    assert result.input_tokens == 0
    assert result.output_tokens == 0

    with pytest.raises(ProviderError) as exc:
        await provider.generate_turn(
            {"display_name": "Local Agent"},
            [{"role": "user", "content": "Run a calculation."}],
            [
                ProviderTool(
                    name="calculator",
                    description="Calculate",
                    parameters={"type": "object"},
                )
            ],
        )

    assert exc.value.code == "mock_tools_unsupported"


@pytest.mark.asyncio
@pytest.mark.skipif(
    not settings.agent_runtime_api_key or not os.getenv("ORGOS_LIVE_PROVIDER_MODEL"),
    reason="Set AGENT_RUNTIME_API_KEY and ORGOS_LIVE_PROVIDER_MODEL to run the live provider smoke test.",
)
async def test_live_openai_compatible_provider_requests_calculator_tool() -> None:
    provider = OpenAICompatibleProvider()
    result = await provider.generate_turn(
        {"model": os.environ["ORGOS_LIVE_PROVIDER_MODEL"]},
        [
            {
                "role": "system",
                "content": (
                    "You must call the calculator function exactly once with expression 6 * 7. "
                    "Do not answer in text."
                ),
            },
            {"role": "user", "content": "Calculate 6 multiplied by 7 using the calculator tool."},
        ],
        [
            ProviderTool(
                name="calculator",
                description="Evaluate bounded numeric arithmetic.",
                parameters={
                    "type": "object",
                    "properties": {"expression": {"type": "string"}},
                    "required": ["expression"],
                    "additionalProperties": False,
                },
            )
        ],
    )

    assert len(result.tool_calls) == 1
    assert result.tool_calls[0].name == "calculator"
    assert result.tool_calls[0].arguments["expression"] == "6 * 7"
