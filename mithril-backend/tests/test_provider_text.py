"""Audit P0.5 (VIS-03, intent rc3-ids-are-drawn-as-lettering): no story or asset ID reaches an image or
video model, in the prompt or in a reference label.

The 2026-11-13 frame S02_SH02 printed "REFERENCE IMAGE 1 / NARIN'S CLP SMARTPHONE /
ITEM:I_NARIN_CELLPHONE / CHAR:C_NARIN_PRESENT / BG:L_NARIN_STUDIO_APARTMENT", and the 2026-11-14 Q2
frames were sent "Reference image N — C_NARIN_PRESENT" whenever consistency mode was off.
"""

import pytest

from app.core import provider_text as pt
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests.test_rc3_frame_handler import env  # noqa: F401

PRINTED = ("REFERENCE IMAGE 1 / NARIN'S CLP SMARTPHONE / ITEM:I_NARIN_CELLPHONE / CHAR:C_NARIN_PRESENT / "
           "BG:L_NARIN_STUDIO_APARTMENT")
NAMES = {"C_NARIN_PRESENT": "Narin", "C_BAEK_EUNHO_PRESENT": "Baek Eunho", "I_NARIN_CELLPHONE": "Narin's phone"}


def test_the_printed_label_of_the_client_run_has_three_ids():
    assert pt.find_ids(PRINTED) == ["ITEM:I_NARIN_CELLPHONE", "CHAR:C_NARIN_PRESENT", "BG:L_NARIN_STUDIO_APARTMENT"]
    assert pt.find_ids(pt.clean(PRINTED, NAMES)) == []


def test_ids_become_names_or_go():
    text = ("Narin (C_NARIN_PRESENT) opens the door; a man (C_BAEK_EUNHO_PRESENT) stands there. "
            "Her phone ITEM:I_NARIN_CELLPHONE rings in L_NEW_DREAMSCAPE.")
    out = pt.clean(text, NAMES)
    assert out == "Narin opens the door; a man (Baek Eunho) stands there. Her phone Narin's phone rings in the place."
    assert pt.find_ids(out) == []


def test_other_words_are_left_alone():
    text = "S02_SH010: 나린이 문을 연다. A 180-square-foot room, man-made lake, NO TEXT."
    assert pt.clean(text, {}) == text


def test_names_come_from_the_story_pack_the_text_and_the_cast_in_that_order():
    run = {"storyPack": {"entities": [
        {"entity_id": "C_NARIN_PRESENT", "display_name": "나린"},
        {"entity_id": "I_NARIN_CELLPHONE", "display_name": "나린의 휴대폰"},
        {"entity_id": "L_ROOM", "display_name": "나린의 자취방"},
    ]}}
    names = pt.names_for(run, {"C_BAEK_EUNHO_PRESENT": "Baek Eunho"}, "Narin (C_NARIN_PRESENT) wakes.")
    assert names == {"C_NARIN_PRESENT": "Narin", "I_NARIN_CELLPHONE": "나린의 휴대폰", "L_ROOM": "나린의 자취방",
                     "C_BAEK_EUNHO_PRESENT": "Baek Eunho"}
    assert pt.names_for(None) == {}


def test_a_label_is_never_an_id():
    assert pt.label("C_NARIN_PRESENT", NAMES, "CHAR:C_NARIN_PRESENT", "sheet") == "Narin's character sheet"
    assert pt.label("I_NARIN_CELLPHONE", NAMES, "ITEM:I_NARIN_CELLPHONE", "sheet") == "Narin's phone (item)"
    assert pt.label("I_UNKNOWN", {}, "ITEM:I_UNKNOWN", "sheet") == "an item"
    assert pt.label("L_NEW_DREAMSCAPE L_NEW_DREAMSCAPE", {}, "BG:L_NEW_DREAMSCAPE", "background") == "the background"
    assert pt.label("C_X", {}, "CHAR:C_X", "sheet") == "a character sheet"
    assert pt.label("", {}, None, "previous_shot") == "previous shot"
    assert pt.label("Narin's character sheet", NAMES, "CHAR:C_NARIN_PRESENT", "sheet") == "Narin's character sheet"
    assert pt.label("Alley", {}, "BG:L1", "background") == "Alley"


@pytest.mark.asyncio
@pytest.mark.parametrize("consistency", [False, True])
async def test_no_id_reaches_the_image_model(env, monkeypatch, consistency):  # noqa: F811
    """VIS-T05: the phone shot, consistency on and off, with no scene graph (a stale or failed one)."""
    sources = env.runs.direction["assetSources"]
    sources["CHAR:C_NARIN_PRESENT"] = {**sources["CHAR:P1"], "name": "C_NARIN_PRESENT"}
    sources["ITEM:I_NARIN_CELLPHONE"] = {**sources["CHAR:P1"], "name": "I_NARIN_CELLPHONE", "kind": "prop"}
    frame = env.runs.storyboard["storyboard"]["frames"][0]
    frame["asset_ids"] = ["CHAR:C_NARIN_PRESENT", "ITEM:I_NARIN_CELLPHONE", "BG:L1"]
    frame["start_state"] = "Narin (C_NARIN_PRESENT) lies in bed in L_NARIN_ROOM."
    frame["visual_instruction"] = "Her phone (ITEM:I_NARIN_CELLPHONE) shows the alarm."
    env.runs.run = {**env.runs.run, "storyPack": {"entities": [
        {"entity_id": "I_NARIN_CELLPHONE", "display_name": "Narin's phone"}]}}
    monkeypatch.setattr(frame_handler.settings, "rc3_keyframe_consistency_enabled", consistency)
    monkeypatch.setattr(frame_handler.settings, "rc3_scene_graph_enabled", False)

    async def no_card(*args, **kwargs):  # X-B1: the card read is a vision call; this test is about IDs, so no card
        return None                       # is read, exactly as when the read fails (the handler is fail-open)

    monkeypatch.setattr(frame_handler.rc3_sheet_cards_service, "card_for", no_card)

    await frame_handler.process_rc3_frame("frame-1")

    request = env.provider.requests[-1][0]
    assert pt.find_ids(request.prompt) == []
    assert not any(pt.find_ids(label) for label in request.reference_labels)
    assert request.reference_labels[:2] == ["Narin's character sheet", "Narin's phone (item)"]
    assert request.prompt.startswith("Narin lies in bed in the place.")
    assert env.runs.frame["prompt"].startswith("Narin (C_NARIN_PRESENT)")  # the stored text is unchanged
