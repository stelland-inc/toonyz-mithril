"""The close look at a drawn picture (``rc4_close_look_enabled``, Step 6 story audit, 2026-12-19): hands and the spots where
things meet, enlarged, put right in the same picture. Invented stories; every paid call is faked."""

from types import SimpleNamespace

import pytest

from app.core import rc3_visual_qa as vq
from app.core import rc4_clip_story as cs
from app.core import rc4_close_look as core
from app.core import rc4_end_picture as ep
from app.prompts import rc4_close_look as prompts
from app.workers.handlers import rc3_frame_generation as frame_handler
from app.workers.handlers import rc4_close_look as handler
from app.workers.handlers import rc4_end_picture as end_handler
from tests import test_rc3_neighbour_redraw as redraw
from tests.test_rc4_clip_story import doc, shot
from tests.test_rc4_end_picture import make, png, studio  # noqa: F401
from tests.test_rc3_neighbour_redraw import env  # noqa: F401

HAND = {"kind": "hand", "what": "the hand on the rail", "box": [400, 400, 500, 500]}


def part(problem="none", what="", n=1):
    return {"part": n, "seen": "four fingers", "problem": problem, "what": what}


# --- what is looked at ---------------------------------------------------------------------------------------------------


def test_a_spot_is_cut_out_with_room_around_it_inside_the_picture_and_once():
    (one,) = core.areas([HAND], 1600, 900)
    x0, y0, x1, y1 = one["crop"]
    assert x1 - x0 == y1 - y0 >= core.LEAST * 1600 - 1 and x0 < 640 < 800 < x1
    for box in ([0, 0, 100, 100], [900, 900, 1000, 1000], [0, 0, 1000, 1000]):
        x0, y0, x1, y1 = core.areas([{**HAND, "box": box}], 1600, 900)[0]["crop"]
        assert 0 <= x0 < x1 <= 1600 and 0 <= y0 < y1 <= 900
    assert len(core.areas([HAND, {**HAND, "kind": "meet", "box": [405, 405, 505, 505]}], 1600, 900)) == 1
    assert core.areas([{**HAND, "box": [500, 500, 400, 400]}], 1600, 900) == []
    parts = core.grid(1600, 900)
    assert len(parts) == 6 and max(p["crop"][2] for p in parts) == 1600 and max(p["crop"][3] for p in parts) == 900
    assert len(handler.enlarged(png("red"), core.areas([HAND], 64, 36))) == 1


def test_a_reply_that_leaves_a_part_out_is_no_reply():
    assert core.look_errors({"parts": [part()]}, 1) == [] and core.look_errors({"parts": [part()]}, 2)
    assert core.look_errors({"parts": [part("odd")]}, 1) and core.find_errors({"spots": [{**HAND, "box": [1, 2]}]})
    assert core.find_errors({"spots": [HAND]}) == []


@pytest.mark.parametrize("problem,said", [
    ("hand", "a thumb and four slim fingers"), ("side", "exactly four fingers show"), ("meet", "each keeps its whole outline"),
    ("told", "as the approved words say")])
def test_each_mistake_is_put_right_in_plain_words_and_nothing_else_is_redrawn(problem, said):
    (found,) = core.problems({"parts": [part(problem, "The thumb is at the top.")]}, [HAND], ["the gate is open"])
    text = core.mend_prompt([found], ["the gate is open"])
    assert found["fix"].startswith("the hand on the rail: The thumb is at the top. ") and said in text
    assert "Redraw ONLY that" in text and "It must be so: the gate is open." in text
    assert core.problems({"parts": [part()]}, [HAND], []) == []
    assert core.problems({"parts": [part("told", "x")]}, [HAND], []) == []  # nothing was told


def test_a_left_hand_is_told_from_a_right_one_by_the_check_and_not_by_the_drawing():
    assert prompts.SIDE in prompts.LOOK_RULES and "whose thumb is hidden behind what it holds is no mistake" in prompts.LOOK_RULES
    assert prompts.SIDE not in core.HANDS  # sent that, the image model put the hand on the wrong side of the thing


