"""Stream B round 3: the climax is the turning moment, not its consequence (pure, no I/O, no provider).

Real gpt-6.2-sol runs on the invented fixtures (coordinator, 2026-12-17, $0.92, 17 runs) named the beat after the
climax in 10 of 17: an approval, an audience rising, another character's answer, the finished task. The v3 prompt says
what a climax is and is not, and that the length never moves it; the plan check refuses a climax labelled or listed as
falling action or resolution (a repair then moves it to the turning moment).
"""

from __future__ import annotations

import copy

import pytest

from app.prompts.rc4_narrative_analysis import (
    ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT,
    ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
)
from app.services.rc4_narrative.analysis import problems_of
from app.services.rc4_narrative.schema import AFTERMATH_ROLES, NarrativePlan, validate_plan
from tests.rc4_narrative_support import STORIES, load


def test_the_analysis_prompt_is_v3_and_teaches_the_turning_moment():
    text = ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT.render()
    assert ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT.version == "v3" and ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT.version == "v3"
    for line in (
        "Choose the climax from the whole story before you think about the length. The length changes seconds and "
        "compression; it never changes which beat is the climax",
        "The climax is the single turning moment where the central conflict reaches its highest tension and its "
        "outcome is settled: by a choice, an act, a confession or a revelation.",
        "What follows from that moment is not the climax, even when it \"completes\" or \"confirms\" it: an official "
        "approval or signature, an audience's reaction or applause, another character's answer or recognition, a "
        "reconciliation, the finished task, the success the choice makes possible. Those beats are `falling_action` or "
        "`resolution`.",
        "When two adjacent beats compete, take the one where the character commits (chooses, acts, confesses) or the "
        "truth comes out and the outcome becomes certain;",
        "Keep that next beat too, critical, right after the climax.",
        "it is never also in `falling_action` or `resolution`.",
        "- The climax is the turning moment, not its consequence",
    ):
        assert line in text, line
    assert "where the protagonist's choice or fate turns for good" not in text, "the v2 wording is gone"


def test_the_repair_prompt_says_how_to_move_a_climax_back():
    text = ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT.render()
    assert ("A climax that is a consequence (its role or place is falling action or resolution): make the turning "
            "moment before it the climax") in text


def _crane():
    return copy.deepcopy(load("short_paper_crane_30s")["plan"])


def _beat(plan, bid):
    return next(b for b in plan["beats"] if b["beat_id"] == bid)


@pytest.mark.parametrize("role", AFTERMATH_ROLES)
def test_a_climax_with_an_aftermath_role_is_a_problem(role):
    plan = _crane()
    _beat(plan, "B005")["narrative_role"] = role
    problems = validate_plan(NarrativePlan.model_validate(plan), target_duration_sec=30)
    assert (f"the climax beat B005 has the role {role}: that is a consequence of the climax, not the turning moment; "
            "make the turning moment before it the climax") in problems
    assert not any(p.endswith(", not climax") for p in problems), "one message, not two"


@pytest.mark.parametrize("where", ["falling_action", "resolution"])
def test_a_climax_also_listed_as_its_aftermath_is_a_problem(where):
    plan = _crane()
    plan["structure"][where] = [*plan["structure"][where], "B005"]
    problems = validate_plan(NarrativePlan.model_validate(plan), target_duration_sec=30)
    assert (f"the climax beat B005 is also listed in structure.{where}: the climax is the turning moment, not its "
            "consequence") in problems


def test_the_paper_crane_pick_of_the_aftermath_goes_to_repair():
    """The real run's mistake, as a plan: Jun finishing the crane (the resolution beat) named as the climax."""
    doc = load("short_paper_crane_30s")
    plan = _crane()
    plan["climax"]["beat_id"] = plan["structure"]["climax"] = "B006"
    _, problems = problems_of(plan, 30, {p["id"] for p in doc["story"]["paragraphs"]},
                              {e["event_id"] for e in doc["story"]["story_pack"]["events"]})
    assert any(p.startswith("the climax beat B006 has the role resolution: that is a consequence") for p in problems)
    assert any(p.startswith("the climax beat B006 is also listed in structure.resolution") for p in problems)


@pytest.mark.parametrize("name", [*STORIES, "lighthouse_30s"])
def test_no_good_plan_is_refused(name):
    doc = load(name)
    plan = doc.get("plan") or doc
    target = plan["adaptation"]["target_duration_sec"]
    assert validate_plan(NarrativePlan.model_validate(plan), target_duration_sec=target) == []
