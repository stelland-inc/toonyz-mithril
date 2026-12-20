"""Step 6 story audit (2026-12-19), part 1: a clip is asked for in the approved Direction's own words, its staging notes
do not say otherwise, and a clip that would open on the end of its own action is stopped before it is paid for.
``rc4_clip_story``, its 06 block and what the clip, the keyframe and the video request do with them. Invented data only.
Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_binding, rc3_frame_prompt, rc3_storyboard, rc3_video
from app.core import rc4_clip_story as cs
from app.prompts import rc4_clip_story as prompts
from app.prompts.rc3_english import english_siblings
from app.prompts.rc3_templates import video_request_template
from app.prompts.registry import ENGLISH_TEMPLATES
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc3_video_request_generation as request_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_frame_handler as frame_tests
from tests import test_rc3_video_request_handler as vt
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import SHOTS, _chain_env, doc_for

KO = {"P1": "미라", "P2": "도윤"}
EN = {"P1": "Mira", "P2": "Doyun"}


def shot(sid="SH1", entry="철문이 빠르게 닫혀 오고 있다.", acting=(), exit_state="철문이 멈춰 있다.", **more):
    return {"shot_id": sid, "scene_id": "SC1", "entry_state": entry, "exit_state": exit_state, "composition": "", "focus": "",
            "camera_movement": "고정한다.", "audio_intent": "쿵 하는 소리.", "asset_ids": [], "primary_beat_ids": ["B1"],
            "acting": [{"actor_ref": who, "beat_id": beat, "instruction": text} for who, beat, text in acting], **more}


def doc(one, *, cast=("P1", "P2"), holding=None, door="closed", shots=("SH1",)):
    graph = copy.deepcopy(staging_reply("SC1", shots, in_frame=[
        {"entity_id": c, "screen": s, "depth": "mid"} for c, s in zip(cast, ("left", "right"), strict=False)]))
    entry = graph["scene"]["entry"]
    entry["characters"].append({**entry["characters"][0], "entity_id": "P2", "name": "Doyun", "outfit": "black coat"})
    entry["openings"][0]["state"] = door
    if holding:
        entry["characters"][0]["holding"] = ["X1"]
        entry["props"] = [{"prop_id": "X1", "description": holding, "holder": "P1", "zone": None, "condition": ""}]
    return {**doc_for(graph), "direction": {"shots": [one] if isinstance(one, dict) else one},
            "assets": [{"asset_id": "ITEM:X1", "description": "미라의 낡은 손전등"}]}


IN_LATER = [("P2", "B1", "문이 닫히기 직전 발을 문틈으로 밀어 넣는다.")]
TAKES_OUT = [("P1", "B1", "주머니에서 손전등을 꺼내 든다.")]


# --- what only comes in during the shot ------------------------------------------------------------------------------


def test_a_person_whose_own_action_brings_them_in_is_late():
    found = cs.later(doc(shot(acting=IN_LATER)), "SH1", KO, EN)
    assert found == {"people": [{"id": "P2", "name": "Doyun"}], "items": []}


@pytest.mark.parametrize("entry,acting", [
    ("닫히는 철문 앞에 도윤이 서 있다.", IN_LATER),  # named by the opening words
    ("닫히는 철문 앞에 한 남자가 서 있다.", IN_LATER),  # somebody is there, not named
    ("철문이 닫혀 오고 있다.", [("P2", "B1", "고개를 들어 문을 노려본다.")]),  # does not come in
    ("철문이 닫혀 오고 있다.", [("P2", "B1", "창문에서 들어오는 빛을 받으며 문을 노려본다.")]),  # the light comes in
    ("", IN_LATER),  # no approved words
])
def test_nobody_is_called_late_without_being_sure(entry, acting):
    assert cs.later(doc(shot(entry=entry, acting=acting)), "SH1", KO, EN) == {"people": [], "items": []}


def test_nobody_is_late_when_the_words_name_is_not_known_or_staging_is_missing():
    assert cs.later(doc(shot(acting=IN_LATER)), "SH1", {}, EN)["people"] == []
    assert cs.later({"direction": {"shots": [shot(acting=IN_LATER)]}}, "SH1", KO, EN) == {"people": [], "items": []}
    assert cs.later(None, "SH1", KO, EN) == {"people": [], "items": []}


def test_an_object_taken_out_during_the_shot_is_late_and_one_already_held_is_not():
    found = cs.later(doc(shot(acting=TAKES_OUT), holding="an old flashlight"), "SH1", KO, EN)
    assert found["items"] == [{"id": "X1", "name": "an old flashlight"}]
    held = doc(shot(entry="미라가 손전등을 들고 서 있다.", acting=TAKES_OUT), holding="an old flashlight")
    assert cs.later(held, "SH1", KO, EN)["items"] == []
    kept = doc(shot(acting=[("P1", "B1", "손전등을 켠다.")]), holding="an old flashlight")
    assert cs.later(kept, "SH1", KO, EN)["items"] == []


def test_english_words_are_read_the_same_way():
    one = shot(entry="The steel door is swinging shut.", acting=[("P2", "B1", "He jams his boot into the gap."),
                                                                  ("P1", "B2", "Pulls the old flashlight out of her pocket.")])
    found = cs.later(doc(one, holding="an old flashlight"), "SH1", EN, EN)
    assert ([p["id"] for p in found["people"]], [i["id"] for i in found["items"]]) == (["P2"], ["X1"])


# --- Step 5: the opening picture -------------------------------------------------------------------------------------


def test_the_opening_picture_leaves_them_out_of_this_shot_only():
    d = doc([shot(acting=IN_LATER), shot("SH2")], shots=("SH1", "SH2"))
    before = copy.deepcopy(d)
    found = cs.later(d, "SH1", KO, EN)
    opening = cs.opening_doc(d, "SH1", found)
    shots = opening["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"]
    assert [[i["entity_id"] for i in s["in_frame"]] for s in shots] == [["P1"], ["P1", "P2"]]
    assert d == before and cs.opening_doc(d, "SH2", cs.later(d, "SH2", KO, EN)) is d
    assert "Doyun, and no part of them" in cs.left_for_later(found)
    assert cs.left_for_later({"people": [], "items": []}) is None


def test_the_spec_leaves_out_what_is_taken_out_later():
    spec = {"props": [{"entityId": "X1"}, {"entityId": "X2"}]}
    assert cs.without_later(spec, {"people": [], "items": [{"id": "X1", "name": "x"}]})["props"] == [{"entityId": "X2"}]
    assert cs.without_later(spec, {"people": [], "items": []}) is spec


# --- the hold --------------------------------------------------------------------------------------------------------

LATE = {"people": [{"id": "P2", "name": "Doyun"}], "items": [{"id": "X1", "name": "an old flashlight"}]}


def test_a_picture_that_was_asked_to_show_it_holds_the_clip_until_it_is_drawn_again():
    old = {"imageKey": "k1", "sentPrompt": "Only Mira and Doyun are in the picture. In hand: her flashlight."}
    message = cs.hold(LATE, old)
    assert "Doyun and an old flashlight" in message and "Nothing was rendered or charged" in message
    redrawn = {"imageKey": "k2", "sentPrompt": "NOT IN THIS PICTURE YET: Doyun; an old flashlight in a hand.",
               cs.DRAWN_WITHOUT: cs.drawn_without(LATE, "k2")}
    assert cs.hold(LATE, redrawn) is None
    # the mark of another picture says nothing of this one
    assert cs.hold(LATE, {**old, cs.DRAWN_WITHOUT: cs.drawn_without(LATE, "k2")})


def test_a_picture_whose_request_is_not_known_or_did_not_ask_for_it_is_not_held():
    assert cs.hold(LATE, {"imageKey": "k1"}) is None
    assert cs.hold(LATE, {"imageKey": "k1", "sentPrompt": "Only Mira is in the picture."}) is None
    assert cs.hold({"people": [], "items": []}, {"imageKey": "k1", "sentPrompt": "Doyun"}) is None


# --- the staging notes beside the words ------------------------------------------------------------------------------

NOTES = "\n".join((
    "STAGING (keep exactly):", "Steel Door is ajar (open only a narrow gap) at the start, blocked by Doyun.",
    "Through the narrow gap of the steel door: the yard.", "In frame: Mira on the left, wearing a hoodie, holding an old flashlight.",
    "In frame: Doyun on the right, standing.", "Nobody else is in the frame."))


def test_the_notes_follow_the_words():
    d = doc(shot(acting=[*IN_LATER, *TAKES_OUT]), holding="an old flashlight")
    text, changed = cs.staging(NOTES, d, "SH1", cs.later(d, "SH1", KO, EN))
    assert changed == ["door", "person", "item"]
    assert "Steel Door is swinging shut when the clip opens" in text and "ajar" not in text and "Through the" not in text
    assert "holding" not in text and "wearing a hoodie." in text and "An old flashlight is in nobody's hand when the clip opens" in text
    assert "In frame: Doyun on the right, standing; not in the picture when the clip opens" in text


def test_notes_that_agree_with_the_words_are_left_as_they_are():
    d = doc(shot(entry="반쯤 닫혀 멈춘 철문 앞에서 미라가 손전등을 들고 도윤을 본다."), holding="an old flashlight")
    assert cs.staging(NOTES, d, "SH1", cs.later(d, "SH1", KO, EN)) == (NOTES, [])
    assert cs.staging(None, d, "SH1", LATE) == (None, [])
    opened = NOTES.replace("ajar (open only a narrow gap)", "closed")
    text, changed = cs.staging(opened, doc(shot(entry="미라가 철문을 밀어 열며 도윤을 본다. 손전등을 들고 있다.")), "SH1", {"people": [], "items": []})
    assert changed == ["door"] and "Steel Door is being opened when the clip opens." in text


def test_two_held_things_lose_only_the_one():
    line = "In frame: Mira on the left, holding a red umbrella and an old flashlight."
    d = doc(shot(acting=TAKES_OUT), holding="an old flashlight")
    text, _ = cs.staging("STAGING (keep exactly):\n" + line, d, "SH1", cs.later(d, "SH1", KO, EN))
    assert "holding a red umbrella." in text
    first = line.replace("a red umbrella and an old flashlight", "an old flashlight and a red umbrella")
    assert "holding a red umbrella." in cs.staging("STAGING (keep exactly):\n" + first, d, "SH1", cs.later(d, "SH1", KO, EN))[0]


# --- the story ---------------------------------------------------------------------------------------------------------


def test_the_story_is_the_approved_words_in_their_order():
    one = shot(acting=[("P1", "B1", "미라가 문을 당긴다."), ("P2", "B1", "발을 밀어 넣는다."), ("P1", "B2", "뒤로 물러선다.")])
    d = {**doc(one), "reading": {"must_land": [{"beat_id": "B1", "effect": "숨이 막히는 순간"}]}}
    text = cs.block(d, "SH1", KO, EN, "- Just before: x")
    lines = text.split("\n")
    assert lines[0] == cs.TITLE and lines[1] == "- Names: 미라 is Mira." and lines[2] == "- Just before: x"
    assert lines[3:8] == ["- The clip opens on: “철문이 빠르게 닫혀 오고 있다.”", "- Then Mira: “미라가 문을 당긴다.”",
                          "- At the same moment Doyun: “발을 밀어 넣는다.”", "- Then Mira: “뒤로 물러선다.”",
                          "- The clip ends on: “철문이 멈춰 있다.”"]
    assert "쿵 하는 소리." in text and "make none" in text and "숨이 막히는 순간" in text
    assert "depends on" not in cs.block(doc(one), "SH1", KO, EN)  # no reading: no key moment is claimed


def test_a_shot_without_words_has_no_story():
    assert cs.block(doc(shot(entry=" ")), "SH1", KO, EN) is None and cs.block(None, "SH1", KO, EN) is None


def test_the_first_frame_sentence_stays_first():
    assert cs.with_story("OPEN.\n\nretold", "STORY", "OPEN.") == f"OPEN.\n\nSTORY\n\n{cs.IN_ENGLISH}\nretold"
    assert cs.with_story("retold", "STORY") == f"STORY\n\n{cs.IN_ENGLISH}\nretold"


def test_the_retelling_names_no_picture_the_clip_is_not_sent():
    assert "Continuing the first frame, Mira waits." in cs.with_story("Continuing the approved keyframe image 3, Mira waits.", "STORY", "Start.")
    assert "From the approved keyframe, Mira" in cs.with_story("From the approved keyframe (image 12), Mira waits.", "STORY")


def test_only_a_shot_of_a_person_who_is_not_there_yet_loses_the_part_of_them_line():
    assert "nobody_yet" in rc3_frame_prompt.compile_frame.__kwdefaults__
    assert rc3_frame_prompt.compile_frame.__kwdefaults__["nobody_yet"] is False


# --- 06 ----------------------------------------------------------------------------------------------------------------


def test_06_gets_its_block_last_in_both_languages():
    base = video_request_template(True, False)
    made = prompts.video_request(base)
    assert made.render() == base.render() + "\n\n" + prompts.RC4_CLIP_STORY_RULES
    assert made.content_hash != base.content_hash and prompts.video_request(base) is made
    sent = english_siblings([made])[made.id]  # what ``rc3_calls.stage_template`` sends an English project
    assert prompts.RC4_CLIP_STORY_RULES in sent.render() and made.id not in ENGLISH_TEMPLATES


@pytest.mark.asyncio
async def test_the_video_request_sends_the_block_and_the_key_moments_only_with_the_switch(monkeypatch):
    for on in (False, True):
        env = vt.env.__wrapped__(monkeypatch)
        monkeypatch.setattr(request_handler.settings, "rc4_story_in_clips_enabled", on)
        beat = env.runs.direction["direction"]["shots"][0]["primary_beat_ids"][0]
        env.runs.direction["reading"] = {"must_land": [{"beat_id": beat, "effect": "relief"}]}
        assert (await vt._process(env, [vt.generation_reply()]))["plan_status"] == "ready"
        sent = str(env.provider.calls[0])
        assert (prompts.RC4_CLIP_STORY_RULES.split("\n")[0] in sent) is on and ("relief" in sent) is on
        assert ("visual_instruction" in sent) is not on


def test_06_is_not_given_another_model_s_words_for_a_shot_that_has_the_approved_ones():
    board = {"frames": [{"shot_id": "SH1", "asset_ids": ["CHAR:P1"], "start_state": "Mira holds a torch.", "visual_instruction": "Show it."},
                        {"shot_id": "SH9", "asset_ids": [], "start_state": "kept", "visual_instruction": "kept"}]}
    told = cs.own_words_only(board, doc(shot()))
    assert told["frames"] == [{"shot_id": "SH1", "asset_ids": ["CHAR:P1"]}, board["frames"][1]]
    assert board["frames"][0]["start_state"] == "Mira holds a torch."  # the stored storyboard is not touched


def _fact(*holding, during=()):
    who = [{"ref": "P1", "name": "Mira", "where": "inside", "holding": list(holding)}, {"ref": "P2", "name": "Doyun", "where": "outside", "holding": []}]
    return {"shot_id": "SH1", "start_frame": {"in_frame": who, "partly_in_frame": [], "not_in_frame": [], "doors": []},
            "during_shot_after_start_frame": list(during)}


def test_the_facts_06_gets_follow_the_approved_words():
    late = cs.facts_as_approved([_fact(during=["Doyun keeps the door from closing."])], doc(shot(acting=IN_LATER)), KO)[0]
    assert [w["ref"] for w in late["start_frame"]["in_frame"]] == ["P1"]
    assert late["start_frame"]["not_in_frame"] == [{"ref": "P2", "name": "Doyun", "where": "outside"}]
    assert late["during_shot_after_start_frame"] == [
        "Doyun comes into the picture; no part of them is in the first frame.", "Doyun keeps the door from closing."]
    for words, taken in ((shot(acting=TAKES_OUT, asset_ids=["ITEM:X1"]), True), (shot(), False)):  # taken out later; not known to the words
        got = cs.facts_as_approved([_fact("old torch (dented)", "a key")], doc(words, holding="old torch"), KO)[0]
        assert got["start_frame"]["in_frame"][0]["holding"] == ["a key"]
        assert got["during_shot_after_start_frame"] == (
            ["Old torch is taken out; it is in nobody's hand in the first frame."] if taken else [])
    same = _fact("old torch")
    held = shot(entry="미라가 손전등을 들고 서 있다.", asset_ids=["ITEM:X1"])
    assert cs.facts_as_approved([same], doc(held, holding="old torch"), KO) == [same]


def test_the_check_does_not_ask_for_what_the_words_do_not_know():
    asked = [{"kind": k, "question": q} for k, q in (
        ("holding", "At the end of the clip, is Mira holding old torch?"), ("holding", "Is Mira holding old torches?"),
        ("cast", "Is Mira visible in the clip?"))]
    assert cs.asked_as_approved(asked, doc(shot(), holding="old torch"), "SH1") == asked[1:]
    taken = doc(shot(acting=TAKES_OUT, asset_ids=["ITEM:X1"]), holding="old torch")  # at the end it is in her hand
    assert cs.asked_as_approved(asked, taken, "SH1") == asked


def test_a_clip_that_speaks_is_not_asked_for_closed_mouths_and_what_is_said_is_no_lettering():
    asked = [{"kind": "mouth", "question": "Does anyone's mouth move as if speaking?"},
             {"kind": "mouth", "question": "Does Mira's mouth move as if speaking?"}, {"kind": "text", "question": "Does any text appear?"}]
    assert cs.asked_as_approved(asked, doc(shot()), "SH1") == asked
    one, text = cs.asked_as_approved(asked, doc(shot()), "SH1", spoken=True)
    assert one == asked[1] and text["question"] == "Does any text appear? Words that are only spoken are not lettering."


# --- how a door moves --------------------------------------------------------------------------------------------------


def _place(look="steel door", hinge=(2.0, 0.0), into="ward", **more):
    """A ward and the hall before it, joined by one door in the ward's south wall."""
    def room(key, y0, y1):
        return {"roomId": key, "label": key, "height": 2.5, "polygon": [[0, y0], [5, y0], [5, y1], [0, y1]]}
    return {"rooms": [room("ward", 0, 4), room("hall", -2, 0)], "openings": [{
        "openingId": "O1", "kind": "door", "label": "Ward Door", "rooms": ["ward", "hall"], "span": [[1.0, 0.0], [2.0, 0.0]],
        "height": 2.1, "hinge": list(hinge), "swingInto": into, "look": look, **more}]}


