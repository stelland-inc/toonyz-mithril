"""Step 6 story audit (2026-12-19), after the paid test: who is beyond a door stays there until they come through it; the
approved ending is drawn first and sent as the clip's last picture; the clip is asked whether it did what the words say.
Invented stories only. Offline and $0."""

from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
from PIL import Image

from app.core import rc3_binding, rc3_video
from app.core import rc3_world_model as wm
from app.core import rc4_clip_story as cs
from app.core import rc4_close_look
from app.core import rc4_end_picture as ep
from app.services import video_frames
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc4_end_picture as draw
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import EN, INSIDE, KO, OUTSIDE, _clip_env, _does, _place, doc, shot

HAND = [("P2", "B1", "닫히는 문틈으로 손을 밀어 넣어 문을 멈춘다.")]
ENDS = "문틈에 낀 도윤의 손이 문을 막고 있다."


def png(colour="red", size=(320, 180)):
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "PNG")
    return out.getvalue()


def staged(one, *, mine="ward", his="hall", door="open", event=None):
    """One door between ward and hall; Mira (P1) on one side of it and Doyun (P2) on the other."""
    d = doc(one, door=door)
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    opening = scene["entry"]["openings"][0]
    ends = ["inside", "outside"]
    scene["geography"]["zones"] = [{"zone_id": "inside", "description": "by the stove"}, {"zone_id": "outside", "description": "on the stairs"}]
    scene["geography"]["openings"][0]["between"] = ends
    for person in scene["entry"]["characters"]:
        person["zone"] = ends[0] if person["entity_id"] == "P1" else ends[1]
    scene["shots"][0]["events"] = [{**event, "target": opening["opening_id"]}] if event else []
    record = _place()
    record["openings"][0]["openingId"] = opening["opening_id"]
    record["zones"] = [
        {"zoneId": ends[0], "room": mine, "at": {"x": 1.5, "y": 0.5}},
        {"zoneId": ends[1], "room": his, "at": {"x": 1.5, "y": -0.5}}]
    return d, record


# --- who is beyond a door ---------------------------------------------------------------------------------------------


def _stamped(monkeypatch, d):
    """What the world model reads of the same scene once its staging is confirmed."""
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    said = {z["zone_id"]: z["description"] for z in scene["geography"]["zones"]}
    monkeypatch.setattr(wm, "shot_inputs", lambda *a, **k: {
        "cameraZone": None, "people": [{"entityId": c["entity_id"], "zone": c["zone"]} for c in scene["entry"]["characters"]],
        "doorZones": {o["opening_id"]: {"between": o["between"], "labels": [said[z] for z in o["between"]]}
                      for o in scene["geography"]["openings"]}} if a[0] else None)


def test_who_is_beyond_the_door_follows_the_side_the_camera_stands_on(monkeypatch):
    d, record = staged(shot(acting=HAND))
    _stamped(monkeypatch, d)
    assert set(cs.beyond_a_door(d, "SH1", record, INSIDE)) == {"P2"}
    assert set(cs.beyond_a_door(d, "SH1", record, OUTSIDE)) == {"P1"}


def test_without_the_place_the_zone_the_camera_stands_in_decides_and_nothing_is_guessed(monkeypatch):
    d, _ = staged(shot(acting=HAND))
    _stamped(monkeypatch, d)
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    zones = {c["entity_id"]: c["zone"] for c in scene["entry"]["characters"]}
    assert set(cs.beyond_a_door(d, "SH1", stand=zones["P1"])) == {"P2"}
    assert set(cs.beyond_a_door(d, "SH1", stand=zones["P2"])) == {"P1"}
    assert cs.beyond_a_door(d, "SH1", stand="nowhere") == {} and cs.beyond_a_door(None, "SH1") == {}


def test_staging_puts_nobody_from_beyond_a_door_in_the_foreground():
    side = {"P2": {"door": "iron door", "there": "stairwell", "here": "kitchen"}}
    text = ("STAGING (keep exactly):\nPlace: stairwell; night, cold light.\nIn frame: Doyun at screen right, in the foreground, "
            "standing, facing iron door.\nNobody else is in the frame.")
    coming = cs.on_their_side(text, {"people": [{"id": "P2", "name": "Doyun"}], "items": []}, side, EN)
    assert "foreground" not in coming and "comes from there, only through its opening" in coming
    assert "Nobody stands or steps in front of the iron door on the camera's side" in coming
    assert "Place: kitchen; night, cold light." in coming  # nobody is in the picture yet: the place is the camera's side
    there = cs.on_their_side(text, {"people": [], "items": []}, side, EN)
    assert "at screen right, beyond the iron door, standing" in there and "Place: stairwell" in there
    assert cs.on_their_side(text, {"people": [], "items": []}, {}, EN) == text


