"""RC4 E1c: the Scene State engine and constrained staging wired in behind two gates (both off by default).
With the gates off nothing changes: the staging call, its payload, its schema and the direction fields are
what they were. With them on: constrained staging's payload, prompt and verbs, and the S0 scene state."""

from itertools import product
from types import SimpleNamespace

import pytest

from app.config import Settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_scene_state as ss
from app.core import rc3_staging
from app.prompts import rc3_staging as prompts
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests.test_rc3_scene_state import NARIN, ROOMS, char, episode, graph, rules, shot

ROOM = {**ROOMS["L_NARIN_STUDIO_APARTMENT"], "version": {
    "zones": [{"zoneId": "z_desk", "label": "at the desk"}, {"zoneId": "z_bed", "label": "by the bed"}],
    "objects": [{"objectId": "obj_desk", "name": "desk", "against": "E", "continuityEssential": True},
                {"objectId": "obj_mug", "name": "mug", "against": None, "continuityEssential": False}]}}


def test_both_gates_are_off_by_default_and_in_no_profile():
    from app.core import rc3_profiles

    s = Settings()
    assert s.rc3_scene_state_enabled is False and s.rc3_constrained_staging_enabled is False
    assert s.rc3_constrained_staging_v4_enabled is False  # RC4 SA-P4 P4-C-7b (B1)
    for profile in rc3_profiles.PROFILES.values():
        assert "rc3_scene_state_enabled" not in profile and "rc3_constrained_staging_enabled" not in profile
        assert "rc3_constrained_staging_v4_enabled" not in profile


# --- the prompt and schema --------------------------------------------------------------------------


@pytest.mark.parametrize("flags", list(product([False, True], repeat=8)))
def test_gate_off_bundles_are_unchanged_and_every_bundle_has_a_constrained_variant(flags):
    template, schema, _ = prompts.staging_bundle(*flags)
    same_template, same_schema, _ = prompts.staging_bundle(*flags, constrained=False)
    assert (template.id, schema) == (same_template.id, same_schema)
    assert "SPACE AND CONTINUITY" not in template.render()
    on_template, on_schema, _ = prompts.staging_bundle(*flags, constrained=True)
    assert on_template.id == f"{template.id}_constrained"
    assert on_template.render().startswith(template.render()) and "SPACE AND CONTINUITY" in on_template.render()
    event = on_schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["events"]["items"]
    assert {"cross", "reblock"} <= set(event["properties"]["verb"]["enum"]) and {"characters", "reason"} <= set(event["required"])


def test_the_constrained_schema_accepts_a_reblock_and_an_interaction():
    _, schema, validator = prompts.staging_bundle(False, True, constrained=True)
    reply = graph("S01", [char(NARIN)], [shot("SH001")])
    for c in reply["scene"]["entry"]["characters"]:
        c["interaction"] = {"with": "obj_desk", "kind": "using"}
    for s in reply["scene"]["shots"]:
        s["transition_in"] = s.get("transition_in") or {"kind": "establishing", "reason": "r"}
        s["events"] = [{"verb": "reblock", "actor": NARIN, "target": None, "to": None, "outfit": None, "source_refs": [],
                        "characters": [{"entity_id": NARIN, "zone": "z_bed", "posture": "standing", "facing": None}],
                        "reason": "cut_new_setup"}]
    assert validator(reply) == []


# --- the staging payload ------------------------------------------------------------------------------


