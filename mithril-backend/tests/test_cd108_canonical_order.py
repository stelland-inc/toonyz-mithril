"""CD-108: the same stored direction always gives the same shot_facts and the same STAGING text.

The 12-09 demo's check 2 flipped between pass and fail on unchanged data: S02_SH01 and S02_SH02 listed the phone first
in one process and the tote bag first in another. The cause is the stamped entry (``stamp.reader.entry``), stored as a
Firestore map: a map read back has no guaranteed key order, and every reader iterated ``entry["props"]`` (and
``characters`` and ``openings``) in that order. ``rc3_state_v2.reader_context`` now hands every reader a copy ordered by
ID. Staging's own list order is not used: it would mean reading staging's raw entry, which no v2 reader may do (P4-F).
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import random
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_handoff_carry as carry
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests.test_cd106_shot_facts_off_baseline import scene_doc

BAG = {"carry": None, "condition": "", "contained_in": None, "description": "canvas tote bag", "holder": None,
       "zone": "zone_bed"}
LAMP = {"carry": None, "condition": "", "contained_in": None, "description": "small reading lamp", "holder": None,
        "zone": "zone_bed"}


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # isolated: restored after the test
    v2.register_readers()


def _three_props() -> dict:
    """The CD-106 demo direction with two more loose props beside Mina's phone in scene 2 (the stamped entry holds
    phone, bag, lamp in that key order)."""
    doc = scene_doc()
    graph = doc["sceneGraphs"]["SCENE_02"]["graph"]
    for pid, prop in (("prop_bag", BAG), ("prop_lamp", LAMP)):
        graph["scene"]["entry"]["props"].append({"prop_id": pid, **prop})
        graph["stamp"]["reader"]["entry"]["props"][pid] = dict(prop)
    return doc


def _reorder(doc: dict, order: list[str]) -> dict:
    """``doc`` with scene 2's stamped props map in ``order``, as a Firestore read might return it."""
    doc = copy.deepcopy(doc)
    props = doc["sceneGraphs"]["SCENE_02"]["graph"]["stamp"]["reader"]["entry"]["props"]
    doc["sceneGraphs"]["SCENE_02"]["graph"]["stamp"]["reader"]["entry"]["props"] = {k: props[k] for k in order}
    return doc


def _shuffled(value, rng: random.Random):
    """Every mapping in ``value`` with its keys in a random order (lists keep theirs, as Firestore arrays do)."""
    if isinstance(value, dict):
        items = [(k, _shuffled(v, rng)) for k, v in value.items()]
        rng.shuffle(items)
        return dict(items)
    if isinstance(value, list):
        return [_shuffled(v, rng) for v in value]
    return value


def _outputs(doc: dict) -> dict[str, str]:
    shots = [s["shot_id"] for s in doc["direction"]["shots"]]
    out = {f"facts:{f['shot_id']}": json.dumps(f, sort_keys=False, ensure_ascii=False)
           for f in carry.shot_facts(doc, shots)}
    for shot_id in shots:
        for handoff in (False, True):
            out[f"staging:{shot_id}:{handoff}"] = sg.staging_for_shot(
                doc, shot_id, {}, continuity=True, sheet_look=True, first_frame=True, split_place=True, handoff=handoff)
    return out


# --- canonical_state ------------------------------------------------------------------------------------------------


def test_canonical_state_orders_every_mapping_by_id_and_leaves_the_input_untouched():
    state = {"characters": {"C_X": {}, "C_A": {}, "C_B": {}}, "props": {"p_z": {}, "p_a": {}, "p_m": {}},
             "openings": {"door_2": {}, "door_1": {}}, "place": {"condition": ""}}
    out = v2.canonical_state(state)
    assert list(out["characters"]) == ["C_A", "C_B", "C_X"]
    assert list(out["props"]) == ["p_a", "p_m", "p_z"]
    assert list(out["openings"]) == ["door_1", "door_2"]
    assert out["place"] is state["place"] and list(state["props"]) == ["p_z", "p_a", "p_m"]  # input untouched


@pytest.mark.parametrize("state", [None, [], {"characters": {}, "props": []}, {"characters": {}, "props": {}}])
def test_canonical_state_returns_a_malformed_state_unchanged_for_the_checker_to_refuse(state):
    assert v2.canonical_state(state) is state


def test_canonical_state_compares_ids_as_text():
    out = v2.canonical_state({"characters": {"b": {}, "a": {}}, "props": {"2": {}, "10": {}}, "openings": {}})
    assert list(out["characters"]) == ["a", "b"] and list(out["props"]) == ["10", "2"]


def test_reader_context_never_hands_out_the_stored_map_s_order(registered):
    doc = _reorder(_three_props(), ["prop_lamp", "prop_bag", "prop_phone"])
    graph = doc["sceneGraphs"]["SCENE_02"]["graph"]
    reader = v2.reader_context(graph)
    assert list(reader["entry"]["props"]) == ["prop_bag", "prop_lamp", "prop_phone"]
    assert list(graph["stamp"]["reader"]["entry"]["props"]) == ["prop_lamp", "prop_bag", "prop_phone"]  # stored: as read


# --- the demo's failure: lying props ---------------------------------------------------------------------------------


@pytest.mark.parametrize("order", [["prop_phone", "prop_bag", "prop_lamp"], ["prop_bag", "prop_phone", "prop_lamp"],
                                   ["prop_lamp", "prop_bag", "prop_phone"], ["prop_lamp", "prop_phone", "prop_bag"]])
def test_lying_props_follow_their_ids_order_whatever_order_the_stored_map_comes_back_in(registered, order):
    doc = _reorder(_three_props(), order)
    (facts,) = carry.shot_facts(doc, ["S02_SH01"])
    assert [x["item"].split(" (")[0] for x in facts["start_frame"]["lying"]] == [
        "canvas tote bag", "small reading lamp", "phone with its screen lit"]
    text = sg.staging_for_shot(doc, "S02_SH01", {}, continuity=True, sheet_look=True, first_frame=True,
                               split_place=True, handoff=True)
    line = next(x for x in text.splitlines() if x.startswith("Also in the place:"))
    assert line.index("canvas tote bag") < line.index("small reading lamp") < line.index("phone")


def test_every_fact_and_staging_text_is_the_same_under_any_key_order_of_the_stored_direction(registered):
    doc = _three_props()
    want = _outputs(doc)
    assert want and all(want.values())
    for seed in range(12):
        assert _outputs(_shuffled(copy.deepcopy(doc), random.Random(seed))) == want, f"shuffle seed {seed}"


# --- across processes and hash seeds -----------------------------------------------------------------------------------

_DIGEST = """
import hashlib, json, sys
sys.path.insert(0, {root!r})
from tests.test_cd108_canonical_order import _outputs, _three_props
from app.core import rc3_state_v2 as v2
v2.register_readers()
print(hashlib.sha256(json.dumps(_outputs(_three_props()), sort_keys=True).encode()).hexdigest())
"""


@pytest.mark.slow
def test_the_outputs_are_byte_identical_across_processes_under_three_hash_seeds():
    root = str(Path(__file__).resolve().parents[1])
    digests = set()
    for seed in ("0", "1", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": seed}
        run = subprocess.run([sys.executable, "-B", "-c", _DIGEST.format(root=root)], cwd=root, env=env,
                             capture_output=True, text=True, timeout=300, check=True)
        digests.add(run.stdout.strip().splitlines()[-1])
    assert len(digests) == 1, digests
    assert len(next(iter(digests))) == len(hashlib.sha256(b"").hexdigest())