def test_the_clip_is_told_what_each_side_of_an_open_door_is_made_of():
    d, record = staged(shot(), event=_does("close"))
    for room, made in zip(record["rooms"], ("green tiles", "bare brick"), strict=True):
        room["finishes"] = made
    text = cs.place_stays(d, "SH1", record, INSIDE)
    assert "The camera is in the ward (green tiles)" in text and "Beyond the Ward Door is the hall (bare brick)" in text
    d, record = staged(shot(), door="closed")
    assert "Beyond" not in cs.place_stays(d, "SH1", record, INSIDE) and cs.place_stays(d, "SH1", None, INSIDE) is None


# --- which clip gets a last picture, and what it is asked -----------------------------------------------------------------


def test_only_a_shot_whose_ending_words_did_not_bring_about_gets_one():
    late, nobody = {"people": [{"id": "P2", "name": "Doyun"}], "items": []}, {"people": [], "items": []}
    assert ep.needed(doc(shot(exit_state=ENDS)), "SH1", late)
    assert not ep.needed(doc(shot(exit_state="")), "SH1", late)
    assert not ep.needed(doc(shot(exit_state=ENDS)), "SH1", nobody)


def test_the_request_holds_the_approved_words_the_side_and_what_was_wrong():
    d = doc(shot(acting=HAND, exit_state=ENDS, composition="문이 화면 가운데에 있다."))
    found = cs.later(d, "SH1", KO, EN)
    side = {"P2": {"door": "iron door", "there": "stairwell", "here": "kitchen"}}
    doors = [f"Iron Door: it hangs on its left edge; {cs.NEVER_SHUT}: a gap is open."]
    text = ep.prompt(d, "SH1", names=EN, said=KO, found=found, beyond=side, doors=doors, look=None)
    assert all(w in text for w in (HAND[0][2], ENDS, "문이 화면 가운데에 있다.", "도윤 is Doyun", "only through its opening", doors[0]))
    assert "WRONG" not in text and "Put this right: keep a gap" in ep.prompt(
        d, "SH1", names=EN, said=KO, found=found, beyond=side, doors=doors, look=None, wrong=["keep a gap"])
    asked = ep.questions(d, "SH1", found, side, doors)
    assert [(q["kind"], q["expect"]) for q in asked] == [
        ("end_ending", "yes"), ("end_place", "yes"), ("end_side", "yes"), ("end_shut", "no")]
    clip = cs.what_must_happen(d, "SH1", found, side, doors, place=True)
    assert [(q["kind"], q["expect"]) for q in clip] == [
        ("door_shut", "no"), ("only_touch", "no"), ("comes_from", "yes"), ("ending", "yes"), ("place_stays", "yes")]
    assert [q["kind"] for q in cs.what_must_happen(d, "SH1", {"people": [], "items": []}, {}, [])] == ["ending"]


def test_the_stills_of_a_clip_are_close_enough_to_see_a_door_shut_for_half_a_second():
    for seconds in (4.0, 5.0, 8.0):
        at = cs.moments(seconds)
        assert at[0] == 0 and at[-1] < seconds and max(b - a for a, b in zip(at, at[1:], strict=False)) < 0.5
    sheet = Image.open(io.BytesIO(video_frames.contact_sheet([png(c) for c in ("red", "blue", "green", "white", "black")], 4)))
    assert sheet.size == (1920, 540)


def test_the_story_check_becomes_one_verdict_with_the_clip_s_other_check():
    base = {"level": "ok", "items": [{"id": "q1"}], "answers": [], "findings": []}
    bad = {"items": [{"id": "s1"}], "answers": [{"id": "s1"}], "findings": [{"id": "s1", "severity": "hard"}], "model": "m", "costUsd": 0.02}
    both = cs.with_story_check(base, bad)
    assert both["level"] == "hard" and [i["id"] for i in both["items"]] == ["q1", "s1"] and both["storyCheck"]["costUsd"] == 0.02
    failed = cs.with_story_check(base, {"error": "no answer"})
    assert failed["level"] == "ok" and failed["storyCheck"]["error"] == "no answer"  # could not be checked: said, never "fine"
    assert cs.with_story_check(None, {"error": "no answer"}) is None