@pytest.mark.parametrize("now,later", [("왼손으로 난간을 잡는다.", "오른손으로 등불을 든다."),
                                       ("She grips the rail with her left hand.", "Her right hand lifts the lamp.")])
def test_the_hand_the_approved_words_name_is_that_hand(now, later):
    d = doc(shot(acting=[("P1", "B1", now), ("P1", "B2", "숨을 고른다."), ("P1", "B3", later)], exit_state="She waits."))
    assert core.hands_named(d, "SH1") == [core.NAMED.format(words=now), core.NAMED_LATER.format(words=later)]
    assert core.hands_named(d, "SH1", last=True) == [core.NAMED.format(words=later)]
    assert core.hands_named(doc(shot(acting=[("P1", "B1", "손을 흔든다. Turns left.")])), "SH1") == []
    assert core.hands_named(None, "SH1") == []


def test_a_door_somebody_stops_shows_its_whole_edge():
    doors = [f"Iron Gate: {cs.NEVER_SHUT}: a gap is open.", f"Iron Gate {cs.ONE_WAY}: it only closes."]
    (said,) = core.stopped(doors, True)
    assert said.startswith("the free edge of the Iron Gate runs straight and unbroken down to its bottom corner")
    assert core.stopped(doors, False) == []


# --- the look and the picture put right -----------------------------------------------------------------------------------


@pytest.fixture
def asked(monkeypatch):
    state = SimpleNamespace(calls=[], spots=[HAND], looks=[], fail=set(), drawn=[], booked=[])

    async def call_stage(recorder, *, stage, payload, media, validator, model, **kw):
        state.calls.append((stage, payload, len(media), model))
        await recorder.update({"calls": [*recorder.calls, {"usage": {"inputTokens": 1000, "outputTokens": 10}}]})
        if stage in state.fail:
            raise RuntimeError("no answer")
        reply = {"spots": state.spots} if stage.endswith("_find") else state.looks.pop(0)
        assert validator(reply) == []
        return reply

    class Provider:
        async def generate_image(self, request, key):
            state.drawn.append(request)
            return png(("green", "blue", "yellow")[len(state.drawn) - 1])

    async def book(*args, **kw):
        state.booked.append(args[2])

    monkeypatch.setattr(handler, "call_stage", call_stage)
    monkeypatch.setattr(handler, "get_llm_provider", lambda name: None)
    monkeypatch.setattr(handler, "draw_provider", lambda *a, **k: Provider())
    monkeypatch.setattr(handler, "book_rc3_cost", book)
    monkeypatch.setattr(handler, "image_call", lambda: {"costUsd": 0.04})
    monkeypatch.setattr(handler, "image_ledger", lambda *a, **k: None)
    return state


async def mended(must=None):
    return await handler.mended(SimpleNamespace(id="J"), png("red"), aspect="16:9", s3_prefix="q", name="n", must=must)


BAD, SIDE, FINE = ({"parts": [part("hand", "stumps")]}, {"parts": [part("side", "thumb on top")]}, {"parts": [part()]})


@pytest.mark.asyncio
async def test_a_right_picture_is_looked_at_once_on_neon_and_kept(asked):
    asked.looks = [FINE]
    image, record = await mended(["the gate is open"])
    assert image == png("red") and record["left"] == [] and not record["mended"] and not asked.drawn
    assert [c[0] for c in asked.calls] == ["rc4_close_look_find", "rc4_close_look"]
    assert asked.calls[1][1] == {"parts": [{"part": 1, "what": HAND["what"]}], "must": ["the gate is open"]} and asked.calls[1][2] == 2
    assert asked.calls[1][3] == "gemini-4-neon" and record["looks"][0]["costUsd"] > 0


@pytest.mark.asyncio
async def test_a_wrong_hand_is_put_right_in_the_picture_itself(asked):
    asked.looks = [BAD, SIDE, FINE]
    image, record = await mended()
    assert [r.edit_image for r in asked.drawn] == [png("red"), png("green")] and not asked.drawn[0].reference_images
    assert image == png("blue") and record["mended"] and record["left"] == [] and record["costUsd"] == 0.08 == sum(asked.booked)


