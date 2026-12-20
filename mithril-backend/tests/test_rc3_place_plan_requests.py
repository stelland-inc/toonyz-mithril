"""What directing, staging and the frames are told of the place plan (``rc3_place_plan_enabled``), and that a place without
one is told nothing new. Offline and $0: every call is a fake."""

from __future__ import annotations

import copy
import json

import pytest

from app.config import get_settings
from app.core import rc3_place_names as names
from app.core import rc3_place_plan as pp
from app.core import rc3_staging
from app.core import rc3_visual_qa as vq
from app.core import rc3_world_model as wm
from app.core.rc3_frame_prompt import NO_EFFECT_MARKS
from app.prompts import rc3_place_plan_blocks as blocks
from app.services import rc3_place_plan as place_service
from app.services import rc3_world_model as world_service
from app.workers.handlers import rc3_direction_generation as handler
from tests.rc4_e1_support import char, ev, graph, shot
from tests.test_cd105_handoff_carry import _on, registered  # noqa: F401 - registered is a fixture
from tests.test_cd105_handoff_off_baseline import keyframe_env
from tests.test_rc3_direction_handler import (  # noqa: F401 - env is a fixture
    _process,
    direction_reply,
    env,
)
from tests.test_rc3_place_plan import HALL, HOME, plan_of, world
from tests.test_rc3_place_plan import shot as door_shot
from tests.test_rc3_staging_v4_chain import Calls

SCENE = {"scene_id": "SC1", "location_ref": HOME, "time_context": "day", "beats": [
    {"beat_id": "B1", "kind": "action", "actor_refs": ["CN"], "text": "She opens the door.", "source_refs": ["P1"]}]}
ASSETS = [{"asset_id": f"BG:{HOME}", "kind": "background", "entity_ref": HOME, "description": "a studio"},
          {"asset_id": "BG:L_LOBBY", "kind": "background", "entity_ref": "L_LOBBY", "description": "a lobby"}]


def record(plan=None):
    plan = plan or plan_of()
    return {**world(plan)[0], "plan": plan}


def staged(inside="entry", outside="corridor_by_front", door="front", *, words=("entry", "corridor"), move=None):
    """Narin inside, Eunho outside, and the door between them, with the names given."""
    reply = graph("SC1", [char("CN", inside), char("CE", outside)],
                  [shot("SH01", [ev("move", "CN", to=move, refs=["P1"])] if move else [],
                        camera={"size": "MS", "angle": "eye", "toward": "CE"}, kind="scene_start")],
                  zones={inside: words[0], outside: words[1]}, openings=[{"opening_id": door, "state": "closed"}])
    reply["scene"]["geography"]["openings"] = [{"opening_id": door, "between": [inside, outside], "description": "door"}]
    return reply


ODD = {"inside": "z_a", "outside": "z_b", "door": "op_1", "words": ("by the shoes", "where he waits")}


async def stage(calls, *, plan=True, v4=True, scene=SCENE, paragraphs=({"id": "P1", "text": "She opens the door."},)):
    return await rc3_staging.stage_scenes(
        script={"scenes": [scene]}, direction={"shots": [{"shot_id": "SH01", "scene_id": "SC1"}]}, assets=ASSETS,
        paragraphs=list(paragraphs), call_pass=calls,
        **({"v4": rc3_staging.V4Staging(rooms={})} if v4 else {}),
        **({"places_planned": {HOME: record()}} if plan else {}))


# --- what staging is sent -----------------------------------------------------------------------------------------------


def test_a_scene_is_sent_its_place_and_the_places_it_opens_onto():
    plan = copy.deepcopy(record()["plan"])
    lobby = next(r for r in plan["rooms"] if r["key"] == HALL)
    lobby["key"] = "L_LOBBY"
    plan["openings"][0]["between"] = [HOME, "L_LOBBY"]
    plan["openings"][0]["opens_into"] = "L_LOBBY"
    payload = rc3_staging.staging_payload(SCENE, [{"shot_id": "SH01"}], ASSETS, [], None, place=record(plan))
    place = payload["place_plan"]
    assert [r["room_id"] for r in place["rooms"]] == [HOME, "L_LOBBY"]  # the scene's own first
    assert {"zone_id": "entry", "description": "entry"} in place["rooms"][0]["spots"]
    assert place["openings"] == [{"opening_id": "front", "name": "front door", "kind": "door",
                                  "joins": [HOME, "L_LOBBY"], "opens_into": "L_LOBBY"}]
    assert [a["entity_ref"] for a in payload["assets"]] == [HOME, "L_LOBBY"]
    assert "span" not in json.dumps(place) and '"at"' not in json.dumps(place)  # words and IDs, no metres