INSIDE = {"room": "ward", "x": 1.5, "y": 3.0, "z": 1.5, "yaw": 180.0, "hfov": 60.0, "pitch": 0.0}  # looks at the door, out
OUTSIDE = {**INSIDE, "room": "hall", "y": -1.8, "yaw": 0.0}


def _moves(one, *, door="open", event=None, after=None, record=None, camera=None):
    d = doc(one, door=door, shots=tuple(s["shot_id"] for s in (one if isinstance(one, list) else [one])))
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    for e in scene["shots"][0]["events"]:
        e.clear()
    scene["shots"][0]["events"] = [event] if event else []
    oid = scene["entry"]["openings"][0]["opening_id"]
    if event:
        event["target"] = oid
    if record:
        record["openings"][0]["openingId"] = oid
    return cs.doors_move(d, "SH1", after, record, camera)


def _does(verb, **more):
    return {"verb": verb, "actor": "P1", "target": "", "source_refs": ["P1"], **more}


@pytest.mark.parametrize("hinge,into,camera,edge,side", [
    ((2.0, 0.0), "ward", INSIDE, "left", "toward the camera"), ((2.0, 0.0), "ward", OUTSIDE, "right", "away from the camera"),
    ((1.0, 0.0), "ward", INSIDE, "right", "toward the camera"), ((1.0, 0.0), "hall", INSIDE, "right", "away from the camera"),
    ((1.0, 0.0), "hall", OUTSIDE, "left", "toward the camera")])
