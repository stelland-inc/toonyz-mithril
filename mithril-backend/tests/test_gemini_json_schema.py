"""#980 step 4 — Gemini sends `response_json_schema` only when asked."""

import asyncio
from types import SimpleNamespace

import pytest

from app.providers.llm.gemini import (
    GeminiLLMProvider,
    generate_structured_with_client,
)

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}}


@pytest.fixture(autouse=True)
def _recording_types(monkeypatch):
    """Record the kwargs given to GenerateContentConfig.

    Other tests replace ``google.genai.types`` with a mock and leave it behind, so
    asserting on real config objects would depend on test order.
    """
    import google.genai as genai

    fake = SimpleNamespace(
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(kwargs=kwargs),
        ThinkingConfig=lambda **kwargs: kwargs,
    )
    monkeypatch.setattr(genai, "types", fake, raising=False)


class _FakeClient:
    def __init__(self, text='{"a": "x"}'):
        self.configs = []
        self._text = text
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._call))

    async def _call(self, *, model, contents, config):
        self.configs.append(config)
        return SimpleNamespace(
            text=self._text,
            parsed=None,
            usage_metadata=SimpleNamespace(
                prompt_token_count=1, candidates_token_count=1, total_token_count=2
            ),
        )


def _run(client, **kwargs):
    return asyncio.run(
        generate_structured_with_client(client, "gemini-2.5-pro", "p", SCHEMA, **kwargs)
    )


def test_default_sends_response_schema_only():
    client = _FakeClient()
    result, _ = _run(client)
    assert result == {"a": "x"}
    kwargs = client.configs[0].kwargs
    assert kwargs["response_schema"] == SCHEMA
    assert "response_json_schema" not in kwargs


def test_json_schema_format_sends_response_json_schema_only():
    client = _FakeClient()
    result, _ = _run(client, schema_format="json_schema")
    assert result == {"a": "x"}
    kwargs = client.configs[0].kwargs
    assert kwargs["response_json_schema"] == SCHEMA
    assert "response_schema" not in kwargs
    assert kwargs["response_mime_type"] == "application/json"


def test_json_schema_format_kept_on_json_repair_retry():
    client = _FakeClient(text="not json at all")
    with pytest.raises(Exception):
        _run(client, schema_format="json_schema")
    assert len(client.configs) == 2
    for config in client.configs:
        assert config.kwargs["response_json_schema"] == SCHEMA
        assert "response_schema" not in config.kwargs


def test_unknown_schema_format_rejected():
    with pytest.raises(KeyError):
        _run(_FakeClient(), schema_format="nope")


def test_provider_passes_schema_format_through(monkeypatch):
    seen = {}

    async def fake(client, model, prompt, schema, **kwargs):
        seen.update(kwargs)
        return {}, SimpleNamespace(
            prompt_token_count=0, candidates_token_count=0, total_token_count=0
        )

    monkeypatch.setattr("app.providers.llm.gemini.generate_structured_with_client", fake)
    monkeypatch.setattr("google.genai.Client", lambda api_key: object())
    asyncio.run(
        GeminiLLMProvider().generate_structured(
            "m", "p", SCHEMA, api_key="k", schema_format="json_schema"
        )
    )
    assert seen["schema_format"] == "json_schema"
    seen.clear()
    asyncio.run(GeminiLLMProvider().generate_structured("m", "p", SCHEMA, api_key="k"))
    assert seen["schema_format"] == "response_schema"
