"""RC4 SA-P4 P4-F.c-2a: byte parity of the engine's existing releases (``none``, ``positions``, ``all``).

``evaluate_scene`` (entry composition, walk, findings, review items, effective exit, reader context) and
``initial_state_v2`` (the next staging call's payload) over REF S02/S03 and every stored direction, chained on verified
exits as ``test_rc3_state_v2_readers._stored_cases`` chains them, must stay byte-identical to the baseline captured
before P4-F.c-2a added the episode-opening modes (owner decision QFC-16: the existing semantics are preserved exactly).
Two baselines, as ``test_rc3_state_v2_parity``:
- **Committed, synthetic** (``fixtures/rc4_e1/v2_entry_golden.json``): hashes over REF and the synthetic fixtures.
- **Local only, original sandbox data**: the same over the original exports (client content, never committed). Set
  ``RC4_E1_ORIGINAL_FIXTURES`` to the folder holding them and ``v2_entry_golden_original.json``; otherwise skipped.

Regenerate only from an engine whose existing releases are the accepted baseline:
    python -m tests.test_rc3_state_v2_entry_golden --write
    RC4_E1_ORIGINAL_FIXTURES=<folder> python -m tests.test_rc3_state_v2_entry_golden --write-original
Offline and $0."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.test_rc3_state_v2_parity import FIX, ORIGINAL, _compare, _h, _sources

GOLDEN = FIX / "v2_entry_golden.json"
ORIGINAL_NAME = "v2_entry_golden_original.json"
RELEASES = ("none", "positions", "all")
COUNT = 207  # 6 stored or run directions with graphs x 27, REF x 18, the coverage chain x 27


def _coverage() -> list[tuple[dict[str, Any], dict[str, Any], dict[str, Any]]]:
    """A hand-written chain (no client content) reaching the composition paths REF and the stored stagings do not:
    inherited temporary parts of both ``until`` kinds, running movement into a continuous shot, staged departures of
    zone, posture, facing, outfit and interaction, an omitted character, prop drops, holder and place changes, a new
    prop, a staged door against an inherited one, an undeclared door (the default), and a ``time_passes`` reblock in a
    scene's first shot."""
    host, visitor = s.HOST, s.VISITOR
    breath = {"text": "out of breath", "kind": "temporary", "until": "time_skip"}
    sleepy = {"text": "sleepy", "kind": "temporary", "until": "action"}
    start = s.graph("C01_START", [
        s.char(host, "z_open_floor", outfit="pyjamas", conditions=[breath, sleepy], movement="running"),
        s.char(visitor, "z_door", outfit="dark coat"),
    ], [s.shot("SH1", kind="scene_change"), s.shot("SH2", [s.ev("open", visitor, target="obj_door", refs=["P1"])],
                                                   kind="continuous")],
        props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": None, "holder": host, "carry": "hand",
                "condition": ""},
               {"prop_id": "p_bag", "description": "a canvas bag", "zone": None, "holder": host, "carry": "worn",
                "condition": ""},
               {"prop_id": "p_key", "description": "a brass key", "zone": None, "holder": None, "contained_in": "p_bag",
                "condition": ""},
               {"prop_id": "p_vase", "description": "a blue vase", "zone": "z_desk", "holder": None, "condition": ""}],
        openings=[{"opening_id": "obj_door", "state": "closed"}], zones={"z_open_floor": "the open floor"})
    nxt = s.graph("C02_NEXT", [
        s.char(host, "z_window", posture="sitting", facing="z_door", outfit="day clothes",
               interaction={"with": "z_desk", "kind": "leaning"},
               conditions=[sleepy, {"text": "cold", "kind": "temporary"}], movement="running"),
    ], [s.shot("SH3", [s.ev("sit", host, refs=["P2"])], kind="continuous")],
        props=[{"prop_id": "p_bag", "description": "a canvas bag", "zone": None, "holder": visitor, "carry": "worn",
                "condition": ""},
               {"prop_id": "p_key", "description": "a brass key", "zone": None, "holder": None, "contained_in": "p_bag",
                "condition": ""},
               {"prop_id": "p_umbrella", "description": "a black umbrella", "zone": None, "holder": host, "carry": "hand",
                "condition": ""},
               {"prop_id": "p_vase", "description": "a blue vase", "zone": "z_bed", "holder": None, "condition": ""}],
        openings=[{"opening_id": "obj_door", "state": "closed"}], zones={"z_window": "the window"})
    later = s.graph("C03_LATER", [s.char(host, "z_bed", outfit="pyjamas"), s.char(visitor, "z_door", outfit="dark coat")], [
        s.shot("SH4", [s.ev("reblock", None, reason="time_passes", refs=["P3"],
                            characters=[{"entity_id": host, "zone": "z_desk", "posture": "standing"}])], kind="cut_in"),
    ], zones={"z_bed": "the bed"})
    home = "L_HOST_STUDIO_APARTMENT"
    scripts = [{"scene_id": "C01_START", "location_ref": home, "time_context": ""},
               {"scene_id": "C02_NEXT", "location_ref": home, "time_context": "직후"},
               {"scene_id": "C03_LATER", "location_ref": home, "time_context": "다음 날 아침"}]
    return [(sc, g, s.bible_room()) for sc, g in zip(scripts, (start, nxt, later), strict=True)]


