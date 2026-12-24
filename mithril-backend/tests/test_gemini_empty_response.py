"""Gemini empty replies are retried once and say why they were empty; the API version is pinned.

An RC3 video request failed with a bare "Empty response from Gemini API" and no retry (test run
2026-11-13). A fresh image with google-genai 3.x failed every structured call because the SDK
defaults to API v1, which has no JSON mode.
"""

import asyncio
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

from app.providers.llm.gemini import empty_response_reason, generate_structured_with_client

SCHEMA = {"type": "object", "properties": {"a": {"type": "string"}}}


@pytest.fixture(autouse=True)
def _recording_types(monkeypatch):
    import google.genai as genai

    fake = SimpleNamespace(
        GenerateContentConfig=lambda **kwargs: SimpleNamespace(kwargs=kwargs),
        ThinkingConfig=lambda **kwargs: kwargs,
    )
    monkeypatch.setattr(genai, "types", fake, raising=False)


def _enum(name):
    return SimpleNamespace(name=name)


def _reply(text, *, finish="STOP", ratings=(), block=None, candidates=True):
    return SimpleNamespace(
        text=text,
        parsed=None,
        prompt_feedback=SimpleNamespace(block_reason=_enum(block) if block else None),
        candidates=[
            SimpleNamespace(
                finish_reason=_enum(finish),
                safety_ratings=[
                    SimpleNamespace(category=_enum(c), probability=_enum(p)) for c, p in ratings
                ],
            )
        ]
        if candidates
        else [],
        usage_metadata=SimpleNamespace(
            prompt_token_count=1, candidates_token_count=1, total_token_count=2
        ),
    )


class _ScriptedClient:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = 0
        self.aio = SimpleNamespace(models=SimpleNamespace(generate_content=self._call))

    async def _call(self, *, model, contents, config):
        self.calls += 1
        return self.replies.pop(0)


def _run(client):
    return asyncio.run(
        generate_structured_with_client(
            client, "gemini-2.5-pro", "p", SCHEMA, initial_delay_ms=0, meta={"stage": "t"}
        )
    )


def test_an_empty_reply_is_retried_once():
    client = _ScriptedClient([_reply("", finish="OTHER"), _reply('{"a": "x"}')])
    result, _ = _run(client)
    assert result == {"a": "x"}
    assert client.calls == 2


def test_a_second_empty_reply_fails_with_its_reason():
    safety = [("HARM_CATEGORY_HARASSMENT", "MEDIUM"), ("HARM_CATEGORY_HATE_SPEECH", "NEGLIGIBLE")]
    client = _ScriptedClient([_reply("", finish="SAFETY", ratings=safety)] * 2)
    with pytest.raises(ValueError) as err:
        _run(client)
    message = str(err.value)
    assert message.startswith("Empty response from Gemini API")
    assert "finish_reason=SAFETY" in message
    assert "HARM_CATEGORY_HARASSMENT:MEDIUM" in message
    assert "HATE_SPEECH" not in message
    assert client.calls == 2


def test_a_blocked_prompt_is_not_retried():
    client = _ScriptedClient([_reply("", block="PROHIBITED_CONTENT", candidates=False)])
    with pytest.raises(ValueError, match="block_reason=PROHIBITED_CONTENT"):
        _run(client)
    assert client.calls == 1


def test_reason_names_missing_candidates():
    reason, retryable = empty_response_reason(_reply("", candidates=False))
    assert reason == "no_candidates"
    assert retryable


def _api_version_after_import(env):
    code = "import os, app; print(os.environ['GOOGLE_GENAI_API_VERSION'])"
    out = subprocess.run(
        [sys.executable, "-c", code], env=env, capture_output=True, text=True, check=True
    )
    return out.stdout.strip()


def test_importing_app_pins_the_genai_api_version():
    env = {k: v for k, v in os.environ.items() if k != "GOOGLE_GENAI_API_VERSION"}
    assert _api_version_after_import(env) == "beta"


def test_an_explicit_api_version_wins():
    env = {**os.environ, "GOOGLE_GENAI_API_VERSION": "v1alpha"}
    assert _api_version_after_import(env) == "v1alpha"


@pytest.mark.parametrize("reply", [_reply("", finish="OTHER"), _reply("not json {"), _reply('{"a": "x"}')])
def test_once_sends_one_request_whatever_comes_back(reply):
    client = _ScriptedClient([reply, _reply('{"a": "second"}')])
    try:
        result, _ = asyncio.run(generate_structured_with_client(
            client, "gemini-2.5-pro", "p", SCHEMA, max_retries=1, initial_delay_ms=0, once=True, meta={"stage": "t"}))
        assert result == {"a": "x"}
    except ValueError:
        assert reply.text != '{"a": "x"}'
    assert client.calls == 1


def test_a_reply_that_is_not_json_keeps_what_it_cost():
    client = _ScriptedClient([_reply("not json {")])
    with pytest.raises(ValueError, match="not JSON") as raised:
        asyncio.run(generate_structured_with_client(client, "gemini-2.5-pro", "p", SCHEMA, max_retries=1, once=True, meta={"stage": "t"}))
    assert raised.value.usage.input_tokens == 1
