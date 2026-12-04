"""W-3 of ROOM_BIBLE_ARCHITECTURE_RECOMMENDATION (owner 2026-11-19: "W3"): a clip is sent the room as its keyframe was.

ROOT_CAUSE_MATRIX K1 / RC-8: a clip was sent the direction's master picture of its place (the wide ``medium`` one) and no
room text, whatever its keyframe had been drawn with. On direction #7 of 사방신 ep.1 the bed-wall shots (04, 05) were
drawn with the bed-wall plate and shot 11 with the hallway view, yet their clips would have seen the wide room. With
``rc3_room_rules_enabled`` the clip gets the keyframe's background picture and the keyframe's SET block (placed when the
keyframe's was), plus a rule that the set holds still for the whole clip.

Offline and $0: no provider is called.
"""

import pytest

from app.core import rc3_native_audio as native_core
from app.core import rc3_places
from app.prompts.rc3_shot_rules import ONE_CONTINUOUS_SHOT
from app.workers.handlers import rc3_clip_generation as handler
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401  (fixture)
from tests.test_rc3_room_rules_w1 import NARIN
from tests.test_rc3_room_rules_w2 import EUNHO_OUT, NARIN_IN, spec, unknown

SOLVED_W = {"status": "solved", "shotState": {"walls": {"faced": "W"}}}
PLATE = "https://cdn/l1-bed-wall.png"
# Every clip ends with the one-framing line and native audio's sound line (both always on since
# intent/1080-rc3-switches-are-too-many-to-set).
CLIP_TAIL = f"\n{ONE_CONTINUOUS_SHOT}; {native_core.SOUND_SUFFIX_NO_LINE}"
BASE_PROMPT = (
    "Image 1 is the opening frame.\n"
    "Image 2: Elisa (character sheet).\n"
    "Image 3: Alley (background).\n\n"
    "Prompt SH1."
)


def keyframe(**fields):
    """A keyframe drawn with place sets on: a character sheet and the bed-wall plate of BG:L1."""
    return {
        "references": [
            {"assetId": "CHAR:P1", "role": "sheet", "imageRef": "https://cdn/p1-face.png"},
            {"assetId": "BG:L1", "role": "background", "view": "bed-wall", "imageRef": PLATE},
        ],
        "placeSet": {"BG:L1": {"wall": "left", "view": "bed-wall", "reason": "faces_wall", "people": "pass"}},
        **fields,
    }


# --- the keyframe's background pictures ---------------------------------------------------------------------------------


def test_the_keyframe_s_background_pictures_are_read_from_its_references():
    frame = {"references": [
        {"assetId": "CHAR:P1", "role": "sheet", "imageRef": "https://cdn/p1.png"},
        {"assetId": "BG:L1", "role": "background", "view": "bed-wall", "imageRef": PLATE},
        {"assetId": "BG:L1", "role": "background", "view": "medium", "imageRef": "https://cdn/l1.png"},  # first wins
        {"assetId": "BG:L2", "role": "background", "imageRef": ""},  # no picture
        {"assetId": "", "role": "background", "imageRef": "https://cdn/x.png"},
        "not a reference",
    ]}
    assert rc3_places.keyframe_backgrounds(frame) == {"BG:L1": {"imageRef": PLATE, "view": "bed-wall"}}
    assert rc3_places.keyframe_backgrounds({"references": None}) == {}
    assert rc3_places.keyframe_backgrounds(None) == {}


# --- the keyframe's SET -------------------------------------------------------------------------------------------------


def test_a_keyframe_drawn_with_a_placed_set_lends_the_same_placed_set():
    stored = {"faced": "W", "source": "solver", "outside": False}
    block, how = rc3_places.clip_room_set(NARIN, keyframe(roomSet=stored, cameraShadow=SOLVED_W))
    assert block == rc3_places.placed_set_block(NARIN, "W")
    assert how == {**stored, "set": "placed"}


def test_a_doorway_keyframe_lends_its_doorway_set_inside_or_outside():
    inside = spec("Baek Eunho", {**EUNHO_OUT, "depth": "mid"}, {**NARIN_IN, "depth": "fore"})
    stored = {"faced": "N", "source": "doorway:target_outside_room", "outside": False}
    frame = keyframe(roomSet=stored, cameraShadow=unknown("target_outside_room"), shotSpec=inside)
    assert rc3_places.clip_room_set(NARIN, frame) == (rc3_places.placed_set_block(NARIN, "N"), {**stored, "set": "placed"})

    outside = spec("Narin", {**EUNHO_OUT, "depth": "fore"}, {**NARIN_IN, "depth": "mid"})
    stored = {"faced": "N", "source": "doorway:target_unrecognised", "outside": True}
    frame = keyframe(roomSet=stored, cameraShadow=unknown("target_unrecognised"), shotSpec=outside)
    assert rc3_places.clip_room_set(NARIN, frame) == (rc3_places.outside_set_block(NARIN, "far"),
                                                       {**stored, "set": "placed"})


def test_a_keyframe_drawn_with_the_plain_set_lends_the_plain_set():
    # direction #7's keyframes were drawn before W-1: the clip must not contradict their picture with a placed set
    block, how = rc3_places.clip_room_set(NARIN, keyframe(cameraShadow=SOLVED_W))
    assert block == rc3_places.set_block(NARIN) and how == {"set": "plain"}
    assert rc3_places.clip_room_set(NARIN, keyframe(roomSet={}, cameraShadow=SOLVED_W)) == (block, {"set": "plain"})


