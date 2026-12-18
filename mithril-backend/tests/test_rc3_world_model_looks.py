"""Which way people look decides the camera's side (paid test 2026-12-19, S04_SH02 and S04_SH04).

Direction asked for Narin, inside, seen from the corridor as she confronts Eunho across her doorway. Staging knew she
faces the open door, but the camera's place ignored it: it was put behind her, inside, and her face was drawn looking
into her own room, away from him. Offline and $0.
"""

from __future__ import annotations

import pytest

from app.core import rc3_handoff_carry
from app.core import rc3_world_model as wm
from tests.test_rc3_place_plan import HOME
from tests.test_rc3_place_plan_requests import record


def shot(*, door="open", gaze=None, size="MCU", **more):
    rec = record()
    people = [
        {"entityId": "CN", "name": "Narin", "zone": "entry", "posture": "standing", "facing": "front",
         "gaze": gaze},
        {"entityId": "CE", "name": "Eunho", "zone": "corridor_by_front", "posture": "standing",
         "facing": "front", "gaze": "CN"},
    ]
    return rec, {"shotId": "S", "camera": {"size": size, "angle": "eye", "toward": "CN"},
                 "inFrame": [{"entity_id": "CN", "screen": "center", "depth": "mid"}], "people": people,
                 "doors": {"front": door}, **more}


@pytest.mark.parametrize("door", ["open", "ajar"])
@pytest.mark.parametrize("gaze", ["CE", None])
def test_someone_who_looks_out_of_the_door_is_seen_from_across_it(door, gaze):
    rec, given = shot(door=door, gaze=gaze)
    plan = wm.shot_plan(rec, given)
    assert plan["ok"] and plan["camera"]["room"] != HOME
    assert not any(n.endswith(("turned_away", "blocked")) for n in plan["camera"]["notes"])


def test_a_closed_door_keeps_the_camera_on_her_side():
    plan = wm.shot_plan(*shot(door="closed"))
    assert plan["camera"]["room"] == HOME


def test_the_back_is_shown_when_direction_asks_for_it_and_other_records_stay_as_they_were():
    rec, given = shot(gaze="CE")
    assert wm.looks_at(rec, wm.place_people(rec, given["people"])[0], {**given, "fromBehind": True}) == {}
    other = {**rec, "madeBy": "someone"}
    assert wm.looks_at(other, wm.place_people(other, given["people"])[0], given) == {}
    assert wm.shot_plan(other, given)["camera"]["room"] == HOME  # what the paid test drew


def test_two_people_are_placed_by_their_screen_sides_alone():
    rec, given = shot(gaze="CE")
    given["inFrame"] = [{"entity_id": "CN", "screen": "left", "depth": "mid"}, {"entity_id": "CE", "screen": "right", "depth": "mid"}]
    assert wm.shot_plan(rec, given)["camera"] == wm.shot_plan(rec, {**given, "fromBehind": True})["camera"]


@pytest.mark.parametrize("words,back", [("나린의 뒷모습 너머로 백은호가 보인다.", True), ("Seen from behind, she waits.", True),
                                        ("나린의 정면 얼굴을 담는다.", False), ("", False)])
def test_directions_words_for_a_view_from_behind(words, back):
    doc = {"direction": {"shots": [{"shot_id": "S1", "composition": words}, {"shot_id": "S2", "composition": "뒷모습"}]}}
    assert wm._wants_the_back(doc, "S1") is back


def test_the_lists_are_never_drawn():
    rec, given = shot(gaze="CE")
    line = "draw no number, dot, arrow or label"
    assert line in wm.world_block(rec, wm.shot_plan(rec, given))
    other = {**rec, "madeBy": "someone"}
    assert line not in wm.world_block(other, wm.shot_plan(other, given))


def test_a_door_nobody_stands_at_says_nothing():
    facts = [{"shot_id": "S", "start_frame": {"doors": [{"door": "front door", "blocked_by": None},
                                                        {"door": "gate", "blocked_by": "Eunho"}], "camera": None}}]
    assert rc3_handoff_carry.without_nobody(facts) == [{"shot_id": "S", "start_frame": {
        "doors": [{"door": "front door"}, {"door": "gate", "blocked_by": "Eunho"}], "camera": None}}]


# --- the frame's writer is told the same camera --------------------------------------------------------------------------


def test_the_writer_is_told_where_the_camera_stands_and_what_it_sees():
    rec, given = shot(gaze="CE")
    words = wm.camera_words(rec, wm.shot_plan(rec, given))
    rooms = {r["roomId"]: wm._the(r["label"]) for r in rec["rooms"]}
    assert words["stands_in"] == rooms["X_CORRIDOR"] and words["looks_at"] == "Narin"
    assert words["looks_through"].endswith(f"into {rooms[HOME]}")
    inside = wm.camera_words(rec, wm.shot_plan(rec, shot(door="closed")[1]))
    assert inside["stands_in"] == rooms[HOME] and "looks_through" not in inside


@pytest.mark.asyncio
async def test_only_shots_at_a_planned_place_get_it(monkeypatch):
    from app.services import rc3_world_model as service

    rec, given = shot(gaze="CE")
    records = {f"BG:{HOME}": rec, "BG:L_OTHER": {**rec, "madeBy": "someone"}}

    async def record_for(runs, project_id, asset_ids):
        return records.get(asset_ids[0])

    monkeypatch.setattr(service, "record_for", record_for)
    monkeypatch.setattr(rc3_handoff_carry, "facts_for_shot", lambda *a, **k: None)
    monkeypatch.setattr(service, "plan_only", lambda doc, shot_id, record, facts, aspect: (
        {"ok": True, "plan": wm.shot_plan(record, given)} if shot_id != "S3" else {"ok": False, "trace": {}}))
    script = {"scenes": [{"scene_id": "A", "location_ref": HOME}, {"scene_id": "B", "location_ref": "L_OTHER"}]}
    doc = {"direction": {"shots": [{"shot_id": s, "scene_id": c} for s, c in (("S1", "A"), ("S2", "B"), ("S3", "A"))]}}
    facts = [{"shot_id": s, "start_frame": {}} for s in ("S1", "S2", "S3")]
    told = await service.camera_facts(None, "p", doc, script, facts, "16:9")
    assert ["camera_place" in t for t in told] == [True, False, False]
    assert told[1:] == facts[1:] and "camera_place" not in facts[0]
