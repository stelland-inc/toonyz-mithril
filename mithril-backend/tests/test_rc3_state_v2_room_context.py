"""SA-P2: ``room_context_v2``, the constrained payload's room with the engine-derived spaces and openings (spec §3.4;
SA-D1, SA-D2, SA-D5, SA-D11 T3; design §6.5.1, AM-3). Checks M21, M23, M29-M32 and M72 at payload level.

P2 builds the payload only: nothing in staging calls it (it is wired with the v4 prompt in SA-P3). The staging payload
golden (``fixtures/rc4_e1/staging_payload_golden.json``) was recorded from the code before P2 and proves the staging
payload, gate off and gate on, is byte-identical. Nothing here calls a provider or Firestore.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
import os
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_scene_state as ss
from app.core import rc3_staging
from app.core import rc3_state_v2 as v2
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests import rc4_e1_support as s

PAYLOAD_GOLDEN = s.FIX / "staging_payload_golden.json"
CORRIDOR_WORDS = ("corridor", "hallway", "stairs", "복도", "계단")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def staging_payloads() -> dict[str, str]:
    """The staging payload of every scene of every stored synthetic staging, gate off (``previous_state``) and gate
    on (production ``_constrained_for``: today's ``room_context`` and ``initial_state``), as hashes."""
    scenes = s.load("script_scenes.json")
    rooms = s.load("bible_rooms.json")
    build = direction_handler._constrained_for(rooms)
    out: dict[str, str] = {}
    for label, staging in s.load("stored_stagings.json").items():
        previous_state, last = None, None
        for scene in scenes:
            graph = (staging.get(scene["scene_id"]) or {}).get("graph")
            shots = list((sg._scene(graph).get("shots") or []) if graph else [])
            for gate, constrained in (("gate_off", None), ("gate_on", build(scene, previous_state, last, "main"))):
                payload = rc3_staging.staging_payload(scene, shots, [], [], previous_state, with_time=True,
                                                      constrained=constrained)
                out[f"{label}/{scene['scene_id']}/{gate}"] = _digest(payload)
            if graph:
                previous_state = sg.end_state(graph)
            last = scene
    return out


def test_the_staging_payload_is_byte_identical_to_before_p2_gate_off_and_on():
    golden = json.loads(PAYLOAD_GOLDEN.read_text())
    assert len(golden) == 30
    assert staging_payloads() == golden


# --- the builder ---------------------------------------------------------------------------------------------------
APP = Path(__file__).resolve().parents[1] / "app"
ORIGINALS = os.environ.get("RC4_E1_ORIGINAL_FIXTURES")
V3_ZONES = ["z_window", "z_door", "z_bed", "z_nightstand", "z_desk", "z_open_floor"]
V3_ADJACENT = [{"space_id": "ext_z_door", "via_zone": "z_door", "opening_id": "obj_door",
                "label": "outside the front door (not modelled)", "modelled": False}]
V3_OPENINGS = [{"opening_id": "obj_door", "between": ["z_door", "ext_z_door"], "states": ["closed", "ajar", "open"]}]


def _zone_variant(**fields: Any) -> dict[str, Any]:
    room = copy.deepcopy(s.bible_room())
    for zone in room["version"]["zones"]:
        if zone["zoneId"] == "z_door":
            zone.update(fields)
    return room


def _variants() -> dict[str, dict[str, Any]]:
    return {"v3": s.bible_room(),
            "boundary_without_door": _zone_variant(anchors=[]),
            "boundary_with_connection": _zone_variant(connection={"toRoom": "room_corridor", "toZone": "z_corridor_door"})}


def _derived(ctx: dict[str, Any]) -> str:
    return json.dumps({"adjacent": ctx["adjacent"], "openings": ctx["openings"]}, ensure_ascii=False).lower()


def _scramble(value: Any) -> None:
    if isinstance(value, dict):
        for item in list(value.values()):
            _scramble(item)
        value["_scrambled"] = True
    elif isinstance(value, list):
        for item in list(value):
            _scramble(item)
        value.append("_scrambled")


@pytest.mark.parametrize("variant", ["v3", "boundary_without_door", "boundary_with_connection", "roomless"])
def test_the_existing_room_context_fields_are_byte_identical(variant):
    room = None if variant == "roomless" else _variants()[variant]
    old, new = ss.room_context(copy.deepcopy(room)), v2.room_context_v2(copy.deepcopy(room))
    if old is None:
        assert new is None
        return
    assert list(new)[:len(old)] == list(old) and set(new) - set(old) == {"adjacent", "openings"}
    assert json.dumps({k: new[k] for k in old}, ensure_ascii=False) == json.dumps(old, ensure_ascii=False)


@pytest.mark.parametrize("variant", ["v3", "boundary_without_door", "boundary_with_connection"])
def test_the_input_room_is_never_changed_and_shares_nothing_with_the_result(variant):
    room = _variants()[variant]
    before, snapshot = _digest(room), copy.deepcopy(room)
    ctx = v2.room_context_v2(room)
    assert _digest(room) == before and room == snapshot
    _scramble(ctx)
    assert _digest(room) == before
    assert v2.room_context_v2(room) == v2.room_context_v2(copy.deepcopy(snapshot))


def test_bible_v3_payload_is_its_six_zones_plus_exactly_ext_z_door_and_obj_door_m23():
    ctx = v2.room_context_v2(s.bible_room())
    assert [z["zone_id"] for z in ctx["zones"]] == V3_ZONES
    assert [z["zone_id"] for z in ctx["zones"] if z.get("boundary")] == ["z_door"]
    assert ctx["adjacent"] == V3_ADJACENT and ctx["openings"] == V3_OPENINGS
    assert set(v2.OPENING_STATES) == set(v2.POSITIONS)


def test_exactly_one_derived_space_and_none_for_the_window_or_any_other_zone_m29():
    ctx = v2.room_context_v2(s.bible_room())
    assert [(a["space_id"], a["via_zone"]) for a in ctx["adjacent"]] == [("ext_z_door", "z_door")]
    assert [o["opening_id"] for o in ctx["openings"]] == ["obj_door"]  # the window is structural, but not a door


def test_a_boundary_zone_without_a_door_anchor_derives_nothing_and_its_finding_stays_out_of_the_payload_m30():
    room = _variants()["boundary_without_door"]
    ctx = v2.room_context_v2(room)
    assert ctx["adjacent"] == [] and ctx["openings"] == []
    assert [(f["rule"], f["entity"]) for f in v2.derive_room(room)["findings"]] == [("BOUNDARY_WITHOUT_DOOR", "z_door")]
    assert "BOUNDARY_WITHOUT_DOOR" not in json.dumps(ctx) and "findings" not in ctx


def test_a_boundary_zone_with_a_connection_derives_nothing_and_the_alias_stays_out_of_the_payload_m31():
    room = _variants()["boundary_with_connection"]
    ctx = v2.room_context_v2(room)
    assert ctx["adjacent"] == [] and ctx["openings"] == []
    assert "ext_z_door" not in json.dumps(ctx) and "z_corridor_door" not in json.dumps(ctx)
    assert v2.resolve_zone(v2.derive_room(room), "ext_z_door") == ("z_corridor_door", None)  # old records still read


@pytest.mark.parametrize("variant", ["v3", "boundary_without_door", "boundary_with_connection"])
def test_no_corridor_hallway_or_stairs_concept_in_the_derived_fields_m32(variant):
    ctx = v2.room_context_v2(_variants()[variant])
    assert not any(word in _derived(ctx) for word in CORRIDOR_WORDS)


def test_the_derived_label_is_the_engine_s_own_and_the_v3_payload_names_no_corridor_m32():
    ctx = v2.room_context_v2(s.bible_room())
    assert [a["label"] for a in ctx["adjacent"]] == ["outside the front door (not modelled)"]
    assert not any(word in json.dumps(ctx, ensure_ascii=False).lower() for word in CORRIDOR_WORDS)


def test_the_payload_room_depends_on_the_bible_room_alone_whatever_the_direction_names_m72():
    """SA-D11 T3: a direction that names a corridor cannot reach the engine's room. The ``initial_state_v2`` half of M72
    belongs to SA-P4."""
    assert list(inspect.signature(v2.room_context_v2).parameters) == ["room"]
    scene = {**s.load("script_scenes.json")[2], "time_context": "A hallway lamp flickers by the stairs; 복도."}
    rooms = s.load("bible_rooms.json")
    ctx = v2.room_context_v2(rooms[scene["location_ref"]])
    assert ctx == v2.room_context_v2(s.bible_room())
    assert not any(word in json.dumps(ctx, ensure_ascii=False).lower() for word in CORRIDOR_WORDS)


def test_the_payload_supplies_obj_door_and_drifted_opening_ids_stay_unmapped_m21():
    room = s.bible_room()
    assert [o["opening_id"] for o in v2.room_context_v2(room)["openings"]] == ["obj_door"]
    geo = v2.derive_room(room)
    for drifted in ("o_door", "front_door", "op_front_door"):
        assert v2.resolve_opening(geo, drifted) == (None, "OPENING_UNMAPPED")
    assert v2.resolve_opening(geo, "obj_door") == ("obj_door", None)
    assert v2.resolve_opening(geo, "door") == ("obj_door", None)  # the door object's own name: an exact alias


def test_nothing_outside_the_engine_calls_the_builder_in_p2():
    users = [str(p) for p in APP.rglob("*.py") if p.name != "rc3_state_v2.py" and "room_context_v2" in p.read_text()]
    assert users == []


@pytest.mark.skipif(not ORIGINALS, reason="local only: the original sandbox export is not committed")
def test_on_the_original_bible_v3_export_local_only():
    rooms = json.loads((Path(ORIGINALS) / "bible_rooms.json").read_text())
    assert len(rooms) == 1
    room = next(iter(rooms.values()))
    before = _digest(room)
    old, new = ss.room_context(copy.deepcopy(room)), v2.room_context_v2(room)
    assert _digest(room) == before
    assert json.dumps({k: new[k] for k in old}, ensure_ascii=False) == json.dumps(old, ensure_ascii=False)
    assert [z["zone_id"] for z in new["zones"]] == V3_ZONES
    assert new["adjacent"] == V3_ADJACENT and new["openings"] == V3_OPENINGS
    assert not any(word in _derived(new) for word in CORRIDOR_WORDS)
