"""Owner review of clip 3-4, 2026-12-20 (``rc4_end_picture_closer_enabled``): an edit of the first picture keeps its framing,
so where the approved camera moves closer, the check refused the last picture for the missing move four times. The drawn
picture is cut closer around what the camera moves to, before it is checked. Invented words only. Offline, $0."""

from __future__ import annotations

import io

import pytest
from PIL import Image

from app.core import rc4_end_picture as ep
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc4_end_picture as draw
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc4_clip_story import _clip_env, doc, shot
from tests.test_rc4_end_picture import make, studio  # noqa: F401 - the fixture

ENDS = "미라가 창가에 서서 밖을 내다본다."


@pytest.mark.parametrize("words", [
    "카메라가 미라의 얼굴로 천천히 다가간다", "두 사람 사이로 부드럽게 다가간다", "카메라가 천천히 줌 인한다",
    "The camera slowly pushes in on Mira's face", "A slow dolly in toward the window", "The camera moves closer to her",
    "the camera zooms in", "the camera creeps closer"])
def test_a_camera_that_moves_closer_is_found(words):
    assert ep.closer(doc(shot(camera_movement=words)), "SH1") == words


@pytest.mark.parametrize("words", [
    "", "복도 쪽에서 아이 레벨로 카메라를 고정한다", "카메라가 천천히 뒤로 물러난다", "The camera pulls back to a wide view",
    "다가갔다가 다시 뒤로 물러난다", "카메라가 다가간 뒤 멀어진다", "It pushes in, then pulls back", "A slow dolly out", "the camera pans left", "Mira walks closer to the camera"])
def test_a_camera_that_stays_turns_or_moves_away_is_not(words):
    assert ep.closer(doc(shot(camera_movement=words)), "SH1") is None


def test_no_shot_or_no_words_moves_nothing():
    assert ep.closer(None, "SH1") is None and ep.closer(doc(shot()), "SH9") is None


def test_a_little_or_very_slow_move_ends_less_close():
    assert ep.zoom("얼굴을 가까이 잡은 채 아주 천천히 앞으로 다가간다") == ep.GENTLE_ZOOM
    assert ep.zoom("The camera pushes in slightly") == ep.GENTLE_ZOOM
    assert ep.zoom("나린의 얼굴로 천천히 다가간다") == ep.ZOOM == 1.5 and ep.zoom("") == ep.ZOOM


def test_without_a_box_the_cut_is_the_middle_with_the_picture_s_shape():
    assert ep.cut(None, 1536, 1024, 1.5) == (256, 171, 1280, 853)
    left, top, right, bottom = ep.cut([0, 0, 0, 0], 1600, 900, 1.25)  # a box with no size: the middle
    assert (right - left, bottom - top) == (1280, 720) and (left, top) == (160, 90)


def test_the_cut_holds_what_the_camera_moves_to_high_in_it_and_stays_inside_the_picture():
    face = [200, 450, 400, 550]  # a face in the middle, in the upper half
    left, top, right, bottom = ep.cut(face, 1000, 1000, 1.5)
    assert right - left == pytest.approx(667, abs=1) and bottom - top == pytest.approx(667, abs=1)
    assert left <= 450 and right >= 550 and top <= 200 and bottom >= 400  # never cut off
    assert (left + right) / 2 == pytest.approx(500, abs=1)
    assert (300 - top) / (bottom - top) == pytest.approx(ep.HEADROOM, abs=0.01)
    assert ep.cut([0, 0, 100, 100], 1000, 1000, 1.5)[:2] == (0, 0)  # in a corner: pushed inside
    assert ep.cut([900, 900, 1000, 1000], 1000, 1000, 1.5)[2:] == (1000, 1000)


