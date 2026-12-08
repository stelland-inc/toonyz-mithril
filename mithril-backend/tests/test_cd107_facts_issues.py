"""CD-107: the shot_facts blocks never ask the model for an issue on a ready reply.

The full 05 (``storyboard``) and 06 (``generation``) schemas tie ``issues`` to ``status``: ``ready`` allows none. That
``allOf`` block is never sent to Gemini (``rc3_script.gemini_schema`` strips it), so the prompt is the only place the
model learns the rule. CD-106's facts-v3 (N-1) told it to note a facts difference in ``issues`` and keep the status;
the demo of 2026-12-09 then got status=ready with three DIRECTION_SHOT_FACT_DISCREPANCY issues, which the full schema
rejected ("Reply does not match the schema: SCHEMA:$.issues"). facts-v4 asks for neither a review nor an issue.
"""

from __future__ import annotations

import re

import pytest

from app.core import rc3_script
from app.prompts import rc3_shot_facts as facts
from app.prompts.rc3 import contracts

VARIANTS = [*facts.STORYBOARD_FACTS_PROMPTS.values(), *facts.VIDEO_FACTS_PROMPTS.values()]
BLOCKS = {"05": facts.RC3_STORYBOARD_FACTS_RULES, "06": facts.RC3_VIDEO_FACTS_RULES}


def _issue_lines(block: str) -> list[str]:
    return [line for line in block.splitlines() if "issues" in line or "issue" in line.lower()]


@pytest.mark.parametrize("stage", sorted(BLOCKS))
def test_the_facts_block_asks_for_no_issue_and_no_review(stage):
    block = BLOCKS[stage]
    text = re.sub(r"\s+", " ", block)
    assert "이 차이만으로 status=review를 내지 않고, issues에도 적지 않는다." in text
    assert "issues에 짧게 적" not in text
    assert "status는 바꾸지 않는다" not in text


@pytest.mark.parametrize("stage", sorted(BLOCKS))
def test_every_issues_mention_in_the_block_is_a_prohibition(stage):
    for line in _issue_lines(re.sub(r"(?<=[^\n])\n(?=[^\n-])", " ", BLOCKS[stage])):
        assert "적지 않는다" in line, line


@pytest.mark.parametrize("variant", VARIANTS, ids=lambda t: t.id)
def test_every_facts_variant_carries_the_v4_block(variant):
    assert variant.version.endswith(".facts-v4")
    assert variant._hash_extra[1] in BLOCKS.values()


@pytest.mark.parametrize("stage", ["storyboard", "generation"])
def test_the_full_schema_still_refuses_an_issue_on_a_ready_reply(stage):
    """Why the block must not ask for one: the reply validated by the handler fails on $.issues."""
    reply = {"status": "ready", "payload": None, "issues": [
        {"code": "DIRECTION_SHOT_FACT_DISCREPANCY", "path": "payload.frames[0].start_state", "message": "m",
         "repair_owner": "direction"}]}
    assert "SCHEMA:$.issues" in contracts.schema_errors(stage, reply)
    assert "issues" not in str(rc3_script.gemini_schema(stage).get("allOf", ""))
