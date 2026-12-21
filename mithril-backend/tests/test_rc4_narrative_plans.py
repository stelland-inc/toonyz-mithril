"""Stream B: the narrative plans of ten invented stories, their checks, and the script check against them.

Each fixture is a hand-written model reply (not a real model output) for an invented story: short, long with many
beats, action-heavy, romance, drama (in Korean), fantasy, many characters, a non-linear timeline, an unexpected
revelation, and an emotional, non-physical climax. Lengths 30, 60, 90, 120 and 180 s are all covered.
"""

from __future__ import annotations

import copy
import json

import pytest

from app.services.rc4_narrative import post_check
from app.services.rc4_narrative.analysis import problems_of
from app.services.rc4_narrative.prompt_view import required_event_ids, script_view, summary
from app.services.rc4_narrative.schema import NarrativePlan, validate_plan
from tests.rc4_narrative_support import (
    STORIES,
    critical_non_climax,
    drop_beat,
    load,
    script_from_plan,
)


def test_the_set_covers_every_kind_and_length():
    assert len(STORIES) == 12
    assert any(sum(len(p["text"]) for p in load(s)["story"]["paragraphs"]) > 30_000 for s in STORIES), "a long source"
    targets = {load(s)["brief"]["target_duration_sec"] for s in STORIES}
    assert targets == {30, 60, 90, 120, 180}
    kinds = {load(s)["plan"]["climax"]["kind"] for s in STORIES}
    assert {"decision", "confession", "sacrifice", "revelation", "relationship_change", "physical_confrontation"} <= kinds


def _refs(doc):
    sources = {p["id"] for p in doc["story"]["paragraphs"]}
    events = {e["event_id"] for e in doc["story"]["story_pack"]["events"]}
    return sources, events


@pytest.mark.parametrize("name", STORIES)
def test_the_good_plan_passes(name):
    doc = load(name)
    target = doc["brief"]["target_duration_sec"]
    plan = NarrativePlan.model_validate(doc["plan"])
    assert validate_plan(plan, target_duration_sec=target) == []
    # The stage's own check (refs cleaned against the story it was given, the brief's length) agrees.
    checked, problems = problems_of(doc["plan"], target, *_refs(doc))
    assert problems == [] and checked is not None
    assert all(b.source_refs for b in checked.beats), "no paragraph ref was lost in the cleaning"


@pytest.mark.parametrize("name", STORIES)
def test_dropping_the_climax_is_caught(name):
    doc = load(name)
    plan = drop_beat(doc["plan"], doc["plan"]["climax"]["beat_id"], None)
    problems = validate_plan(NarrativePlan.model_validate(plan), target_duration_sec=doc["brief"]["target_duration_sec"])
    assert "the climax is not kept" in problems


@pytest.mark.parametrize("name", STORIES)
def test_losing_a_critical_beat_is_caught(name):
    doc = load(name)
    bid = critical_non_climax(doc["plan"])
    plan = drop_beat(doc["plan"], bid, None)
    problems = validate_plan(NarrativePlan.model_validate(plan))
    assert f"critical beat {bid} dropped without a kept carrier" in problems


@pytest.mark.parametrize("name", STORIES)
def test_seconds_off_the_target_are_caught(name):
    doc = load(name)
    target = doc["brief"]["target_duration_sec"]
    plan = NarrativePlan.model_validate(doc["plan"])
    assert any("target is" in p for p in validate_plan(plan, target_duration_sec=target + 30))
    # A plan made for another length is named even when its own seconds add up.
    other = copy.deepcopy(doc["plan"])
    other["adaptation"]["target_duration_sec"] = target + 30
    _, problems = problems_of(other, target, *_refs(doc))
    assert any(f"the brief asks {target}" in p for p in problems)