def _scene_input(scene: dict[str, Any], graph: dict[str, Any], room: dict[str, Any] | None, release: str) -> dict:
    return {"sceneId": scene["scene_id"], "graph": graph, "beats": scene.get("beats"), "room": v2.derive_room(room),
            "release": release, "decisionContinuous": release == "none"}


def _chain(label: str, scenes: list[tuple[dict[str, Any], dict[str, Any] | None, dict[str, Any] | None]],
           out: dict[str, str]) -> None:
    """``scenes``: ``(script scene, graph or None, room)`` in order. Each scene with a graph is evaluated under every
    release on the chain's verified exit (the chain itself uses the v4 builder's release), and each exit's payload is
    built under every release, with and without the next scene's room."""
    previous, last = None, None
    build = v2.constrained_for_v4({})
    for scene, graph, room in scenes:
        if graph:
            for release in RELEASES:
                out[f"{label}:{scene['scene_id']}:evaluate:{release}"] = _h(
                    v2.evaluate_scene(_scene_input(scene, graph, room, release), previous))
            chain_release = build(scene, previous, last, "main")["initial_state"]["release"] if previous else "all"
            exit_state = v2.evaluate_scene(_scene_input(scene, graph, room, chain_release), previous)["effectiveExit"]
            for release in RELEASES:
                for room_key, with_room in (("room", room), ("roomless", None)):
                    out[f"{label}:{scene['scene_id']}:initial_state:{release}:{room_key}"] = _h(
                        v2.initial_state_v2(exit_state, release, with_room))
            previous = exit_state
        last = scene


def v2_entry_outputs(folder: Path = FIX, sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    out: dict[str, str] = {}
    rooms = json.loads((folder / "bible_rooms.json").read_text())
    scripts = json.loads((folder / "script_scenes.json").read_text())
    for label, staging in sources if sources is not None else _sources(folder):
        if not any((e or {}).get("graph") for e in staging.values()):
            continue
        _chain(label, [(scene, (staging.get(scene["scene_id"]) or {}).get("graph"), rooms.get(scene.get("location_ref")))
                       for scene in scripts], out)
    ref_scripts = {x["scene_id"]: x for x in s.load("script_scenes.json")}
    _chain("REF", [(ref_scripts["S02_MEETING"], s.ref_s02(), s.bible_room()),
                   (ref_scripts["S03_WARNING"], s.ref_s03(), s.bible_room())], out)
    _chain("coverage", _coverage(), out)
    return out


def test_the_existing_releases_are_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, v2_entry_outputs())
    assert len(golden) == COUNT


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_the_existing_releases_on_the_original_sandbox_data_are_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / ORIGINAL_NAME).read_text())
    _compare(golden, v2_entry_outputs(folder, _sources(folder, label_of=lambda key: key[:8])))
    assert len(golden) == COUNT


def test_the_baseline_is_not_vacuous():
    """Every release reaches the composition: the hashes differ by release for the scenes that inherit a state."""
    out = v2_entry_outputs()
    for label in ("REF:S03_WARNING", "stored:stored_a:S03_WARNING", "coverage:C02_NEXT", "coverage:C03_LATER"):
        assert len({out[f"{label}:evaluate:{r}"] for r in RELEASES}) == 3, label
        assert len({out[f"{label}:initial_state:{r}:room"] for r in RELEASES}) == 3, label


def test_the_coverage_chain_reaches_the_paths_it_names():
    """The coverage chain's second and third scenes, under ``none`` and ``positions``, raise the findings it is for."""
    scenes = _coverage()
    first = v2.evaluate_scene(_scene_input(scenes[0][0], scenes[0][1], scenes[0][2], "all"), None)["effectiveExit"]
    none = v2.evaluate_scene(_scene_input(scenes[1][0], scenes[1][1], scenes[1][2], "none"), first)
    rules = {(f["rule"], f.get("attribute")) for f in none["findings"]}
    assert {("ENTRY_DEPARTURE", "zone"), ("ENTRY_DEPARTURE", "posture"), ("ENTRY_DEPARTURE", "interaction"),
            ("ENTRY_DEPARTURE", "facing"), ("ENTRY_DEPARTURE", "outfit"), ("NEW_PROP_IN_CONTINUOUS_ENTRY", "prop"),
            ("CT25", "prop"), ("ENTRY_DEPARTURE", "opening"), ("ENTRY_DEPARTURE", "condition")} <= rules, rules
    positions = v2.evaluate_scene(_scene_input(scenes[1][0], scenes[1][1], scenes[1][2], "positions"), first)
    assert any(p.get("provenance") == "condition_end" for p in positions["reader"]["entry"]["prov"].values())
    later = v2.evaluate_scene(_scene_input(scenes[2][0], scenes[2][1], scenes[2][2], "none"), none["effectiveExit"])
    assert "REBLOCK_REASON_NOT_ALLOWED" in {f["rule"] for f in later["findings"]}


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(v2_entry_outputs(), indent=0, sort_keys=True))
        print("wrote", GOLDEN, len(json.loads(GOLDEN.read_text())), "outputs")
    if "--write-original" in sys.argv:
        folder = Path(ORIGINAL)
        target = folder / ORIGINAL_NAME
        target.write_text(json.dumps(v2_entry_outputs(folder, _sources(folder, label_of=lambda key: key[:8])),
                                     indent=0, sort_keys=True))
        print("wrote", target, len(json.loads(target.read_text())), "outputs")
