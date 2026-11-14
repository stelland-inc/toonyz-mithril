"""W5, intent rc3-continuity-is-checked-only-at-the-edges: continuity checks and expression paths."""

from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa, rc3_voice_performance, story_checks
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_staging import ASSETS, DIRECTION, SCRIPT, staging_reply


def perf(entity="P1", gaze="left", nuance="neutral.calm", line=None, **extra):
    return {"entity_id": entity, "role": "speaker" if line else "actor", "intent": "", "nuance": nuance,
            "start_nuance": nuance, "end_nuance": nuance, "intensity": 3, "gaze": gaze, "reacts_to": None,
            "line": line, **extra}


DESTROY = {"verb": "destroy", "actor": "P1", "target": "sword", "to": None, "outfit": None, "detail": None,
           "source_refs": ["P0001"]}
WORLD = [{"entityId": "C_OLD", "currentIds": ["P1"], "name": "Mira",
          "facts": [{"attribute": "condition", "key": "vision", "value": "blind", "detail": "eyes clouded"}]}]
ASSET_LIST = [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"},
              {"asset_id": "BG:L1", "kind": "background", "entity_ref": "L1", "description": "alley"}]
CHECK_DIRECTION = {"shots": [
    {"shot_id": "SH1", "scene_id": "SC1", "primary_beat_ids": ["B1"], "asset_ids": ["CHAR:P1"]},
    {"shot_id": "SH2", "scene_id": "SC2", "primary_beat_ids": ["B2"], "asset_ids": ["CHAR:P1"]},
    {"shot_id": "SH3", "scene_id": "SC2", "primary_beat_ids": ["B3"], "asset_ids": ["CHAR:P1"]},
]}
CHECK_SCRIPT = {"scenes": [
    {"scene_id": "SC1", "location_ref": "L1", "beats": [
        {"beat_id": "B1", "kind": "action", "actor_refs": ["P1"], "text": "미라가 칼을 부순다."}]},
    {"scene_id": "SC2", "location_ref": "L1", "beats": [
        {"beat_id": "B2", "kind": "action", "actor_refs": ["P1"], "text": "미라가 편지를 읽는다."},
        {"beat_id": "B3", "kind": "dialogue", "actor_refs": ["P1"], "text": "그 사람은 죽었어."}]},
]}


def graphs(sc2_condition="blind, eyes clouded", gaze="sword", conceal=None, keep_sword=True):
    sc1 = staging_reply("SC1", ("SH1",), events={"SH1": [DESTROY]})
    sc1["scene"]["entry"]["props"] = [{"prop_id": "sword", "description": "a short sword", "holder": None,
                                       "zone": "alley", "condition": ""}]
    sc2 = staging_reply("SC2", ("SH2", "SH3"))
    sc2["scene"]["entry"]["characters"][0]["condition"] = sc2_condition
    sc2["scene"]["entry"]["props"] = (
        [{"prop_id": "sword", "description": "A short sword.", "holder": None, "zone": "alley", "condition": ""}]
        if keep_sword else []
    )
    sc2["scene"]["shots"][0]["performances"] = [perf(gaze=gaze)]
    sc2["scene"]["shots"][1]["performances"] = [
        perf(nuance="smile.joyful", line={"addressee": "all", "conceal": conceal, "pace": "normal", "loudness": "soft"})
    ]
    return {"SC1": {"graph": sc1, "violations": [], "error": None},
            "SC2": {"graph": sc2, "violations": [], "error": None}}


def codes(findings):
    return [(f["code"], f["sceneId"]) for f in findings]


# --- the checks ----------------------------------------------------------------------------------------


def test_every_scene_is_checked_against_the_lasting_state():
    found = story_checks.world_checks(CHECK_DIRECTION, graphs(), CHECK_SCRIPT, WORLD, {"SC1": "L1", "SC2": "L1"},
                                      ASSET_LIST)
    assert codes(found) == [
        ("ENTRY_CONTRADICTS_STATE", "SC1"),  # SC1 starts without the blindness
        ("ITEM_DESTROYED", "SC2"),  # destroyed in SC1, back in SC2
        ("ACTS_AGAINST_CONDITION", "SC2"),  # a blind character looks at the sword
        ("EXPRESSION_AGAINST_LINE", "SC2"),  # joyful on "그 사람은 죽었어", hiding nothing
        ("SCRIPT_SEES_WHILE_BLIND", "SC2"),  # "편지를 읽는다"
    ]
    assert all(f["level"] == "warning" for f in found)
    assert found[0]["message"].startswith("Mira is blind (eyes clouded) from earlier")
    assert found[2]["shotId"] == "SH2" and found[3]["shotId"] == "SH3"