def test_refs_the_story_does_not_have_are_dropped_not_repaired():
    doc = load("short_paper_crane_30s")
    plan = copy.deepcopy(doc["plan"])
    plan["beats"][0]["source_refs"] = ["P0001", "P9999"]
    plan["beats"][0]["event_refs"] = ["E99"]
    checked, problems = problems_of(plan, 30, *_refs(doc))
    assert problems == []
    assert checked.beats[0].source_refs == ["P0001"] and checked.beats[0].event_refs == []


# --- what 02 is sent -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", STORIES)
def test_the_script_view_carries_parts_climax_and_carriers(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    view = script_view(plan)
    assert sum(p["seconds"] for p in view["parts"]) == doc["brief"]["target_duration_sec"]
    assert view["climax"]["beat_id"] == plan.climax.beat_id
    on_screen = [b["beat_id"] for b in view["on_screen"]]
    assert plan.climax.beat_id in on_screen
    assert set(plan.structure.resolution) & set(on_screen)
    assert on_screen == sorted(on_screen), "story order"
    parts = {b["beat_id"]: b["part"] for b in view["on_screen"]}
    assert parts[plan.climax.beat_id] == "climax"
    assert {d["beat_id"] for d in view["dropped"]} == {d.beat_id for d in plan.adaptation.dropped}
    assert "importance_scores" not in str(view), "the script writer is not sent the scores"


def test_required_events_are_the_critical_on_screen_beats_events_in_story_pack_order():
    doc = load("long_salt_caravan_60s")
    plan = NarrativePlan.model_validate(doc["plan"])
    events = [e["event_id"] for e in doc["story"]["story_pack"]["events"]]
    assert required_event_ids(plan, events) == ["E01", "E02", "E04", "E05", "E06"]  # E03 is the cut side plot
    assert required_event_ids(plan, ["E06", "E01"]) == ["E06", "E01"]  # only ids the StoryPack has, in its order


def test_the_summary_says_what_was_understood():
    doc = load("action_bridge_60s")
    s = summary(NarrativePlan.model_validate(doc["plan"]))
    assert s["status"] == "ready" and s["targetDurationSec"] == 60
    assert s["climax"]["kind"] == "physical_confrontation" and "bridge" in s["climax"]["event"]
    assert s["dropped"][0]["carriedBy"].startswith("Ilya crashes")
    assert [p["part"] for p in s["parts"]] == ["setup", "inciting_incident", "rising_action", "climax", "resolution"]
    assert s["tradeoffs"]


# --- the script against its plan -------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", STORIES)
def test_a_script_that_follows_the_plan_has_no_warning(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    result = post_check.check(plan, script, doc["brief"]["target_duration_sec"], "digest")
    assert result["warnings"] == []
    # Only a beat that shares every paragraph with another beat and has no event of its own cannot be checked.
    assert result["unchecked"] == (["B007"] if name == "shared_paragraphs_kiln_60s" else [])
    assert result["beatScenes"][plan.climax.beat_id]
    assert result["scriptDigest"] == "digest" and result["planDigest"]


@pytest.mark.parametrize("name", STORIES)
def test_a_script_that_loses_the_climax_is_flagged(name):
    doc = load(name)
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    climax_refs = set(next(b for b in doc["plan"]["beats"] if b["beat_id"] == plan.climax.beat_id)["source_refs"])
    for scene in script["scenes"]:
        scene["beats"] = [b for b in scene["beats"] if not set(b["source_refs"]) & climax_refs] or scene["beats"][:0]
    script["scenes"] = [s for s in script["scenes"] if s["beats"]]
    result = post_check.check(plan, script, doc["brief"]["target_duration_sec"], None)
    codes = {w["code"] for w in result["warnings"]}
    assert post_check.CLIMAX_MISSING in codes
    assert post_check.DURATION_OFF in codes  # the climax scene's seconds went with it


def test_a_lost_resolution_carrier_and_order_are_flagged():
    doc = load("emotional_radio_30s")
    # B004 is dropped and carried by the climax (B005, P0005). Marked critical here, losing the climax also loses the
    # carrier of a critical beat.
    critical = copy.deepcopy(doc["plan"])
    next(b for b in critical["beats"] if b["beat_id"] == "B004")["importance"] = "critical"
    plan = NarrativePlan.model_validate(critical)
    assert validate_plan(plan) == []
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    climax_scene = next(s for s in script["scenes"] if any("P0005" in b["source_refs"] for b in s["beats"]))
    resolution_scene = script["scenes"][-1]
    script["scenes"] = [s for s in script["scenes"] if s is not climax_scene]
    codes = {w["code"] for w in post_check.check(plan, script, 30, None)["warnings"]}
    assert {post_check.CLIMAX_MISSING, post_check.CARRIER_MISSING} <= codes
    assert post_check.RESOLUTION_MISSING not in codes

    moved = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    moved["scenes"] = [moved["scenes"][-1], *moved["scenes"][:-1]]
    codes = {w["code"] for w in post_check.check(plan, moved, 30, None)["warnings"]}
    assert codes == {post_check.RESOLUTION_BEFORE_CLIMAX}

    gone = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    gone["scenes"] = gone["scenes"][:-1]
    gone["scenes"][0]["estimated_duration_sec"] += resolution_scene["estimated_duration_sec"]
    codes = {w["code"] for w in post_check.check(plan, gone, 30, None)["warnings"]}
    assert codes == {post_check.RESOLUTION_MISSING}


def test_a_lost_critical_beat_and_the_tolerance():
    doc = load("revelation_understudy_60s")
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    for scene in script["scenes"]:
        scene["beats"] = [b for b in scene["beats"] if "P0001" not in b["source_refs"]]
    script["scenes"] = [s for s in script["scenes"] if s["beats"]]
    script["scenes"][0]["estimated_duration_sec"] += 6
    result = post_check.check(plan, script, 60, None)
    assert [(w["code"], w["beatId"]) for w in result["warnings"]] == [(post_check.BEAT_MISSING, "B001")]
    # Within max(3 s, 10 %) of the target is no warning (6 s over is still within); beyond it is.
    script["scenes"][0]["estimated_duration_sec"] += 6
    assert post_check.DURATION_OFF not in {w["code"] for w in post_check.check(plan, script, 60, None)["warnings"]}
    script["scenes"][0]["estimated_duration_sec"] += 1
    assert result["toleranceSec"] == 6.0
    assert post_check.DURATION_OFF in {w["code"] for w in post_check.check(plan, script, 60, None)["warnings"]}


def test_a_plan_without_refs_is_unchecked_not_missing():
    """The lighthouse plan predates the refs: nothing can be matched, so nothing is reported missing."""
    import json

    from tests.rc4_narrative_support import FIXTURES

    plan = NarrativePlan.model_validate(json.loads((FIXTURES / "lighthouse_30s.json").read_text()))
    script = {"scenes": [{"scene_id": "SC1", "estimated_duration_sec": 30, "beats": [
        {"source_refs": ["P0001"], "event_refs": []}]}]}
    result = post_check.check(plan, script, 30, None)
    assert result["warnings"] == [] and len(result["unchecked"]) == len(plan.beats)


# --- 02's own scene tags (switch on) ---------------------------------------------------------------------------------


def test_the_tagged_schema_adds_one_optional_field_and_leaves_the_package_schema():
    from app.core import rc3_script
    from app.services.rc4_narrative import scene_tags

    before = (json.dumps(rc3_script.full_schema("adaptation")), json.dumps(rc3_script.gemini_schema("adaptation")))
    # 12-17: OpenAI refuses a root ``allOf`` like Gemini, so both get the schema without the root conditions.
    for provider_id, base in (("gemini", rc3_script.gemini_schema), ("openai", rc3_script.gemini_schema),
                              ("anthropic", rc3_script.full_schema)):
        tagged = scene_tags.tagged_schema(provider_id)
        items = tagged["$defs"]["payload"]["properties"]["scenes"]["items"]
        assert items["properties"].pop("narrative_beat_ids")["type"] == "array"
        assert tagged == base("adaptation"), "only the one optional field differs"
    after = (json.dumps(rc3_script.full_schema("adaptation")), json.dumps(rc3_script.gemini_schema("adaptation")))
    assert before == after


def test_tagged_replies_are_checked_like_the_package_ones():
    from app.services.rc4_narrative import scene_tags

    doc = load("action_bridge_60s")
    reply = {"status": "ready", "payload": script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=True),
             "issues": []}
    assert scene_tags.validate_tagged(reply) == []
    reply["payload"]["scenes"][1]["extra"] = 1
    errors = scene_tags.validate_tagged(reply)
    assert any(e.startswith("SCHEMA:$.payload.scenes[1]") for e in errors), "other extra fields are still refused"


@pytest.mark.parametrize("bad", ["B001", ["B001", ""], [3], None, {"B001": 1}, ["", ""]])
def test_a_malformed_tag_is_never_an_error(bad):
    """Round 2 (B1): the tag is optional help for the check; one bad tag must not fail the whole script."""
    from app.services.rc4_narrative import scene_tags

    doc = load("action_bridge_60s")
    reply = {"status": "ready", "payload": script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=True),
             "issues": []}
    reply["payload"]["scenes"][0]["narrative_beat_ids"] = bad
    assert scene_tags.validate_tagged(reply) == []
    tags = scene_tags.pop_tags(reply["payload"])
    assert "narrative_beat_ids" not in reply["payload"]["scenes"][0]
    assert set(tags.get("SC1", [])) <= {"B001"}


