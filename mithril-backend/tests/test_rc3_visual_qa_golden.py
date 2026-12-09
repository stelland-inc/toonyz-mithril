"""RC4 SA-P4 P4-F.b (M38): v1 byte parity of visual QA for unstamped graphs.

Visual QA's two checklists (``keyframe_checklist``, ``clip_checklist``) over every unstamped graph, shot and flag
combination must stay byte-identical to the baseline captured at ``f90649e8``, before P4-F.b touched anything. Two
baselines, as ``test_rc3_state_v2_parity``:
- **Committed, synthetic** (``fixtures/rc4_e1/v1_visual_qa_golden.json``): hashes over the synthetic fixtures.
- **Local only, original sandbox data**: the same over the original exports (client content, never committed). Set
  ``RC4_E1_ORIGINAL_FIXTURES`` to the folder holding them and ``v1_visual_qa_golden_original.json``; otherwise skipped.

Regenerate only from a module whose v1 behaviour is the accepted baseline:
    python -m tests.test_rc3_visual_qa_golden --write
    RC4_E1_ORIGINAL_FIXTURES=<folder> python -m tests.test_rc3_visual_qa_golden --write-original
Offline and $0."""

from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_visual_qa as vq
from tests.test_rc3_state_v2_parity import FIX, ORIGINAL, _compare, _h, _sources

GOLDEN = FIX / "v1_visual_qa_golden.json"
ORIGINAL_NAME = "v1_visual_qa_golden_original.json"
COUNT = 3504  # 73 shots x (32 keyframe + 16 clip) combinations


def _identity(variant: str, characters: list[str]) -> dict[str, Any]:
    """The keyframe's identity and place inputs: none, or every one of them on (sheets, cards, a place card, a
    background, a hidden face, lasting states and abilities)."""
    if variant == "plain":
        return {}
    return {"sheet_ids": set(characters), "cards": {c: {"hair": "dark", "costume": "a plain outfit"} for c in characters},
            "background": "background: B", "place_card": {"door": "a plain wooden door"},
            "face_hidden": set(characters[:1]), "lasting": True, "abilities": True}


def v1_visual_qa_outputs(sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    """A hash of both checklists over every graph, shot and flag combination."""
    out: dict[str, str] = {}
    for label, scenes in sources if sources is not None else _sources(FIX):
        doc = {"sceneGraphs": {sid: {"graph": e.get("graph")} for sid, e in scenes.items() if e.get("graph")},
               "sceneGraphDigest": "d", "directionDigest": "d", "assets": []}
        for sid, entry in sorted(scenes.items()):
            graph = entry.get("graph")
            if not graph:
                continue
            characters = sorted(sg.initial_state(graph)["characters"])
            for shot in sg._scene(graph).get("shots") or []:
                key = f"{label}:{sid}:{shot.get('shot_id')}"
                for flags in itertools.product((False, True), repeat=4):
                    conditions, sheet_look, keyframe_fixes, structured = flags
                    for variant in ("plain", "strict"):
                        out[f"{key}:keyframe:{variant}:{''.join(str(int(f)) for f in flags)}"] = _h(vq.keyframe_checklist(
                            doc, shot.get("shot_id"), conditions=conditions, sheet_look=sheet_look,
                            keyframe_fixes=keyframe_fixes, structured=structured, **_identity(variant, characters)))
                for speaker in (None, *characters[:1]):
                    for flags in itertools.product((False, True), repeat=3):
                        timing, conditions, sheet_look = flags
                        out[f"{key}:clip:{speaker}:{''.join(str(int(f)) for f in flags)}"] = _h(vq.clip_checklist(
                            doc, shot.get("shot_id"), speaker, timing=timing, conditions=conditions,
                            sheet_look=sheet_look, lasting=True, abilities=True))
    return out


def test_v1_visual_qa_is_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, v1_visual_qa_outputs())
    assert len(golden) == COUNT


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_v1_visual_qa_on_the_original_sandbox_data_is_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / ORIGINAL_NAME).read_text())
    _compare(golden, v1_visual_qa_outputs(sources=_sources(folder, label_of=lambda key: key[:8])))
    assert len(golden) == COUNT


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(v1_visual_qa_outputs(), indent=0, sort_keys=True))
        print("wrote", GOLDEN, len(json.loads(GOLDEN.read_text())), "outputs")
    if "--write-original" in sys.argv:
        folder = Path(ORIGINAL)
        target = folder / ORIGINAL_NAME
        target.write_text(json.dumps(v1_visual_qa_outputs(sources=_sources(folder, label_of=lambda key: key[:8])),
                                     indent=0, sort_keys=True))
        print("wrote", target, len(json.loads(target.read_text())), "outputs")


def test_cd105_the_handoff_carry_leaves_every_v1_checklist_as_it_was():
    """CD-105 F-8 (rc3_handoff_carry_enabled): a v1 shot has no hand-off facts, so its keyframe checklist is unchanged."""
    from app.core import rc3_handoff_carry as carry

    for _label, scenes in _sources(FIX):
        doc = {"sceneGraphs": {sid: {"graph": e.get("graph")} for sid, e in scenes.items() if e.get("graph")},
               "sceneGraphDigest": "d", "directionDigest": "d"}
        for entry in scenes.values():
            graph = entry.get("graph")
            for shot_id in [x.get("shot_id") for x in sg._scene(graph).get("shots") or []] if graph else []:
                items = vq.keyframe_checklist(doc, shot_id, conditions=True, sheet_look=True, keyframe_fixes=True)
                assert carry.checklist(items, carry.facts_for_shot(doc, shot_id)) == items
