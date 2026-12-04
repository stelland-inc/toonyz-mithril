"""W6, intent rc3-flashbacks-carry-the-present: flashbacks and dreams have their own state."""

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_world as route
from app.core import rc3_scene_graph as sg
from app.core import rc3_staging, rc3_state_refs
from app.core import story_position as sp
from app.core import story_state as ss
from app.prompts import rc3_staging as staging_prompt
from app.workers.handlers import rc3_direction_generation as direction_handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests.test_rc3_staging import staging_reply

# Phase 0 P0-4f: these tests reach past the story-world and Voice Bible routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_world_access_allowed")

USER = SimpleNamespace(uid="u1", name="PD Kim", email=None)


def fact(project, attribute, value, entity="A", scene="S01", **extra):
    return {"entryId": f"{project}-{scene}-{value}", "projectId": project, "entityId": entity, "name": entity,
            "attribute": attribute, "value": value, "validFrom": {"sceneId": scene, "shotId": f"{scene}_SH010"},
            "status": "approved", **extra}


def values(snapshots):
    return [f["value"] for row in snapshots for f in row["facts"]]


# --- as of an anchor (audit §6.1, §6.4) -----------------------------------------------------------------

RANK = {"ep1": 1, "ep2": 2, "ep3": 3}


def test_a_flashback_sees_what_was_true_at_its_anchor():
    blind = fact("ep1", "condition", "blind", key="vision", permanence="permanent", scene="S05")
    assert ss.resolve_as_of([blind], RANK, {"start": True}, "ep2") == []
    assert ss.resolve_as_of([blind], RANK, {"projectId": "ep1", "sceneId": "S03"}, "ep2") == []  # before the fire
    assert values(ss.resolve_as_of([blind], RANK, {"projectId": "ep1", "sceneId": "S06"}, "ep2")) == ["blind"]
    assert values(ss.resolve_as_of([blind], RANK, {"projectId": "ep2"}, "ep4")) == ["blind"]
    ended = {**blind, "validUntil": {"projectId": "ep3", "sceneId": "S09"}}
    assert values(ss.resolve_as_of([ended], RANK, {"projectId": "ep3", "sceneId": "S05"}, "ep4")) == ["blind"]
    assert ss.resolve_as_of([ended], RANK, {"projectId": "ep3", "sceneId": "S10"}, "ep4") == []
    assert ss.resolve_as_of([blind], RANK, None, "ep2") == []


def test_a_forest_before_its_fire_is_healthy():
    burning = fact("ep1", "place_condition", "burning", entity="L_FOREST", scene="S07")
    burned = fact("ep1", "place_condition", "burned", entity="L_FOREST", scene="S08")
    assert values(ss.resolve([burning, burned], RANK, "ep2")) == ["burned"]
    assert ss.resolve_as_of([burning, burned], RANK, {"projectId": "ep1", "sceneId": "S07"}, "ep2") == []
    assert values(ss.resolve_as_of([burning, burned], RANK, {"projectId": "ep1", "sceneId": "S09"}, "ep2")) == ["burned"]


# --- the staging chain follows the timeline -----------------------------------------------------------------

SCENES = ["SC1", "SC2", "SC3", "SC4", "SC5"]
SCRIPT = {"scenes": [{"scene_id": s, "location_ref": "L1", "beats": [
    {"beat_id": f"B{s}", "kind": "action", "actor_refs": ["P1"], "text": "t", "source_refs": []}]} for s in SCENES]}
DIRECTION = {"shots": [{"shot_id": f"{s}_SH1", "scene_id": s, "primary_beat_ids": [f"B{s}"], "composition": "c",
                        "asset_ids": ["CHAR:P1"]} for s in SCENES]}
TIMELINES = {"SC1": {"timeline": "main"}, "SC2": {"timeline": "dream"}, "SC3": {"timeline": "dream"},
             "SC4": {"timeline": "main"}, "SC5": {"timeline": "flashback", "asOf": {"start": True}}}
WORLD = [{"entityId": "P1", "name": "Mira", "facts": [{"attribute": "condition", "key": "vision", "value": "blind"}]}]


async def _stage(**kwargs):
    payloads = {}

    async def call_pass(payload, scene_id, attempt):
        payloads[scene_id] = payload
        return staging_reply(scene_id, (f"{scene_id}_SH1",), outfit=f"outfit of {scene_id}")

    graphs = await rc3_staging.stage_scenes(script=SCRIPT, direction=DIRECTION, assets=[], paragraphs=[],
                                            call_pass=call_pass, opening_state={"from": "ep1"}, **kwargs)
    return payloads, graphs