def test_what_agrees_with_the_state_is_quiet_and_skipped_scenes_are_not_checked():
    quiet = story_checks.world_checks(CHECK_DIRECTION, graphs(gaze="left", conceal="cry.grief", keep_sword=False),
                                      {"scenes": []}, WORLD, {}, ASSET_LIST)
    assert codes(quiet) == [("ENTRY_CONTRADICTS_STATE", "SC1")]
    assert story_checks.world_checks(CHECK_DIRECTION, graphs(), CHECK_SCRIPT, WORLD, {}, ASSET_LIST,
                                     skip={"SC1", "SC2"}) == []
    # without a world state: no lasting condition, but the episode's own destruction and the line still count
    assert codes(story_checks.world_checks(CHECK_DIRECTION, graphs(), CHECK_SCRIPT, None, {}, ASSET_LIST)) == [
        ("ITEM_DESTROYED", "SC2"), ("EXPRESSION_AGAINST_LINE", "SC2")]


# --- the vision questions --------------------------------------------------------------------------------


def vision_doc():
    graph = staging_reply("SC1", ("SH1",))
    return {
        "direction": {"shots": [{"shot_id": "SH1", "scene_id": "SC1"}]},
        "directionDigest": "d", "sceneGraphDigest": "d",
        "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}},
        "assets": ASSET_LIST + [{"asset_id": "ITEM:I_SWORD", "kind": "prop", "entity_ref": "I_SWORD",
                                 "description": "a short sword."}],
        "shotStates": {"SH1": [
            {"assetId": "CHAR:P1", "stateKey": "k1", "stateText": "blind (eyes clouded)", "destroyed": False},
            {"assetId": "BG:L1", "stateKey": "k2", "stateText": "burned", "destroyed": False},
            {"assetId": "ITEM:I_SWORD", "stateKey": "k3", "stateText": "destroyed", "destroyed": True},
        ]},
    }


def test_the_vision_checks_ask_about_the_lasting_state():
    doc = vision_doc()
    keyframe = {i["kind"]: (i["question"], i["expect"]) for i in rc3_visual_qa.keyframe_checklist(doc, "SH1", lasting=True)}
    assert keyframe["lasting"] == ("Does Mira visibly show this lasting state: blind (eyes clouded)?", "yes")
    assert keyframe["lasting_place"] == ("Does the place visibly show this lasting state: burned?", "yes")
    assert keyframe["destroyed"] == ("Is a short sword visible anywhere?", "no")
    clip = {i["kind"]: i["question"] for i in rc3_visual_qa.clip_checklist(doc, "SH1", lasting=True)}
    assert clip["lasting"] == "Does Mira visibly show this lasting state throughout the clip: blind (eyes clouded)?"
    plain = {i["kind"] for i in rc3_visual_qa.keyframe_checklist(doc, "SH1")}
    assert not plain & {"lasting", "lasting_place", "destroyed"}


@pytest.mark.asyncio
async def test_the_keyframe_check_asks_the_lasting_questions_with_the_gate(monkeypatch):
    seen = []

    def checklist(direction_doc, shot_id, conditions=False, lasting=False, **kwargs):
        seen.append(lasting)
        return None

    async def write_frame(fields):
        return None

    monkeypatch.setattr(frame_handler.rc3_visual_qa, "keyframe_checklist", checklist)
    for on in (True, False):
        monkeypatch.setattr(frame_handler.settings, "rc3_world_checks_enabled", on)
        await frame_handler._check_frame(SimpleNamespace(id="f"), ("p", "r", "d", "s", "SH1"), {}, b"", [], [], write_frame)
    assert seen == [True, False]


# --- multi-step expressions ---------------------------------------------------------------------------------

PATH = [{"nuance": "neutral.attentive", "at": 0, "cue": ""},
        {"nuance": "surprise.shock", "at": 0.4, "cue": "as B speaks"},
        {"nuance": "fear.dread", "at": 1, "cue": "the name"}]