def test_a_door_that_moves_hangs_where_its_place_says_seen_from_this_camera(hinge, into, camera, edge, side):
    line, way = _moves(shot(entry="She waits."), event=_does("close"), record=_place(hinge=hinge, into=into), camera=camera)
    assert f"hangs on its {edge} edge" in line and f"opens {side}" in line and "never swings through the frame" in line
    assert "never fully shut" not in line  # it is closed in this shot
    assert cs.ONE_WAY in way and "it only closes" in way


@pytest.mark.parametrize("look,label", [("sliding glass door", "Ward Door"), ("흰 미닫이", "Ward Door"), ("", "Elevator Door")])
def test_a_door_that_slides_is_told_of_no_hinge(look, label):
    solid, way = _moves(shot(entry="She waits."), event=_does("close"), record=_place(look, label=label), camera=INSIDE)
    assert "hangs" not in solid + way and cs.ONE_WAY in way and solid.endswith(f": {cs.SOLID_DOOR}.")


def test_a_door_at_rest_is_not_spoken_of():
    assert _moves(shot(entry="She waits."), record=_place(), camera=INSIDE) == []
    assert _moves(shot(entry="문 앞에 서 있다."), door="closed") == []


@pytest.mark.parametrize("next_opens,open_still", [
    ("The door is swinging shut.", True), ("문이 빠르게 닫혀 오고 있다.", True), ("She stands in the dark hall.", False)])
def test_a_door_still_closing_as_the_next_shot_opens_is_never_shut_in_this_one(next_opens, open_still):
    one = [shot(entry="She waits."), shot("SH2", entry=next_opens)]
    said = _moves(one, event=_does("close"), after="SH2", record=_place(), camera=INSIDE)
    assert ("a gap is open from the first picture to the last" in said[0]) is open_still
    assert "never fully shut" not in str(_moves(one, event=_does("close"), record=_place(), camera=INSIDE))  # nothing goes on from it


def test_a_door_seen_closing_that_staging_leaves_ajar_is_never_shut():
    line, way = _moves(shot(entry="철문이 빠르게 닫혀 오고 있다."), door="ajar")
    assert "it only closes" in way
    assert line.endswith(f"it is never fully shut in this clip: a gap is open from the first picture to the last; {cs.SOLID_DOOR}.")


@pytest.mark.parametrize("acting,event,way", [
    ([("P1", "B1", "문을 밀어 연다.")], _does("open"), "opens"),
    ([("P1", "B1", "She pulls the door.")], _does("close"), "closes"),
    ([("P1", "B1", "문을 활짝 열고 밖을 살핀 뒤 다시 닫는다.")], _does("close"), None),  # it has to do both
    ([("P1", "B1", "Opens the door, looks out and shuts it.")], _does("close"), None),
])
def test_a_door_is_told_to_move_one_way_unless_the_words_move_it_both(acting, event, way):
    lines = _moves(shot(entry="She waits.", acting=acting), event=event, door="ajar" if event["verb"] == "close" else "closed")
    said = [x for x in lines if cs.ONE_WAY in x]
    assert [f"it only {way}" in x for x in said] == ([True] if way else [])