@pytest.mark.asyncio
async def test_main_scenes_chain_past_dreams_and_flashbacks_start_empty():
    payloads, graphs = await _stage(timelines=TIMELINES, world_state=WORLD, scene_world={"SC5": []})
    end = {s: sg.end_state(graphs[s]["graph"]) for s in SCENES}
    assert payloads["SC1"]["previous_state"] == {"from": "ep1"}
    assert payloads["SC2"]["previous_state"] is None  # a dream block starts empty
    assert payloads["SC3"]["previous_state"] == end["SC2"]  # and chains within itself
    assert payloads["SC4"]["previous_state"] == end["SC1"]  # reality resumes where it left off
    assert payloads["SC5"]["previous_state"] is None
    assert payloads["SC2"]["scene"]["timeline"]["note"].startswith("A dream")
    assert payloads["SC5"]["scene"]["timeline"]["asOf"] == "before the series"
    assert payloads["SC1"]["scene"]["timeline"] == {"timeline": "main", "asOf": None, "note": None}
    assert [r["entityId"] for r in payloads["SC2"]["world_state"]] == ["P1"]  # dreamers stay who they are
    assert payloads["SC5"]["world_state"] == []  # before the series: nothing lasting yet


@pytest.mark.asyncio
async def test_without_timelines_the_chain_is_as_before():
    payloads, graphs = await _stage()
    assert payloads["SC4"]["previous_state"] == sg.end_state(graphs["SC3"]["graph"])
    assert "timeline" not in payloads["SC1"]["scene"]


def test_a_flashback_shot_gets_its_own_lasting_state():
    assets = [{"asset_id": "CHAR:P1", "kind": "character", "entity_ref": "P1", "description": "hero"}]
    graphs = {s: {"graph": staging_reply(s, (f"{s}_SH1",)), "violations": [], "error": None} for s in SCENES}
    states = rc3_state_refs.shot_states(DIRECTION, graphs, WORLD, {}, assets, scene_world={"SC5": []})
    assert "SC5_SH1" not in states and states["SC4_SH1"][0]["stateText"] == "blind"


# --- timeline checks and dream_enter ----------------------------------------------------------------------------


def test_flashbacks_without_an_anchor_or_with_a_present_variant_are_flagged():
    script = {"scenes": [
        {"scene_id": "SC1", "beats": [{"beat_id": "B1", "actor_refs": ["C_NARIN_PRESENT"]}]},
        {"scene_id": "SC2", "beats": [{"beat_id": "B2", "actor_refs": ["C_NARIN_PRESENT", "C_EUNHO_PRESENT"]},
                                      {"beat_id": "B3", "actor_refs": ["C_NARIN_PRESENT"]}]},
        {"scene_id": "SC3", "beats": [{"beat_id": "B4", "actor_refs": ["C_NARIN_CHILD"]}]},
    ]}
    assets = [{"asset_id": "CHAR:C_NARIN_CHILD", "kind": "character", "entity_ref": "C_NARIN_CHILD"},
              {"asset_id": "CHAR:C_NARIN_PRESENT", "kind": "character", "entity_ref": "C_NARIN_PRESENT"},
              {"asset_id": "CHAR:C_EUNHO_PRESENT", "kind": "character", "entity_ref": "C_EUNHO_PRESENT"}]
    timelines = {"SC1": {"timeline": "main"}, "SC2": {"timeline": "flashback"},
                 "SC3": {"timeline": "flashback", "asOf": {"start": True}}}
    found = sp.timeline_checks(script, timelines, assets)
    assert [(f["code"], f["sceneId"], f["entityId"]) for f in found] == [
        ("FLASHBACK_UNANCHORED", "SC2", None),
        ("FLASHBACK_PRESENT_VARIANT", "SC2", "C_NARIN_PRESENT"),  # once per scene; Eunho has no younger sheet
    ]


def test_dream_enter_opens_a_dream_and_is_offered_only_with_the_gate():
    graph = staging_reply("SC2", ("SH1",))
    graph["scene"]["shots"][0]["transition_in"] = {"kind": "dream_enter", "reason": "falls asleep"}
    timelines = sp.scene_timelines({"scenes": [{"scene_id": "SC1"}, {"scene_id": "SC2"}]},
                                   {"SC2": {"graph": graph, "violations": [], "error": None}})
    assert timelines["SC2"] == {"timeline": "dream", "source": "transition", "cue": "dream_enter"}
    kinds = lambda schema: schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"][  # noqa: E731
        "transition_in"]["properties"]["kind"]["enum"]
    _, with_gate, _ = staging_prompt.staging_bundle(False, True, dream_enter=True)
    _, without, _ = staging_prompt.staging_bundle(False, True)
    assert "dream_enter" in kinds(with_gate) and "dream_enter" not in kinds(without)
    anchored = sp.scene_timelines({"scenes": [{"scene_id": "SC1", "time_context": "회상"}]}, None, None,
                                  {"SC1": {"start": True}})
    assert anchored["SC1"]["asOf"] == {"start": True}


# --- the route ---------------------------------------------------------------------------------------------------


class Runs:
    def __init__(self):
        self.updates = []

    async def get_run(self, project_id, run_id):
        return {"script": {"scenes": [{"scene_id": "S2"}]}}

    async def update_run(self, project_id, run_id, fields):
        self.updates.append(fields)


