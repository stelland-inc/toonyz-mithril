"""Hands off the door, open item O-1 (2026-12-15): the keyframe's render-contract path adds the "STAGING wins" rule
only when the handoff carry is on and the shot has a STAGING block.

The hands-off step-end mutation left ``rules=[wins_line(...) if handoff and staging_core else "", ...]`` in
``rc3_frame_generation`` alive (IfExp test -> True, ``and`` -> ``or``, ``""`` -> ``"x"``): no test drew a contract
keyframe with the handoff off, or without STAGING. These draw one through the real job (``process_rc3_frame``) with
fake provider boundaries, and read the RULES block of the request the image model would get. Tests only; every switch
these turn on is turned on by the harness for this test alone, and nothing leaves the process.

Invented data only (P6).
"""

from __future__ import annotations

import pytest

from app.core import rc3_handoff_carry, rc3_world_model
from app.core import rc4_render_contract as rc
from app.prompts.rc3_shot_rules import NO_LETTERING
from tests.test_rc4_fact_gate import registered  # noqa: F401
from tests.test_rc4_slice4_render_contract_jobs import _draw

# 12-17 (966809966, reviewed): the WORLD rule names the layout guide only when one is sent (none here), and the lettering
# rule also forbids drawn names and numbers.
RULES = [rc3_world_model.world_rule(False), f"{NO_LETTERING} {rc.NO_LABELS}"]


def _rules(prompt: str) -> list[str]:
    """The lines of the request's RULES block (the block runs to the next blank line)."""
    assert prompt.count(rc.RULES_HEAD) == 1, prompt
    block = prompt[prompt.index(rc.RULES_HEAD):].split("\n\n")[0].splitlines()
    assert block[0] == rc.RULES_HEAD
    return block[1:]


def _without_handoff(monkeypatch):
    def prepare(state):
        from app.workers.handlers import rc3_frame_generation as handler

        monkeypatch.setattr(handler.settings, "rc3_handoff_carry_enabled", False)

    return prepare


def _without_staging(monkeypatch):
    def prepare(state):
        from app.workers.handlers import rc3_frame_generation as handler

        monkeypatch.setattr(handler.rc3_scene_graph, "staging_for_shot", lambda *a, **k: None)

    return prepare


async def _rules_sent(monkeypatch, prepare=None):
    from app.workers.handlers import rc3_frame_generation as handler

    state, _asked, result, _reads, paid = await _draw(monkeypatch, prepare)
    assert result["status"] == "completed", state.queue.failures
    assert paid == []
    (request, _key), = state.provider.requests
    assert request.prompt.startswith(rc.FACTS_HEAD)  # the contract path, not the legacy prompt
    return request.prompt, _rules(request.prompt), handler


@pytest.mark.asyncio
async def test_the_contract_keyframe_says_staging_wins_with_the_handoff_and_staging(monkeypatch, registered):  # noqa: F811
    prompt, rules, handler = await _rules_sent(monkeypatch)
    assert handler.settings.rc3_handoff_carry_enabled and handler.settings.rc3_scene_graph_enabled
    assert "STAGING (keep exactly)" in prompt
    assert rules == [rc3_handoff_carry.STAGING_WINS, *RULES]


@pytest.mark.asyncio
async def test_no_staging_wins_rule_with_the_handoff_off(monkeypatch, registered):  # noqa: F811
    prompt, rules, handler = await _rules_sent(monkeypatch, _without_handoff(monkeypatch))
    assert not handler.settings.rc3_handoff_carry_enabled
    assert "STAGING (keep exactly)" in prompt  # STAGING is still sent: only the rule is the handoff's
    assert rules == [*RULES]
    assert rc3_handoff_carry.STAGING_WINS not in prompt


@pytest.mark.asyncio
async def test_no_staging_wins_rule_without_a_staging_block(monkeypatch, registered):  # noqa: F811
    prompt, rules, handler = await _rules_sent(monkeypatch, _without_staging(monkeypatch))
    assert handler.settings.rc3_handoff_carry_enabled  # the handoff is on: only STAGING is missing
    assert "STAGING (keep exactly)" not in prompt
    assert rules == [*RULES]
    assert rc3_handoff_carry.STAGING_WINS not in prompt