def test_a_large_thing_is_never_cut_off_and_one_that_fills_the_picture_is_not_cut():
    left, top, right, bottom = ep.cut([100, 100, 700, 700], 1000, 1000, 1.5)  # 600 wide: 750 at the most
    assert right - left == 750 and left <= 100 and right >= 700
    assert ep.cut([50, 50, 900, 900], 1000, 1000, 1.5) is None  # 850 wide leaves a move too small to see
    assert ep.cut([0, 0, 1000, 700], 1000, 1000, 1.5) is None
    assert ep.cut(None, 1000, 1000, 1.05) is None


# --- drawing it --------------------------------------------------------------------------------------------------------


def stripes(size=(320, 180)):
    """A picture whose left half is red and right half blue: the cut shows which part was kept."""
    picture = Image.new("RGB", size, "blue")
    picture.paste(Image.new("RGB", (size[0] // 2, size[1]), "red"), (0, 0))
    out = io.BytesIO()
    picture.save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def aimed(studio, monkeypatch):  # noqa: F811 - the fixture
    studio.aims, studio.reply, studio.drawn = [], {"what": "Mira's face", "found": True, "box": [100, 50, 400, 250]}, None

    async def call_stage(recorder, **kw):
        studio.aims.append(kw)
        if isinstance(studio.reply, Exception):
            raise studio.reply
        return studio.reply

    class Provider:
        async def generate_image(self, request, key):
            studio.requests.append(request)
            return stripes()

    async def check(**kw):
        studio.checks.append(kw)
        return studio.verdicts.pop(0) if studio.verdicts else {"findings": [], "answers": [], "costUsd": 0.01}

    monkeypatch.setattr(draw, "call_stage", call_stage)
    monkeypatch.setattr(draw, "get_llm_provider", lambda name: None)
    monkeypatch.setattr(draw, "draw_provider", lambda *a, **k: Provider())
    monkeypatch.setattr(draw.rc3_visual_qa_check, "run_check", check)
    return studio


async def closer_make(words="카메라가 미라의 얼굴로 천천히 다가간다", before=None):
    from types import SimpleNamespace

    return await draw.make(
        SimpleNamespace(id="J", rc3_shot_id="SH1"), project_id="P", run_id="R", prefix="x", aspect="16:9", first_url="u",
        first_key="k", sheets=[{"name": "Mira", "imageRef": "r"}], text=lambda wrong: f"draw it {wrong or ''}",
        questions=[{"id": "q1"}], before=before, moves_closer=words)


def colours(image):
    picture = Image.open(io.BytesIO(image)).convert("RGB")
    return picture.size, picture.getpixel((5, 90)), picture.getpixel((314, 90))


@pytest.mark.asyncio
async def test_the_drawn_picture_is_cut_closer_around_what_the_camera_moves_to_before_it_is_checked(aimed):
    record = await closer_make()
    (asked,) = aimed.aims
    assert asked["payload"] == {"camera": "카메라가 미라의 얼굴로 천천히 다가간다"} and asked["stage"] == "rc4_end_picture_aim"
    moved = record["tries"][0]["closer"]
    assert moved["what"] == "Mira's face" and moved["zoom"] == 1.5 and moved["cut"] == [0, 0, 213, 120]  # top left, held inside
    whole = Image.open(io.BytesIO(stripes())).convert("RGB")
    expected = whole.crop((0, 0, 213, 120)).resize((320, 180), Image.Resampling.LANCZOS)
    checked = Image.open(io.BytesIO(aimed.checks[0]["target"][0])).convert("RGB")
    assert checked.size == (320, 180) and checked.tobytes() == expected.tobytes()
    assert record["wrong"] == []


@pytest.mark.asyncio
async def test_where_it_is_not_found_the_cut_is_the_middle(aimed):
    aimed.reply = RuntimeError("timeout")
    record = await closer_make("The camera pushes in slightly")
    size, left, right = colours(aimed.checks[0]["target"][0])
    assert size == (320, 180) and left == (255, 0, 0) and right == (0, 0, 255)
    assert record["tries"][0]["closer"]["error"] == "timeout" and record["tries"][0]["closer"]["zoom"] == ep.GENTLE_ZOOM
    aimed.reply = {"what": "the window", "found": False, "box": [0, 0, 1000, 1000]}
    record = await closer_make("The camera pushes in")
    assert record["tries"][0]["closer"]["box"] is None and record["tries"][0]["closer"]["cut"] == [53, 30, 267, 150]


@pytest.mark.asyncio
async def test_each_new_draw_is_cut_and_a_cut_one_is_not_used_again_for_an_uncut_one(aimed):
    aimed.verdicts = [{"findings": [{"id": "q1", "correction": "keep the door"}], "answers": [], "costUsd": 0.01}]
    record = await closer_make()
    assert len(aimed.aims) == 2 and all("closer" in t for t in record["tries"])
    assert (await closer_make(before=record))["reused"] and len(aimed.requests) == 2
    assert not (await closer_make(words=None, before=record)).get("reused") and len(aimed.aims) == 2


@pytest.mark.asyncio
async def test_a_picture_put_right_in_itself_is_not_cut_again(aimed, monkeypatch):
    from types import SimpleNamespace

    from app.core import rc4_close_look

    looks = [{"problems": [{"kind": "hand", "what": "a hand", "fix": "five fingers"}]}, {"problems": []}]

    async def look(job, image, **kw):
        return looks.pop(0)

    monkeypatch.setattr(draw, "get_settings", lambda: SimpleNamespace(rc4_close_look_enabled=True, gemini_api_key="",
                                                                      rc3_visual_qa_model="gemini-3.5-flash-lite"))
    monkeypatch.setattr(draw.close_look, "look", look)
    monkeypatch.setattr(rc4_close_look, "mend_prompt", lambda problems, must: "mend it")
    record = await closer_make()
    assert len(aimed.requests) == 2 and aimed.requests[1].prompt == "mend it" and len(aimed.aims) == 1
    assert "closer" in record["tries"][0] and "closer" not in record["tries"][1] and record["wrong"] == []


@pytest.mark.asyncio
async def test_without_the_words_nothing_is_cut_and_nothing_is_asked(aimed):
    record = await closer_make(words=None)
    size, left, right = colours(aimed.checks[0]["target"][0])
    assert aimed.aims == [] and left == (255, 0, 0) and right == (0, 0, 255) and "closer" not in record["tries"][0]


# --- the clip ----------------------------------------------------------------------------------------------------------


def _clip(monkeypatch, *, switch, moves="카메라가 미라의 얼굴로 천천히 다가간다"):
    state = _clip_env(monkeypatch, True)
    for one in state.runs.direction["direction"]["shots"]:
        one.update(exit_state=ENDS, camera_movement=moves)
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_long_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc4_end_picture_closer_enabled", switch)
    monkeypatch.setattr(ep, "LONG_SEC", 8.0)  # the test clip is 8 s
    asked = []

    async def made(job, **kw):
        asked.append(kw.get("moves_closer"))
        return {"imageUrl": "https://cdn/end.png", "imageKey": "e", "wrong": [], "spentUsd": 0.05, "madeFrom": "m"}

    monkeypatch.setattr(clip_handler.rc4_end_picture_draw, "make", made)
    return state, asked


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("switch,moves,told", [
    (True, "카메라가 미라의 얼굴로 천천히 다가간다", "카메라가 미라의 얼굴로 천천히 다가간다"),
    (True, "카메라를 고정한다", None), (False, "카메라가 미라의 얼굴로 천천히 다가간다", None)])
async def test_the_clip_asks_for_the_cut_only_with_the_switch_on_and_a_camera_that_moves_closer(monkeypatch, switch, moves, told):
    state, asked = _clip(monkeypatch, switch=switch, moves=moves)
    await clip_handler.process_rc3_clip("clip-SH2")
    request = clip_tests.FakeSeedance.instances[-1].submits[-1][0]
    assert asked == [told] and request.image_end_url == "https://cdn/end.png" and state.runs.clips["SH2"]["status"] == "done"