def test_every_door_that_moves_or_is_stopped_is_solid_and_held_on_its_own_side():
    # Owner review 2026-12-20: a hand reached through a closing door for the inside handle (3-9) and a door swung through a
    # leg (3-5). Said of a door that moves, and only of it.
    line, way = _moves(shot(entry="She waits."), event=_does("close"), record=_place(), camera=INSIDE)
    assert cs.SOLID_DOOR in line and "holds it only on their own side" in cs.SOLID_DOOR and cs.SOLID_DOOR not in way
    # The door closes with no push in the words (3-9: "closes the door from outside"): each side is told how it closes.
    assert "it is closed by pulling it from the hall, and by pushing it from the ward" in line
    opening, _ = _moves(shot(entry="She waits."), event=_does("open"), door="closed", record=_place(), camera=INSIDE)
    assert "is closed by" not in opening and cs.SOLID_DOOR in opening
    assert _moves(shot(entry="She waits."), record=_place(), camera=INSIDE) == []


def test_a_door_that_closes_is_told_which_way_it_is_closed_from_each_side_even_without_a_push():
    record = {"rooms": [{"roomId": "R1", "label": "studio"}, {"roomId": "R2", "label": "corridor"}]}
    door = {"swingInto": "R2", "rooms": ["R1", "R2"]}
    told = "; it is closed by pulling it from the studio, and by pushing it from the corridor"
    assert cs._closed_by(door, record, "He takes the outside handle and closes the door.", closes=True) == told
    assert cs._closed_by(door, record, "He takes the outside handle and closes the door.") == ""
    assert cs._closed_by(door, record, "현관문을 힘껏 밀어 닫는다.") == told


def test_a_door_that_lets_somebody_through_is_not_told_to_move_one_way():
    state = {"characters": {"P1": {"zone": "Z1", "present": True}}}
    assert not cs._passes(state, copy.deepcopy(state))
    assert cs._passes(state, {"characters": {"P1": {"zone": "Z2", "present": True}}})
    assert cs._passes(state, {"characters": {"P1": {"zone": "Z1", "present": False}}})



# --- the clip ----------------------------------------------------------------------------------------------------------