def test_a_place_with_fixed_spots_or_no_plan_is_sent_nothing():
    plain = rc3_staging.staging_payload(SCENE, [{"shot_id": "SH01"}], ASSETS, [], None)
    assert plain == rc3_staging.staging_payload(SCENE, [{"shot_id": "SH01"}], ASSETS, [], None, place=None)
    assert "place_plan" not in plain and [a["entity_ref"] for a in plain["assets"]] == [HOME]
    fixed = {"room_context": {"zones": [{"zone_id": "Z1"}]}, "initial_state": {"release": "all"}}
    assert rc3_staging.staging_payload(SCENE, [], ASSETS, [], None, constrained=fixed, place=record()) == \
        rc3_staging.staging_payload(SCENE, [], ASSETS, [], None, constrained=fixed)


# --- the free check, and the names put right ------------------------------------------------------------------------------


def test_names_the_plan_knows_need_nothing():
    assert names.unresolved(record(), staged()) == []
    # words it lists are enough: an own name for the corridor, and the door told by the rooms it joins
    assert names.unresolved(record(), staged("entry", "s2", "op_1", words=("entry", "corridor outside"))) == []


def test_names_it_does_not_know_are_told_with_the_ones_it_has():
    found = names.unresolved(record(), staged(**ODD))
    assert [v["code"] for v in found] == [names.CODE] * 3
    assert "z_a" in found[0]["message"] and "entry (entry)" in found[0]["message"] and "front (front door)" in found[2]["message"]


def test_only_the_names_of_a_repair_are_taken():
    first = staged(**ODD, move="z_b")
    other = staged(move="corridor_by_front")
    other["scene"]["shots"][0]["camera"]["size"] = "WS"
    renamed, used = names.adopt(record(), first, other)
    assert used == {"z_a": "entry", "z_b": "corridor_by_front", "op_1": "front"}
    assert renamed["scene"]["shots"][0]["events"][0]["to"] == "corridor_by_front"
    assert renamed["scene"]["shots"][0]["camera"]["size"] == "MS"  # nothing but the names
    assert names.unresolved(record(), renamed) == []


def test_two_spots_are_never_made_one_and_a_repair_of_two_minds_is_not_used():
    one = staged("entry", "entry")
    _, used = names.adopt(record(), staged(**ODD), one)
    assert list(used.values()).count("entry") <= 1
    split = staged(move="entry")  # z_b is the corridor for him and the entry for her walk
    _, used = names.adopt(record(), staged(**ODD, move="z_b"), split)
    assert "z_b" not in used


@pytest.mark.asyncio
async def test_v4_one_repair_puts_the_names_right_and_the_scene_is_judged_with_them():
    calls = Calls({"SC1": [staged(**ODD), staged()]})
    kept = (await stage(calls))["SC1"]
    assert calls.attempts() == [("SC1", 1), ("SC1", 2)]
    assert {v["code"] for v in calls.payload("SC1", 2)["violations"]} >= {names.CODE}
    assert kept["placeNames"] == {"unknown": 3, "renamed": {"z_a": "entry", "z_b": "corridor_by_front", "op_1": "front"}}
    assert [c["zone"] for c in kept["graph"]["scene"]["entry"]["characters"]] == ["entry", "corridor_by_front"]
    assert names.unresolved(record(), kept["graph"]) == []
    assert "corridor_by_front" in json.dumps(kept["stateValidation"]["effectiveExit"])  # what the next scene inherits


@pytest.mark.asyncio
@pytest.mark.parametrize("second", [RuntimeError("down"), staged(**ODD)])
async def test_v4_names_that_stay_unknown_keep_the_first_reply_and_ask_no_more(second):
    calls = Calls({"SC1": [staged(**ODD), second]})
    kept = (await stage(calls))["SC1"]
    assert len(calls.made) == 2 and kept["placeNames"]["renamed"] == {} and kept["error"] is None
    assert kept["graph"]["scene"]["entry"]["characters"][0]["zone"] == "z_a"


