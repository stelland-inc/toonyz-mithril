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
    rec, given = shot(gaze="CE", door="ajar")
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


# --- nobody half behind a door frame, a low angle that is not steep, the right words -------------------------------------


def test_the_camera_does_not_see_half_of_someone_past_the_door_frame():
    rec, given = shot(gaze="CE")
    plan = wm.shot_plan(rec, given)
    cost, _ = wm._cut_off(rec, plan["camera"], plan["placed"], given["inFrame"], plan["doors"])
    assert cost == 0.0 and plan["camera"]["room"] == "X_CORRIDOR"
    beside = {**plan["camera"], **dict(zip("xy", _beside_the_frame(rec, plan), strict=True))}
    assert wm._cut_off(rec, beside, plan["placed"], given["inFrame"], plan["doors"])[0] > 0


def _beside_the_frame(rec, plan):
    """A floor point of the corridor that sees the person's middle but not both their sides."""
    person = next(iter(plan["placed"].values()))
    poly = next(r["polygon"] for r in rec["rooms"] if r["roomId"] == "X_CORRIDOR")
    xs, ys = [p[0] for p in poly], [p[1] for p in poly]
    for i in range(1, 60):
        for j in range(1, 20):
            at = (min(xs) + (max(xs) - min(xs)) * i / 60, min(ys) + (max(ys) - min(ys)) * j / 20)
            if not wm.blocked(rec, at, (person["x"], person["y"]), plan["doors"]) and wm._cut_off(
                    rec, {"x": at[0], "y": at[1]}, plan["placed"], [{"entity_id": person["entityId"]}], plan["doors"])[0]:
                return at
    raise AssertionError("no such point")


def test_a_low_close_up_looks_up_gently_at_a_planned_place_only():
    rec, given = shot(door="closed")
    given = {**given, "camera": {**given["camera"], "size": "CU", "angle": "low"}}
    assert 10 < wm.shot_plan(rec, given)["camera"]["pitch"] <= wm.PLANNED_UP + 0.01
    assert wm.shot_plan({**rec, "madeBy": "someone"}, given)["camera"]["pitch"] > 30


def test_the_sketch_goes_with_a_close_shot_through_a_doorway():
    rec, given = shot(gaze="CE")
    close = {**given, "camera": {**given["camera"], "size": "MCU"}}
    assert wm.shot_plan(rec, close)["guide"] is True
    assert wm.shot_plan(rec, {**close, "doors": {k: "ajar" for k in close["doors"]}})["guide"] is False
    assert wm.shot_plan(rec, {**close, "doors": {k: "closed" for k in close["doors"]}})["guide"] is False


def test_staging_does_not_say_what_shows_through_the_door():
    told = "Place: inside.\nThrough the open doorway of the front door: outside.\nIn frame: Narin."
    assert wm.without_through(told) == "Place: inside.\nIn frame: Narin."


def test_the_check_asks_about_the_place_once_and_about_the_hair_the_card_says():
    from app.services.rc3_world_model import qa_items

    items = [{"id": "q1", "kind": "place", "question": "Compare the place with the image labelled x. Does it?"},
             {"id": "q2", "kind": "identity", "question": "Is Narin's hair the same colour and style as on Narin's sheet?"},
             {"id": "q3", "kind": "identity", "question": "Is Eunho's hair the same colour and style as on Eunho's sheet?"},
             {"id": "q4", "kind": "record_hair", "question": "Does Narin's hair look like this: dark brown?"}]
    planned = qa_items(items, [{"kind": wm.PLAN_CHECK, "question": "Is there any door?"}])
    assert [(i["id"], i["kind"]) for i in planned] == [("q1", "identity"), ("q2", "record_hair"), ("q3", wm.PLAN_CHECK)]
    assert planned[0]["question"].startswith("Is Eunho")
    assert len(qa_items(items, [{"kind": "world", "question": "x"}])) == 5


def test_an_open_door_beside_the_frame_is_not_a_second_door_and_keeps_its_colour():
    rec, given = shot(gaze="CE", door="ajar")
    rec = {**rec, "openings": [{**o, "look": "Dark grey steel."} if o["openingId"] == "front_door" or o.get("kind") == "door"
                               else o for o in rec["openings"]]}
    plan = wm.shot_plan(rec, given)
    assert "on both faces" in wm.world_block(rec, plan) and "Dark grey steel." in wm.world_block(rec, plan)
    asked = wm.plan_checks(rec, {**plan, "view": {**plan["view"], "items": []}})
    assert any("door or window in the picture other than the" in q["question"] for q in asked)


def test_the_pictures_of_a_planned_place_are_introduced_without_numbers():
    from app.providers.image.base import ImageGenerateRequest
    from app.providers.image.gemini import sent_text

    given = {"prompt": "A room.", "reference_images": [b"a", b"b"], "reference_labels": ["the door", "the room"],
             "reference_roles": ["background", "background"], "reference_roles_always": True}
    numbered = sent_text(ImageGenerateRequest(**given))
    plain = sent_text(ImageGenerateRequest(**given, reference_unnumbered=True))
    assert "Reference 2 — the room" in numbered and "Reference — the room" in plain
    assert not any(f"Reference {n}" in plain for n in (1, 2))


def test_a_shot_through_the_doorway_says_what_stays_beyond_it():
    rec, given = shot(gaze="CE", door="ajar")
    plan = wm.shot_plan(rec, given)
    assert wm.across(rec, plan) == HOME and "stays beyond the doorway" in wm.world_block(rec, plan)
    inside = wm.shot_plan(*shot(door="closed"))
    assert wm.across(rec, inside) is None and "stays beyond" not in wm.world_block(rec, inside)
    assert wm.across({**rec, "madeBy": "someone"}, plan) is None


