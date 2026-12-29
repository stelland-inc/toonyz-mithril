"""The request says beside each person, thing and room which of its pictures shows it (``rc3_input_images``)."""

import asyncio
import copy
import re

import pytest

from app.core import rc3_frame_prompt as fp
from app.core import rc3_input_images as ii
from app.core import rc4_clip_story
from app.providers.image import openai
from app.workers.handlers import rc3_frame_generation as handler
from tests import test_rc3_frame_prompt as frame
from tests import test_rc3_place_plan_requests as rooms
from tests.test_rc3_place_plan import HALL, HOME
from tests.test_rc4_approved_picture import (  # noqa: F401 - the fixture
    PLANNED,
    approved_doc,
    draw,
    readers,
)

RECORD = {"placeKey": "L_POOL", "rooms": [{"roomId": "POOL", "label": "Pool Hall"}, {"roomId": "PUMP", "label": "Pump Room"}],
          "objects": [{"objectId": "boat", "label": "small boat", "room": "POOL"}, {"objectId": "b1", "label": "bench"}, {"objectId": "b2", "label": "bench"}],
          "openings": [{"openingId": "D", "label": "pump room door"}],
          "pictures": [{"pictureId": "pool_n", "room": "POOL"}, {"pictureId": "pump_n", "room": "PUMP", "assetId": "BG:PUMP_SHEET"}]}
REFERENCES = [{"assetId": "CHAR:C_H", "role": "sheet"}, {"assetId": "CHAR:C_H", "role": "sheet", "crop": "face"}, {"assetId": "ITEM:lamp", "role": "sheet"},
              {"assetId": "WORLD:L_POOL:pool_n", "role": "background"}, {"assetId": "WORLD:L_POOL:guide", "role": "background", "world": "guide"},
              {"assetId": "BG:PUMP_SHEET", "role": "background"}, {"assetId": "WORLD:L_POOL:D", "role": "background", "world": "crop"},
              {"assetId": "WORLD:L_POOL:b1", "role": "background", "world": "crop"}, {"assetId": "BG:ELSEWHERE", "role": "background"}]
SPEC = {"visibleCast": [{"entityId": "C_H", "name": "Haskett"}, {"entityId": "C_P", "name": "Priya"}],
        "props": [{"entityId": "lamp", "description": "iron lamp"}, {"entityId": "key", "description": "key"}]}
PLAN = {"camera": {"room": "POOL"}}


def test_each_picture_is_known_by_the_number_it_is_sent_with():
    found = ii.numbers(REFERENCES, RECORD, first=2)
    assert found["assets"] == {"CHAR:C_H": [2, 3], "ITEM:lamp": [4]} and found["guide"] == [6]
    assert found["rooms"] == {"POOL": [5], "PUMP": [7]}, "a place nobody knows the room of is given to none"
    assert found["things"] == {"D": [8], "b1": [9]}
    assert ii.numbers([{"assetId": "BG:L_POOL", "role": "background"}], {**RECORD, "rooms": RECORD["rooms"][:1]})["rooms"] == {"POOL": [1]}, "the place's one room"
    assert ii.numbers([{"assetId": "BG:L_POOL", "role": "background"}], {**RECORD, "placeKey": "BG:L_POOL", "rooms": RECORD["rooms"][:1]})["rooms"] == {"POOL": [1]}
    assert ii.numbers([{"assetId": "BG:L_POOL", "role": "background"}], RECORD)["rooms"] == {}, "which of its two rooms nobody knows"
    both = {**RECORD, "pictures": [{"pictureId": "a", "room": "POOL", "assetId": "BG:X"}, {"pictureId": "b", "room": "PUMP", "assetId": "BG:X"}]}
    assert ii.numbers([{"assetId": "BG:X", "role": "background"}], both)["rooms"] == {}


def test_the_room_pictures_the_app_draws_have_a_colon_in_their_ids():
    record = {**rooms.record(), "madeBy": ii.wm.PLANNED}
    record["pictures"] = [rooms.picture(record, HOME, "in"), rooms.picture(record, HALL, "in")]
    references = asyncio.run(rooms.looks(record, rooms.door_shot(record, "CE", "entry", "entry")))
    names = {r["roomId"]: r["label"] for r in record["rooms"]}
    found = ii.numbers(references, record)["rooms"]
    assert set(found) == {HOME, HALL}, [r["assetId"] for r in references]
    assert all(names[room].lower() in references[n - 1]["name"].lower() for room, (n,) in found.items())