@pytest.mark.asyncio
async def test_one_that_stays_wrong_is_not_kept_for_the_first_and_is_said(asked):
    asked.looks = [BAD, BAD, SIDE]
    image, record = await mended()
    assert image == png("red") and not record["mended"] and record["left"][0]["kind"] == "hand" and len(asked.drawn) == core.MENDS


@pytest.mark.asyncio
async def test_a_look_that_cannot_run_changes_nothing_and_says_so(asked):
    asked.fail = {"rc4_close_look"}
    image, record = await mended()
    assert image == png("red") and record["error"] == "no answer" and record["left"] == [] and not asked.drawn
    asked.fail, asked.looks = {"rc4_close_look_find"}, [{"parts": [part(n=n) for n in range(1, 7)]}]
    assert (await mended())[1]["error"] is None and asked.calls[-1][2] == 7  # where to look is not known: part by part
    asked.fail, asked.spots, before = set(), [], len(asked.calls)
    assert (await mended())[1]["left"] == [] and len(asked.calls) == before + 1  # nothing to look at


# --- the keyframe and the last picture -------------------------------------------------------------------------------------


def test_what_is_still_wrong_goes_to_the_page_with_the_frame_s_check():
    checked = {"level": "ok", "items": [{"id": "q1"}], "answers": [], "findings": [], "storySeverity": "acceptable"}
    left = core.problems(BAD, [HAND], [])
    out = core.with_findings(checked, {"left": left})
    assert out["level"] == vq.SOFT and out["findings"][0]["kind"] == core.KIND and [i["id"] for i in out["items"]] == ["q1", "close1"]
    assert core.with_findings(checked, {"left": []}) is checked and core.with_findings(checked, None) is checked
    assert "level" not in core.with_findings({"error": "x"}, {"left": left})


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_a_keyframe_is_asked_for_whole_hands_looked_at_and_stored_put_right(env, monkeypatch, on):  # noqa: F811
    seen = []

    async def mended(job, image, **kw):
        seen.append(kw)
        return png("green"), {"left": [], "costUsd": 0.04}

    monkeypatch.setattr(frame_handler.rc4_close_look_handler, "mended", mended)
    monkeypatch.setattr(frame_handler.settings, "rc4_close_look_enabled", on)
    monkeypatch.setattr(frame_handler.rc3_scene_graph, "names_for_shot", lambda *a, **k: {"P1": "Mira"})
    request, frame = await redraw._draw(env, monkeypatch, on=False, redraw=True)
    assert (core.HANDS in request["prompt"]) is on and ("closeLook" in frame) is on and len(seen) == int(on)


@pytest.mark.asyncio
async def test_a_last_picture_wrong_from_close_by_is_put_right_and_checked_again(studio, monkeypatch):  # noqa: F811
    looks = [{"problems": core.problems(BAD, [HAND], [])}, {"problems": []}]
    musts = []

    async def look(job, image, **kw):
        musts.append(kw["must"])
        return looks.pop(0)

    monkeypatch.setattr(end_handler.close_look, "look", look)
    assert (await make())["wrong"] == [] and len(studio.requests) == 1 and not musts  # off: not looked at
    monkeypatch.setattr(end_handler.get_settings(), "rc4_close_look_enabled", True)
    record = await make()
    first, again = studio.requests[1:]
    assert core.HANDS in first.prompt and "Redraw ONLY that" in again.prompt and again.edit_image == png() and not again.reference_images
    assert record["wrong"] == [] and len(record["tries"]) == 2 and len(studio.checks) == 3 and musts == [None, None]
    always = [{"problems": core.problems(BAD, [HAND], [])}] * 9
    looks.extend(always)
    assert (await make())["wrong"] and len(studio.requests) == 3 + ep.DRAWS + core.MENDS  # still wrong: the clip is not made