def _clip_env(monkeypatch, on, entry="미라가 골목에 서 있다.", **frame):
    state = _chain_env(monkeypatch, kinds=("establishing", "cut_in", "cut_out"))
    state.runs.direction["direction"] = {"shots": [shot(s, entry=entry, acting=[("P1", "B1", "천천히 돌아선다.")]) for s in SHOTS]}
    state.runs.run["storyPack"] = {"entities": [{"entity_id": "P1", "display_name": "미라"}]}
    state.runs.frames[1].update(frame)
    monkeypatch.setattr(clip_handler.settings, "rc4_story_in_clips_enabled", on)
    return state


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_is_sent_the_words_and_the_retelling_beside_them(monkeypatch):
    state = _clip_env(monkeypatch, True)
    await clip_handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    parts = ["Start exactly from the given first frame", cs.TITLE, "“미라가 골목에 서 있다.”", "Then Mira: “천천히 돌아선다.”",
             cs.IN_ENGLISH, "Prompt SH2.", "STAGING (keep exactly):", cs.WINS]
    assert [sent.index(p) for p in parts] == sorted(sent.index(p) for p in parts)
    clip = state.runs.clips["SH2"]
    assert clip["story"]["putRight"] == [] and clip["story"]["block"] in sent and clip["providerPrompt"] == "Prompt SH2."


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("version,edge", [(3, True), (4, False)])
async def test_the_clip_is_told_how_the_door_of_its_place_moves(monkeypatch, version, edge):
    state = _clip_env(monkeypatch, True, worldModel={"ok": True, "camera": INSIDE, "record": {"placeKey": "BG:L1", "version": 3}})
    scene = next(iter(state.runs.direction["sceneGraphs"].values()))["graph"]["scene"]
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = "open"
    for s in scene["shots"]:
        s["events"] = [_does("close", target=oid)] if s["shot_id"] == "SH2" else []

    async def get_world_record(project_id, key):
        record = _place()
        record["openings"][0]["openingId"] = oid
        return {**record, "placeKey": key, "version": version}

    state.runs.get_world_record = get_world_record
    await clip_handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert ("hangs on its left edge, as the first picture shows it, and opens toward the camera" in sent) is edge
    # A moving door is always said to be solid (its own line, with the edge when the place is the picture's) and to move one way.
    assert len(state.runs.clips["SH2"]["story"]["doors"]) == 2 and cs.SOLID_DOOR in sent
    assert f"{cs.ONE_WAY}: from how far open" in sent


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_off_nothing_of_it_is_sent_or_stored(monkeypatch):
    state = _clip_env(monkeypatch, False)
    await clip_handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert "STORY" not in sent and "미라" not in sent and "story" not in state.runs.clips["SH2"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_that_would_open_on_the_end_of_its_action_is_stopped_before_it_is_paid_for(monkeypatch):
    state = _clip_env(monkeypatch, True, sentPrompt="Only Mira is in the picture.")
    for one in state.runs.direction["direction"]["shots"]:
        one.update(entry_state="철문이 닫혀 오고 있다.", acting=[{"actor_ref": "P1", "beat_id": "B1", "instruction": "골목에서 문틈으로 뛰어든다."}])
    for s in next(iter(state.runs.direction["sceneGraphs"].values()))["graph"]["scene"]["shots"]:
        if s["shot_id"] == "SH1":
            s["in_frame"] = []  # nobody has seen her yet
    await clip_handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH2"]
    assert clip["status"] == "failed" and clip["error"]["code"] == cs.HELD and not state.credits.rows
    assert not any(s.submits for s in clip_tests.FakeSeedance.instances)
    # a redraw that failed leaves its own references beside the older picture: still the older picture
    state.runs.frames[1]["references"] = [{"assetId": "BG:L1"}]
    state.job.status = clip_tests.JobStatus.PENDING
    await clip_handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH2"]["error"]["code"] == cs.HELD and not any(s.submits for s in clip_tests.FakeSeedance.instances)
    state.runs.frames[1][cs.DRAWN_WITHOUT] = {"imageKey": "k-SH2", "people": ["P1"], "items": []}
    state.job.status = clip_tests.JobStatus.PENDING
    await clip_handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH2"]["status"] == "done"


# --- the keyframe ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_new_picture_leaves_it_out_and_says_so(monkeypatch):
    for on in (False, True):
        env = frame_tests.env.__wrapped__(monkeypatch)
        one = shot(acting=[("P1", "B1", "문틈으로 뛰어든다.")])
        env.runs.direction.update({**doc(one, cast=("P1",)), "assets": []})
        env.runs.run = {**(getattr(env.runs, "run", None) or {}), "storyPack": {"entities": [{"entity_id": "P1", "display_name": "미라"}]}}
        monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", True)
        monkeypatch.setattr(frame_handler.settings, "rc4_story_in_clips_enabled", on)
        await frame_handler.process_rc3_frame("frame-1")
        request, _ = env.provider.requests[0]
        assert ("NOT IN THIS PICTURE YET" in request.prompt) is on and ("In frame: Mira" in request.prompt) is not on
        frame = env.runs.frame if hasattr(env.runs, "frame") else {}
        assert (frame.get(cs.DRAWN_WITHOUT) is not None) is on


def test_the_payload_without_the_new_inputs_is_the_same():
    run, direction, plan = {"script": vt.SCRIPT}, {"direction": vt.DIRECTION, "assets": []}, {"jobs": [{"job_id": "J", "shot_ids": ["SH1"]}]}
    args = (run, direction, {}, {"text_policy": {}, "audio_mode": "native"}, plan, True)
    assert rc3_video.video_payload(*args, going_on=None, shot_intent=None) == rc3_video.video_payload(*args)


# --- the sentences an independent review tried (2026-12-19) ----------------------------------------------------------

NOT_IN = [  # nobody comes in here
    "얼굴에 놀란 기색이 나타난다.", "미소가 얼굴에 나타난다.", "열쇠를 자물쇠에 밀어 넣는다.", "손을 주머니에 집어넣는다.", "노트북을 가방에 집어넣는다.",
    "책을 책장에 밀어 넣는다.", "신분증을 들이민다.", "손끝에 힘이 들어온다.", "건물이 들어선 거리를 바라본다.", "말에 끼어든다.", "강물에 뛰어든다.",
    "눈에 들어오는 글자를 읽는다.", "전원이 들어온 화면을 본다.", "창문에서 들어오는 빛을 본다.", "문을 노려본다.", "손을 들어 문을 두드린다.",
    "steps into the light", "appears calm, then smiles", "appears to be listening", "pushes the key into the lock",
    "sticks the note in her pocket", "slides the letter into the envelope", "comes into focus", "runs in place", "bursts into tears",
    "steps in front of the door", "enters the code", "walks in circles", "steps in closer", "a smile appears", "slides her hand between the cushions"]
COMES_IN = [
    "문이 닫히기 직전 발을 문틈으로 밀어 넣는다.", "망설임 없이 구두 신은 한쪽 발을 문틈 바닥으로 정확히 밀어 넣어 버틴다.", "문틈에 구두를 끼워 넣는다.",
    "방 안으로 들어온다.", "천천히 방으로 들어섰다.", "화면 안으로 뛰어든다.", "문가에 나타난다.", "어둠 속에서 모습을 드러낸다.",
    "jams his boot into the gap", "wedges a foot in the door", "enters the room", "walks into the kitchen", "comes through the door",
    "rushes in through the front door", "appears in the doorway"]


def test_only_the_sure_words_bring_somebody_in():
    def late(action):
        one = shot(entry="닫힌 서랍과 낡은 자물쇠.", acting=[("P2", "B1", action)])
        return bool(cs.later(doc(one), "SH1", KO, EN)["people"])
    assert [a for a in NOT_IN if late(a)] == [] and [a for a in COMES_IN if not late(a)] == []


@pytest.mark.parametrize("entry,ko,en", [
    ("Elizabeth sits at the window.", "Elizabeth Bennet", "Elizabeth Bennet"), ("태오가 벽에 기대어 있다.", "강태오", "Kang Taeo"),
    ("강태오가 벽에 기대어 있다.", "강태오 형사", "Detective Kang"), ("떨리는 눈동자가 화면을 가득 채운다.", "강태오", "Kang Taeo"),
    ("Close-up of trembling lips.", "강태오", "Kang Taeo"), ("누군가 문 앞에 서 있다.", "강태오", "Kang Taeo"),
    ("두 명이 마주 서 있다.", "강태오", "Kang Taeo"), ("A soldier waits by the gate.", "강태오", "Kang Taeo")])
def test_an_opening_that_shows_them_under_any_name_is_not_late(entry, ko, en):
    one = shot(entry=entry, acting=[("P2", "B1", "방 안으로 들어온다.")])
    assert cs.later(doc(one), "SH1", {**KO, "P2": ko}, {**EN, "P2": en})["people"] == []


@pytest.mark.parametrize("action,thing,out", [
    ("가방에서 편지를 꺼낸다.", "leather 가방", False), ("She takes a letter out of the bag.", "leather bag", False),
    ("종이컵을 내려놓고 조심스럽게 말을 꺼낸다.", "하얀 종이컵", False), ("takes a sip from the cup", "paper cup", False),
    ("pulls her hand away from the cup", "paper cup", False), ("takes the phone from her", "phone", False),
    ("gets up from the chair", "chair", False), ("오른손으로 가방에서 핸드폰을 재빨리 꺼내 치켜든다.", "핸드폰", True),
    ("주머니에서 열쇠를 꺼냈다.", "낡은 열쇠", True), ("takes a letter out of the bag", "sealed letter", True),
    ("She pulls the phone from her pocket.", "phone", True), ("picks up the old lantern", "lantern", True),
    ("digs a crumpled note out of the drawer", "note", True), ("칼을 뽑아 든다.", "칼날 검은 칼", False)])
def test_only_the_thing_itself_is_taken_out(action, thing, out):
    found = cs.later(doc(shot(entry="빈 골목.", acting=[("P1", "B1", action)]), holding=thing), "SH1", KO, EN)
    assert bool(found["items"]) is out


@pytest.mark.parametrize("entry,shutting", [
    ("미라가 문 앞에 서서 창문이 닫히는 소리를 듣는다.", False), ("미라가 소문을 듣고 닫히는 서랍을 본다.", False), ("신문을 보는 사이 상자가 닫히고 있다.", False),
    ("She stands by the door, closing her umbrella.", False), ("질문에 입이 닫히는 순간.", False), ("문이 반쯤 열린 채 엘리베이터가 닫히고 있다.", False),
    ("The door of the shop, its closing sign.", False), ("The door has just stopped closing.", False), ("문이 닫혀 있다.", False),
    ("현관문 하단이 문틀을 향해 빠르게 닫혀 오고 있다.", True), ("문이 쾅 닫힌다.", True), ("문이 닫혀 온다.", True), ("닫혀 오는 철문.", True), ("닫히는 문 사이로 빛이 샌다.", True),
    ("The door is slowly swinging shut.", True), ("The door swings shut.", True), ("Light through the closing door.", True)])
def test_only_a_door_that_shuts_is_called_shutting(entry, shutting):
    text, changed = cs.staging(NOTES, doc(shot(entry=entry)), "SH1", {"people": [], "items": []})
    assert ("swinging shut" in text) is shutting, changed


def test_the_mark_travels_with_its_picture_through_a_restore():
    mark = cs.drawn_without(LATE, "A")
    frame = {"imageKey": "B", "imageUrl": "b", "prompt": "p", "sentPrompt": "Doyun", cs.DRAWN_WITHOUT: {"imageKey": "B", "people": [], "items": []},
             "history": [rc3_storyboard.history_entry({"imageKey": "A", "imageUrl": "a", "prompt": "p", "sentPrompt": "Doyun; an old flashlight", cs.DRAWN_WITHOUT: mark})]}
    back = {**frame, **rc3_storyboard.restore_frame(frame, "A", frame["history"][0]["prompt"], evidence=True)}
    assert back[cs.DRAWN_WITHOUT] == mark and cs.hold(LATE, back) is None
    plain = {"imageKey": "B", "prompt": "p", "history": [rc3_storyboard.history_entry({"imageKey": "A", "prompt": "p"})]}
    assert cs.DRAWN_WITHOUT not in rc3_storyboard.restore_frame(plain, "A", plain["history"][0]["prompt"])
    assert cs.hold(LATE, {"imageKey": "k", "sentPrompt": "Only Mira.\nNot in frame: Doyun (the yard)."}) is None


def test_a_shoe_in_a_door_still_opens_on_its_picture_and_somebody_who_walks_in_whole_keeps_their_sheet(monkeypatch):
    monkeypatch.setattr(clip_handler.settings, "rc4_story_in_clips_enabled", True)
    d = doc(shot(acting=IN_LATER))
    camera = d["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"][0]["camera"]
    frame = {"imageKey": "k", "references": [{"assetId": "CHAR:P1"}], cs.DRAWN_WITHOUT: cs.drawn_without({**LATE, "items": []}, "k")}
    request = {"startImage": {"imageUrl": "u"}, "references": [{"assetId": "CHAR:P1"}, {"assetId": "CHAR:P2"}]}

    def mode():
        return rc3_video.frame_mode(request, frame, False, clip_handler._only_a_part(d, "SH1", frame))[0]
    assert mode() == rc3_video.OMNI_REFERENCE
    camera.update(size="ECU", toward="back_door")
    assert mode() == rc3_video.FIRST_FRAME
    frame["imageKey"] = "another"
    assert mode() == rc3_video.OMNI_REFERENCE


def test_hands_are_emptied_in_the_picture_request_too():
    assert "holding" not in cs.hands_free(NOTES, ["an old flashlight"]) and cs.hands_free(NOTES, []) == NOTES


def test_the_clip_s_contract_is_compiled_without_whom_its_picture_left_out(monkeypatch):
    from app.core import rc4_fact_gate, rc4_place_names
    from app.services import rc4_render_contract

    class Seen(Exception):
        pass

    seen = []

    def place_ids(direction_doc, shot_id, frame):
        seen.append([i["entity_id"] for i in direction_doc["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"][0]["in_frame"]])
        raise Seen

    monkeypatch.setattr(rc4_place_names, "named", lambda d, rooms: d)
    monkeypatch.setattr(rc4_fact_gate, "_place_ids", place_ids)
    for frame in ({"imageKey": "k"}, {"imageKey": "k", cs.DRAWN_WITHOUT: cs.drawn_without(LATE, "k")}):
        with pytest.raises(Seen):
            rc4_render_contract.compile_now(doc(shot(acting=IN_LATER)), {}, frame, "SH1", built=None, rooms={}, keyframe_fixes=True)
    assert seen == [["P1", "P2"], ["P1"]]


@pytest.mark.asyncio
async def test_a_picture_is_not_drawn_when_the_names_cannot_be_read(monkeypatch):
    env = frame_tests.env.__wrapped__(monkeypatch)
    env.runs.direction.update({**doc(shot(acting=IN_LATER)), "assets": []})
    monkeypatch.setattr(frame_handler.settings, "rc4_story_in_clips_enabled", True)

    async def broken(*a):
        raise RuntimeError("store down")

    monkeypatch.setattr(env.runs, "get_run", broken)
    result = await frame_handler.process_rc3_frame("frame-1")
    assert result["status"] == "failed" and env.provider.requests == []


# --- a thing staging has in nobody's hand yet, and somebody takes out during the shot (shot 3-6, 2026-12-20) ----------


def _phone(entry="문 앞에 미라가 서 있다.", act="재빨리 휴대폰을 꺼내 단단히 움켜쥔다.", name="미라의 핸드폰", listed=True, holding=None):
    d = doc(shot(entry=entry, acting=[("P1", "B1", act)], **({"asset_ids": ["ITEM:X1"]} if listed else {})), holding=holding)
    return {**d, "assets": [{"asset_id": "ITEM:X1", "description": name}]}


@pytest.mark.parametrize("case", [
    {}, {"name": "Mira's phone", "entry": "Mira stands at the door.", "act": "Quickly pulls the phone out of her pocket."},
    {"name": "Mira's phone", "entry": "Mira stands at the door.", "act": "Takes her smartphone out of her bag and grips it."},
    {"name": "낡은 열쇠", "act": "주머니에서 열쇠를 꺼낸다."}])
def test_a_thing_only_taken_out_later_is_said_to_be_in_no_hand(case):
    found = cs.put_away(_phone(**case), "SH1")
    assert [i["id"] for i in found] == ["X1"]
    assert "in a hand" in cs.left_for_later({"people": [], "items": found})


@pytest.mark.parametrize("case", [
    {"entry": "미라가 휴대폰을 쥐고 서 있다."},                 # there already, by another everyday word for it
    {"act": "휴대폰을 바라본다."},                              # nobody takes it out
    {"listed": False}, {"holding": "a phone"}, {"name": ""}])
def test_nothing_is_said_of_a_thing_that_is_there_or_not_of_this_shot(case):
    assert cs.put_away(_phone(**case), "SH1") == []


def test_the_scripts_own_name_is_read_where_the_direction_only_describes_the_thing():
    d = _phone(name="미라가 아침에 알람을 맞추고 신고할 때 쓰는 기기. 색과 기종은 나오지 않는다.")
    assert cs.put_away(d, "SH1") == []
    assert cs.put_away(d, "SH1", {"X1": "미라의 핸드폰"}) == [{"id": "X1", "name": "미라의 핸드폰"}]
    held = {**_phone(holding="a smartphone"), "assets": d["assets"]}
    assert cs.later(held, "SH1", {**KO, "X1": "미라의 핸드폰"}, EN)["items"] == [{"id": "X1", "name": "a smartphone"}]


# --- somebody the shot before just showed is still there (shot 3-5, 2026-12-20) ---------------------------------------


@pytest.mark.parametrize("acting,opens,said,name", [
    (IN_LATER, "철문이 빠르게 닫혀 오고 있다.", KO, "Doyun"),
    ([("P2", "B1", "He jams his boot into the gap.")], "The steel door is swinging shut.", EN, "Doyun")])
def test_who_stood_there_in_the_shot_before_stays_and_only_what_they_do_comes_later(acting, opens, said, name):
    both = doc([shot(), shot("SH2", entry=opens, acting=acting)], shots=("SH1", "SH2"))
    found = cs.later(both, "SH2", said, EN)
    assert found["people"] == [] and [p["name"] for p in found[cs.WAITS]] == [name]
    assert cs.opening_doc(both, "SH2", found) is both  # still in the picture
    line = cs.left_for_later(found)
    assert name in line and "NOT IN THIS PICTURE" not in line and "comes later" in line
    # a picture drawn before without them: the clip still brings them in
    old = {"imageKey": "k", cs.DRAWN_WITHOUT: {"imageKey": "k", "people": ["P2"], "items": []}}
    assert cs.as_drawn(found, old) == {"people": [{"id": "P2", "name": name}], "items": []}
    assert cs.as_drawn(found, {"imageKey": "k"}) is found


def test_who_the_shot_before_did_not_show_or_who_went_elsewhere_since_still_comes_in():
    unseen = doc([shot(), shot("SH2", acting=IN_LATER)], shots=("SH1", "SH2"))
    shots = unseen["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"]
    shots[0]["in_frame"] = [i for i in shots[0]["in_frame"] if i["entity_id"] != "P2"]
    assert [p["id"] for p in cs.later(unseen, "SH2", KO, EN)["people"]] == ["P2"]
    assert [p["id"] for p in cs.later(doc(shot(acting=IN_LATER)), "SH1", KO, EN)["people"]] == ["P2"]  # the first shot


# --- a thing of the next scene (shot 1-4, 2026-12-20) -------------------------------------------------------------------


@pytest.mark.parametrize("name,silent,tells", [
    ("미라의 휴대폰", "미라가 풀밭을 본다.", "미라가 전화기를 본다."), ("Mira's phone", "Mira looks at the meadow.", "Mira checks her phone.")])
def test_a_listed_thing_nobody_has_and_no_word_names_sends_no_picture(name, silent, tells):
    def made(entry):
        one = shot(entry=entry)
        one["asset_ids"] = ["CHAR:P1", "ITEM:I_PHONE"]
        return {**doc(one), "assets": [{"asset_id": "ITEM:I_PHONE", "description": name}]}

    said = {"P1": "미라", "I_PHONE": name}
    assert cs.not_there(made(silent), "SH1", {"props": []}, said) == {"ITEM:I_PHONE"}
    assert cs.not_there(made(tells), "SH1", {"props": []}, said) == set()
    assert cs.not_there(made(silent), "SH1", {"props": [{"entityId": "I_PHONE"}]}, said) == set()  # somebody has it
    assert cs.not_there(made(silent), "SH1", {"props": []}, {}) == set()  # what it is called is not known: kept


# --- a hand that reaches into what its owner sees (shot 1-4, 2026-12-20) ------------------------------------------------


@pytest.mark.parametrize("opens,does,moves,name", [
    ("골목에 아무도 없다.", "얼굴과 몸은 나오지 않고 오른손만 화면 아래쪽에서 들어온다.", "천천히 걸어 나온다.", "Doyun"),
    ("The alley is empty.", "Only his right hand comes into the frame from the lower edge.", "He walks out slowly.", "Doyun")])
def test_the_hand_of_who_watches_comes_in_only_during_the_clip_and_is_dressed_as_they_are(monkeypatch, opens, does, moves, name):
    def made(act):
        one = doc(shot(entry=opens, acting=[("P2", "B1", act)]))
        for s in one["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"]:
            s["in_frame"] = [i for i in s["in_frame"] if i["entity_id"] != "P2"]
        return one

    line = cs.reaching(made(does), "SH1", EN)
    assert name in line and "NOT IN THIS PICTURE YET" in line
    (found,) = cs.eyes_of(made(does), "SH1", EN)
    told = cs.block(made(does), "SH1", KO, EN)
    assert f"{name} is not in the picture: the camera stands where" in told and f"are {name}'s" in told
    assert not found["wears"] or found["wears"] in told
    assert cs.reaching(made(moves), "SH1", EN) is None and "is not in the picture" not in cs.block(made(moves), "SH1", KO, EN)
    # 2026-12-20: whoever is the clip's camera needs no sheet, so the clip opens on its approved picture; somebody who walks
    # in still needs theirs.
    monkeypatch.setattr(clip_handler.settings, "rc4_story_in_clips_enabled", True)
    assert clip_handler._needs_no_sheet(made(does), "SH1", {}) == {"CHAR:P2"} and clip_handler._needs_no_sheet(made(moves), "SH1", {}) == set()
    request = {"startImage": {"imageUrl": "u"}, "references": [{"assetId": "CHAR:P2"}]}
    assert rc3_video.frame_mode(request, {}, False, clip_handler._needs_no_sheet(made(does), "SH1", {}))[0] == "first_frame"


@pytest.mark.parametrize("words,said", [("현관문을 힘껏 밀어 닫으려 한다.", True), ("She pushes the front door shut.", True),
                                        ("문을 밀어 연다.", False), ("She closes the door.", False)])
def test_a_door_that_opens_out_is_pulled_shut_from_the_room(words, said):
    record = {"rooms": [{"roomId": "r", "label": "Studio"}, {"roomId": "c", "label": "Corridor"}]}
    told = cs._closed_by({"rooms": ["r", "c"], "swingInto": "c"}, record, words)
    assert told == ("; it is closed by pulling it from the Studio, and by pushing it from the Corridor" if said else "")
    assert cs._closed_by({"rooms": ["r", "c"]}, record, words) == ""


@pytest.mark.parametrize("name,now,then", [("나린", "Narin", "Young Narin"), ("Emma", "Emma Reed", "Young Emma")])
def test_a_name_two_people_share_is_not_given_to_one_of_them(name, now, then):
    assert cs.called([(name, now), (name, then), ("X", "Y"), (name, now)]) == [
        f"{name} is {now} or {then}, whichever of them the words speak of", "X is Y"]


def test_the_place_line_is_the_same_with_and_without_the_place_record():
    assert cs.STAYS.startswith("PLACE (the walls, floor") and cs.STAYS.endswith(").")


@pytest.mark.parametrize("opens,does,ends,camera,holds", [
    ("현관 바닥 높이에서 본 문 하단과 문턱. 운동화가 물러난다.", "오른발을 문틈으로 밀어 넣는다.", "구두 발등에 문이 걸려 멈춘다.", "낮은 위치에 고정한다.", True),
    ("현관 바닥 높이에서 본 문 하단과 문턱. 운동화가 물러난다.", "오른발을 문틈으로 밀어 넣는다.", "놀란 얼굴이 드러난다.", "위로 올라간다.", False),
    ("The floor at the door, seen from floor level. Her sneakers step back.", "He pushes his foot into the gap.", "The door rests on his shoe.", "Fixed.", True),
    ("The floor at the door, seen from floor level. Her sneakers step back.", "He pushes his foot into the gap.", "The door rests on his shoe.",
     "It tilts up to her face.", False)])
def test_a_clip_of_a_detail_holds_to_it_and_is_told_of_no_face(opens, does, ends, camera, holds):
    """2026-12-20: a clip of two pairs of shoes cut to the faces above them halfway."""
    d = doc(shot(entry=opens, exit_state=ends, acting=[("P2", "B1", does)]))
    d["direction"]["shots"][0]["camera_movement"] = camera
    spec = {"framing": {"detail": True}}
    assert cs.stays_on_a_detail(d, "SH1", spec) is holds and not cs.stays_on_a_detail(d, "SH1", {"framing": {"size": "MS"}})
    told = cs.block(d, "SH1", KO, EN, "- Just before: her face.", close_up=holds)
    assert (cs.CLOSE_UP in told) is holds and ("her face." in told) is not holds
    look = cs.look_on_a_detail("LOOK:\nMina: female; eyes brown\nwearing a red cardigan, blue jeans, and white sneakers.", d, "SH1")
    assert look == "LOOK:\nMina: wearing blue jeans, white sneakers."


def test_such_a_clip_is_not_asked_to_keep_faces_or_a_bag_on_a_shoulder():
    said = cs.shows_only_that(f"{rc3_binding.FIRST_FRAME_LINE}\nIn frame: Mina at screen left, standing, facing the door, wearing a school bag worn on her shoulder.\n"
                              "In frame: Jun, holding a key.")
    assert "face," not in said and "bag" not in said and "facing the door.\nIn frame: Jun, holding a key." in said


@pytest.mark.parametrize("does", ["얼굴과 몸은 나오지 않고 오른손만 화면 아래쪽에서 뻗어 들어온다.", "Only his right hand comes into the frame from the lower edge."])
def test_whoever_is_the_camera_gives_no_expression(does):
    d = doc(shot(entry="The alley is empty.", acting=[("P2", "B1", does)]))
    for s in d["sceneGraphs"]["SC1"]["graph"]["scene"]["shots"]:
        s["in_frame"] = [i for i in s["in_frame"] if i["entity_id"] != "P2"]
    name = EN["P2"]
    assert cs.only_faces_seen(f"PERFORMANCE:\nMina: calm.\n{name}: shock; looking at Mina.", d, "SH1", EN) == "PERFORMANCE:\nMina: calm."


def test_a_door_that_is_stopped_closes_no_further_than_the_last_picture():
    from app.core import rc4_end_picture as ep
    nobody = {"people": [], "items": []}
    assert ep.NO_FURTHER in ep.last_frame_line(nobody, True) and ep.NO_FURTHER not in ep.last_frame_line(nobody)


@pytest.mark.parametrize("start, words, found", [
    ({"holder": "P1", "carry": "pocket"}, "주머니에서 휴대폰을 꺼내 움켜쥔다.", True),
    ({"holder": "P1", "carry": "hand", "contained_in": "X9"}, "She pulls the phone from her bag.", True),
    ({"holder": "P1", "carry": "hand"}, "주머니에서 휴대폰을 꺼내 움켜쥔다.", False),  # staging has it in the hand already: ``later``
    ({"holder": None, "carry": None}, "picks up the phone", False),  # it lies there, in the picture
    ({"holder": "P1", "carry": "pocket"}, "문에서 손을 뗀다.", False),  # the words do not take it out
])
def test_a_thing_kept_out_of_sight_is_found_when_the_words_bring_it_out(monkeypatch, start, words, found):
    """2026-12-20, shot 3-6: staging had the phone in her pocket, rightly, so the clip got no picture of it."""
    thing = {"description": "Mira's smartphone kept in her pocket", "holder": "P1", "carry": "hand"}
    monkeypatch.setattr(cs.sg, "walk", lambda graph: ([{"props": {"X1": {**thing, **start}}}, {"props": {"X1": thing}}], []))
    d = doc(shot(entry="문 앞에 서 있다.", acting=[("P1", "B1", words)]))
    assert cs.brought_out(d, "SH1", {"X1": "미라의 핸드폰"}) == ([{"id": "X1", "name": "Mira's smartphone"}] if found else [])


def test_who_lies_sits_up_and_who_stands_sits_down():
    """2026-12-20, shot 2-1: who lay in bed was told to sit down."""
    d, none = doc(shot(entry="침대에 누워 있다.")), {"people": [], "items": []}
    text = "In frame: Mira in the center, {}, facing up.\nIn this shot: Mira sits down."
    assert "Mira sits up." in cs.staging(text.format("lying"), d, "SH1", none)[0]
    assert "Mira sits down." in cs.staging(text.format("standing"), d, "SH1", none)[0]


# --- door facts for the short video text (rc4_compact_prompt) ----------------------------------------------------------


def _facts(one, *, door="open", event=None, record=None, camera=None):
    d = doc(one, door=door, shots=("SH1",))
    scene = next(iter(d["sceneGraphs"].values()))["graph"]["scene"]
    scene["shots"][0]["events"] = [event] if event else []
    oid = scene["entry"]["openings"][0]["opening_id"]
    if event:
        event["target"] = oid
    if record:
        record["openings"][0]["openingId"] = oid
    return cs.door_facts(d, "SH1", record, camera)


def test_every_door_of_the_shot_is_told_with_the_look_and_size_of_its_place():
    """3-3/3-4, 2026-12-20: told of a door by name only, the video model drew a wooden one four times too wide."""
    (still,) = _facts(shot(entry="She waits."), record=_place(), camera=OUTSIDE)
    assert {k: still[k] for k in ("name", "look", "width", "height", "edge", "opens", "way", "gap", "only", "rooms")} == {
        "name": "Ward Door", "look": "steel door", "width": 1.0, "height": 2.1, "edge": "right",
        "opens": "away from the camera", "way": None, "gap": False, "only": True, "rooms": ["ward", "hall"]}
    assert still["movedBy"] == "" and still["state"] == "open"


def test_a_door_that_closes_says_which_way_and_how_it_is_moved_from_each_side():
    (shut,) = _facts(shot(entry="She waits."), event=_does("close"), record=_place(into="hall"), camera=INSIDE)
    assert shut["way"] == "closes" and shut["edge"] == "left" and shut["opens"] == "away from the camera"
    assert shut["movedBy"] == "pulling it from the ward, and by pushing it from the hall"


def test_a_sliding_door_has_no_hinge_and_a_door_is_one_of_several():
    record = _place(look="sliding glass door")
    record["openings"].append({**record["openings"][0], "openingId": "O2", "look": "steel door", "span": [[3.0, 0.0], [4.0, 0.0]]})
    (glass,) = _facts(shot(entry="She waits."), record=record, camera=INSIDE)
    assert glass["slides"] and glass["edge"] is None and glass["opens"] is None and glass["only"] is False


def test_no_place_tells_no_door_and_no_camera_tells_it_without_its_hinges():
    """3-2, 2026-12-20: a place approved again after its picture still says what its door looks like and how big it is."""
    assert _facts(shot(entry="She waits."), record=None, camera=INSIDE) == []
    record = _place()
    record["openings"].append({**record["openings"][0], "openingId": "O2", "rooms": ["hall", "yard"]})
    (blind,) = _facts(shot(entry="She waits."), record=record, camera=None)
    assert (blind["look"], blind["width"], blind["edge"], blind["opens"], blind["only"]) == ("steel door", 1.0, None, None, False)
    (seen,) = _facts(shot(entry="She waits."), record=record, camera=INSIDE)
    assert seen["only"] is False and seen["edge"] == "left"
    (alone,) = _facts(shot(entry="She waits."), record={**record, "openings": record["openings"][:1]}, camera=None)
    assert alone["only"] is True


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_short_text_replaces_the_long_one_only_with_its_switch_and_the_long_one_is_kept(monkeypatch, on):
    """Seedance research 2026-12-20 (rc4_compact_prompt_enabled): the same facts, short, in English, with the door of the place."""
    state = _clip_env(monkeypatch, True, worldModel={"ok": True, "camera": INSIDE, "record": {"placeKey": "BG:L1", "version": 3}})
    monkeypatch.setattr(clip_handler.settings, "rc4_compact_prompt_enabled", on)
    scene = next(iter(state.runs.direction["sceneGraphs"].values()))["graph"]["scene"]
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = "open"
    for s in scene["shots"]:
        s["events"] = [_does("close", target=oid)] if s["shot_id"] == "SH2" else []

    async def get_world_record(project_id, key):
        record = _place()
        record["openings"][0]["openingId"] = oid
        return {**record, "placeKey": key, "version": 3}

    state.runs.get_world_record = get_world_record
    await clip_handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    clip = state.runs.clips["SH2"]
    if not on:
        assert cs.TITLE in sent and "longPrompt" not in clip and "promptVersion" not in clip
        return
    assert cs.TITLE not in sent and "미라" not in sent and "STAGING" not in sent and sent.startswith("Start exactly from the first frame.")
    assert "\nPrompt SH2.\n" in sent and "The Ward Door is a single steel door, about 1.0 m wide and 2.10 m tall" in sent
    assert "It closes only while a hand seen in the picture moves it by its handle" in sent and "hinged on its left edge" in sent
    assert clip["sentPrompt"] == sent and cs.TITLE in clip["longPrompt"] and clip["promptVersion"] == "rc4.compact.v1"
    assert len(sent) < len(clip["longPrompt"])


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_short_text_whose_place_was_approved_again_still_says_its_door_without_its_hinges(monkeypatch):
    state = _clip_env(monkeypatch, True, worldModel={"ok": True, "camera": INSIDE, "record": {"placeKey": "BG:L1", "version": 2}})
    monkeypatch.setattr(clip_handler.settings, "rc4_compact_prompt_enabled", True)
    scene = next(iter(state.runs.direction["sceneGraphs"].values()))["graph"]["scene"]
    oid = scene["entry"]["openings"][0]["opening_id"]
    scene["entry"]["openings"][0]["state"] = "open"
    asked = []

    async def get_world_record(project_id, key):
        asked.append(key)
        record = _place()
        record["openings"][0]["openingId"] = oid
        return {**record, "placeKey": key, "version": 3}

    state.runs.get_world_record = get_world_record
    await clip_handler.process_rc3_clip("clip-SH2")
    sent = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert "The Ward Door is a single steel door, about 1.0 m wide and 2.10 m tall" in sent and "hinged on" not in sent
    assert "Place:" not in sent and asked == ["BG:L1", "BG:L1"]