@pytest.fixture
def cited(monkeypatch):
    monkeypatch.setattr(ii.wm, "in_doorway", lambda *_a: None)
    return lambda text, spec=SPEC, **more: ii.cite(text, ii.numbers(REFERENCES, RECORD, **more), spec=spec, record=RECORD, plan=PLAN)


@pytest.mark.parametrize(("said", "now"), [
    ("- Haskett, on the left. Look: grey.", "- Haskett (input images 1 and 2), on the left. Look: grey."),
    ("- Haskett. Look: grey.", "- Haskett (input images 1 and 2). Look: grey."),
    ("- Priya, on the left.", None),  # no picture of her is sent
    ("- Haskett is about 0.8 m from Priya.", None),
    ("- Priya, on the left. In hand: key, iron lamp. Standing.", "- Priya, on the left. In hand: key, iron lamp (input image 3). Standing."),
    ("- Priya, on the left. In hand: iron lamp stand.", None),
    (f"PLACE: The Pool Hall (white tiles). {fp.FIXED_PLACE}", f"PLACE: The Pool Hall (white tiles) (input image 4). {fp.FIXED_PLACE}"),
    ("- Through the pump room door, and only there, part of Pump Room shows: a rack.",
     "- Through the pump room door, and only there, part of Pump Room (input image 6) shows: a rack."),
    ("- pump room door, in the middle, open.", "- pump room door (input image 7), in the middle, open."),
    ("- bench, on the left.", None),  # two are called so
    (f"{fp.NOT_DRAWN}rack.", "- In the room's picture (input images 4 and 6) but out of sight from here, so not drawn: rack."),
    ("- small boat, on the right. Now, whatever its picture or the room's shows: loose.",
     "- small boat, on the right. Now, whatever its picture or the room's (input images 4 and 6) shows: loose."),
    ("The iron lamp, where it shows. Now, whatever its picture or the room's shows: out.",
     "The iron lamp, where it shows. Now, whatever its picture (input image 3) or the room's (input images 4 and 6) shows: out."),
    ("where they stand from this text and the layout guide.", "where they stand from this text and the layout guide (input image 5)."),
    ("“He whispers “go”. Then the room's picture shows it, and the layout guide.”", None),
    ("“\n- Haskett, on the left. and the layout guide.”", None),  # the approved words are nobody's to change
])
def test_the_number_stands_beside_what_the_picture_shows(cited, said, now):
    assert cited(said) == (now or said)
    assert ii.uncited(cited(said)) == said, "a number is only ever put in"


def test_two_of_one_name_get_no_number(cited):
    two = {**SPEC, "visibleCast": [{"entityId": "C_H", "name": "Haskett"}, {"entityId": "C_X", "name": "Haskett"}]}
    assert cited("- Haskett, on the left.", spec=two) == "- Haskett, on the left."
    lamp = {**SPEC, "props": [{"entityId": "lamp", "description": "small boat"}]}  # as a thing of the place is called
    for text in ("- Priya, on the left. In hand: small boat.", "- small boat, on the right. Now, whatever its picture shows: loose."):
        assert cited(text, spec=lamp) == text
    for name, longer, text in (("hat", "long coat, hat", "- Priya, on the left. In hand: long coat, hat."), ("Dr", "Dr. Kim", "- Dr. Kim, on the left.")):
        spec = {"visibleCast": [{"entityId": "C_H", "name": name}, {"entityId": "C_X", "name": longer}],
                "props": [{"entityId": "lamp", "description": name}, {"entityId": "key", "description": longer}]}
        assert cited(text, spec=spec) == text
    assert cited("- Priya, on the left. In hand: iron lamp.", links={"lamp": "ITEM:other"}) == "- Priya, on the left. In hand: iron lamp."


def test_who_and_what_is_told_apart():
    assert ii._told_apart([("p", "Robot"), ("o", "robot"), ("q", "Ana")]) == {("q", "Ana")}, "a robot and a statue of it"
    assert ii._told_apart([("lamp", "iron lamp"), ("lamp", "lamp")]) == {("lamp", "iron lamp"), ("lamp", "lamp")}, "one thing by two names"
    assert ii._told_apart([("a", "cup"), ("b", "cupboard, oak"), ("c", "oak"), ("d", "")]) == {("a", "cup"), ("b", "cupboard, oak")}
    robot = {**RECORD, "objects": [{"objectId": "r", "label": "Haskett", "room": "POOL"}]}
    for n in ({"assets": {"CHAR:C_H": [1]}, "things": {}}, {"assets": {}, "things": {"r": [1]}}):
        text = "- Haskett, on the left and low: brass."
        assert ii.cite(text, {**n, "rooms": {}, "guide": [], "links": {}}, spec=SPEC, record=robot, plan={"camera": {"room": "POOL"}, "view": {"items": []}}) == text


