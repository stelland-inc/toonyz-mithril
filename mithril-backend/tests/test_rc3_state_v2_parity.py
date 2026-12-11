"""RC4 E1 P1 (M24 and its family): v1 byte parity for unstamped graphs.

Two baselines:
- **Committed, synthetic** (``fixtures/rc4_e1/v1_golden.json``): a hash of every output of the 10 state-reading functions
  of ``rc3_scene_graph`` over the synthetic fixtures (structural clones of the sandbox's stored stagings and of E1d runs
  1-2, every free-text value replaced; see ``rc4_e1_support``). It was computed with the ``rc3_scene_graph`` of
  ``5aa3592d``, before P1 touched it, and checked equal to the current module.
- **Local only, original sandbox data**: the same outputs over the original exports, which are client content and are
  not committed. Set ``RC4_E1_ORIGINAL_FIXTURES`` to the folder holding ``stored_stagings.json``, ``e1d_runs.json`` and
  ``v1_golden_original.json`` to run it; otherwise it is skipped.

Regenerate the synthetic golden only from a module whose v1 behaviour is the accepted baseline:
    python -m tests.test_rc3_state_v2_parity --write
"""

from __future__ import annotations

import hashlib
import itertools
import json
import os
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg

FIX = Path(__file__).parent / "fixtures" / "rc4_e1"
GOLDEN = FIX / "v1_golden.json"
ORIGINAL = os.environ.get("RC4_E1_ORIGINAL_FIXTURES")


def _sources(folder: Path, label_of=lambda key: key) -> list[tuple[str, dict[str, Any]]]:
    out = []
    stored = json.loads((folder / "stored_stagings.json").read_text())
    for direction, scenes in sorted(stored.items()):
        out.append((f"stored:{label_of(direction)}", scenes))
    runs = json.loads((folder / "e1d_runs.json").read_text())
    for label in ("run1", "run2"):
        out.append((label, runs[label]))
    return out


def _h(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:20]


def v1_outputs(module: Any = sg, sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    """A hash of every output of the 10 state-reading functions, over every graph, shot, flag combination, keyframe
    mode and character."""
    out: dict[str, str] = {}
    for label, scenes in sources if sources is not None else _sources(FIX):
        doc = {"sceneGraphs": {sid: {"graph": e.get("graph")} for sid, e in scenes.items() if e.get("graph")},
               "sceneGraphDigest": "d", "directionDigest": "d"}
        for sid, entry in sorted(scenes.items()):
            graph = entry.get("graph")
            if not graph:
                continue
            key = f"{label}:{sid}"
            shots = module._scene(graph).get("shots") or []
            shot_ids = [s.get("shot_id") for s in shots]
            out[f"{key}:initial_state"] = _h(module.initial_state(graph))
            out[f"{key}:walk"] = _h(module.walk(graph))
            out[f"{key}:walk_ids"] = _h(module.walk(graph, shot_ids))
            out[f"{key}:end_state"] = _h(module.end_state(graph))
            out[f"{key}:check"] = _h(module.check(graph, shot_ids, []))
            characters = sorted(module.initial_state(graph)["characters"])
            for shot_id in shot_ids:
                for flags in itertools.product((False, True), repeat=4):
                    continuity, sheet_look, first_frame, split_place = flags
                    out[f"{key}:{shot_id}:compile_staging:{''.join(str(int(f)) for f in flags)}"] = _h(
                        module.compile_staging(graph, shot_id, {}, continuity=continuity, sheet_look=sheet_look,
                                               first_frame=first_frame, split_place=split_place))
                for first_frame in (False, True):
                    out[f"{key}:{shot_id}:compile_performance:{int(first_frame)}"] = _h(
                        module.compile_performance(graph, shot_id, {}, first_frame=first_frame))
                    out[f"{key}:{shot_id}:places_for_shot:{int(first_frame)}"] = _h(
                        module.places_for_shot(doc, shot_id, first_frame=first_frame))
                    out[f"{key}:{shot_id}:look_for_shot:{int(first_frame)}"] = _h(
                        module.look_for_shot(doc, shot_id, first_frame=first_frame))
                out[f"{key}:{shot_id}:names_for_shot"] = _h(module.names_for_shot(doc, shot_id))
                for cid in characters:
                    out[f"{key}:{shot_id}:condition_of:{cid}"] = _h(module.condition_of(doc, shot_id, cid))
    return out


def _compare(golden: dict[str, str], now: dict[str, str]) -> None:
    assert set(now) == set(golden), sorted(set(now) ^ set(golden))[:10]
    changed = sorted(k for k in golden if golden[k] != now[k])
    assert not changed, changed[:20]


def test_v1_outputs_are_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, v1_outputs())
    assert len(golden) == 1915  # every graph, shot, flag combination and reader, as over the original data


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_v1_outputs_on_the_original_sandbox_data_are_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / "v1_golden_original.json").read_text())
    _compare(golden, v1_outputs(sources=_sources(folder, label_of=lambda key: key[:8])))
    assert len(golden) == 1915


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(v1_outputs(), indent=0, sort_keys=True))
        print("wrote", GOLDEN, len(json.loads(GOLDEN.read_text())), "outputs")


def test_cd105_the_handoff_carry_leaves_every_v1_staging_as_it_was():
    """CD-105 (rc3_handoff_carry_enabled): over every synthetic v1 graph, shot and flag combination, STAGING with the
    carry on equals STAGING with it off (an unstamped graph has no door positions or room geometry: it is never
    changed), and no v1 shot has hand-off facts."""
    from app.core import rc3_handoff_carry as carry

    for _label, scenes in _sources(FIX):
        doc = {"sceneGraphs": {sid: {"graph": e.get("graph")} for sid, e in scenes.items() if e.get("graph")},
               "sceneGraphDigest": "d", "directionDigest": "d"}
        for entry in scenes.values():
            graph = entry.get("graph")
            for shot_id in [x.get("shot_id") for x in sg._scene(graph).get("shots") or []] if graph else []:
                for flags in itertools.product((False, True), repeat=4):
                    kw = dict(zip(("continuity", "sheet_look", "first_frame", "split_place"), flags, strict=True))
                    assert sg.compile_staging(graph, shot_id, {}, handoff=True, **kw) == \
                        sg.compile_staging(graph, shot_id, {}, **kw), (shot_id, kw)
                assert carry.facts_for_shot(doc, shot_id) is None
