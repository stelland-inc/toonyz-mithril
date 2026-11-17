"""RC4 SA-P4 P4-F.d-0: v1 byte parity of the remaining downstream readers for unstamped graphs.

The readers P4-F.d touches must stay byte-identical for unstamped graphs to the baseline captured at ``5a8fa080``,
before P4-F.d changed anything (the P0 invariant names the shot spec and the sound plan):
- the shot spec: ``rc3_shot_spec.build``, ``validate`` and ``framing_line``;
- the audio plan: ``rc3_sound_plan.plan_from_graphs`` / ``sound_plan`` (with ``rc3_vocal_plan.vocal_cues``) and
  ``segments`` (the plan laid on a cut, with and without event times, trims and speeds), and
  ``rc3_vocal_plan.space``;
- the raw readers: ``rc3_vocal_state.vocal_states`` and W7's ``story_abilities.uses`` and ``checks``.

Over every stored and run source, the hand-written REF graphs and a synthetic coverage episode (no client content)
that reaches the branches the stored data never does. Two baselines, as ``test_rc3_state_v2_parity``:
- **Committed, synthetic** (``fixtures/rc4_e1/v1_downstream_golden.json``): hashes only.
- **Local only, original sandbox data**: the same over the original exports (client content, never committed). Set
  ``RC4_E1_ORIGINAL_FIXTURES`` to the folder holding them and ``v1_downstream_golden_original.json``; otherwise skipped.

Regenerate only from modules whose v1 behaviour is the accepted baseline:
    python -m tests.test_rc3_downstream_golden --write
    RC4_E1_ORIGINAL_FIXTURES=<folder> python -m tests.test_rc3_downstream_golden --write-original
Offline and $0."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_shot_spec, rc3_sound_plan, rc3_vocal_plan, rc3_vocal_state, story_abilities
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_episode_golden import _direction_doc
from tests.test_rc3_state_v2_parity import FIX, ORIGINAL, _compare, _h, _sources

GOLDEN = FIX / "v1_downstream_golden.json"
ORIGINAL_NAME = "v1_downstream_golden_original.json"
COUNT = 1355  # every source, scene, shot, character and input variant of v1_downstream_outputs (the originals too)
THIRD = "C_THIRD_PRESENT"
STRANGER = "C_NOT_IN_THIS_EPISODE"
ABILITY = "AB_FLIGHT"
PROFILES = [
    {"abilityId": ABILITY, "ownerKey": "host", "name": "flight", "look": "a soft blue glow", "status": "approved",
     "initiallyAvailable": True},
    {"abilityId": "AB_DRAFT", "ownerKey": "host", "name": "a draft power", "look": "", "status": "draft"},
]
LOST_AT_START = [{"entityId": HOST, "facts": [{"attribute": "ability", "key": ABILITY, "value": "unavailable"}]}]


def _cast(*entries: tuple[str, str, str]) -> list[dict[str, Any]]:
    return [{"entity_id": e, "screen": side, "depth": depth} for e, side, depth in entries]


def _perf(entity: str, role: str, nuance: str, intensity: int = 2, **extra: Any) -> dict[str, Any]:
    return {"entity_id": entity, "role": role, "nuance": nuance, "intensity": intensity, **extra}


def _coverage() -> tuple[str, dict[str, Any]]:
    """A hand-written unstamped episode that reaches every branch of the readers above: who is in frame (the close-up
    rule, the camera's subject left out of the frame, a character arriving), props held, lying in view, held off screen
    and lying elsewhere, an outfit changed by a sourced event, every Foley and vocal cue (pain, grunt, gasp, sob, laugh,
    breath), music arcs, every voice state (hoarse, sniffling, out of breath), every reverb preset, and every ability
    case (known, unknown, lost, regained, unavailable from an earlier episode)."""
    breathless = char(VISITOR, "z_hall", outfit="dark coat")
    breathless["condition"] = "out of breath"  # v1 reads the condition string
    hall = graph("S01_HALL", [char(HOST, "z_hall", outfit="pyjamas"), breathless, char(THIRD, None, present=False)], [
        shot("SH001", [ev("open", HOST, target="o_door", refs=["P1"]), ev("pick_up", HOST, target="p_cup", refs=["P1"])],
             kind="scene_change", camera={"size": "MS", "angle": "eye", "toward": HOST},
             in_frame=_cast((HOST, "left", "fore"), (VISITOR, "right", "mid"))),
        shot("SH002", [ev("push", HOST, target=VISITOR, refs=["P2"]), ev("fall", VISITOR, refs=["P2"])],
             camera={"size": "CU", "angle": "low", "toward": VISITOR},
             in_frame=_cast((HOST, "left", "fore"), (VISITOR, "right", "mid"))),
        shot("SH003", [ev("enter", THIRD, to="z_hall", refs=["P3"]), ev("hand_over", HOST, target="p_cup", to=VISITOR,
                                                                         refs=["P3"]),
                       ev("injure", VISITOR, target=HOST, refs=["P3"]),
                       ev("change_outfit", HOST, outfit="a raincoat", refs=["P3"])],
             camera={"size": "WS", "angle": "high", "move": "dolly_in", "toward": THIRD},
             in_frame=_cast((HOST, "center", "mid"), (THIRD, "right", "back"))),
        shot("SH004", [ev("put_down", VISITOR, target="p_cup", refs=["P4"]), ev("sit", HOST, refs=["P4"]),
                       ev("use_ability", HOST, detail=ABILITY, refs=["P4"]),
                       ev("lose_ability", HOST, detail=ABILITY, refs=["P4"])],
             camera={"size": "MS", "angle": "eye", "toward": VISITOR}, in_frame=_cast((HOST, "left", "mid"))),
        shot("SH005", [ev("use_ability", HOST, detail="flight", refs=["P5"]),
                       ev("gain_ability", HOST, detail=ABILITY, refs=["P5"]),
                       ev("use_ability", HOST, detail=ABILITY, refs=["P5"]),
                       ev("use_ability", VISITOR, detail="an unknown power", refs=["P5"]),
                       ev("close", HOST, target="o_door", refs=["P5"]), ev("hug", HOST, target=VISITOR, refs=["P5"]),
                       ev("stand", HOST, refs=["P5"]), ev("exit", THIRD, refs=["P5"])],
             camera={"size": "MS", "angle": "eye", "toward": "o_door"},
             in_frame=_cast((HOST, "left", "mid"), (VISITOR, "right", "mid"))),
    ], props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": "z_hall", "holder": None, "condition": ""},
              {"prop_id": "p_key", "description": "a brass key", "zone": None, "holder": THIRD, "condition": ""},
              {"prop_id": "p_book", "description": "", "zone": "z_room", "holder": None, "condition": ""}],
        openings=[{"opening_id": "o_door", "state": "closed"}],
        zones={"z_hall": "a large hall", "z_room": "a small bedroom"})
    hall["scene"]["geography"]["openings"] = [{"opening_id": "o_door", "between": ["z_hall", "z_room"],
                                               "description": "the hall door"}]
    hall["scene"]["look"] = {"time_of_day": "night"}
    shots = hall["scene"]["shots"]
    shots[0]["performances"] = [
        _perf(HOST, "speaker", "anger.cold", 4, line={"loudness": "shout", "addressee": VISITOR}),
        _perf(VISITOR, "listener", "fear.dread", 3, reacts_to="SH001#0"),
    ]
    shots[1]["performances"] = [_perf(VISITOR, "reactor", "cry.grief", 4, reacts_to="SH002#0")]  # one cue a shot: pain
    shots[3]["performances"] = [_perf(HOST, "reactor", "cry.grief", 4, reacts_to="SH004#0")]  # the sob
    shots[2]["performances"] = [_perf(THIRD, "witness", "surprise.shock", 3, reacts_to="SH003#2"),
                                _perf(HOST, "speaker", "neutral", 2, line={"loudness": "normal"})]
    shots[4]["performances"] = [_perf(HOST, "listener", "laugh.genuine", 3, reacts_to="SH005#5"),
                                _perf(VISITOR, "speaker", "smile.warm", 2, line={"loudness": "quiet"})]
    outside = char(VISITOR, "z_street")
    outside["condition"] = "panting"  # visible, silent and out of breath in SH006: the breath cue
    room = graph("S02_ROOM", [char(HOST, "z_room", outfit="a raincoat"), outside], [
        shot("SH006", [ev("sit", VISITOR, refs=["P6"])], kind="time_skip",
             camera={"size": "MCU", "angle": "eye", "toward": HOST},
             in_frame=_cast((HOST, "center", "fore"), (VISITOR, "right", "back"))),
        # Out of breath only by the shot's end (no target: no pain cue masks the breath), so the shot's start and end
        # states differ for the breath cue.
        shot("SH007", [ev("injure", HOST, detail="exhausted", refs=["P7"])],
             camera={"size": "ECU", "angle": "pov", "toward": HOST}, in_frame=_cast((HOST, "center", "fore"))),
    ], zones={"z_room": "a small bedroom", "z_street": "a quiet street", "z_closet": "a narrow closet"})
    room["scene"]["shots"][0]["performances"] = [_perf(HOST, "speaker", "social.tender", 2, line={})]
    return "coverage", {"S01_HALL": {"graph": hall}, "S02_ROOM": {"graph": room}}


def _ref() -> tuple[str, dict[str, Any]]:
    """The hand-written REF graphs (proposal §8), unstamped: the readers' twins for the stamped REF in F.d-1 to F.d-3."""
    return "REF", {"S02_MEETING": {"graph": s.ref_s02()}, "S03_WARNING": {"graph": s.ref_s03()}}


def _validate_inputs(characters: list[str], props: list[str]) -> dict[str, tuple[list[str], dict[str, Any]]]:
    """The storyboard's references and the drawn sheets: every reference drawn (drops and keeps), or only the first
    character drawn and few references named (missing and added sheets)."""
    every = [*(f"CHAR:{c}" for c in characters), f"CHAR:{STRANGER}", *(f"ITEM:{p}" for p in props), "ITEM:I_UNKNOWN"]
    first = characters[:1]
    return {
        "all_drawn": (every, {a: {"imageRef": f"ref/{a}"} for a in every}),
        "first_drawn": ([f"ITEM:{p}" for p in props[:1]],
                        {**{f"CHAR:{c}": {"imageRef": f"ref/{c}"} for c in first},
                         **{f"CHAR:{c}": {} for c in characters[1:]}}),
    }


def v1_downstream_outputs(sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    """A hash of every output of the readers above over every source, scene, shot, character and input variant."""
    out: dict[str, str] = {}
    for label, scenes in [*(sources if sources is not None else _sources(FIX)), _ref(), _coverage()]:
        doc = _direction_doc(scenes)
        stale = {**doc, "directionDigest": "other"}
        direction, graphs = doc["direction"], doc["sceneGraphs"]
        with_graph = sorted(sid for sid, e in scenes.items() if e.get("graph"))
        skips = {"none": frozenset(), "first": frozenset(with_graph[:1])}
        # The audio plan, as the direction worker and the cut read it.
        plan = rc3_sound_plan.plan_from_graphs(direction, graphs)
        out[f"{label}:sound:plan"] = _h(plan)
        out[f"{label}:sound:current"] = _h(rc3_sound_plan.sound_plan(doc))
        out[f"{label}:sound:stale"] = _h(rc3_sound_plan.sound_plan(stale))
        shot_ids = [x["shot_id"] for x in direction["shots"]]
        events = {f"{x.get('shot_id')}#{i}": 1.0 for e in graphs.values() if e.get("graph")
                  for x in sg._scene(e["graph"]).get("shots") or [] for i, _ in enumerate(x.get("events") or [])}
        durations = [3.0] * len(shot_ids)
        out[f"{label}:segments:untimed"] = _h(rc3_sound_plan.segments(plan, shot_ids, durations))
        out[f"{label}:segments:timed"] = _h(rc3_sound_plan.segments(plan, shot_ids, durations, events))
        out[f"{label}:segments:trimmed"] = _h(rc3_sound_plan.segments(plan, shot_ids, durations, events,
                                                                      [0.5] * len(shot_ids), [1.25] * len(shot_ids)))
        # W7, as the direction worker reads it.
        for skip_key, skip in skips.items():
            for profiles_key, profiles in (("none", []), ("profiles", PROFILES)):
                out[f"{label}:w7:uses:{profiles_key}:{skip_key}"] = _h(story_abilities.uses(direction, graphs,
                                                                                           profiles, skip))
            owners = {HOST: story_abilities.approved(PROFILES)}
            for world_key, world in (("none", None), ("lost", LOST_AT_START)):
                out[f"{label}:w7:checks:{world_key}:{skip_key}"] = _h(story_abilities.checks(direction, graphs, owners,
                                                                                            world, skip))
        for sid in with_graph:
            graph_ = graphs[sid]["graph"]
            characters = sorted(sg.initial_state(graph_)["characters"])
            props = sorted(sg.initial_state(graph_)["props"])
            first_shots = {x.get("shot_id"): {characters[0]} if characters else set()
                           for x in sg._scene(graph_).get("shots") or []}
            out[f"{label}:{sid}:vocal_cues:plain"] = _h(rc3_vocal_plan.vocal_cues(graph_))
            out[f"{label}:{sid}:vocal_cues:speakers"] = _h(rc3_vocal_plan.vocal_cues(graph_, first_shots))
            for x in sg._scene(graph_).get("shots") or []:
                key = f"{label}:{sid}:{x.get('shot_id')}"
                for face_key, face in (("plain", None), ("hidden", set(characters[:1]))):
                    spec = rc3_shot_spec.build(doc, x.get("shot_id"), face)
                    out[f"{key}:spec:{face_key}"] = _h(spec)
                    out[f"{key}:framing:{face_key}"] = _h(rc3_shot_spec.framing_line(spec))
                    for variant, (assets, drawn) in _validate_inputs(characters, props).items():
                        out[f"{key}:validate:{face_key}:{variant}"] = _h(rc3_shot_spec.validate(spec, assets, drawn))
                for speaker in (None, *characters):
                    out[f"{key}:space:{speaker}"] = _h(rc3_vocal_plan.space(doc, x.get("shot_id"), speaker))
                for speaker in characters:
                    out[f"{key}:voice:{speaker}"] = _h(rc3_vocal_state.vocal_states(doc, x.get("shot_id"), speaker))
        out[f"{label}:spec:missing_shot"] = _h(rc3_shot_spec.build(doc, "SH_NOT_IN_THIS_DIRECTION"))
        out[f"{label}:spec:stale"] = _h(rc3_shot_spec.build(stale, shot_ids[0] if shot_ids else "SH001"))
    return out


def test_v1_downstream_readers_are_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, v1_downstream_outputs())
    assert len(golden) == COUNT


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_v1_downstream_readers_on_the_original_sandbox_data_are_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / ORIGINAL_NAME).read_text())
    _compare(golden, v1_downstream_outputs(_sources(folder, label_of=lambda key: key[:8])))
    assert len(golden) == COUNT