def test_the_expression_block_rides_on_performance_templates_only():
    template, schema, validator = staging_prompt.staging_bundle(True, False, False, expression=True)
    assert template.id == "rc3_staging_performance_expression"
    assert template.render().endswith(staging_prompt.RC3_EXPRESSION_TEXT)
    world, _, _ = staging_prompt.staging_bundle(True, True, True, world=True, expression=True)
    assert world.id == "rc3_staging_performance_transitions_voice_world_expression"
    plain, _, _ = staging_prompt.staging_bundle(False, False, False, expression=True)
    assert plain.id == "rc3_staging"  # no performances, no path
    reply = staging_reply("SC1", ("SH1",))
    reply["scene"]["shots"][0]["events"] = []
    for event in reply["scene"]["shots"][0]["events"]:
        event["salience"] = "low"
    reply["scene"]["shots"][0]["performances"] = [
        {k: v for k, v in perf(nuance="neutral.attentive", nuance_path=PATH).items() if k != "line"}
    ]
    assert validator(reply) == []
    reply["scene"]["shots"][0]["performances"][0]["nuance_path"] = PATH * 2
    assert validator(reply)  # at most three steps


def test_a_path_is_checked_described_and_voiced_in_order():
    good = staging_reply("SC1", ("SH1",))
    good["scene"]["shots"][0]["performances"] = [
        perf(nuance="neutral.attentive", end_nuance="fear.dread", nuance_path=PATH)
    ]
    assert [v for v in sg.check_performance(good) if v["code"] == "NUANCE_PATH"] == []
    bad = staging_reply("SC1", ("SH1",))
    bad["scene"]["shots"][0]["performances"] = [
        perf(nuance="neutral.attentive", end_nuance="fear.dread", nuance_path=[PATH[1], PATH[0], PATH[2]])
    ]
    assert [v["code"] for v in sg.check_performance(bad) if v["code"] == "NUANCE_PATH"] == ["NUANCE_PATH"]
    block = sg.compile_performance(good, "SH1", {})
    assert ", then " in block and "(as B speaks)" in block and "(the name)" in block
    performance = perf(nuance="neutral.attentive", end_nuance="fear.dread", nuance_path=PATH)
    delivery = rc3_voice_performance.compile_line("Your brother. Today? No, that cannot be.", performance,
                                                  voice_id="v", model="m")
    assert [s["nuance"] for s in delivery.segments] == ["neutral.attentive", "surprise.shock", "fear.dread"]
    assert delivery.sources["path"] == ["neutral.attentive", "surprise.shock", "fear.dread"]
    no_path = rc3_voice_performance.compile_line("Your brother. Today? No, that cannot be.",
                                                 perf(nuance="neutral.attentive", end_nuance="fear.dread"),
                                                 voice_id="v", model="m")
    assert "path" not in no_path.sources


# --- the direction handler ---------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_staging_stores_the_checks_and_asks_for_paths_with_the_gates(monkeypatch):
    staged = {"SC1": {"graph": staging_reply("SC1", ("SH1",)), "violations": [], "error": None}}
    bundles = []

    async def stage_scenes(**kwargs):
        return staged

    async def update(fields):
        return None

    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a: bundles.append(a) or real(*a))
    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    settings = direction_handler.settings
    for name, value in (("rc3_story_timeline_enabled", False), ("rc3_state_refs_enabled", False),
                        ("rc3_world_state_enabled", True), ("rc3_world_checks_enabled", True),
                        ("rc3_nuance_path_enabled", True)):
        monkeypatch.setattr(settings, name, value)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    kwargs = dict(run={"script": SCRIPT}, direction=DIRECTION, assets=ASSETS, provider_id="gemini", model="m",
                  api_key="k", world_state=WORLD)
    out = await direction_handler._stage(recorder, **kwargs)
    assert "worldChecks" in out and bundles[-1][4] is True
    monkeypatch.setattr(settings, "rc3_world_checks_enabled", False)
    monkeypatch.setattr(settings, "rc3_nuance_path_enabled", False)
    out = await direction_handler._stage(recorder, **kwargs)
    assert "worldChecks" not in out and bundles[-1][4] is False
