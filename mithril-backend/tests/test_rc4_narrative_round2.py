"""Stream B round 2: the plan's parts, trade-offs, seconds, refs and the producer's locked lines (pure, no I/O).

Invented stories only (``tests/fixtures/rc4_narrative``). No provider is called.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.prompts.rc3_script_narrative import NARRATIVE_VERSION
from app.prompts.rc3_script_narrative import RC3_SCRIPT_NARRATIVE_RULES as NARRATIVE_BLOCK_KO
from app.prompts.rc4_narrative_analysis import (
    ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT,
    ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT,
)
from app.services.rc4_narrative import analysis, post_check
from app.services.rc4_narrative.analysis import (
    analysis_payload,
    fidelity_problems,
    normalise_seconds,
    problems_of,
    protected_refs,
    ref_problems,
)
from app.services.rc4_narrative.prompt_view import on_screen_ids, script_view
from app.services.rc4_narrative.schema import NarrativePlan, plan_warnings, validate_plan
from tests.rc4_narrative_support import (
    STORIES,
    critical_non_climax,
    drop_beat,
    load,
    script_from_plan,
)

CRANE = "short_paper_crane_30s"


def _crane() -> dict:
    return copy.deepcopy(load(CRANE)["plan"])


def _part(plan: dict, section: str) -> dict:
    return next(p for p in plan["adaptation"]["allocation"] if p["section"] == section)


def _beat(plan: dict, bid: str) -> dict:
    return next(b for b in plan["beats"] if b["beat_id"] == bid)


def _problems(plan: dict, target: int = 30) -> list[str]:
    return validate_plan(NarrativePlan.model_validate(plan), target_duration_sec=target)


def _refs(doc: dict) -> tuple[set[str], set[str]]:
    return ({p["id"] for p in doc["story"]["paragraphs"]},
            {e["event_id"] for e in doc["story"]["story_pack"]["events"]})


# --- B2: the per-part allocation ---------------------------------------------------------------------------------------


def _repeat_part(d):
    d["adaptation"]["allocation"].append(copy.deepcopy(_part(d, "setup")) | {"beat_ids": [], "seconds": 0})


def _beat_in_no_part(d):
    _part(d, "setup")["beat_ids"] = []
    _part(d, "inciting_incident")["seconds"] += 0  # (seconds still add up to the target elsewhere)


def _beat_in_two_parts(d):
    _part(d, "inciting_incident")["beat_ids"].append("B001")


def _dropped_beat_in_a_part(d):
    d.update(drop_beat(d, "B003", "B002"))
    d["adaptation"]["tradeoffs"].append("The lessons are gone.")
    _part(d, "rising_action")["beat_ids"].insert(0, "B003")


def _part_seconds_off(d):
    _part(d, "setup")["seconds"] += 3
    _part(d, "inciting_incident")["seconds"] -= 3


def _climax_in_the_wrong_part(d):
    _part(d, "climax")["beat_ids"].remove("B005")
    _part(d, "rising_action")["beat_ids"].append("B005")


def _climax_role(d):
    _beat(d, "B005")["narrative_role"] = "turning_point"


def _resolution_in_the_wrong_part(d):
    _part(d, "resolution")["beat_ids"].remove("B006")
    _part(d, "climax")["beat_ids"].append("B006")


def _beat_under_two_seconds(d):
    _beat(d, "B001")["estimated_duration_sec"] = 1
    _beat(d, "B004")["estimated_duration_sec"] += 3
    _part(d, "setup")["seconds"] = 1
    _part(d, "rising_action")["seconds"] += 3


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (_repeat_part, "allocation lists a part more than once: ['setup']"),
        (_beat_in_no_part, "on-screen beat B001 is in no part of the allocation"),
        (_beat_in_two_parts, "beat B001 is in more than one part: ['setup', 'inciting_incident']"),
        (_dropped_beat_in_a_part, "dropped beat B003 is in the allocation (rising_action)"),
        (_part_seconds_off, "part setup takes 7s but its beats take 4s"),
        (_climax_in_the_wrong_part, "the climax beat B005 is not in the climax part"),
        (_climax_role, "the climax beat B005 has the role turning_point, not climax"),
        (_resolution_in_the_wrong_part, "resolution beat B006 is not in the resolution part"),
        (_beat_under_two_seconds, "on-screen beat B001 has 1s, under 2s"),
    ],
)
def test_each_allocation_problem_is_named(mutate, expected):
    plan = _crane()
    assert _problems(plan) == []
    mutate(plan)
    assert expected in _problems(plan)


@pytest.mark.parametrize("name", [*STORIES, "lighthouse_30s"])
def test_every_good_plan_has_sound_parts(name):
    doc = load(name)
    plan = doc.get("plan") or doc
    target = plan["adaptation"]["target_duration_sec"]
    assert _problems(plan, target) == []


def test_the_02_block_and_view_name_the_ending_by_beat():
    doc = load("romance_umbrellas_90s")
    plan = NarrativePlan.model_validate(doc["plan"])
    view = script_view(plan)
    shown = on_screen_ids(plan)
    assert view["resolution_beat_ids"] == [b for b in plan.structure.resolution if b in shown]
    assert view["resolution_beat_ids"], "every fixture keeps an ending"
    assert "narrative_plan.resolution_beat_ids" in NARRATIVE_BLOCK_KO
    assert "part가 resolution인" not in NARRATIVE_BLOCK_KO
    assert NARRATIVE_VERSION == "narrative-v2"


# --- B8: trade-offs, the beat count, the seconds -----------------------------------------------------------------------


def test_a_dropped_important_beat_needs_a_tradeoff_line():
    doc = load("romance_umbrellas_90s")
    bid = critical_non_climax(doc["plan"])
    plan = drop_beat(doc["plan"], bid, doc["plan"]["climax"]["beat_id"])
    plan = json.loads(json.dumps(NarrativePlan.model_validate(plan).model_dump()))
    target = plan["adaptation"]["target_duration_sec"]
    plan = normalise_seconds(NarrativePlan.model_validate(plan), target).model_dump()
    plan["adaptation"]["tradeoffs"] = []
    problems = _problems(plan, target)
    assert any(p.startswith("tradeoffs has 0 line(s) for") and bid in p for p in problems)
    plan["adaptation"]["tradeoffs"] = ["The second meeting is gone; the climax carries their history."]
    assert not any(p.startswith("tradeoffs") for p in _problems(plan, target))


def test_a_merged_critical_beat_needs_a_tradeoff_line():
    plan = _crane()  # B002 (critical) is merged with B003
    plan["adaptation"]["tradeoffs"] = []
    assert any(p.startswith("tradeoffs has 0 line(s) for 1 important losses (B002+B003)") for p in _problems(plan))


def test_a_dropped_supporting_beat_needs_no_tradeoff_line():
    plan = copy.deepcopy(load("emotional_radio_30s")["plan"])  # B004 (supporting) is dropped
    plan["adaptation"]["tradeoffs"] = []
    assert _problems(plan) == []


def test_too_many_beats_for_the_length_is_a_warning_not_a_problem():
    for name in STORIES:
        assert plan_warnings(NarrativePlan.model_validate(load(name)["plan"])) == []
    plan = _crane()
    plan["adaptation"]["target_duration_sec"] = 15
    warnings = plan_warnings(NarrativePlan.model_validate(plan))
    assert warnings == ["6 beats on screen for 15s (more than one per 3s)"]


def _seconds(plan: NarrativePlan) -> dict[str, float]:
    shown = on_screen_ids(plan)
    return {b.beat_id: b.estimated_duration_sec for b in plan.beats if b.beat_id in shown}


def _sound(plan: NarrativePlan, target: int) -> None:
    sec = _seconds(plan)
    assert sum(sec.values()) == target and plan.adaptation.total_sec == target
    assert all(float(s).is_integer() and s >= 2 for s in sec.values())
    for part in plan.adaptation.allocation:
        assert part.seconds == sum(sec.get(b, 0) for b in part.beat_ids)
    assert validate_plan(plan, target_duration_sec=target) == []


@pytest.mark.parametrize(
    "change",
    [
        {"B001": 5},  # one second over
        {"B001": 4.5, "B004": 4.5},  # half seconds
        {"B001": 1, "B004": 8},  # under the floor, total right
        {"B001": 6, "B005": 9, "B006": 7},  # 4 s over: within 15 %
        {"B005": 5},  # 3 s short
    ],
)
def test_seconds_within_15_percent_are_set_right_without_a_repair(change):
    plan = _crane()
    for bid, sec in change.items():
        _beat(plan, bid)["estimated_duration_sec"] = sec
    parsed = NarrativePlan.model_validate(plan)
    fixed = normalise_seconds(parsed, 30)
    _sound(fixed, 30)
    assert normalise_seconds(fixed, 30) == fixed, "a second pass changes nothing"
    assert normalise_seconds(parsed, 30) == fixed, "the same plan always gives the same seconds"
    checked, problems = problems_of(plan, 30, *_refs(load(CRANE)))
    assert problems == [] and checked == fixed


def test_a_wrong_total_alone_is_set_right():
    plan = _crane()
    plan["adaptation"]["total_sec"] = 31
    checked, problems = problems_of(plan, 30, *_refs(load(CRANE)))
    assert problems == [] and checked.adaptation.total_sec == 30


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: _beat(d, "B001").update(estimated_duration_sec=12),  # 8 s over: outside 15 %
        _beat_in_two_parts,  # parts not sound: left for the checks to name
        _repeat_part,
        lambda d: d["adaptation"].update(target_duration_sec=60),  # the plan's own target is another length
    ],
)
def test_seconds_are_left_alone_outside_the_band_or_with_broken_parts(mutate):
    plan = _crane()
    mutate(plan)
    parsed = NarrativePlan.model_validate(plan)
    assert normalise_seconds(parsed, 30) == parsed


def test_every_fixture_is_already_whole_seconds():
    for name in [*STORIES, "lighthouse_30s"]:
        doc = load(name)
        parsed = NarrativePlan.model_validate(doc.get("plan") or doc)
        assert normalise_seconds(parsed, parsed.adaptation.target_duration_sec) == parsed, name


# --- B3: refs that do not point into the source -----------------------------------------------------------------------


def test_an_uncited_climax_or_ending_is_a_problem():
    doc = load(CRANE)
    plan = _crane()
    _beat(plan, "B005")["source_refs"] = ["P0099"]  # not a paragraph of this story: cleaned away
    _beat(plan, "B006")["source_refs"] = []
    _, problems = problems_of(plan, 30, *_refs(doc))
    assert any(p.startswith("the climax beat B005 cites no paragraph of the source") and "P0001..P0006" in p
               for p in problems)
    assert any(p.startswith("resolution beat B006 cites no paragraph of the source") for p in problems)


def test_many_uncited_beats_are_a_problem_a_few_are_not():
    doc = load(CRANE)
    plan = _crane()
    _beat(plan, "B001")["source_refs"] = []
    _, problems = problems_of(plan, 30, *_refs(doc))
    assert problems == [], "one of six (17 %) is under the 30 % line"
    for bid in ("B002", "B003"):
        _beat(plan, bid)["source_refs"] = ["chapter 1"]
    checked, problems = problems_of(plan, 30, *_refs(doc))
    assert any(p.startswith("3 of 6 on-screen beats cite no paragraph of the source (B001, B002, B003)")
               for p in problems)
    assert ref_problems(checked, _refs(doc)[0]) == [p for p in problems if "cite" in p]


@pytest.mark.parametrize("name", STORIES)
def test_the_fixtures_cite_real_paragraphs(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    assert ref_problems(plan, _refs(doc)[0]) == []


# --- B3: beats that share paragraphs ------------------------------------------------------------------------------------

KILN = "shared_paragraphs_kiln_60s"


def _kiln_check(script: dict) -> dict:
    doc = load(KILN)
    return post_check.check(NarrativePlan.model_validate(doc["plan"]), script, 60, "d")


def test_beats_that_share_a_paragraph_are_told_apart_by_their_events():
    doc = load(KILN)
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    result = _kiln_check(script)
    assert result["warnings"] == [] and result["unchecked"] == ["B007"]
    assert result["beatSources"]["B003"] == result["beatSources"]["B004"] == "matched"


def test_a_lost_beat_is_found_even_when_its_paragraph_is_still_cited():
    """B004 (Ilsu signs) and B003 (loading the kiln) share P0003. A script that keeps the loading but loses the
    signing still cites P0003; before round 2 that counted as showing B004."""
    doc = load(KILN)
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    for scene in script["scenes"]:
        scene["beats"] = [b for b in scene["beats"] if "E03" not in b["event_refs"]]
    assert any("P0003" in b["source_refs"] for s in script["scenes"] for b in s["beats"])
    result = _kiln_check(script)
    assert [(w["code"], w["beatId"]) for w in result["warnings"]] == [(post_check.BEAT_MISSING, "B004")]


def test_a_scene_citing_the_climax_paragraph_without_its_event_does_not_show_it():
    doc = load(KILN)
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    for scene in script["scenes"]:
        for beat in scene["beats"]:
            beat["event_refs"] = [e for e in beat["event_refs"] if e != "E05"]
    result = _kiln_check(script)
    assert (post_check.CLIMAX_MISSING, "B006") in [(w["code"], w["beatId"]) for w in result["warnings"]]


def test_a_tag_still_wins_over_shared_paragraphs():
    doc = load(KILN)
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=True)
    from app.services.rc4_narrative import scene_tags

    tags = scene_tags.pop_tags(script)
    result = post_check.check(plan, script, 60, "d", tags)
    assert result["warnings"] == [] and result["beatSources"]["B004"] == "tagged"


def test_a_beat_with_only_its_own_paragraph_still_matches_by_it():
    doc = load(CRANE)
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    for scene in script["scenes"]:
        for beat in scene["beats"]:
            beat["event_refs"] = []
    result = post_check.check(plan, script, 30, "d")
    assert result["warnings"] == [] and result["unchecked"] == []


# --- B4: the producer's locked lines and must-keep moments ----------------------------------------------------------------

FIDELITY = {
    "locked_dialogue": [{"text": "Finish it yourself.", "speaker": "mina", "source_ref": "P0005"}],
    "must_keep_source_refs": [{"source_refs": ["P0003"], "moment": "The nightly lessons."}],
    "dialogue_policy": "keep",
}


def test_the_protected_paragraphs_come_from_the_contract():
    assert protected_refs(FIDELITY) == {"P0005", "P0003"}
    assert protected_refs({}) == set() and protected_refs(None) == set()
    assert protected_refs({"locked_dialogue": [{"text": "x"}, "bad"], "must_keep_source_refs": [{"source_refs": [1]}]}) \
        == set()


def test_dropping_a_must_keep_moment_is_a_problem():
    doc = load(CRANE)
    plan = drop_beat(doc["plan"], "B003", "B002")  # B003 is P0003, the must-keep moment
    _, problems = problems_of(plan, 30, *_refs(doc), protected_refs(FIDELITY))
    assert "beat B003 holds a locked line or a must-keep moment (P0003) and is dropped; keep it" in problems
    _, without = problems_of(plan, 30, *_refs(doc))
    assert not any("must-keep" in p for p in without)
    assert fidelity_problems(NarrativePlan.model_validate(doc["plan"]), protected_refs(FIDELITY)) == []


def test_the_analysis_is_sent_the_contract_and_the_beat_limit():
    doc = load(CRANE)
    args = (doc["brief"], doc["story"]["paragraphs"], doc["story"]["story_pack"], "ko")
    plain = analysis_payload(*args)
    assert plain["limits"] == {"max_beats": analysis.BEATS_DEFAULT} and "fidelity" not in plain
    sent = analysis_payload(*args, max_beats=60, fidelity=FIDELITY)
    assert sent["limits"] == {"max_beats": 60} and sent["fidelity"] == FIDELITY
    assert list(sent) == ["brief", "output_language", "limits", "fidelity", "source", "story_pack"]


# --- B7 / B8: the prompt text --------------------------------------------------------------------------------------------


def test_the_prompt_asks_for_the_round_2_rules():
    template = ACTIVE_RC4_NARRATIVE_ANALYSIS_PROMPT
    text = template.render()
    assert template.version == "v2" and ACTIVE_RC4_NARRATIVE_REPAIR_PROMPT.version == "v2"
    assert ("Use whole seconds. First fix the five parts' seconds so they add up to the target, then split each part "
            "among its beats; `total_sec` is the target.") in text
    assert "series_regular" in text and "limits.max_beats" in text and "must_preserve" in text
    assert "tradeoffs" in text and "2 s" in text


# --- B7: a long source ----------------------------------------------------------------------------------------------------

LONG = "long_road_mapmaker_120s"


def test_a_long_source_asks_for_more_beats_and_the_plan_fits_the_output():
    doc = load(LONG)
    chars = analysis.source_chars(doc["story"]["paragraphs"])
    assert chars > analysis.LONG_SOURCE_CHARS
    for model in ("gpt-6.2-sol", "gemini-3.8-flash"):
        cap = analysis.beat_cap(model, chars)
        assert cap == analysis.BEATS_LONG_SOURCE
        assert cap * analysis.OUTPUT_TOKENS_PER_BEAT <= analysis.output_ceiling(model) // 2
    plan = doc["plan"]
    assert len(plan["beats"]) <= analysis.BEATS_LONG_SOURCE
    # About 4 characters a token: the whole plan is far inside the room the cap leaves for it.
    assert len(json.dumps(plan)) / 4 < analysis.BEATS_LONG_SOURCE * analysis.OUTPUT_TOKENS_PER_BEAT
    assert analysis.skip_reason(doc["brief"], doc["story"]["paragraphs"],
                                analysis.max_source_chars("gpt-6.2-sol", 200_000)) is None
    assert analysis.skip_reason(doc["brief"], doc["story"]["paragraphs"], 30_000) == analysis.SKIP_SOURCE_TOO_LONG
