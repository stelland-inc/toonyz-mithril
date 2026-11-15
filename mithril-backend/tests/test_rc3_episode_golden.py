"""RC4 SA-P4 P4-F.c-0: v1 byte parity of the episode end state and the ledger proposals for unstamped graphs.

``rc3_episode_state.episode_end_state`` (the W0 / Batch 8 ``rc3EndState``) and ``rc3_ledger.proposals_from_graphs`` over
every unstamped direction and every input that changes their output must stay byte-identical to the baseline captured at
``93ca7248``, before P4-F.c touched anything (the P0 invariant: the episode state and the ledger are byte-identical for
unstamped graphs). Two baselines, as ``test_rc3_state_v2_parity``:
- **Committed, synthetic** (``fixtures/rc4_e1/v1_episode_golden.json``): hashes over the synthetic fixtures.
- **Local only, original sandbox data**: the same over the original exports (client content, never committed). Set
  ``RC4_E1_ORIGINAL_FIXTURES`` to the folder holding them and ``v1_episode_golden_original.json``; otherwise skipped.

Regenerate only from modules whose v1 behaviour is the accepted baseline:
    python -m tests.test_rc3_episode_golden --write
    RC4_E1_ORIGINAL_FIXTURES=<folder> python -m tests.test_rc3_episode_golden --write-original
Offline and $0."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_episode_state, rc3_ledger
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_state_v2_parity import FIX, ORIGINAL, _compare, _h, _sources

GOLDEN = FIX / "v1_episode_golden.json"
ORIGINAL_NAME = "v1_episode_golden_original.json"
COUNT = 120  # 8 sources (7 stored or run, plus the synthetic coverage source) x (9 end-state + 6 ledger) inputs
EPISODE = {"projectId": "p", "runId": "r", "directionId": "d"}
ATTRIBUTES = {"outfit", "possession", "condition", "appearance", "item_condition", "place_condition", "ability",
              "identity_state"}


def _coverage() -> tuple[str, dict[str, Any]]:
    """A hand-written unstamped episode (no client content) whose events reach every proposal branch of the ledger
    and whose end state has held props, conditions and a character who leaves: the stored fixtures only reach the
    outfit branch. A dream comes first, as in the stored episodes."""
    tired = char(HOST, "z_bed", outfit="pyjamas")
    tired["condition"] = "tired"  # v1 reads the condition string
    dream = graph("S01_DREAM", [char(HOST, "z_field", outfit="pyjamas")], [
        shot("SH001", [ev("change_outfit", HOST, outfit="a white dress", refs=["P1"])], kind="scene_change"),
    ], zones={"z_field": "a wide field"})
    meeting = graph("S02_MEETING", [tired, char(VISITOR, "z_door", outfit="dark coat")], [
        shot("SH002", [ev("change_outfit", HOST, outfit="a raincoat", refs=["P2"]),
                       ev("hand_over", HOST, target="p_cup", to=VISITOR, refs=["P2"]),
                       ev("injure", HOST, target=VISITOR, refs=["P2"], detail="cut hand"),
                       ev("heal", VISITOR, refs=["P2"]),
                       ev("change_hair", HOST, detail="cropped short", refs=["P2"])], kind="scene_change"),
        shot("SH003", [ev("damage", HOST, target="p_vase", refs=["P3"]), ev("burn", None, refs=["P3"]),
                       ev("gain_ability", HOST, detail="AB_FIRE", refs=["P3"]),
                       ev("lose_ability", HOST, detail="AB_FIRE", refs=["P3"]),
                       ev("switch_identity", HOST, detail="the fox form", refs=["P3"]),
                       ev("transform", HOST, detail="none", refs=["P3"])]),
    ], props=[{"prop_id": "p_cup", "description": "a chipped cup", "zone": None, "holder": HOST, "condition": ""},
              {"prop_id": "p_vase", "description": "a blue vase", "zone": "z_bed", "holder": None, "condition": ""},
              {"prop_id": "p_key", "description": "", "zone": None, "holder": VISITOR, "condition": ""}],
        zones={"z_bed": "the narrow bed", "z_door": "inside the front door"})
    warning = graph("S03_WARNING", [char(HOST, "z_door", outfit="a raincoat"), char(VISITOR, "z_door", outfit="dark coat")], [
        shot("SH004", [ev("destroy", HOST, target="p_vase", refs=["P4"]), ev("repair", HOST, target="p_vase", refs=["P4"]),
                       ev("flood", None, refs=["P4"]), ev("sit", HOST, refs=["P4"]), ev("exit", VISITOR, refs=["P4"])],
             kind="scene_change"),
    ], props=[{"prop_id": "p_vase", "description": "a blue vase", "zone": "z_door", "holder": None, "condition": ""}],
        zones={"z_door": "inside the front door"})
    return "coverage", {"S01_DREAM": {"graph": dream}, "S02_MEETING": {"graph": meeting},
                        "S03_WARNING": {"graph": warning}}


def _direction_doc(scenes: dict[str, Any]) -> dict[str, Any]:
    """The direction doc the cut worker reads: the scenes' shots in scene order, and every stored graph."""
    shots = [{"shot_id": x.get("shot_id"), "scene_id": sid}
             for sid in sorted(scenes) for x in ((scenes[sid].get("graph") or {}).get("scene") or {}).get("shots") or []]
    return {"direction": {"shots": shots}, "sceneGraphs": {sid: dict(e) for sid, e in scenes.items()},
            "sceneGraphDigest": "d", "directionDigest": "d"}