def test_the_baseline_is_not_vacuous():
    """The inputs reach real output on every branch F.d will touch, so a change to any of them shows in a hash."""
    label, scenes = _coverage()
    doc = _direction_doc(scenes)
    hall = scenes["S01_HALL"]["graph"]
    specs = {x["shot_id"]: rc3_shot_spec.build(doc, x["shot_id"]) for x in hall["scene"]["shots"]}
    assert [c["entityId"] for c in specs["SH002"]["visibleCast"]] == [VISITOR]  # the close-up rule
    assert [c.get("subjectOnly") for c in specs["SH004"]["visibleCast"]] == [None, True]  # the subject left out
    assert {p["entityId"] for p in specs["SH001"]["props"]} == {"p_cup"}  # lying in view
    assert specs["SH003"]["props"][0]["heldBy"] == HOST and specs["SH004"]["props"] == [{"entityId": "p_cup",
                                                                                         "heldBy": VISITOR,
                                                                                         "description": "a chipped cup"}]
    assert specs["SH004"]["visibleCast"][0]["outfit"] == {"source": "event", "label": "a raincoat"}
    assert rc3_shot_spec.framing_line(specs["SH003"]).startswith("FRAMING (this shot's camera")
    checks = {v: rc3_shot_spec.validate(specs["SH001"], *_validate_inputs([HOST, VISITOR, THIRD], ["p_book", "p_cup",
                                                                                                   "p_key"])[v])
              for v in ("all_drawn", "first_drawn")}
    assert checks["all_drawn"]["dropped"] and checks["first_drawn"]["missing"] and checks["first_drawn"]["added"]
    plan = rc3_sound_plan.plan_from_graphs(doc["direction"], doc["sceneGraphs"])
    first = plan["scenes"][0]
    assert first["music"] and first["foley"]
    assert {c["kind"] for c in first["vocal"]} == {"pain", "grunt", "gasp", "sob", "laugh"}
    assert [(c["shot_id"], c["entity_id"], c["kind"]) for c in plan["scenes"][1]["vocal"]] == [
        ("SH006", VISITOR, "breath"), ("SH007", HOST, "breath")]  # SH007: breathless only at the shot's end
    assert {rc3_vocal_plan.space(doc, sid, HOST)["reverb"] is None for sid in ("SH001", "SH006")} == {False}
    assert rc3_vocal_plan.space(doc, "SH006", VISITOR)["reverb"] is None  # outdoors is dry
    kinds = {k["kind"] for who in (HOST, VISITOR) for k in rc3_vocal_state.vocal_states(doc, "SH005", who)}
    assert kinds == {rc3_vocal_state.HOARSE, rc3_vocal_state.SNIFFLING, rc3_vocal_state.BREATHLESS}
    uses = story_abilities.uses(doc["direction"], doc["sceneGraphs"], PROFILES)
    assert {u["known"] for u in uses["SH005"]} == {True, False}
    codes = {c["code"] for c in story_abilities.checks(doc["direction"], doc["sceneGraphs"],
                                                       {HOST: story_abilities.approved(PROFILES)}, LOST_AT_START)}
    assert codes == {"ABILITY_UNKNOWN", "ABILITY_UNAVAILABLE"}
    timed = {f"SH00{i}#{j}": 1.0 for i in range(1, 8) for j in range(8)}
    laid = rc3_sound_plan.segments(plan, [x["shot_id"] for x in doc["direction"]["shots"]], [3.0] * 7, timed)
    assert laid["foley"] and laid["vocal"] and laid["beds"] and laid["music"]
    # The stored and REF sources reach real output too.
    for name, source in [*_sources(FIX), _ref()]:
        source_doc = _direction_doc(source)
        if not any(e.get("graph") for e in source.values()):
            continue  # stored_c has no graph
        assert rc3_sound_plan.sound_plan(source_doc), name
        assert any(rc3_shot_spec.build(source_doc, x["shot_id"]) for x in source_doc["direction"]["shots"]), name


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(v1_downstream_outputs(), indent=0, sort_keys=True))
        print("wrote", GOLDEN, len(json.loads(GOLDEN.read_text())), "outputs")
    if "--write-original" in sys.argv:
        folder = Path(ORIGINAL)
        target = folder / ORIGINAL_NAME
        target.write_text(json.dumps(v1_downstream_outputs(_sources(folder, label_of=lambda key: key[:8])),
                                     indent=0, sort_keys=True))
        print("wrote", target, len(json.loads(target.read_text())), "outputs")