def test_a_camera_in_the_open_doorway_is_told_only_the_room_it_looks_into():
    rec, given = shot(gaze="CE")
    plan = wm.shot_plan(rec, given)
    if wm.in_doorway(rec, plan) is None:  # put it there: just outside the gap, looking at her
        person = plan["placed"]["CN"]
        cam = plan["camera"]
        for _ in range(40):
            nearer = {**cam, "x": cam["x"] + (person["x"] - cam["x"]) * 0.03, "y": cam["y"] + (person["y"] - cam["y"]) * 0.03}
            if wm.room_of(rec, (nearer["x"], nearer["y"])) != cam["room"]:
                break
            cam = nearer
        plan = {**plan, "camera": cam}
    assert wm.in_doorway(rec, plan) == HOME
    told, words = wm.world_block(rec, plan), wm.camera_words(rec, plan)
    doors = [o["label"] for o in rec["openings"]]
    assert "fills the frame" in told and "In the open doorway".lower() in told.lower()
    assert not any(f"- {d}:" in told for d in doors) and "looks_through" not in words
    assert not any(d in words["sees"] for d in doors)
    assert wm.in_doorway(rec, {**plan, "doors": {k: "ajar" for k in plan["doors"]}}) is None
    assert wm.in_doorway({**rec, "madeBy": "someone"}, plan) is None
    # the prose and STAGING ask for no door either; who faces it faces the camera, and the place's light stays
    door, who = doors[0], plan["placed"]["CN"]["name"]
    text = (f"Seen through the open {door} at {who}. {who} holds her phone. The open {door} is visible. The door is open. "
            f"{who} waits by the door.\n\nPlace: inside the door; morning.\n{door} is open at the start.\n"
            f"In frame: {who}, facing {door}, standing.")
    assert wm.entered_text(text, rec, plan) == (
        f"{who} holds her phone. {who} waits by the door.\n\nPlace: inside the door; morning.\n"
        f"In frame: {who}, facing the camera, which stands in the doorway, standing.")
    assert wm.entered_text(text, rec, {**plan, "doors": {k: "ajar" for k in plan["doors"]}}) == text


def test_a_planned_frame_says_where_it_cuts_what_they_carry_and_what_each_item_picture_is():
    spec = {"framing": {"size": "MCU"}, "visibleCast": [{"entityId": "C_N", "name": "Narin"}],
            "props": [{"entityId": "I_PHONE", "heldBy": "C_N", "description": "Narin's smartphone."},
                      {"entityId": "bag", "heldBy": "C_N", "description": "small crossbody bag"},
                      {"entityId": "cup", "heldBy": None, "description": "a cup"}]}
    assert "from the chest up" in wm.size_line(spec)
    worn = wm.worn_line(spec)
    assert "- Narin: small crossbody bag" in worn and "- Narin: Narin's smartphone" in worn and "cup" not in worn
    refs = [{"assetId": "CHAR:C_N"}, {"assetId": "ITEM:I_PHONE"}]
    got = wm.item_labels(refs, ["Narin's face", "I_PHONE", "a style picture"], spec)
    assert got[0] == "Narin's face" and got[2] == "a style picture"
    assert got[1].startswith("Narin's smartphone: this exact object")
    # an item staging calls by another id is found through its link
    linked = {**spec, "props": [{"entityId": "phone_1", "heldBy": "C_N", "description": "her phone"}]}
    assert wm.item_labels(refs, ["a", "I_PHONE"], linked, {"phone_1": "ITEM:I_PHONE"})[1].startswith("her phone: this")
    # a close-up carries no list of things; a wide shot, or nobody in frame, has no cut
    close = {**spec, "framing": {"size": "CU"}}
    assert wm.worn_line(close) is None and "collar" in wm.size_line(close)
    assert wm.size_line({**spec, "framing": {"size": "WS"}}) is None
    assert wm.size_line({**spec, "visibleCast": []}) is None and wm.size_line(None) is None
    assert wm.worn_line(None) is None and wm.item_labels([], ["x"], None) == ["x"]


def test_a_door_this_camera_does_not_see_is_said_to_be_outside_the_frame():
    rec, given = shot(door="closed")
    plan = wm.shot_plan(rec, given)
    door = rec["openings"][0]["label"]
    unseen = {**plan, "behind": [], "view": {**plan["view"], "items": [
        it for it in plan["view"]["items"] if it["kind"] != "opening"]}}
    assert f"Outside this frame, even where the text below names it: {door}" in wm.world_block(rec, unseen)
    assert "Outside this frame" not in wm.world_block(rec, {**unseen, "behind": [door]})
    assert "Outside this frame" not in wm.world_block({**rec, "madeBy": "someone"}, unseen)


def test_an_ajar_door_says_which_side_its_leaf_covers_and_where_it_opens():
    rec, given = shot(gaze="CE", door="ajar")
    plan = wm.shot_plan(rec, given)
    told = wm.world_block(rec, plan)
    side = "left" if f"{wm.HINGED} left edge" in told else "right"
    free = "right" if side == "left" else "left"
    assert f"its leaf covers the {side.upper()} part" in told and f"opening is at the {free.upper()}" in told
    opened = wm.shot_plan(*shot(gaze="CE", door="open"))
    assert "its leaf covers" not in wm.world_block(rec, opened)
    assert "its leaf covers" not in wm.world_block({**rec, "madeBy": "someone"}, plan)
