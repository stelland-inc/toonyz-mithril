"""Step 6 story audit (2026-12-19), the six things found in the whole system: a thing keeps its look, a wound and new hair
are asked for, the speaker has a name, hair is asked about from one source, what happens is on screen long enough, and the
approved acting is not answered by a stock list. Invented stories only, Korean and English. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_duration, rc4_approved_acting, rc4_object_look
from app.core import rc3_frame_prompt as fp
from app.core import rc3_visual_qa as vq
from app.core import rc4_clip_story as cs
from app.core import rc4_end_picture as ep
from app.prompts.rc3_performance_lexicon import NUANCES, describe
from app.services import rc3_neighbours as nb
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_frame_generation as frame_handler
from tests import test_rc3_clip_handler as clip_tests
from tests import test_rc3_neighbour_redraw as redraw
from tests.test_rc3_duration import _glance_doc, say, script
from tests.test_rc3_frame_handler import env  # noqa: F401 - a fixture
from tests.test_rc3_frame_prompt import _compile
from tests.test_rc4_clip_story import EN, KO, TAKES_OUT, _clip_env, doc, shot
from tests.test_rc4_end_picture import make, studio  # noqa: F401 - a fixture

LAMP = "an old flashlight"


def scene_of(d):
    return next(iter(d["sceneGraphs"].values()))["graph"]["scene"]


# --- 2. a wound, wet clothes, new hair ---------------------------------------------------------------------------------


@pytest.mark.parametrize("wound", ["bleeding cut on the left cheek", "머리부터 발끝까지 젖음"])
def test_what_is_different_about_somebody_is_read_from_the_staging_and_asked_for(wound):
    d = doc(shot())
    scene_of(d)["entry"]["characters"][0]["condition"] = wound
    scene_of(d)["entry"]["characters"][1]["condition"] = "normal"
    assert fp.now_is(d, "SH1") == {"P1": wound}
    staging = ("STAGING (keep exactly):\nPlace: middle; morning.\n"
               f"In frame: Narin in the center, in the middle ground, standing, wearing a coat, long, {wound}, holding a cup.")
    assert wound not in _compile(staging=staging)["text"]  # what was lost: it stands after the clothes
    made = _compile(staging=staging, now={"C_NARIN": wound})["text"]
    assert made.count(wound) == 1 and f"whatever their picture shows: {wound}." in made


def test_new_hair_wins_over_the_hair_of_the_sheet():
    d = doc(shot(), shots=("SH1", "SH2"))
    scene_of(d)["shots"][0]["events"] = [{"verb": "change_hair", "actor": "P1", "target": None, "to": None, "detail": "cut to a short crop",
                                          "beat_id": "B1", "source_ref": "P0001"}]
    assert fp.now_is(d, "SH1") == {} and fp.now_is(d, "SH2") == {"P1": "hair now: cut to a short crop"}
    made = _compile(now={"C_NARIN": "hair now: cut to a short crop"})["text"]
    assert "short crop" in made and "bangs" not in made and "dark brown" not in made and "Look: female." in made
    assert fp.now_is(None, "SH1") == {} and fp.now_is(d, "none") == {}


# --- 4. one source for hair ----------------------------------------------------------------------------------------------


def test_hair_is_asked_once_as_the_record_has_it():
    items = [{"kind": "identity", "question": "Is Mira's hair the same colour and style as on Mira's sheet (the sheet: black)?"},
             {"kind": "identity", "question": "Is Doyun's hair the same colour and style as on Doyun's sheet?"},
             {"kind": "record_hair", "question": "Does Mira's hair look like this: dark brown, long?"},
             {"kind": "identity", "question": "Is Mira wearing the costume from Mira's sheet (a coat)?"}]
    assert rc4_approved_acting.questions(items, doc(shot()), "SH1") == items[1:]
    assert rc4_approved_acting.questions(items[:2], doc(shot()), "SH1") == items[:2]  # nothing else asks: it stays


# --- 6. the approved acting and the stock list --------------------------------------------------------------------------


ASKS = [("P1", "B1", "미간을 좁히고 날 선 목소리로 따져 묻는다.")]
STOCK = ("PERFORMANCE (keep exactly):\n"
         "Mira: nose wrinkled, upper lip raised, head pulled back, hand raised to keep away, then body rigid, eyes wide and unblinking "
         "(hears a step behind her, then a voice); looking at Doyun. Intent: ask him why. Not a confident nod.\n"
         "Doyun: jaw set, hand to the chest; looking at Mira. Not a smile.")


def test_for_written_acting_the_stock_list_speaks_of_the_face_only():
    said = rc4_approved_acting.as_approved(STOCK, doc(shot(acting=ASKS)), "SH1").split("\n")
    assert said[1] == ("Mira: nose wrinkled, upper lip raised, then eyes wide (hears a step behind her, then a voice); looking at Doyun. "
                       "Intent: ask him why.")
    assert said[2] == STOCK.split("\n")[2]  # nobody wrote his acting: as it was
    assert said[3] == rc4_approved_acting.BODY
    for unwritten in (doc(shot()), None):
        assert rc4_approved_acting.as_approved(STOCK, unwritten, "SH1") == STOCK
    assert rc4_approved_acting.as_approved(None, doc(shot(acting=ASKS)), "SH1") is None


def test_where_nothing_of_the_face_is_left_the_feeling_is_said_in_a_word():
    d, block = doc(shot(acting=ASKS)), "PERFORMANCE (keep exactly):\nMira: hands shaking, body rigid; looking at Doyun."
    assert "Mira: dread; looking at Doyun." in rc4_approved_acting.as_approved(block, d, "SH1", {"Mira": "dread"})
    assert "Mira: looking at Doyun." in rc4_approved_acting.as_approved(block, d, "SH1")


def test_no_expression_of_the_list_moves_a_hand_or_a_body():
    for nuance in NUANCES:
        face = rc4_approved_acting.face_only(describe(nuance, None))
        assert not any(w in face for w in ("hand", "arm", "shoulder", "body", "head", "step", "blink", "breath", "nod")), (nuance, face)


@pytest.mark.parametrize("question,left", [
    ("Does Mira show jaw set, hand raised to keep away?", "Does Mira show jaw set?"),
    ("By the end of the clip, does Mira show jaw set, body rigid?", "By the end of the clip, does Mira show jaw set?"),
    ("Does Mira show body rigid, hands up?", None),
    ("Does Doyun show body rigid, hands up?", "Does Doyun show body rigid, hands up?")])
def test_the_check_asks_what_the_picture_was_asked_for(question, left):
    cues = question.split(" show ")[1].rstrip("?")
    item = {"kind": "expression", "question": question, "correction": f"redraw ({cues})"}
    got = rc4_approved_acting.questions([item], doc(shot(acting=ASKS)), "SH1")
    assert [i["question"] for i in got] == ([left] if left else [])
    if left:
        assert got[0]["correction"] == f"redraw ({left.split(' show ')[1].rstrip('?')})"


# --- 5. long enough to be seen --------------------------------------------------------------------------------------------


def test_a_moment_that_must_land_and_something_done_are_no_glances():
    lines = script([say("B1", 10), say("B2", 10)])
    d = _glance_doc(SH2="insert", SH3="reaction")
    assert rc3_duration.glances(d, lines) == {"SH2", "SH3"}
    d["direction"]["shots"][1]["primary_beat_ids"] = ["B9"]
    d["reading"] = {"must_land": [{"beat_id": "B9", "effect": "the door does not shut"}]}
    assert rc3_duration.glances(d, lines) == {"SH3"}
    d["direction"]["shots"][2]["acting"] = [{"actor_ref": "P1", "instruction": x} for x in ("She looks up.", "She runs.")]
    assert rc3_duration.glances(d, lines) == set()


@pytest.mark.parametrize("event,happens", [
    (None, False), ({"verb": "pick_up", "actor": "P1", "target": "X1"}, True), ({"verb": "exit", "actor": "P2"}, True),
    ({"verb": "open", "actor": "P1", "target": "door"}, True)])
def test_something_done_is_read_from_how_the_shot_leaves_things(event, happens):
    d = doc(shot(acting=[("P1", "B1", "문을 노려본다.")]))
    scene = scene_of(d)
    scene["entry"]["props"] = [{"prop_id": "X1", "description": LAMP, "holder": None, "zone": scene["entry"]["characters"][0]["zone"], "condition": ""}]
    if event:
        target = scene["entry"]["openings"][0]["opening_id"] if event.get("target") == "door" else event.get("target")
        scene["shots"][0]["events"] = [{"to": None, "detail": None, "beat_id": "B1", "source_ref": None, **event, "target": target}]
    assert rc3_duration.something_happens(d, "SH1") is happens


# --- 1. one thing, one look -------------------------------------------------------------------------------------------------


SHOTS = ("SH1", "SH2", "SH3")


def lamp_story(carry="hand"):
    """She takes the lamp out in SH1; SH2 and SH3 open on her holding it."""
    holds = "미라가 낡은 손전등을 들고 서 있다."
    d = doc([shot("SH1", acting=TAKES_OUT, exit_state="미라가 손전등을 비춘다."), shot("SH2", entry=holds), shot("SH3", entry=holds)],
            holding=LAMP, shots=SHOTS)
    return d


def test_a_thing_taken_out_during_a_clip_gets_a_last_picture_with_its_own_look():
    d = lamp_story()
    found = cs.later(d, "SH1", KO, EN)
    assert ep.needed(d, "SH1", found) and not ep.needed(d, "SH2", cs.later(d, "SH2", KO, EN))
    text = ep.prompt(d, "SH1", names=EN, said=KO, found=found, beyond={}, doors=[], look=None, objects=[LAMP])
    label = rc4_object_look.label(LAMP)
    assert f"“{label}”" in text and "미라가 손전등을 비춘다." in text
    asked = [q for q in ep.questions(d, "SH1", found, {}, [], [LAMP]) if q["kind"] == "end_object"]
    assert len(asked) == 1 and label in asked[0]["question"]
    assert not [q for q in ep.questions(d, "SH1", found, {}, []) if q["kind"] == "end_object"]


def test_its_look_is_the_approved_picture_else_the_first_picture_that_shows_it():
    d = lamp_story()
    assert rc4_object_look.sheet_of(d, "SH1", "X1", {"ITEM:X1": {"imageRef": "https://cdn/lamp.png"}}) == "https://cdn/lamp.png"
    assert rc4_object_look.sheet_of(d, "SH1", "X1", {"ITEM:X1": {}}) is None
    assert rc4_object_look.shown_in(d, "SH3", "X1") == ["SH2"]  # not SH1: there it is still in the pocket
    assert rc4_object_look.shown_in(d, "SH1", "X1") == ["SH2", "SH3"]
    for s in scene_of(d)["shots"]:
        s["camera"]["size"] = "CU"
    assert rc4_object_look.shown_in(d, "SH1", "X1") == []  # a face fills the frame
    assert rc4_object_look.shown_in(None, "SH1", "X1") == rc4_object_look.shown_in(d, "SH1", "nothing") == []


def test_only_what_step_3_made_no_picture_of_is_looked_for():
    spec = {"props": [{"entityId": "X1", "heldBy": "P1", "description": LAMP}, {"entityId": "X2", "heldBy": None, "description": "a box"}],
            "knownCharacters": ["P1"]}
    assert rc4_object_look.without_a_sheet(spec, {}) == [{"id": "X1", "name": LAMP}]
    assert rc4_object_look.without_a_sheet(spec, {"ITEM:X1": {"imageRef": "u"}}) == []
    assert rc4_object_look.without_a_sheet(None, {}) == []
    assert rc4_object_look.without_a_sheet({**spec, "framing": {"size": "CU"}}, {}) == []  # a face fills it
    assert rc4_object_look.label("Mira's lamp") == "how Mira's lamp looks"


@pytest.mark.asyncio
async def test_the_first_good_picture_sets_the_look():
    d = lamp_story()
    board = {"storyboard": {"frames": [redraw._sb(s) for s in SHOTS]}}
    runs = redraw.Runs({"SH2": redraw._done("SH2"), "SH3": redraw._done("SH3")})
    found = await nb.look_of(runs, redraw.IDS, d, board, "SH1", "X1")
    assert found == {"shotId": "SH2", "imageKey": "k-SH2", "imageUrl": "https://cdn/SH2.png"}
    assert await nb.look_of(runs, redraw.IDS, d, board, "SH1", "X1", skip={"SH2"}) is None  # it is there already
    runs.frames["SH2"]["status"] = "failed"
    assert (await nb.look_of(runs, redraw.IDS, d, board, "SH1", "X1"))["shotId"] == "SH3"
    assert await nb.look_of(None, redraw.IDS, d, board, "SH1", "X1") is None


@pytest.mark.asyncio
async def test_the_last_picture_is_held_against_the_look_of_the_thing(studio):  # noqa: F811
    sheet = {"name": LAMP, "imageRef": "r", "label": rc4_object_look.only_the_look(LAMP), "asked": rc4_object_look.label(LAMP)}
    await make(sheets=[sheet])
    assert studio.requests[0].reference_labels == [sheet["label"]]
    assert [name for name, _ in studio.checks[0]["sheets"]] == [cs.FIRST_PICTURE, sheet["asked"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("sources,picture", [({"ITEM:X1": {"imageRef": "https://cdn/lamp.png"}}, "https://cdn/lamp.png"),
                                             ({}, "https://cdn/SH2.png")])
async def test_the_clip_looks_it_up(sources, picture):
    d = lamp_story()
    runs = redraw.Runs({"SH2": redraw._done("SH2")})
    board = {"storyboard": {"frames": [redraw._sb(s) for s in SHOTS]}}
    things = await clip_handler._things_taken_out(runs, redraw.IDS, d, board, "SH1", cs.later(d, "SH1", KO, EN), sources)
    assert [(t["name"], t["imageRef"]) for t in things] == [(LAMP, picture)]


@pytest.mark.asyncio
async def test_a_keyframe_is_sent_the_look_once_and_only_with_the_switch(env, monkeypatch):  # noqa: F811
    asked = []

    async def look_of(runs, ids, direction_doc, board, shot_id, prop_id, skip=None, **kw):
        asked.append((prop_id, skip))
        return None if "SH0" in skip else {"shotId": "SH0", "imageKey": "k-SH0", "imageUrl": "https://cdn/SH0.png"}

    monkeypatch.setattr(frame_handler.rc3_neighbours, "look_of", look_of)
    monkeypatch.setattr(frame_handler.rc4_object_look, "without_a_sheet", lambda spec, sources: [
        {"id": "X1", "name": LAMP}, {"id": "X2", "name": "small red bag"}])

    async def drawn(on, neighbours):
        monkeypatch.setattr(frame_handler.settings, "rc4_clip_joins_enabled", on)
        return await redraw._draw(env, monkeypatch, on=neighbours, redraw=True)

    plain, frame = await drawn(False, False)
    assert "objectLooks" not in frame and not asked
    monkeypatch.setattr(frame_handler.rc3_shot_spec, "build", lambda *a, **k: {"framing": {}, "props": [], "visibleCast": []})
    monkeypatch.setattr(frame_handler.settings, "rc3_shot_spec_enabled", True)
    request, frame = await drawn(True, False)
    both = rc4_object_look.only_the_look(f"{LAMP} and the small red bag")
    assert request["reference_labels"].count(both) == 1
    assert frame["objectLooks"] == [{"objects": ["X1", "X2"], "shotId": "SH0", "imageKey": "k-SH0"}]


# --- 3. the speaker's name, and the whole clip ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_a_clip_that_starts_from_its_picture_knows_who_speaks(monkeypatch, on):
    _clip_env(monkeypatch, on)
    seen = []
    real = clip_handler.native_core.label_map
    monkeypatch.setattr(clip_handler.native_core, "label_map", lambda lines, names: seen.append(dict(names)) or real(lines, names))
    await clip_handler.process_rc3_clip("clip-SH2")
    assert clip_tests.FakeSeedance.instances[-1].submits
    assert seen and (seen[0].get("P1") == "Mira") is on


def test_the_checklist_itself_is_as_it_was():
    d = doc(shot(acting=ASKS))
    before = copy.deepcopy(vq.keyframe_checklist(d, "SH1"))
    rc4_approved_acting.questions(before, d, "SH1")
    assert vq.keyframe_checklist(d, "SH1") == before
