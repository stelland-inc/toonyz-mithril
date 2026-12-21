"""12-17 (real-output proof): OpenAI refuses a schema whose root has ``allOf`` (or oneOf/anyOf/enum/const/not), strict
or not. Every RC3 package schema has a root ``allOf`` (its conditional rules), so every RC3 call on OpenAI failed with a
400 before any answer. The RC3 request schema for OpenAI is now the one without the root conditions (as for Gemini),
the reply is still checked against the full schema, and the provider never sends the refused root keywords. No network.
"""

from __future__ import annotations

import json

import pytest

from app.core import rc3_script
from app.providers.llm import openai as mod
from app.providers.llm.openai import (
    OpenAILLMProvider,
    OpenAIReplyError,
    sendable_schema,
    strict_schema,
)
from app.services.rc4_narrative.scene_tags import tagged_schema
from tests.test_openai_llm_provider_1217 import _reply, client  # noqa: F401  (the fixture)

REFUSED_AT_ROOT = {"oneOf", "anyOf", "allOf", "enum", "const", "not"}
STAGES = sorted(p.name[: -len(".schema.json")] for p in (rc3_script.contracts.ROOT / "schemas").glob("*.schema.json"))


def test_every_rc3_stage_has_a_root_condition_block():
    # The reason for the fix: the delivered package schemas all carry one.
    assert STAGES and all("allOf" in rc3_script.full_schema(stage) for stage in STAGES)


@pytest.mark.parametrize("stage", STAGES)
def test_openai_gets_the_rc3_schema_without_root_conditions_and_it_is_strict(stage):
    sent = rc3_script.request_schema(stage, "openai")
    assert not REFUSED_AT_ROOT & sent.keys()
    strict, _ = strict_schema(sent)
    assert strict is not None and not REFUSED_AT_ROOT & strict.keys()


@pytest.mark.parametrize("stage", STAGES)
def test_gemini_is_unchanged_and_anthropic_keeps_the_full_schema(stage):
    assert rc3_script.request_schema(stage, "gemini") == rc3_script.gemini_schema(stage)
    assert rc3_script.request_schema(stage, "GEMINI") == rc3_script.gemini_schema(stage)
    assert rc3_script.request_schema(stage, "anthropic") == rc3_script.full_schema(stage)


def test_the_tagged_script_schema_for_openai_has_no_root_conditions():
    schema = tagged_schema("openai")
    assert not REFUSED_AT_ROOT & schema.keys()
    assert strict_schema(schema)[0] is not None


def test_sendable_schema_drops_only_the_refused_root_keywords():
    schema = {"type": "object", "properties": {"a": {"type": "string", "enum": ["x"]}}, "allOf": [{"required": ["a"]}],
              "oneOf": [{}], "required": []}
    sent = sendable_schema(schema)
    assert "allOf" not in sent and "oneOf" not in sent
    assert sent["properties"]["a"]["enum"] == ["x"]  # nested keywords stay
    assert "allOf" in schema  # the caller's schema is not changed
    plain = {"type": "object", "properties": {}}
    assert sendable_schema(plain) is plain


@pytest.mark.asyncio
async def test_a_non_strict_schema_is_sent_without_root_conditions_and_the_reply_still_checked_against_them(client):  # noqa: F811
    # Not strict (a free-form object inside), with a root condition that the reply breaks.
    schema = {"type": "object", "properties": {"kind": {"type": "string"}, "extra": {"type": "object"}},
              "required": ["kind"], "allOf": [{"if": {"properties": {"kind": {"const": "a"}}},
                                               "then": {"required": ["extra"]}}]}
    c = client(_reply(json.dumps({"kind": "a"})))
    with pytest.raises(OpenAIReplyError):
        await OpenAILLMProvider().generate_structured("gpt-6.2-sol", "invented", schema, api_key="",
                                                      meta={"stage": "s"})
    sent = c.sent[0]["response_format"]["json_schema"]
    assert sent["strict"] is False and "allOf" not in sent["schema"]


@pytest.mark.asyncio
async def test_an_rc3_story_schema_goes_out_strict_on_openai(client):  # noqa: F811
    c = client(_reply(json.dumps({})))
    try:
        await OpenAILLMProvider().generate_structured("gpt-6.2-sol", "invented", rc3_script.request_schema("story", "openai"),
                                                      api_key="", meta={"stage": "rc3_story_understanding"},
                                                      validate_reply=False)
    except Exception:
        pass  # the stand-in reply is empty; only what was sent matters here
    sent = c.sent[0]["response_format"]["json_schema"]
    assert sent["strict"] is True and not REFUSED_AT_ROOT & sent["schema"].keys()
    assert mod._ROOT_REFUSED  # the guard list exists