@pytest.mark.parametrize("provider_id", ["gemini", "openai"])
def test_the_tag_schema_asks_for_no_minimum_length(provider_id):
    from app.services.rc4_narrative import scene_tags

    schema = scene_tags.tagged_schema(provider_id)
    field = scene_tags._scene_items(schema)["properties"][scene_tags.TAG_FIELD]
    assert field["items"] == {"type": "string"}


def test_tags_come_off_the_script():
    from app.services.rc4_narrative import scene_tags

    doc = load("short_paper_crane_30s")
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"], tags=True)
    script["scenes"][0]["narrative_beat_ids"] = ["B001", "B001", "", 3]
    script["scenes"][1]["narrative_beat_ids"] = []
    tags = scene_tags.pop_tags(script)
    assert tags["SC1"] == ["B001"] and "SC2" not in tags
    assert script == script_from_plan(doc["plan"], doc["story"]["story_pack"])


def test_tags_win_over_matching_and_bad_tags_are_ignored():
    doc = load("emotional_radio_30s")
    plan = NarrativePlan.model_validate(doc["plan"])
    script = script_from_plan(doc["plan"], doc["story"]["story_pack"])
    climax = plan.climax.beat_id
    # 02 says the first scene shows the climax too, names a beat the plan does not have, and a scene that is gone.
    tags = {"SC1": [climax, "B999"], "SC99": ["B001"]}
    result = post_check.check(plan, script, 30, None, tags)
    assert result["beatScenes"][climax] == ["SC1"] and result["beatSources"][climax] == "tagged"
    assert "B999" not in result["beatScenes"]
    assert result["beatSources"]["B001"] == "matched", "a tag on a scene the script lacks does not count"
    # Tags that put every resolution scene before the climax are flagged.
    last = script["scenes"][-1]["scene_id"]
    first = script["scenes"][0]["scene_id"]
    resolution = [b for b in plan.structure.resolution]
    flipped = {first: resolution, last: [climax]}
    codes = {w["code"] for w in post_check.check(plan, script, 30, None, flipped)["warnings"]}
    assert codes == {post_check.RESOLUTION_BEFORE_CLIMAX}