@pytest.mark.asyncio
async def test_v4_good_names_ask_for_no_repair_and_no_plan_changes_nothing():
    calls = Calls({"SC1": [staged()]})
    assert "placeNames" not in (await stage(calls))["SC1"] and len(calls.made) == 1
    bare = Calls({"SC1": [staged(**ODD)]})
    await stage(bare, plan=False)
    assert len(bare.made) == 1 and "place_plan" not in bare.payload("SC1")


@pytest.mark.asyncio
async def test_v1_the_names_ride_in_its_one_retry():
    calls = Calls({"SC1": [staged(**ODD), staged()]})
    kept = (await stage(calls, v4=False))["SC1"]
    assert len(calls.made) == 2 and names.unresolved(record(), kept["graph"]) == []


# --- what directing is sent ---------------------------------------------------------------------------------------------


def test_the_shot_list_is_told_each_place_once_and_shortly():
    records = names.by_place([record()])
    assert list(records) == [HOME]
    view = names.for_direction(records, {"scenes": [SCENE, SCENE, {"location_ref": "L_ELSEWHERE"}]})
    assert len(view) == 1 and "spots" not in view[0]["rooms"][0] and "look" not in json.dumps(view)
    assert view[0]["rooms"][0]["things"][0]["name"] and view[0]["openings"][0]["opens_into"] == HALL


@pytest.mark.asyncio
async def test_directing_reads_the_plan_only_when_there_is_one(env, monkeypatch):  # noqa: F811
    planned = record()
    planned["plan"] = json.loads(json.dumps(planned["plan"]).replace(HOME, "L1"))
    planned = json.loads(json.dumps(planned).replace(HOME, "L1"))
    given = {"records": []}

    async def records(project_id):
        return given["records"]

    monkeypatch.setattr(handler.rc3_place_plan_service, "planned_records", records)
    await _process(env, [direction_reply()])
    without = env.provider.calls[0]
    env.runs.doc["status"], env.job.status = "pending", handler.JobStatus.PENDING
    given["records"] = [planned]
    await _process(env, [direction_reply()])
    told = env.provider.calls[0]
    assert json.loads(told["prompt"])["place_plan"][0]["rooms"][0]["room_id"] == "L1"
    assert told["system_instruction"] == without["system_instruction"] + "\n\n" + blocks.RC3_PLACE_PLAN_DIRECTION_RULES
    assert "place_plan" not in without["prompt"]
    assert env.runs.doc["placePlanSent"] == {"L1": 1}
    assert env.runs.doc["placePlanRead"] == {"L1": pp.told_digest(planned)}  # so a new picture of it keeps the direction


@pytest.mark.asyncio
async def test_staging_is_given_its_block_only_for_a_scene_with_a_plan(monkeypatch):
    sent = []

    async def call(recorder, **kwargs):
        sent.append(kwargs)
        return staged()

    async def none(run):
        return []

    monkeypatch.setattr(handler, "call_stage", call)
    monkeypatch.setattr(handler, "_source_paragraphs", none)
    monkeypatch.setattr(handler.rc3_derived, "staged_fields", lambda **k: ({}, []))
    monkeypatch.setattr(handler.settings, "rc3_constrained_staging_v4_enabled", True)
    recorder = handler.CallRecorder("x", None)
    elsewhere = {**SCENE, "scene_id": "SC2", "location_ref": "L_ELSEWHERE"}
    run = {"script": {"scenes": [SCENE, elsewhere]}}
    direction = {"shots": [{"shot_id": "SH01", "scene_id": "SC1"}, {"shot_id": "SH02", "scene_id": "SC2"}]}
    await handler._stage(recorder, run=run, direction=direction, assets=ASSETS, provider_id="gemini", model="m",
                         api_key="k", places_planned={HOME: record()})
    by = {k["payload"]["scene"]["scene_id"]: k for k in sent}
    assert by["SC1"]["template"].render() == by["SC2"]["template"].render() + "\n\n" + blocks.RC3_PLACE_PLAN_STAGING_RULES
    assert by["SC1"]["template"].content_hash != by["SC2"]["template"].content_hash
    assert "place_plan" not in by["SC2"]["payload"]


