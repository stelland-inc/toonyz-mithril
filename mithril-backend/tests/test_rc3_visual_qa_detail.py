"""A frame that shows only a part of someone and no face (paid drawing 2026-12-19, shot 4-3: a shoe in a closing door) was
checked for hair and expression; the check answered "hair is out of frame" and reported a critical point."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.core import rc3_visual_qa as vq
from app.workers.handlers import rc3_frame_generation as handler


def _items():
    coat = "charcoal long trench coat and black leather dress shoes"
    return vq._numbered([
        vq._item("crowd", vq.HARD, "Are there exactly 1 person?", "yes", "x"),
        vq._item("cast", vq.HARD, "Is Eunho visible?", "yes", "x"),
        vq._item("identity", vq.HARD, "Is Eunho's hair the same colour and style as on Eunho's sheet?", "yes", "x"),
        {**vq._item("identity", vq.HARD, "Is Eunho's hair the same colour and style as on Eunho's sheet (the sheet: silver)?",
                    "yes", "x"), "hair": "silver", "report": "hair"},
        {**vq._item("identity", vq.HARD, f"Is Eunho wearing the costume from Eunho's sheet ({coat})?", "yes", "x"),
         "report": "garments", "costume": coat},
        vq._item("identity", vq.SOFT, "Is Eunho's face hidden (seen from behind, in shadow, or out of frame)?", "yes", "x"),
        {**vq._item("record_hair", vq.SOFT, "Does Eunho's hair look like this: silver?", "yes", "x"), "hair": "silver"},
        vq._item("record_outfit", vq.SOFT, f"Is Eunho wearing this: {coat}?", "yes", "x"),
        vq._item("expression", vq.SOFT, "Does Eunho show a steady gaze?", "yes", "x"),
        vq._item("opening", vq.SOFT, "Is the front door ajar?", "yes", "x"),
    ])


def test_a_detail_is_not_asked_about_hair_or_expression():
    before = _items()
    found = vq.for_a_detail(before)
    assert [i["kind"] for i in found] == ["crowd", "cast", "identity", "identity", "record_outfit", "opening"]
    assert [i["id"] for i in found] == [f"q{n}" for n in range(1, 7)]
    assert not any("'s hair" in i["question"] for i in found)
    assert before == _items()  # the caller's list is not changed


def test_clothes_are_judged_by_what_is_in_view():
    found = {i["kind"] + i.get("report", ""): i for i in vq.for_a_detail(_items())}
    for key in ("identitygarments", "record_outfit"):
        assert found[key]["question"].endswith(" (judge only the clothes that are in view)?")
    assert "in view" not in found["opening"]["question"] and "in view" not in found["identity"]["question"]
    assert found["identitygarments"]["severity"] == vq.HARD and found["identitygarments"]["costume"]


def test_nothing_to_ask_stays_nothing():
    assert vq.for_a_detail(None) is None and vq.for_a_detail([]) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("detail", [True, False])
async def test_the_check_of_a_detail_leaves_the_face_out_and_any_other_check_does_not(detail, monkeypatch):
    asked = []

    async def run_check(*, items, **_):
        asked.extend(items)
        return {"level": "ok", "findings": []}

    monkeypatch.setattr(handler.rc3_visual_qa, "keyframe_checklist", lambda *a, **k: _items())
    monkeypatch.setattr(handler.rc3_visual_qa, "cast_names", lambda *a: {})
    monkeypatch.setattr(handler.rc3_visual_qa_check, "record_looks", AsyncMock(return_value=({}, None)))
    monkeypatch.setattr(handler.rc3_visual_qa_check, "run_check", run_check)
    monkeypatch.setattr(handler, "_auto_redraw", AsyncMock(return_value=False))
    written = AsyncMock()
    world = [vq._item("place", vq.SOFT, "Is the front door near the middle of the frame?", "yes", "x")]
    await handler._check_frame(SimpleNamespace(id="j"), ("p", "r", "d", "s", "S04_SH03"), {}, b"png", [], [], written,
                               world_questions=world, detail=detail)
    kinds = [i["kind"] for i in asked]
    assert ("record_hair" in kinds, "expression" in kinds) == (not detail, not detail)
    assert "place" in kinds and [i["id"] for i in asked] == [f"q{n + 1}" for n in range(len(asked))]
    written.assert_awaited_once()