def test_a_shot_of_a_hand_is_not_asked_about_hair():
    items = [{"kind": "record_hair", "question": "?"}, {"kind": "count", "question": "?"}]
    d = doc(shot())
    assert [i["kind"] for i in cs.asked_as_approved(items, d, "SH1", part=True)] == ["count"]
    assert len(cs.asked_as_approved(items, d, "SH1")) == 2


# --- drawing it --------------------------------------------------------------------------------------------------------


@pytest.fixture
def studio(monkeypatch):
    state = SimpleNamespace(requests=[], checks=[], booked=[], verdicts=[], fail=None)

    class Provider:
        async def generate_image(self, request, key):
            state.requests.append(request)
            if state.fail:
                raise RuntimeError(state.fail)
            return png()

    async def check(**kw):
        state.checks.append(kw)
        return state.verdicts.pop(0) if state.verdicts else {"findings": [], "answers": [], "costUsd": 0.01}

    async def download(url):
        return png("blue")

    async def upload(data, key, mime):
        return f"https://cdn/{key}"

    async def book(*args, **kw):
        state.booked.append(args[2])

    async def none(*args, **kw):
        return None

    monkeypatch.setattr(draw, "draw_provider", lambda *a, **k: Provider())
    monkeypatch.setattr(draw, "download_image", download)
    monkeypatch.setattr(draw, "upload_image", upload)
    monkeypatch.setattr(draw, "book_rc3_cost", book)
    monkeypatch.setattr(draw, "book_rc3_image_failures", none)
    monkeypatch.setattr(draw, "image_call", lambda: {"costUsd": 0.05})
    monkeypatch.setattr(draw, "image_ledger", lambda *a, **k: None)
    monkeypatch.setattr(draw.rc3_visual_qa_check, "run_check", check)
    return state


async def make(before=None, words="draw it", sheets=None):
    return await draw.make(
        SimpleNamespace(id="J", rc3_shot_id="SH1"), project_id="P", run_id="R", prefix="x", aspect="16:9", first_url="u", first_key="k",
        sheets=sheets or [{"name": "Doyun", "imageRef": "r"}], text=lambda wrong: f"{words} {wrong or ''}", questions=[{"id": "q1"}], before=before)


WRONG = {"findings": [{"id": "q1", "correction": "keep a gap"}], "answers": [], "costUsd": 0.01}


@pytest.mark.asyncio
async def test_a_right_one_is_drawn_once_from_the_first_picture_and_used_again(studio):
    record = await make()
    (request,) = studio.requests
    assert request.edit_image == png("blue") and len(request.reference_images) == 1 and record["wrong"] == []
    assert studio.checks[0]["critical"] is True and record["spentUsd"] == 0.05
    again = await make(record)
    assert again["reused"] and len(studio.requests) == 1 and again["spentUsd"] == 0.05
    await make(record, words="other words")
    assert len(studio.requests) == 2


@pytest.mark.asyncio
async def test_a_wrong_one_is_drawn_once_more_with_what_was_wrong_and_then_held(studio):
    studio.verdicts = [WRONG]
    assert (await make())["wrong"] == [] and "keep a gap" in studio.requests[1].prompt
    studio.verdicts = [WRONG, WRONG]
    record = await make()
    assert record["wrong"] == ["keep a gap"] and len(studio.requests) == 4 and record["spentUsd"] == 0.1
    assert not ep.usable(record, record["madeFrom"])  # a wrong one is never sent: the next try draws anew
    assert (await make(record))["spentUsd"] == 0.15
    assert rc3_video.spent_usd([{"costUsd": 1.0, "endPicture": record}, {"costUsd": 1.0}]) == pytest.approx(2.1)


@pytest.mark.asyncio
async def test_a_check_that_could_not_run_or_was_not_sure_holds_nothing_and_is_said(studio):
    studio.verdicts = [{"error": "timeout"}]
    record = await make()
    assert record["wrong"] == [] and record["checkError"] == "timeout"
    studio.verdicts = [{"findings": [{**WRONG["findings"][0], "unsure": True}]}]
    assert (await make())["wrong"] == []


# --- the clip ----------------------------------------------------------------------------------------------------------