def test_the_switch_is_off_by_default():
    assert get_settings().model_fields["rc3_place_plan_enabled"].default is False


# --- the frames: the look kept, the layout checks, and the next place when the layout cannot help --------------------------

REFS = [{"assetId": f"BG:{HOME}", "role": "background", "imageRef": "https://home.png"},
        {"assetId": "CHAR:CN", "role": "character", "imageRef": "https://narin.png"}]


def picture(record, room, view):
    pose = pp.poses(record, room)[view]
    return {"pictureId": f"{room}:{view}", "room": room, "view": view, "imageRef": f"https://{room}-{view}.png", "pose": pose,
            "crops": {}, "size": [1280, 720]}


async def looks(rec, plan):
    async def download(url):
        raise AssertionError("no crop was expected")

    out, _ = await world_service._references(rec, plan, REFS, download, 16 / 9, False, sources={
        f"BG:{HOME}": {"imageRef": "https://home.png"}})
    return out


@pytest.mark.asyncio
async def test_a_planned_place_with_no_picture_yet_keeps_its_own_as_the_look():
    rec = {**record(), "madeBy": wm.PLANNED}
    plan = door_shot(rec, "CE", "entry", "entry")
    assert [r["imageRef"] for r in await looks(rec, plan)] == ["https://home.png"]
    assert plan["references"]["missing"] == [HALL]  # the corridor has none: WORLD says what it is like
    text = wm.world_block(rec, plan)
    assert "corridor has no approved picture" in text and "studio has no approved picture" not in text


@pytest.mark.asyncio
async def test_a_camera_no_picture_was_taken_from_is_sent_the_nearest_one():
    rec = {**record(), "madeBy": wm.PLANNED}
    rec["pictures"] = [picture(rec, HOME, "in"), picture(rec, HALL, "in")]
    plan = door_shot(rec, "CE", "entry", "entry")  # she looks out; the studio's only picture looks in
    sent = await looks(rec, plan)
    assert any(r["imageRef"] == f"https://{HOME}-in.png" and r["world"] == "look" for r in sent)
    assert all(r["imageRef"] != "https://home.png" for r in sent)


def test_the_three_checks_a_planned_place_may_ask_a_redraw_for():
    rec = {**record(), "madeBy": wm.PLANNED}
    plan = door_shot(rec, "CE", "entry", "entry")
    hard = [q for q in wm.qa_questions(rec, plan) if q["severity"] == "hard"]
    assert {q["kind"] for q in hard} == {wm.PLAN_CHECK}
    said = " | ".join(q["question"] for q in hard)
    # square to a door that opens away from the camera: its leaf runs back, and nothing stands across the doorway (3-5, 2026-12-20)
    assert "Does the open leaf of the front door run back, away from the camera, from the left side of the doorway" in said
    assert "Is there any door or window in the picture other than the front door?" in said
    from_him = wm.qa_questions(rec, door_shot(rec, "CN", "s2", "corridor outside"))  # the leaf hangs out of this picture
    assert not any("leaf" in q["question"] or "hinged" in q["question"] for q in from_him)
    measured = {k: v for k, v in rec.items() if k != "madeBy"}
    assert all(q["severity"] == "soft" for q in wm.qa_questions(measured, plan))  # every other record as before


def test_a_landmark_is_asked_for_on_its_side():
    rec = {**record(), "madeBy": wm.PLANNED}
    for o in rec["objects"]:
        o["landmark"] = True
    asked = [q["question"] for toward, zone in (("CE", "studio_middle"), ("CN", "entry"), ("CN", "s2"))
             for q in wm.plan_checks(rec, door_shot(rec, toward, zone, "corridor outside" if zone == "s2" else zone))]
    assert any("visible on the" in q or "visible near the middle" in q for q in asked)


def test_only_the_listed_kind_may_act():
    from app.core import rc3_visual_qa as vq

    check = {"findings": [{"severity": "hard", "kind": wm.PLAN_CHECK, "correction": "x"}]}
    assert vq.blocking_findings(check, set()) == [] and vq.blocking_findings(check, {wm.PLAN_CHECK})