def test_a_face_at_another_age_is_not_this_person():
    found = ii.numbers([{"assetId": "AGE:C_H", "role": "sheet"}, {"assetId": "CHAR:C_H", "role": "sheet"}], RECORD)
    assert ii.cite("- Haskett, on the left.", found, spec=SPEC, record={}, plan=PLAN) == "- Haskett (input image 2), on the left."


def test_a_clip_is_not_stopped_by_the_word_input_image():
    later = {"people": [], "items": [{"id": "I", "name": "printed image"}]}
    assert rc4_clip_story.hold(later, {"sentPrompt": "- Haskett (input image 1), on the left."}) is None
    assert rc4_clip_story.hold(later, {"sentPrompt": "- Haskett, on the left, holds the printed image."}) is not None


def test_the_whole_request_differs_only_by_the_numbers():
    record, references = frame._record(), [{"assetId": "CHAR:C_NARIN", "role": "sheet"}, {"assetId": "BG:FLAT", "role": "background"}]
    def text(**more):
        return frame._compile(record=record, references=references, contacts=[], words={"entry_state": "Narin stands.", "composition": "One person."}, **more)
    was, now = text(), text(pictures=ii.numbers(references, record))
    assert "- Narin (input image 1), " in now["text"] and "(input image 2)" in next(x for x in now["text"].split("\n") if x.startswith("PLACE: "))
    assert ii.uncited(now["text"]) == was["text"] and {**now, "text": ""} == {**was, "text": ""}


def test_the_clip_repeats_the_place_without_the_numbers():
    block = "PLACE: The Hall{}. It is the same.\n- In the room's picture{} but out of sight from here, so not drawn: rack."
    assert rc4_clip_story.place_drawn("WHO: x\n\n" + block.format(" (input image 2)", " (input images 2, 3 and 4)") + "\n\nLIGHT: day.") \
        == rc4_clip_story.place_drawn("WHO: x\n\n" + block.format("", "") + "\n\nLIGHT: day.")


@pytest.mark.asyncio
@pytest.mark.parametrize("style", [False, True])
async def test_the_numbers_are_those_the_pictures_are_sent_with(monkeypatch, style):
    sent = []
    if style:
        async def anchor(*_a):
            return b"style", None

        async def as_they_are(_runs, _job, _project, references, **_k):
            return references, {}
        monkeypatch.setattr(handler.rc3_identity_assets, "style_anchor", anchor)
        monkeypatch.setattr(handler.rc3_identity_assets, "identity_references", as_they_are)
        monkeypatch.setattr(handler.settings, "rc3_identity_assets_enabled", True)
    monkeypatch.setattr(handler, "drawing_provider", lambda **_k: "openai")
    request = handler.ImageGenerateRequest
    monkeypatch.setattr(handler, "ImageGenerateRequest", lambda **k: sent.append(request(**k)) or sent[-1])
    record = copy.deepcopy(PLANNED)  # with a picture of each room as Step 3 draws them
    record["pictures"] = [{"pictureId": f"{r['roomId']}:in", "room": r["roomId"], "view": "in", "imageRef": f"https://{r['roomId']}.png", "crops": {}, "size": [1280, 720],
                           "pose": {"x": r["polygon"][0][0] + 1.0, "y": 2.0, "z": 1.5, "yaw": 0.0, "hfov": 60.0, "pitch": 0.0}} for r in record["rooms"]]
    state, asked = await draw(monkeypatch, copy.deepcopy(approved_doc()), record=record)
    assert asked is not None, state.queue.failures
    assert len(sent[-1].anchor_images) == style
    text, _ = openai.layout(sent[-1])
    body, listed = text.split("REFERENCE IMAGES", 1)
    shown = {number: line for line, number in re.findall(r"^(Reference.*) \[(input image \d+)\]$", listed, re.M)}
    for what, pattern in (("Mina", r"^- Mina \((.*?)\), "), ("Jun", r"^- Jun \((.*?)\), "), ("one-room flat", r"^PLACE: .*?flat \((.*?)\)\. "),
                          ("layout guide", r"and the layout guide \((.*?)\)\.")):
        assert what in shown[re.search(pattern, body, re.M)[1]]


@pytest.mark.asyncio
async def test_gemini_is_sent_the_request_as_before(monkeypatch):
    monkeypatch.setattr(handler, "drawing_provider", lambda **_k: "gemini")
    state, asked = await draw(monkeypatch, approved_doc())
    assert asked is not None and "input image" not in state.runs.frame["sentPrompt"]