def test_a_place_that_no_longer_places_as_the_keyframe_did_lends_the_plain_set():
    stored = {"faced": "E", "source": "solver", "outside": False}  # the keyframe faced E; the record now says W
    block, how = rc3_places.clip_room_set(NARIN, keyframe(roomSet=stored, cameraShadow=SOLVED_W))
    assert block == rc3_places.set_block(NARIN)
    assert how == {"set": "plain", "reason": "keyframe_set_changed"}
    # the same when the placed set can no longer be built at all (no element of the record shares the target's words)
    frame = keyframe(roomSet={"faced": "N", "source": "doorway:angle_pov", "outside": False},
                     cameraShadow=unknown("angle_pov"), shotSpec=spec("a ceiling fan"))
    assert rc3_places.clip_room_set(NARIN, frame) == (rc3_places.set_block(NARIN),
                                                      {"set": "plain", "reason": "keyframe_set_changed"})


def test_a_keyframe_with_no_set_lends_none():
    frame = keyframe(cameraShadow=SOLVED_W)
    del frame["placeSet"]  # drawn before place sets
    assert rc3_places.clip_room_set(NARIN, frame) == (None, None)
    assert rc3_places.clip_room_set(None, keyframe()) == (None, None)
    assert rc3_places.clip_room_set({"elements": []}, keyframe()) == (None, None)
    assert rc3_places.clip_room_set(NARIN, None) == (None, None)


# --- the clip -----------------------------------------------------------------------------------------------------------


def _clip_env(env, monkeypatch, frame_fields, *, record=NARIN, on=True):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_room_rules_enabled", on)
    env.runs.frames[0].update({"inputReferences": None, **frame_fields})  # merge 2026-11-24: a frame drawn before #1027 currency records no inputs to compare
    env.runs.direction["assetSources"]["BG:L1"].update(sheetType="background", docId="bg-l1")
    env.record_reads = []

    async def get_place_record(project_id, background_id):
        env.record_reads.append(background_id)
        if isinstance(record, Exception):
            raise record
        return record

    env.runs.get_place_record = get_place_record


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_clip_gets_the_keyframe_s_plate_and_placed_set(env, monkeypatch):  # noqa: F811
    stored = {"faced": "W", "source": "solver", "outside": False}
    _clip_env(env, monkeypatch, keyframe(roomSet=stored, cameraShadow=SOLVED_W))
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", PLATE]  # not the wide https://cdn/l1.png
    assert request.prompt == (
        f"{BASE_PROMPT}\n\n{rc3_places.placed_set_block(NARIN, 'W')}\n{rc3_places.CLIP_SET_RULE}{CLIP_TAIL}"
    )
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["sentPrompt"] == request.prompt
    assert clip["references"][1]["imageRef"] == PLATE
    assert clip["roomSet"] == {**stored, "set": "placed", "backgrounds": {"BG:L1": "bed-wall"}}
    assert env.record_reads == ["bg-l1"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_set_follows_the_staging(env, monkeypatch):  # noqa: F811
    _clip_env(env, monkeypatch, keyframe(cameraShadow=SOLVED_W))
    monkeypatch.setattr(handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_performance_enabled", False)
    monkeypatch.setattr(handler.rc3_scene_graph, "staging_for_shot", lambda *a, **k: "STAGING:\n- Elisa by the bed.")
    await handler.process_rc3_clip("clip-SH1")
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.prompt.endswith(
        f"Prompt SH1.\n\nSTAGING:\n- Elisa by the bed.\n\n{rc3_places.set_block(NARIN)}\n{rc3_places.CLIP_SET_RULE}{CLIP_TAIL}"
    )
    assert env.runs.clips["SH1"]["roomSet"] == {"set": "plain", "backgrounds": {"BG:L1": "bed-wall"}}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_record_that_cannot_be_read_sends_the_plate_and_no_set(env, monkeypatch):  # noqa: F811
    _clip_env(env, monkeypatch, keyframe(cameraShadow=SOLVED_W), record=RuntimeError("firestore down"))
    await handler.process_rc3_clip("clip-SH1")
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", PLATE]
    assert request.prompt == BASE_PROMPT + CLIP_TAIL
    assert env.runs.clips["SH1"]["status"] == "done"
    assert env.runs.clips["SH1"]["roomSet"] == {"set": None, "backgrounds": {"BG:L1": "bed-wall"}}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_background_the_keyframe_did_not_draw_lends_nothing(env, monkeypatch):  # noqa: F811
    other = {"references": [{"assetId": "BG:L2", "role": "background", "view": "medium", "imageRef": "https://cdn/l2.png"}],
             "placeSet": {"BG:L2": {}}}
    _clip_env(env, monkeypatch, other)
    # the direction has that place too, but this clip does not reference it (sandbox QA 2026-11-15: meadow vs apartment)
    env.runs.direction["assetSources"]["BG:L2"] = {"name": "Meadow", "sheetType": "background", "docId": "bg-l2",
                                                   "imageRef": "https://cdn/l2-master.png"}
    await handler.process_rc3_clip("clip-SH1")
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    assert request.prompt == BASE_PROMPT + CLIP_TAIL
    assert "roomSet" not in env.runs.clips["SH1"] and env.record_reads == []


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_with_the_room_rules_off_the_clip_is_unchanged(env, monkeypatch):  # noqa: F811
    _clip_env(env, monkeypatch, keyframe(roomSet={"faced": "W", "source": "solver", "outside": False},
                                         cameraShadow=SOLVED_W), on=False)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    assert request.prompt == BASE_PROMPT + CLIP_TAIL
    assert "roomSet" not in env.runs.clips["SH1"] and env.record_reads == []