@pytest.mark.asyncio
async def test_a_flashback_anchor_is_set_cleared_and_checked(monkeypatch):
    from google.cloud.firestore_v1 import DELETE_FIELD

    runs = Runs()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(route.get_settings(), "rc3_story_timeline_enabled", True)

    def req(**kwargs):
        return route.TimelineRequest(project_id="p", run_id="r", scene_id="S2", **kwargs)

    out = await route.set_timeline(req(timeline="flashback", as_of={"start": True}), USER)
    assert out["asOf"] == {"start": True}
    await route.set_timeline(req(timeline="flashback", as_of={"projectId": "ep1", "sceneId": "S05"}), USER)
    await route.set_timeline(req(timeline="flashback"), USER)  # no as_of: the anchor is kept
    await route.set_timeline(req(timeline="flashback", as_of={}), USER)  # {}: cleared
    assert runs.updates == [
        {"sceneTimelineOverrides.S2": "flashback", "sceneTimelineAnchors.S2": {"start": True}},
        {"sceneTimelineOverrides.S2": "flashback", "sceneTimelineAnchors.S2": {"projectId": "ep1", "sceneId": "S05"}},
        {"sceneTimelineOverrides.S2": "flashback"},
        {"sceneTimelineOverrides.S2": "flashback", "sceneTimelineAnchors.S2": DELETE_FIELD},
    ]
    for request, reason in ((req(timeline="dream", as_of={"start": True}), "as_of_needs_flashback"),
                            (req(timeline="flashback", as_of={"sceneId": "S1"}), "bad_as_of")):
        with pytest.raises(HTTPException) as refused:
            await route.set_timeline(request, USER)
        assert refused.value.detail["code"] == reason


# --- the handlers ----------------------------------------------------------------------------------------------------


def _gates(monkeypatch, on=True):
    for settings in (direction_handler.settings, script_handler.settings):
        for name, value in (("rc3_timeline_state_enabled", on), ("rc3_story_timeline_enabled", True),
                            ("rc3_entity_registry_mode", "off")):
            monkeypatch.setattr(settings, name, value)


@pytest.mark.asyncio
async def test_flashback_states_are_resolved_by_episode_order(monkeypatch):
    class Ledger:
        async def list_earlier_ledger(self, project_id):
            return [fact("ep1", "condition", "blind", key="vision", permanence="permanent", scene="S05")]

        async def episode_order(self, project_id):
            return {"order": {"ep1": 1, "ep2": 2}}

    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: Ledger())
    _gates(monkeypatch)
    out = await script_handler._world_states_as_of("ep2", {"SC5": {"start": True}, "SC6": {"projectId": "ep1",
                                                                                          "sceneId": "S09"}})
    assert out["SC5"] == [] and values(out["SC6"]) == ["blind"]
    assert await script_handler._world_states_as_of("ep2", {}) == {}


@pytest.mark.asyncio
async def test_the_direction_gives_each_scene_its_timeline_and_state(monkeypatch):
    async def as_of(project_id, anchors):
        return {scene: [{"entityId": "P1", "name": "Mira", "facts": []}] for scene in anchors}

    monkeypatch.setattr(script_handler, "_world_states_as_of", as_of)
    run = {"script": {"scenes": [{"scene_id": "SC1", "time_context": "밤"}, {"scene_id": "SC2", "time_context": "회상"},
                                 {"scene_id": "SC3", "time_context": "과거"}, {"scene_id": "SC4"}]},
           "sceneTimelineOverrides": {"SC4": "alternate"}, "sceneTimelineAnchors": {"SC3": {"start": True}}}
    _gates(monkeypatch, on=False)
    assert await direction_handler._timeline_state("p", run, WORLD) == (None, None)
    _gates(monkeypatch)
    timelines, scene_world = await direction_handler._timeline_state("p", run, WORLD)
    assert [timelines[s]["timeline"] for s in ("SC1", "SC2", "SC3", "SC4")] == ["main", "flashback", "flashback",
                                                                                "alternate"]
    assert scene_world == {"SC2": [], "SC3": [{"entityId": "P1", "name": "Mira", "facts": []}], "SC4": []}
    assert (await direction_handler._timeline_state("p", run, None))[1] is None  # no world state (W3 off)

    seen, bundles = {}, []

    async def stage_scenes(**kwargs):
        seen.update(kwargs)
        return {}

    async def update(fields):
        return None

    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a: bundles.append(a) or real(*a))
    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    out = await direction_handler._stage(recorder, run=run, direction={"shots": []}, assets=[], provider_id="gemini",
                                         model="m", api_key="k", timelines=timelines, scene_world=scene_world)
    assert seen["timelines"] == timelines and seen["scene_world"] == scene_world
    assert bundles[-1][5] is True  # dream_enter
    assert [c["code"] for c in out["timelineChecks"]] == ["FLASHBACK_UNANCHORED"]