SCENE = {"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "직후", "beats": []}
PREVIOUS = {"characters": {NARIN: {"present": True, "zone": "z_desk", "posture": "sitting", "facing": "north",
                                   "holding": ["p_phone"], "outfit": "t-shirt", "condition": ""}},
            "props": {"p_phone": {"holder": NARIN, "zone": None}}, "openings": {"o_door": "closed"}}


def test_without_the_gate_the_payload_keeps_previous_state():
    payload = rc3_staging.staging_payload(SCENE, [], [], [], PREVIOUS)
    assert payload["previous_state"] == PREVIOUS and "room_context" not in payload and "initial_state" not in payload


def test_with_the_gate_room_context_and_initial_state_replace_previous_state():
    constrained = {"room_context": ss.room_context(ROOM), "initial_state": ss.initial_state(PREVIOUS, "none")}
    payload = rc3_staging.staging_payload(SCENE, [], [], [], PREVIOUS, constrained=constrained)
    assert "previous_state" not in payload
    assert payload["room_context"] == {"room_id": "room_narin", "approval": "approved",
                                       "zones": [{"zone_id": "z_desk", "label": "at the desk"}, {"zone_id": "z_bed", "label": "by the bed"}],
                                       "connections": [], "essential_objects": [{"object_id": "obj_desk", "name": "desk", "against": "E"}]}
    narin = payload["initial_state"]["characters"][0]
    assert (narin["zone"], narin["posture"], narin["holding"], payload["initial_state"]["release"]) == ("z_desk", "sitting", ["p_phone"], "none")


def test_room_context_flags_the_room_edge_and_passes_ids_and_labels_only():
    """The approved 나린 layout v3 (six zones): only the door zone is a boundary. Display aliases, anchors,
    evidence and the (absent) polygon stay in the Bible, out of the staging payload."""
    def zone(zone_id, label, ko, anchors, **extra):
        return {"zoneId": zone_id, "label": label, "displayLabels": {"ko": ko}, "anchors": anchors, "polygon": None,
                "confidence": "inferred", "evidence": [{"view": "view_x", "seen": "…"}], **extra}

    room = {**ROOM, "version": {**ROOM["version"], "zones": [
        zone("z_window", "window area", "창가", ["obj_window"]),
        zone("z_door", "front-door area (room boundary)", "현관문 앞", ["obj_door"], boundary=True, connection=None),
        zone("z_bed", "bed area", "침대 옆", ["obj_bed"], boundary=False),
        zone("z_open_floor", "open floor in the middle of the room", "방 중앙", []),
    ]}}
    assert ss.room_context(room)["zones"] == [
        {"zone_id": "z_window", "label": "window area"},
        {"zone_id": "z_door", "label": "front-door area (room boundary)", "boundary": True},
        {"zone_id": "z_bed", "label": "bed area"},
        {"zone_id": "z_open_floor", "label": "open floor in the middle of the room"},
    ]


def test_a_release_drops_positions_but_keeps_what_is_held():
    released = ss.initial_state(PREVIOUS, "positions")
    assert released["characters"] == [{"entity_id": NARIN, "holding": ["p_phone"], "outfit": "t-shirt", "condition": ""}]
    assert released["objects"] == [{"object_id": "o_door", "state": "closed"}]
    assert ss.initial_state(PREVIOUS, "all") == {"release": "all", "characters": [], "objects": []}
    assert ss.initial_state(None, "none")["release"] == "all"
    assert ss.room_context(None) is None


def test_the_release_comes_from_the_script_alone():
    first = {"scene_id": "S01", "location_ref": "L1", "time_context": "저녁"}
    assert ss.staging_release(None, first, None, "main") == "all"
    assert ss.staging_release(first, {**first, "scene_id": "S02", "time_context": "직후"}, "main", "main") == "none"
    assert ss.staging_release(first, {**first, "scene_id": "S02", "time_context": "다음 날 아침"}, "main", "main") == "positions"
    assert ss.staging_release(first, {"scene_id": "S02", "location_ref": "L2", "time_context": ""}, "main", "main") == "positions"


@pytest.mark.asyncio
async def test_stage_scenes_hands_each_scene_its_chain_and_previous_scene():
    script = {"scenes": [{"scene_id": "S01", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "", "beats": []},
                         {"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "직후", "beats": []}]}
    direction = {"shots": [{"shot_id": "SH001", "scene_id": "S01"}, {"shot_id": "SH002", "scene_id": "S02"}]}
    replies = {"S01": graph("S01", [char(NARIN, holding=["p_phone"])], [shot("SH001")], props=[("p_phone", NARIN, None)]),
               "S02": graph("S02", [char(NARIN, holding=["p_phone"])], [shot("SH002")], props=[("p_phone", NARIN, None)])}
    seen, payloads = [], []

    async def call_pass(payload, scene_id, attempt):
        payloads.append(payload)
        return replies[scene_id]

    def constrained_for(scene, previous, last, timeline):
        seen.append((scene["scene_id"], (last or {}).get("scene_id"), timeline))
        return direction_handler._constrained_for({"L_NARIN_STUDIO_APARTMENT": ROOM})(scene, previous, last, timeline)

    await rc3_staging.stage_scenes(script=script, direction=direction, assets=[], paragraphs=[], call_pass=call_pass,
                                   constrained_for=constrained_for)
    assert seen == [("S01", None, "main"), ("S02", "S01", "main")]
    assert payloads[0]["initial_state"]["release"] == "all" and payloads[1]["initial_state"]["release"] == "none"
    assert payloads[1]["initial_state"]["characters"][0]["holding"] == ["p_phone"]
    assert all("previous_state" not in p and p["room_context"]["room_id"] == "room_narin" for p in payloads)


# --- the new verbs in the walk and the engine ------------------------------------------------------------


def test_cross_and_reblock_change_state_and_feed_the_engine():
    reblocked = graph("S01", [char(NARIN, zone="z_desk", posture="sitting")], [
        shot("SH001", {"verb": "reblock", "actor": NARIN, "characters": [{"entity_id": NARIN, "zone": "z_bed", "posture": "standing"}],
                       "reason": "story_beat"}),
        shot("SH002", {"verb": "cross", "actor": NARIN, "target": "o_door", "to": "z_door"}),
        shot("SH003"),
    ])
    states, violations = sg.walk(reblocked)
    assert (states[1]["characters"][NARIN]["zone"], states[1]["characters"][NARIN]["posture"]) == ("z_bed", "standing")
    assert states[2]["characters"][NARIN]["zone"] == "z_door" and not sg.errors(violations)
    result = episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", reblocked))
    assert result["snapshots"]["S01"][1]["characters"][NARIN]["provenance"] == "reblock"
    assert rules(result) == ["CT04"]  # crossed a closed door
    no_reason = graph("S01", [char(NARIN)], [shot("SH001", {"verb": "reblock", "actor": NARIN, "characters": [], "reason": None})])
    assert "REBLOCK_WITHOUT_REASON" in {v["code"] for v in sg.walk(no_reason)[1]}
    assert rules(episode(("S01", "L_NARIN_STUDIO_APARTMENT", "", no_reason))) == ["CT23"]
    assert "goes through" in sg._event_sentence({"verb": "cross", "actor": NARIN, "target": "o_door"}, {}, reblocked["scene"])


def test_standing_up_moving_or_a_reblock_ends_an_interaction():
    # E1d: "lying on the bed" was carried into the next scene after she had stood up.
    lying = {**char(NARIN, posture="lying"), "interaction": {"with": "obj_bed", "kind": "lying_on"}}
    stands = graph("S01", [lying], [shot("SH001", {"verb": "stand", "actor": NARIN}), shot("SH002")])
    assert sg.end_state(stands)["characters"][NARIN]["interaction"] is None
    moved = graph("S01", [lying], [shot("SH001", {"verb": "reblock", "actor": NARIN, "reason": "story_beat",
                                                  "characters": [{"entity_id": NARIN, "zone": "z_door"}]})])
    assert sg.end_state(moved)["characters"][NARIN]["interaction"] is None
    talks = graph("S01", [lying], [shot("SH001", {"verb": "turn", "actor": NARIN, "target": "o_door"})])
    assert sg.end_state(talks)["characters"][NARIN]["interaction"] == {"with": "obj_bed", "kind": "lying_on"}
    plain = graph("S01", [char(NARIN)], [shot("SH001", {"verb": "stand", "actor": NARIN})])
    assert "interaction" not in sg.end_state(plain)["characters"][NARIN]  # gate-off states keep their shape


def test_the_constrained_rules_tell_staging_to_keep_ids():
    # E1d: the phone came back as a new prop id ("in her bag"), so it read as dropped.
    assert "Never give an object a new id" in prompts.RC3_CONSTRAINED_TEXT
    template, _, _ = prompts.staging_bundle(True, True, constrained=True)
    assert template.version == "v3"


BOUNDARY_RULE = ('A zone marked "boundary": true in room_context.zones represents a spatial boundary or transition '
                 "between the room interior and an adjacent outside area.")


def test_the_constrained_rules_give_the_owner_boundary_semantics_only_with_the_gate():
    text = prompts.RC3_CONSTRAINED_TEXT
    assert BOUNDARY_RULE in text
    for line in ("Treat it as a spatial constraint, not as an additional physical object.",
                 "Preserve which side of the boundary each character occupies.",
                 "Do not infer additional walls, doors, or architectural elements unless explicitly defined"):
        assert line in text
    for flags in product((False, True), repeat=3):  # performance, transitions, voice
        on, _, _ = prompts.staging_bundle(*flags, constrained=True)
        off, _, _ = prompts.staging_bundle(*flags)
        assert BOUNDARY_RULE in on.render() and on.version == "v3"
        assert BOUNDARY_RULE not in off.render()


def test_an_entry_interaction_is_carried_only_when_staged():
    plain = graph("S01", [char(NARIN)], [shot("SH001")])
    assert "interaction" not in sg.initial_state(plain)["characters"][NARIN]  # gate-off states are unchanged
    with_it = graph("S01", [{**char(NARIN), "interaction": {"with": "obj_desk", "kind": "using"}}], [shot("SH001")])
    assert sg.initial_state(with_it)["characters"][NARIN]["interaction"] == {"with": "obj_desk", "kind": "using"}


# --- the direction handler ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stage_passes_the_constrained_inputs_only_with_the_gate(monkeypatch):
    calls = []

    async def stage_scenes(**kwargs):
        calls.append(kwargs)
        return {}

    bundles = []
    real = direction_handler.staging_bundle
    monkeypatch.setattr(direction_handler, "staging_bundle", lambda *a, **k: bundles.append(k) or real(*a, **k))
    monkeypatch.setattr(direction_handler.rc3_staging, "stage_scenes", stage_scenes)
    settings = direction_handler.settings
    for name in ("rc3_story_timeline_enabled", "rc3_state_refs_enabled", "rc3_world_checks_enabled"):
        monkeypatch.setattr(settings, name, False)

    async def update(fields):
        return None

    recorder = SimpleNamespace(s3_prefix="rc3/p/r", update=update, job=None, calls=[])
    kwargs = dict(run={"script": {"scenes": []}}, direction={"shots": []}, assets=[], provider_id="gemini", model="m", api_key="k")
    monkeypatch.setattr(settings, "rc3_constrained_staging_enabled", False)
    await direction_handler._stage(recorder, **kwargs)
    assert bundles[-1] == {} and "constrained_for" not in calls[-1]  # exactly the old call
    monkeypatch.setattr(settings, "rc3_constrained_staging_enabled", True)
    await direction_handler._stage(recorder, rooms={"L1": ROOM}, **kwargs)
    assert bundles[-1] == {"constrained": True} and callable(calls[-1]["constrained_for"])


def test_the_scene_state_step_summarises_and_never_raises(monkeypatch):
    s1 = graph("S01", [char(NARIN, holding=["p_phone"])], [shot("SH001")], props=[("p_phone", NARIN, None)])
    s2 = graph("S02", [char(NARIN, posture="standing")], [shot("SH002")])
    run = {"script": {"scenes": [{"scene_id": "S01", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": ""},
                                 {"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT", "time_context": "직후"}]}}
    direction = {"shots": [{"shot_id": "SH001", "scene_id": "S01"}, {"shot_id": "SH002", "scene_id": "S02"}]}
    fields = {"sceneGraphs": {"S01": {"graph": s1}, "S02": {"graph": s2}},
              "sceneTimelines": {"S01": {"timeline": "main"}, "S02": {"timeline": "main"}}}
    summary, docs = direction_handler._scene_state(run, direction, fields, {"L_NARIN_STUDIO_APARTMENT": ROOM})
    assert summary["stage"] == "S0" and sorted(f["rule"] for f in summary["findings"]) == ["CT07", "CT25"]
    assert [t["decision"] for t in summary["sceneTransitions"]] == ["episode_start", "continuous"]
    assert sorted(docs) == ["S01", "S02"] and docs["S02"]["exit"]["characters"][NARIN]["posture"] == "standing"
    assert docs["S01"]["shots"][0]["environment"]["roomId"] == "room_narin"
    empty, _ = direction_handler._scene_state({"script": None}, {"shots": []}, {"sceneGraphs": {}}, {})
    assert empty["findings"] == [] and empty["scenes"] == []

    def fails(*a, **k):
        raise RuntimeError("engine bug")

    monkeypatch.setattr(direction_handler.rc3_scene_state, "episode_state", fails)
    broken, none = direction_handler._scene_state(run, direction, fields, {})
    assert broken == {"stage": "S0", "error": "RuntimeError: engine bug"} and none == {}


@pytest.mark.asyncio
async def test_the_bible_rooms_read_never_fails_the_direction(monkeypatch):
    class Broken:
        async def get_project(self, project_id):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(direction_handler, "get_rc3_run_service", lambda: Broken())
    assert await direction_handler._bible_rooms("p1") == {}