def _with_late(monkeypatch, on):
    state = _clip_env(monkeypatch, True)
    for one in state.runs.direction["direction"]["shots"]:
        one.update(entry_state="철문이 닫혀 오고 있다.", exit_state=ENDS,
                   acting=[{"actor_ref": "P1", "beat_id": "B1", "instruction": "문틈으로 손을 밀어 넣는다."}])
    state.runs.frames[1][cs.DRAWN_WITHOUT] = {"imageKey": "k-SH2", "people": ["P1"], "items": []}
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_enabled", on)
    return state


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("wrong", [[], ["keep a gap"]])
async def test_the_clip_ends_on_it_or_is_not_rendered(monkeypatch, wrong):
    state = _with_late(monkeypatch, True)
    asked = []

    async def made(job, **kw):
        asked.append((kw["text"](None), kw["questions"]))
        return {"imageUrl": "https://cdn/end.png", "imageKey": "e", "wrong": wrong, "spentUsd": 0.05, "madeFrom": "m"}

    monkeypatch.setattr(clip_handler.rc4_end_picture_draw, "make", made)
    await clip_handler.process_rc3_clip("clip-SH2")
    clip, sent = state.runs.clips["SH2"], [s for p in clip_tests.FakeSeedance.instances for s in p.submits]
    assert ENDS in asked[0][0] and clip["endPicture"]["imageUrl"] == "https://cdn/end.png"
    if wrong:
        assert clip["error"]["code"] == ep.WRONG and "keep a gap" in clip["error"]["message"] and not sent
        return
    request = sent[-1][0]
    assert clip["status"] == "done" and request.image_end_url == "https://cdn/end.png" and request.bind_frames
    assert f"{rc3_binding.FIRST_FRAME_LINE} {ep.LAST_FRAME_LINE}" in request.prompt


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_one_that_could_not_be_drawn_costs_no_clip(monkeypatch):
    state = _with_late(monkeypatch, True)

    async def made(job, **kw):
        raise RuntimeError("no picture")

    monkeypatch.setattr(clip_handler.rc4_end_picture_draw, "make", made)
    await clip_handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH2"]["error"]["code"] == ep.NOT_DRAWN
    assert not any(s.submits for s in clip_tests.FakeSeedance.instances)


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_off_the_clip_is_sent_its_first_picture_only(monkeypatch):
    state = _with_late(monkeypatch, False)
    await clip_handler.process_rc3_clip("clip-SH2")
    request = clip_tests.FakeSeedance.instances[-1].submits[0][0]
    assert request.image_end_url is None and ep.LAST_FRAME_LINE not in request.prompt
    assert "endPicture" not in state.runs.clips["SH2"]


def test_a_dressed_arm_that_reaches_in_is_drawn_first_in_its_sleeve():
    """2026-12-20, shot 1-4: told of the sleeve in words only, the clip drew a bare arm."""
    nobody = {"people": [], "items": []}
    d = doc(shot(exit_state=ENDS, camera_movement="앞으로 빠르게 다가간다."))
    hands = [{"id": "P9", "name": "Mina", "hand": True, "wears": "a red wool coat"}]
    assert ep.needed(d, "SH1", nobody, hands) and not ep.needed(d, "SH1", nobody, [])
    text = ep.prompt(d, "SH1", names=EN, said=KO, found=nobody, beyond={}, doors=[], look=None, hands=hands)
    assert "are Mina's" in text and "a red wool coat" in text
    asked = ep.questions(d, "SH1", nobody, {}, [], None, hands)
    assert [q["kind"] for q in asked] == ["end_ending", "end_place", "end_sleeve"] and "a red wool coat" in asked[-1]["question"]
    assert "앞으로 빠르게 다가간다." in asked[1]["question"]
    assert "approved move" not in ep.questions(doc(shot(exit_state=ENDS, camera_movement="")), "SH1", nobody, {}, [])[1]["question"]


def test_the_two_looks_at_a_stopped_door_ask_for_the_same_thing(monkeypatch):
    """2026-12-20, shot 3-5: the one refused a shoe over the door, the other a shoe beside it, so no picture could pass."""
    monkeypatch.setattr(cs, "stopped_doors", lambda doc, shot_id: ["door"])
    d = doc(shot(acting=HAND, exit_state=ENDS))
    found, door = cs.later(d, "SH1", KO, EN), f"Iron Door: it hangs on its left edge; {cs.NEVER_SHUT}: a gap is open."
    (must,) = ep.must_be(d, "SH1", [door])
    asked = ep.questions(d, "SH1", found, {}, [door])[0]
    assert asked["kind"] == "end_ending" and must in asked["question"] and "is a yes" in asked["question"]
    assert f"{must}. {ep.MEETS}." in ep.prompt(d, "SH1", names=EN, said=KO, found=found, beyond={}, doors=[door], look=None)
    assert ep.MEETS not in ep.questions(d, "SH1", found, {}, [])[0]["question"]