def _script(folder: Path, scenes: dict[str, Any]) -> dict[str, Any]:
    by_id = {x.get("scene_id"): x for x in json.loads((folder / "script_scenes.json").read_text())}
    return {"scenes": [by_id[sid] for sid in sorted(scenes) if sid in by_id]}


def v1_episode_outputs(folder: Path = FIX, sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    """A hash of the episode end state and the ledger proposals over every source and input that changes them."""
    out: dict[str, str] = {}
    for label, scenes in [*(sources if sources is not None else _sources(folder)), _coverage()]:
        doc = _direction_doc(scenes)
        script = _script(folder, scenes)
        with_graph = sorted(sid for sid, e in scenes.items() if e.get("graph"))
        skips = {"none": frozenset(), "first": frozenset(with_graph[:1]), "last": frozenset(with_graph[-1:])}
        for script_key, script_value in (("noscript", None), ("script", script)):
            for skip_key, skip in skips.items():
                out[f"{label}:end_state:{script_key}:{skip_key}"] = _h(
                    rc3_episode_state.episode_end_state(doc, script_value, skip))
            failed = {**doc, "sceneGraphs": {**doc["sceneGraphs"], **{  # a failed last scene (none without graphs)
                sid: {**doc["sceneGraphs"][sid], "error": "TimeoutError: staging"} for sid in with_graph[-1:]}}}
            out[f"{label}:end_state:{script_key}:failed_last"] = _h(
                rc3_episode_state.episode_end_state(failed, script_value))
        out[f"{label}:end_state:stale"] = _h(rc3_episode_state.episode_end_state({**doc, "directionDigest": "other"}))
        locations = {x.get("scene_id"): x.get("location_ref") for x in script["scenes"]}
        for skip_key in ("none", "first"):
            out[f"{label}:proposals:plain:{skip_key}"] = _h(rc3_ledger.proposals_from_graphs(
                doc["direction"], doc["sceneGraphs"], EPISODE, skips[skip_key]))
            out[f"{label}:proposals:world:{skip_key}"] = _h(rc3_ledger.proposals_from_graphs(
                doc["direction"], doc["sceneGraphs"], EPISODE, skips[skip_key], world=True))
            out[f"{label}:proposals:world_located:{skip_key}"] = _h(rc3_ledger.proposals_from_graphs(
                doc["direction"], doc["sceneGraphs"], EPISODE, skips[skip_key], world=True, locations=locations))
    return out


def test_v1_episode_state_and_ledger_proposals_are_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, v1_episode_outputs())
    assert len(golden) == COUNT


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_v1_episode_state_and_ledger_proposals_on_the_original_sandbox_data_are_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / ORIGINAL_NAME).read_text())
    _compare(golden, v1_episode_outputs(folder, _sources(folder, label_of=lambda key: key[:8])))
    assert len(golden) == COUNT


def test_the_baseline_is_not_vacuous():
    """The inputs reach real output: end states with characters, and proposals of every attribute the ledger proposes
    (the stored fixtures reach only the outfit; the coverage source reaches the rest)."""
    sources = [*_sources(FIX), _coverage()]
    states = {label: rc3_episode_state.episode_end_state(_direction_doc(scenes)) for label, scenes in sources}
    assert sum(1 for state in states.values() if state and state["characters"]) == 7  # stored_c has no graph
    label, scenes = _coverage()
    doc = _direction_doc(scenes)
    locations = {sid: f"L_{sid}" for sid in scenes}
    proposed = rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], EPISODE, world=True,
                                                locations=locations)
    assert {p["attribute"] for p in proposed} == ATTRIBUTES
    assert {p["attribute"] for p in rc3_ledger.proposals_from_graphs(doc["direction"], doc["sceneGraphs"], EPISODE)} == \
        {"outfit", "possession", "condition"}  # without world, only the W0-era attributes
    state = states[label]
    host = next(c for c in state["characters"] if c["entityId"] == HOST)
    assert host["outfit"] == "a raincoat" and state["props"]


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(v1_episode_outputs(), indent=0, sort_keys=True))
        print("wrote", GOLDEN, len(json.loads(GOLDEN.read_text())), "outputs")
    if "--write-original" in sys.argv:
        folder = Path(ORIGINAL)
        target = folder / ORIGINAL_NAME
        target.write_text(json.dumps(v1_episode_outputs(folder, _sources(folder, label_of=lambda key: key[:8])),
                                     indent=0, sort_keys=True))
        print("wrote", target, len(json.loads(target.read_text())), "outputs")