DOCS = [{"matchedLocationId": HOME, "name": "Studio", "connectedTo": ["L_HALL", "L_BATH"]},
        {"matchedLocationId": "L_HALL", "name": "Apartment corridor", "description": "Beige walls, green doors."},
        {"matchedLocationId": "L_BATH", "name": "Bathroom"}]
FAR = {"farSide": [{"door": "front door", "zone": "corridor outside"}], "set": None}


def test_which_place_is_beyond_the_door_is_told_by_words_and_never_guessed():
    near = names.beside(HOME, DOCS, None)
    assert [n["key"] for n in near] == ["L_HALL", "L_BATH"]
    assert names.across(FAR, near)["key"] == "L_HALL"
    assert names.across({"farSide": [{"door": "door", "zone": "outside"}]}, near) is None
    assert names.across({"farSide": [{"door": "door", "zone": "outside"}]}, near[:1])["key"] == "L_HALL"
    assert names.across({"farSide": []}, near) is None and names.across(None, near) is None
    assert [n["key"] for n in names.beside("L_HALL", DOCS, None)] == [HOME]  # said by the other place only
    planned = names.beside(HOME, DOCS, {**record(), "pictures": [{"room": HALL, "imageRef": "https://hall.png"}]})
    assert [(n["key"], n["imageRef"]) for n in planned] == [(HALL, "https://hall.png")]


def test_the_next_place_is_optional_unless_the_camera_stands_there():
    from app.core import rc3_reference_budget as budget

    found = {"key": "L_HALL", "name": "Apartment corridor", "imageRef": "https://hall.png", "description": "Beige walls."}
    seen = names.with_next(REFS, found, False)
    assert [r["assetId"] for r in seen] == [f"BG:{HOME}", "CHAR:CN", "BG:L_HALL"]
    assert [e["kind"] for e in budget.classify(seen, None)][2] == budget.BACKGROUND_EXTRA
    there = names.with_next(REFS, found, True)
    assert [r["assetId"] for r in there] == ["BG:L_HALL", "CHAR:CN", f"BG:{HOME}"]
    kinds = [e["kind"] for e in budget.classify(there, None)]
    assert kinds[0] == budget.BACKGROUND and kinds[2] == budget.BACKGROUND_BEHIND_DOOR
    assert names.next_words(found, False) == "BEYOND THE DOOR: Apartment corridor: Beige walls."


@pytest.mark.asyncio
async def test_the_frame_is_sent_the_next_place_only_with_the_switch(monkeypatch):
    class Runs:
        async def list_backgrounds(self, project_id):
            return DOCS

        async def list_world_records(self, project_id, planned=False):
            return []

    monkeypatch.setattr(place_service, "_runs", lambda: Runs())
    sources = {"BG:L_HALL": {"imageRef": "https://hall.png"}}
    assert await place_service.next_place("p", HOME, FAR, sources) is None
    monkeypatch.setattr(get_settings(), "rc3_place_plan_enabled", True)
    found = await place_service.next_place("p", HOME, FAR, sources)
    assert (found["key"], found["imageRef"], found["outside"]) == ("L_HALL", "https://hall.png", False)
    assert await place_service.next_place("p", HOME, FAR, {}) is None  # no picture, nothing to send
    assert await place_service.next_place("p", HOME, {"farSide": []}, sources) is None


