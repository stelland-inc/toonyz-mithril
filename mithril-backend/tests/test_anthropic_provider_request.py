"""AnthropicLLMProvider request shape: structured calls steer by instruction, never force tool_choice."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

from app.providers.llm import anthropic as mod


class _Stream:
    def __init__(self, message):
        self._message = message

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get_final_message(self):
        return self._message


def _run(system_instruction):
    message = SimpleNamespace(
        content=[SimpleNamespace(type="tool_use", input={"ok": True})],
        usage=SimpleNamespace(
            input_tokens=1, output_tokens=1,
            cache_creation_input_tokens=0, cache_read_input_tokens=0,
        ),
    )
    client = MagicMock()
    client.messages.stream = MagicMock(return_value=_Stream(message))
    provider = mod.AnthropicLLMProvider()
    provider._client = lambda max_retries: client
    result, _ = asyncio.run(
        provider.generate_structured(
            "claude-sonnet-5-5", "prompt", {"type": "OBJECT", "properties": {}},
            api_key="", system_instruction=system_instruction,
        )
    )
    return result, client.messages.stream.call_args.kwargs


def test_structured_call_does_not_force_tool_choice():
    result, kwargs = _run(None)
    assert result == {"ok": True}
    assert kwargs["tool_choice"] == {"type": "auto"}


def test_structured_call_names_the_tool_in_the_system_prompt():
    _, kwargs = _run("Be terse.")
    assert kwargs["system"].startswith("Be terse.")
    assert mod._STRUCTURED_TOOL_NAME in kwargs["system"]


def test_structured_call_without_system_prompt_still_gets_instruction():
    _, kwargs = _run(None)
    assert mod._STRUCTURED_TOOL_NAME in kwargs["system"]


def test_root_conditionals_are_not_sent_in_the_tool_schema():
    """12-18: the API refuses oneOf/allOf/anyOf at a tool input_schema's root (the RC3 direction schema has allOf)."""
    schema = {"type": "OBJECT", "properties": {"a": {"type": "STRING"}}, "required": ["a"],
              "allOf": [{"if": {"required": ["a"]}, "then": {"required": ["a"]}}]}
    sent, wrapped = mod._to_tool_input_schema(schema)
    assert not wrapped
    assert "allOf" not in sent and sent["properties"] == {"a": {"type": "string"}} and sent["required"] == ["a"]
    assert "allOf" in schema  # the caller's schema, used to check the reply, keeps its conditions
    nested = {"type": "OBJECT", "properties": {"b": {"anyOf": [{"type": "STRING"}, {"type": "NULL"}]}}}
    assert mod._to_tool_input_schema(nested)[0]["properties"]["b"]["anyOf"]  # only the root is changed