def test_who_stops_a_door_from_beyond_pushes_straight_through_the_gap_also_when_seen_from_the_start(monkeypatch):
    """2026-12-20, shot 3-5: only who came into view later was told, so his shoe lay along the door and over its corner."""
    monkeypatch.setattr(cs, "who_stops", lambda doc, shot_id: {"door": "P2"})
    side = {"P2": {"door": "iron door", "there": "stairwell", "here": "kitchen"}}
    (line,) = cs.stops_from_beyond({}, "SH1", side, EN)
    assert "Doyun stops the iron door from beyond it" in line and "straight toward the camera" in line and "never points sideways" in line
    assert cs.stops_from_beyond({}, "SH1", {}, EN) == []  # on the camera's side, or not known: nothing is said
    assert cs.stops_from_beyond({}, "SH1", side, {}) == []
    found = {"people": [], "items": []}
    assert line in ep.prompt(doc(shot(exit_state=ENDS)), "SH1", names=EN, said=KO, found=found, beyond=side, doors=[line], look=None)
    assert [q["kind"] for q in cs.what_must_happen(doc(shot(exit_state=ENDS)), "SH1", found, side, [line])] == ["only_touch", "ending"]


def test_a_door_that_is_not_shut_slants_and_stays_one_leaf():
    """2026-12-20, shot 3-5: the last picture laid the stopped door flat in its frame at half its width; the clip then split it in two."""
    line = ("Iron door: it hangs on its left edge, as the first picture shows it, and opens {}; it turns only there; " + cs.ONE_LEAF
            + f"; {cs.NEVER_SHUT}: a gap is open.")
    away, near = line.format("away from the camera"), line.format("toward the camera")
    assert "so it is higher in the picture" in rc4_close_look.stopped([away], True)[0] and "never lies flat" in rc4_close_look.stopped([away], True)[0]
    assert "so it is lower in the picture" in rc4_close_look.stopped([near], True)[0]
    assert "one flat leaf" not in rc4_close_look.stopped([f"Glass sliding door: {cs.NEVER_SHUT}: a gap is open."], True)[0]  # turns on nothing
    asked = [q["kind"] for q in cs.what_must_happen(doc(shot(exit_state=ENDS)), "SH1", {"people": [], "items": []}, {}, [away])]
    assert "one_leaf" in asked and "door_shut" in asked


def test_where_the_foot_stops_follows_the_side_the_door_opens_to(monkeypatch):
    monkeypatch.setattr(cs, "who_stops", lambda doc, shot_id: {"door": "P2"})
    side = {"P2": {"door": "iron door", "there": "stairwell", "here": "kitchen"}}
    away = "Iron door: it hangs on its left edge and opens away from the camera."
    assert "still beyond the threshold" in cs.stops_from_beyond({}, "SH1", side, EN, [away])[0]
    for other in ([], [away.replace("away from", "toward")]):
        assert "into the gap" in cs.stops_from_beyond({}, "SH1", side, EN, other)[0]


def test_a_covered_corner_is_left_to_the_close_look_a_wrong_slant_is_not(monkeypatch):
    monkeypatch.setattr(cs, "stopped_doors", lambda doc, shot_id: ["door"])
    door = f"Iron door: it hangs on its left edge and opens away from the camera; {cs.NEVER_SHUT}: a gap is open."
    ask = lambda close: ep.questions(doc(shot(exit_state=ENDS)), "SH1", {"people": [], "items": []}, {}, [door], close=close)[0]["question"]  # noqa: E731
    assert "That alone is never a no" in ask(True) and "higher in the picture" in ask(True) and "the corner itself shows whole" not in ask(True)
    assert "That alone is never a no" not in ask(False) and "the corner itself shows whole" in ask(False)  # nobody looks closer: asked here


def test_what_stops_a_door_is_there_before_the_door(monkeypatch):
    """2026-12-20, shot 3-5: the door shut, opened again, and only then was the foot set down."""
    monkeypatch.setattr(cs, "who_stops", lambda doc, shot_id: {"door": "P2"})
    (line,) = cs.stops_from_beyond({}, "SH1", {"P2": {"door": "iron door", "there": "", "here": ""}}, EN)
    assert "in its place before the iron door gets there" in line and "at no moment, earlier or later, further shut" in line