@pytest.mark.asyncio
async def test_a_planned_record_is_not_read_with_the_switch_off(monkeypatch):
    class Runs:
        async def get_world_record(self, project_id, key):
            return {**record(), "madeBy": wm.PLANNED}

    assert await world_service.record_for(Runs(), "p", [f"BG:{HOME}"]) is None
    monkeypatch.setattr(get_settings(), "rc3_place_plan_enabled", True)
    assert (await world_service.record_for(Runs(), "p", [f"BG:{HOME}"]))["madeBy"] == wm.PLANNED


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id, outside", [("S03_SH07", False), ("S03_SH06", True)])
async def test_a_keyframe_across_the_door_carries_both_places(monkeypatch, registered, shot_id, outside):  # noqa: F811
    from app.workers.handlers import rc3_frame_generation as frames

    async def drawn(on):
        state, _ = keyframe_env(monkeypatch, shot_id)
        _on(monkeypatch, frames.settings)
        monkeypatch.setattr(frames.settings, "rc3_place_plan_enabled", on)
        state.runs.backgrounds = [{"matchedLocationId": "L1", "name": "Studio", "connectedTo": ["L9"]},
                                  {"matchedLocationId": "L9", "name": "Corridor", "description": "Beige walls."}]

        async def none(project_id, planned=False):
            return []

        state.runs.list_world_records = none
        monkeypatch.setattr(place_service, "_runs", lambda: state.runs)
        state.runs.direction["assetSources"]["BG:L9"] = {"sheetType": "background", "imageRef": "https://cdn/corridor.png"}
        assert (await frames.process_rc3_frame("frame-1"))["status"] == "completed"
        return state.runs.frame, state.provider.requests[0][0]

    frame, request = await drawn(True)
    assert "FAR_SIDE_HAS_NO_PICTURE" not in frame["envTrace"]["warnings"]
    words = "AROUND THE CAMERA: Corridor: Beige walls." if outside else "BEYOND THE DOOR: Corridor: Beige walls."
    assert words in request.prompt
    bare, plain = await drawn(False)
    assert "Corridor: Beige" not in plain.prompt and "FAR_SIDE_HAS_NO_PICTURE" in bare["envTrace"]["warnings"]
    # owner, 2026-12-20: no comic's drawn effects in a picture a clip opens on; with the switch off nothing is added
    assert request.prompt.count(NO_EFFECT_MARKS) == 1 and NO_EFFECT_MARKS not in plain.prompt
    assert len(request.reference_images) == len(plain.reference_images) + 1


def test_drawn_effects_are_asked_about_last_and_only_flag_the_picture():
    items = vq._numbered([vq._item("crowd", vq.HARD, "Are there exactly 1 person?", "yes", "x"),
                          vq._item("text", vq.HARD, "Is there any lettering?", "no", "x")])
    asked = vq.with_effect_marks(items)
    assert asked[:2] == items and [i["id"] for i in asked] == ["q1", "q2", "q3"]
    assert asked[2]["kind"] == "effects" and asked[2]["expect"] == "no"
    # what belongs to the scene is never taken for a drawn mark, in the request and in the check
    for said in (NO_EFFECT_MARKS, asked[2]["question"]):
        assert all(x in said for x in ("smoke", "water", "power"))
    assert vq.impact_of(asked[2]) == (vq.PICTURE, vq.MAJOR)  # never the critical story point that redraws by itself


@pytest.mark.asyncio
@pytest.mark.parametrize("on, cast, more", [(True, True, ["effects", "natural"]), (True, False, ["effects"]), (False, True, [])])
async def test_the_check_of_a_first_picture_asks_more_with_the_switch(monkeypatch, on, cast, more):
    from types import SimpleNamespace

    from app.workers.handlers import rc3_frame_generation as frames

    sent = {}

    async def run_check(**kw):
        sent["items"] = kw["items"]
        return {}

    async def nothing(*_a, **_k):
        return None

    async def no_look(*_a, **_k):
        return {}, None

    monkeypatch.setattr(frames.settings, "rc3_place_plan_enabled", on)
    monkeypatch.setattr(frames.rc3_visual_qa, "keyframe_checklist", lambda *_a, **_k: vq._numbered(
        [vq._item("text", vq.HARD, "Is there any lettering?", "no", "x")]))
    monkeypatch.setattr(frames.rc3_visual_qa, "cast_names", lambda *_a: {"C": "Moa"} if cast else {})
    for name, fake in (("run_check", run_check), ("record_looks", no_look), ("record_cast", nothing),
                       ("record_fields", lambda *_a, **_k: {})):
        monkeypatch.setattr(frames.rc3_visual_qa_check, name, fake)
    monkeypatch.setattr(frames, "_auto_redraw", nothing)
    await frames._check_frame(SimpleNamespace(id="j"), ("p", "r", "d", "s", "S1"), {}, b"\x89PNG", [], [], nothing)
    assert [i["kind"] for i in sent["items"]] == ["text", *more]
