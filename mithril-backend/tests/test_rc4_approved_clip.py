"""Spatial ownership, stage 6: a clip is told by the positions its first picture was drawn from (``rc4_clip_from_approved_enabled``,
off). What the record is, what the text says of it, what is held before anything is paid, which pictures a clip waits for, and what an
edited instruction is told. Invented stories and places. Offline and $0."""

from __future__ import annotations

import copy

import pytest

from app.config import Settings, get_settings
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2, rc3_storyboard
from app.core import rc4_approved_clip as ac
from app.core import rc4_approved_picture as ap
from app.core import rc4_clip_story as cs
from app.core import rc4_direction_positions as pos
from app.core import rc4_shot_agreement as ag
from app.core.rc3_handoff_carry import AJAR_GLOSS
from app.services import firestore
from app.workers.handlers import rc3_clip_generation as handler
from tests import test_rc3_clip_handler as clips
from tests import test_rc3_cut_route as cuts
from tests import test_rc3_durable_runtime as _native
from tests import test_rc3_video_route as route
from tests.rc4_e1_support import ev
from tests.test_rc3_clip_handler import env  # noqa: F401 - the fixture
from tests.test_rc3_durable_runtime import lip, native  # noqa: F401 - the fixtures
from tests.test_rc3_transitions import _chain_env
from tests.test_rc4_approved_picture import stored
from tests.test_rc4_direction_positions import PLAN, SCRIPT_OF, person, said
from tests.test_rc4_intent_mismatch import ENTRY
from tests.test_rc4_shot_agreement import JUN, KO, MINA

SWITCH = "rc4_clip_from_approved_enabled"
NAMES = {MINA: "Mina", JUN: "Jun"}


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


def frame(shot="SH1", key="k", status="as_approved", of="k"):
    return {"shotId": shot, "imageKey": key, "approvedPicture": {"status": status, "imageKey": of}}


def told(doc, *, frames=None):
    """The finished STAGING of the first shot, as the clip is sent it, and the record it follows."""
    loaded = ac.opened(ac.loaded(doc, {}, KO, frames if frames is not None else [frame()]))
    clip, names = ac.of(loaded, "SH1"), sg.names_for_shot(loaded, "SH1")
    text = sg.staging_for_shot(loaded, "SH1", {}, continuity=True, sheet_look=True, split_place=True, handoff=True)
    found = cs.later(loaded, "SH1", KO, names)
    if clip is None:
        return cs.staging(text, loaded, "SH1", found)[0], None, names
    later = ac.comes_later(clip, found, names, KO)
    return cs.staging(ac.staging(text, clip, names), loaded, "SH1", later, doors_told=False, whose=lambda lines: ac.whose(lines, clip, names))[0], clip, names


# --- off, and for a picture drawn the older way -----------------------------------------------------------------------------


def test_it_is_off_and_needs_all_it_stands_on():
    assert Settings.model_fields[SWITCH].default is False
    on = {SWITCH: True, "rc4_picture_from_approved_enabled": True, "rc4_position_review_enabled": True, "rc4_shot_agreement_enabled": True,
          "rc3_place_plan_enabled": True, "rc4_staging_versions_enabled": True, "rc3_scene_graph_enabled": True, "rc4_story_in_clips_enabled": True}
    settings = get_settings()
    before = {k: getattr(settings, k) for k in on}
    try:
        for k, v in on.items():
            setattr(settings, k, v)
        assert ac.enabled(settings)
        for k in on:
            setattr(settings, k, False)
            assert not ac.enabled(settings), k
            setattr(settings, k, True)
    finally:
        for k, v in before.items():
            setattr(settings, k, v)


@pytest.mark.parametrize("one,how", [
    ({"imageKey": "k"}, None), (frame(status="not_used"), None), (frame(), ap.AS_APPROVED),
    (frame(of="older"), ap.HELD), (frame(status="held", of=None), ap.HELD), (frame(key=None, of=None), ap.HELD), (None, None)])
def test_how_a_picture_was_drawn_is_read_from_its_own_mark(one, how):
    assert ac.drawn(one) == how


def test_a_shot_whose_picture_was_drawn_the_older_way_is_read_as_before():
    doc = stored([person(MINA), person(JUN, seen="later")])
    for frames in ([], [{"shotId": "SH1", "imageKey": "k"}], [frame(status="not_used")], [frame("SH2")]):
        assert ac.opened(ac.loaded(doc, {}, KO, frames)) == ag.loaded(doc, {}, KO)
    rows = [{"shot_id": "SH1", "start_frame": {"in_frame": [], "doors": [{"door": "front door", "position": "ajar"}]}}]
    assert ac.facts(rows, ag.loaded(doc, {}, KO)) == rows


def _unplanned(key="k"):
    return {"shotId": "SH1", "imageKey": "k", "approvedPicture": ap.kept(ap.NOT_USED, why=ap.NO_PLAN) | {"imageKey": key}}


def test_a_clip_follows_the_approved_positions_where_nobody_planned_the_place():
    """The picture was asked for by the same positions in words; only the layout beforehand is missing (28 of 94 stored shots)."""
    assert ac.drawn(_unplanned()) == ap.AS_APPROVED
    assert ac.drawn(_unplanned("older")) is None and ac.drawn(_unplanned(None)) is None  # another picture, or none drawn yet: as before, never held
    for why in (ap.NO_DATA, ap.NO_STAGING):
        assert ac.drawn({**_unplanned(), "approvedPicture": {**_unplanned()["approvedPicture"], "why": why}}) is None
    loaded = ac.loaded(stored([person(MINA), person(JUN, seen="later")]), {}, KO, [_unplanned()])
    assert ac.of(loaded, "SH1")["later"] == [JUN]


def test_who_is_never_seen_in_the_shot_needs_no_sheet():
    doc = {**stored([person(MINA)]), ac.KEY: {"SH1": {**CLIP, "others": [JUN], "unseen": [JUN], "later": [], "stay": []}}}
    assert ac.never_seen(doc, "SH1") == {JUN} and handler._needs_no_sheet(doc, "SH1", {}) >= {f"CHAR:{JUN}"}
    assert ac.never_seen(doc, "SH2") == set() == ac.never_seen({}, "SH1")


ONLY_MINA = {"in_frame": ({"entity_id": MINA, "screen": "left", "depth": "mid"},), "entry": "미나가 서 있다.", "acting": ((MINA, "듣는다."),)}


@pytest.mark.parametrize("jun,more,never", [
    (person(JUN, seen="no", here=False), {}, True),  # behind the shut door all the while
    (person(JUN, seen="no", here=False), {"events": [ev("enter", JUN, to=ENTRY)]}, False),  # he walks in, though no list of the shot has him
    (person(JUN, seen="no", here=False), {"events": [ev("open", JUN, target="front_door", to="open")]}, False),
    (person(JUN, seen="no", here=False), {"exit_state": "미나와 준호가 마주 선다."}, False),
    (person(JUN, seen="partly"), {}, False), (person(JUN), {}, False)])
def test_only_who_surely_never_comes_into_the_shot_goes_without_a_sheet(jun, more, never):
    doc = stored([person(MINA), jun], [("front door", "closed")], **{**ONLY_MINA, "absent": (JUN,), **more})
    assert (JUN in ac.never_seen(ac.loaded(doc, {}, KO, [frame()]), "SH1")) is never


# --- the record and the text ------------------------------------------------------------------------------------------------


def test_who_comes_in_later_is_told_so_and_whence():
    doc = stored([person(MINA), person(JUN, seen="later", here=False)], [("front door", "closed")], plan=PLAN, absent=(JUN,),
                 events=[ev("open", JUN, target="front_door", to="open"), ev("enter", JUN, to=ENTRY)])
    text, clip, names = told(doc)
    assert clip["later"] == [JUN] and clip["comesBy"] == {JUN: "front_door"}
    line = next(x for x in text.split("\n") if x.startswith("In frame: Jun "))
    assert cs.NOT_YET in line and cs.NOT_YET not in next(x for x in text.split("\n") if x.startswith("In frame: Mina "))
    assert not ac.differs(text, clip, names)
    asked = ac.questions(clip, names, {})
    assert [q["kind"] for q in asked] == ["not_there_yet", "comes_by"] and "front door" in asked[1]["question"].lower()
    assert all(q["severity"] == "soft" for q in asked)
    assert [q["kind"] for q in ac.questions(clip, names, {JUN: {}})] == ["not_there_yet"]  # whence is asked already


def test_somebody_the_words_do_not_bring_in_is_late_when_the_approved_record_says_so():
    doc = stored([person(MINA), person(JUN, seen="later")], entry="미나가 서 있다.")  # nothing in the words says he comes in
    loaded = ag.loaded(doc, {}, KO)
    assert cs.later(loaded, "SH1", KO, NAMES)["people"] == []
    text, clip, names = told(doc)
    assert clip["later"] == [JUN] and clip["comesBy"] == {} and not ac.differs(text, clip, names)
    assert [q["kind"] for q in ac.questions(clip, names, {})] == ["not_there_yet"]


def test_a_door_half_open_is_told_so_and_not_as_a_narrow_gap():
    clip = {"picture": {"people": {}, "doors": {"d1": "ajar", "d2": "ajar"}, "halfOpen": ["d1"]}, "later": [], "ends": [],
            "doorNames": {"d1": "red door", "d2": "blue door"}, "comesBy": {}}
    text = f"Red door is {AJAR_GLOSS} at the start.\nBlue door is ajar at the start.\nThrough the narrow gap of the red door: the yard."
    out = ac.staging(text, clip, {})
    assert out.split("\n") == ["Red door is half open at the start.", f"Blue door is {AJAR_GLOSS} at the start.",
                               "Through the half open red door: the yard."]
    assert not ac.differs(out, clip, {})
    assert [f["code"] for f in ac.differs(text, clip, {})] == ["door_state"]


def test_the_ending_says_only_what_changes_and_both_sides_agree_on():
    clip = {"doorNames": {"d": "wooden front door"}, "picture": {"doors": {"d": "closed"}}, "ends": [
        {"what": "door", "door": "d", "value": "open"}, {"what": "left", "who": MINA, "value": None}, {"what": "posture", "who": JUN, "value": "fallen"},
        {"what": "posture", "who": "nobody_named", "value": "sitting"}]}
    assert ac.ending(clip, NAMES) == "At the end: the front door is open; Mina has left; Jun has fallen."
    assert ac.ending({**clip, "ends": []}, NAMES) is None


def test_the_ends_are_read_from_the_walk_and_only_where_agreed():
    agree, differ = ac.compared.AGREE, ac.compared.DIFFER

    def fact(what, who, status=agree):
        return {"what": what, "who": who, "when": ac.compared.END, "status": status}
    picture = {"people": {MINA: {}, JUN: {}}, "doors": {"d": "closed", "e": "open"}}
    start = {"characters": {MINA: {"present": True, "posture": "standing"}, JUN: {"present": True, "posture": "standing"}}}
    end = {"characters": {MINA: {"present": True, "posture": "sitting"}, JUN: {"present": False}}, "openings": {"d": "open", "e": "open"}}
    facts = [fact("door", "d"), fact("door", "e"), fact("posture", MINA), fact("present", JUN)]
    assert ac._ends(facts, picture, [], start, end) == [
        {"what": "door", "door": "d", "value": "open"}, {"what": "posture", "who": MINA, "value": "sitting"}, {"what": "left", "who": JUN, "value": None}]
    assert ac._ends([{**f, "status": differ} for f in facts], picture, [], start, end) == []


def test_the_place_is_said_once():
    text = "Place: middle of the mill; night.\nNot in frame: Jun (middle of the mill).\nAlso in the place: broom (middle of the mill); jar (the shelf)."
    clip = {"picture": {"people": {}, "doors": {}, "halfOpen": []}, "ends": [], "doorNames": {}, "later": [], "comesBy": {}}
    assert ac.staging(text, clip, {}).split("\n")[1:] == ["Not in frame: Jun.", "Also in the place: broom; jar (the shelf)."]


def test_a_side_and_a_depth_are_the_approved_ones_and_a_place_named_center_is_no_side():
    clip = {"picture": {"people": {MINA: {"side": "right", "depth": "back"}}, "doors": {}, "halfOpen": []}, "ends": [], "doorNames": {}, "later": [], "comesBy": {}}
    out = ac.staging("In frame: Mina in the center, in the foreground, in the bench in the center of the hall, standing.", clip, NAMES)
    assert out == "In frame: Mina at screen right, in the background, in the bench in the center of the hall, standing."
    assert not ac.differs(out, clip, NAMES)


def test_06_is_given_the_same_opening():
    doc = stored([person(MINA, side="left"), person(JUN, seen="later")], entry="미나가 서 있다.")
    loaded = ac.opened(ac.loaded(doc, {}, KO, [frame()]))
    rows = [{"shot_id": "SH1", "start_frame": {"in_frame": [{"ref": MINA, "name": "Mina", "screen": "center", "depth": "back"}, {"ref": JUN, "name": "Jun"}],
                                               "doors": [], "partly_in_frame": [], "not_in_frame": []}}]
    out = ac.facts(cs.facts_as_approved(rows, loaded, KO, ac.later_in), loaded)[0]
    picture = ac.of(loaded, "SH1")["picture"]["people"][MINA]
    assert [w["ref"] for w in out["start_frame"]["in_frame"]] == [MINA] and [w["ref"] for w in out["start_frame"]["not_in_frame"]] == [JUN]
    assert (out["start_frame"]["in_frame"][0]["screen"], out["start_frame"]["in_frame"][0]["depth"]) == (picture["side"], picture["depth"])


# --- the guard: every planted fault is held, and the right text is not ---------------------------------------------------------


def _whole():
    return told(stored([person(MINA, side="left", depth="mid"), person(JUN, side="right", depth="mid")], [("front door", "open")], door="open"))


def test_the_text_made_from_the_record_is_never_held():
    text, clip, names = _whole()
    assert clip and ac.differs(text, clip, names) == []


@pytest.mark.parametrize("fault,code", [
    (lambda t: "\n".join(x for x in t.split("\n") if not x.startswith("In frame: Jun ")), "person_missing"),
    (lambda t: t.replace("In frame: Jun ", "In frame: Tae "), "person_not_in_it"),
    (lambda t: t + "\nIn frame: Tae at screen left, standing.", "person_not_in_it"),
    (lambda t: t.replace("at screen left", "@").replace("at screen right", "at screen left").replace("@", "at screen right"), "sides_swapped"),
    (lambda t: t.replace(" is open at the start", " is closed at the start"), "door_state"),
    (lambda t: t.replace("In frame: Mina at screen left", f"In frame: Mina at screen left; {cs.NOT_YET}"), "person_missing"),
])
def test_a_planted_fault_is_held(fault, code):
    text, clip, names = _whole()
    wrong = fault(text)
    assert wrong != text
    found = ac.named(ac.differs(wrong, clip, names), clip, names)
    assert code in {f["code"] for f in found} and ac.held(found)
    assert ac.message(found).startswith(ac.HOLD) and "None" not in ac.message(found)


def test_somebody_told_as_there_who_only_comes_in_later_is_held():
    text, clip, names = told(stored([person(MINA), person(JUN, seen="later")]))
    wrong = text.replace(f"; {cs.NOT_YET}, only once the STORY brings them in.", ".")
    assert wrong != text and [f["code"] for f in ac.differs(wrong, clip, names)] == ["person_too_early"]


def test_one_step_aside_is_told_and_holds_nothing():
    text, clip, names = _whole()
    found = ac.differs(text.replace("In frame: Mina at screen left", "In frame: Mina in the center"), clip, names)
    assert [f["code"] for f in found] == ["one_step_aside"] and not ac.held(found)


# --- which pictures a clip waits for -----------------------------------------------------------------------------------------


def _plan(*ids, going_on=None):
    return {"plan": {"jobs": [{"shot_ids": [i]} for i in ids]}, **({"goingOn": going_on} if going_on is not None else {})}


def test_a_clip_waits_for_its_own_picture_and_the_one_it_goes_straight_on_from():
    plan = _plan("A", "B", "C", "D", going_on={"B": "A"})
    ready = {"B", "C"}
    assert ac.waits_for(plan, "A", ready) == ["A"] and ac.waits_for(plan, "B", ready) == ["A"]
    assert ac.waits_for(plan, "C", ready) == [] and ac.waits_for(plan, "D", ready) == ["D"]
    # a plan that recorded nothing of it: the shot before, to be on the safe side
    assert ac.waits_for(_plan("A", "B", "C"), "C", {"C"}) == ["B"] and ac.waits_for(_plan("A", "B"), "A", {"A"}) == []


def test_the_mark_travels_with_its_picture_through_a_restore():
    mine = {"status": "as_approved", "imageKey": "A"}
    entry = rc3_storyboard.history_entry({"imageKey": "A", "prompt": "p", "status": "done", "approvedPicture": mine})
    now = {"imageKey": "B", "prompt": "p", "status": "done", "approvedPicture": {"status": "held", "imageKey": None}, "history": [entry]}
    assert ac.drawn({**now, **rc3_storyboard.restore_frame(now, "A", "p")}) == ap.AS_APPROVED
    older = {**now, "history": [{k: v for k, v in entry.items() if k != "approvedPicture"}]}
    assert ac.drawn({**older, **rc3_storyboard.restore_frame(older, "A", "p")}) is None
    plain = {"imageKey": "B", "prompt": "p", "history": [rc3_storyboard.history_entry({"imageKey": "A", "prompt": "p", "status": "done"})]}
    assert "approvedPicture" not in rc3_storyboard.restore_frame(plain, "A", "p")


# --- an edited instruction ---------------------------------------------------------------------------------------------------


CLIP = {"picture": {"people": {MINA: {}}, "doors": {"d": "closed"}}, "later": [JUN], "others": ["T"], "doorNames": {"d": "front door"},
        "ends": [{"what": "door", "door": "d", "value": "open"}]}


@pytest.mark.parametrize("text,codes", [
    ("Mina looks up. Jun steps in by the front door.", []),
    ("Mina looks at the closed door. The front door is open by the end.", []),
    ("Tae stands behind Mina.", ["person_not_in_it"]),
    ("Mina thinks of Tae. Tae is not here.", []),
    ("Jun stands by the wall while Mina reads.", ["person_too_early"]),
    ("Mina reads. Jun stands by the wall.", []),
    ("", []),
])
def test_only_a_sure_contradiction_is_told(text, codes):
    names = {**NAMES, "T": "Tae"}
    assert [f["code"] for f in ac.contradicts(text, CLIP, names)] == codes


def test_a_door_in_a_state_it_never_has_is_told():
    still = {**CLIP, "ends": []}
    assert [(f["code"], f["doorName"]) for f in ac.contradicts("The front door stands wide open.", still, NAMES)] == [("door_state", "front door")]
    assert ac.contradicts("The front door is shut.", still, NAMES) == [] == ac.contradicts("The front door is open.", CLIP, NAMES)


def test_the_warnings_are_of_the_edited_shots_drawn_as_approved():
    doc = stored([person(MINA)], [("front door", "open")], door="open", in_frame=({"entity_id": MINA, "screen": "left", "depth": "mid"},))
    plan = {"jobs": [{"job_id": "J1", "shot_ids": ["SH1"]}, {"job_id": "J2", "shot_ids": ["SH2"]}]}
    text = {"jobs": [{"job_id": "J1", "provider_prompt": "Jun stands beside Mina."}, {"job_id": "J2", "provider_prompt": "Jun stands."}]}
    clip = ac.of_shot(doc, "SH1")
    assert JUN in clip["others"]
    out = ac.warnings(doc, {}, [frame(), frame("SH2")], text, plan, ["SH1"])
    assert list(out) == ["SH1"] and out["SH1"]["imageKey"] == frame()["imageKey"] and [f["code"] for f in out["SH1"]["found"]] == ["person_not_in_it"]
    assert ac.warnings(doc, {}, [{"shotId": "SH1", "imageKey": "k"}], text, plan, ["SH1"]) == {"SH1": None}


# --- the chain -----------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_picture_that_is_not_ready_holds_its_own_clip_and_the_chain_goes_on(env, monkeypatch):  # noqa: F811
    queue = env.queue
    made = queue.create_rc3_clip_job

    async def create(request, user_id):
        if request.shot_id == "SH2":
            raise firestore.Rc3StoryboardRefused(ac.REFUSED, ac.waits_message(["SH2"]))
        return await made(request, user_id)
    monkeypatch.setattr(queue, "create_rc3_clip_job", create)
    env.job.rc3_chain = True
    env.runs.plan = {**env.runs.plan, "audioMode": "silent_draft"}
    await handler.process_rc3_clip(env.job.id)
    after = env.runs.clips
    assert after["SH1"]["status"] == "done", after["SH1"].get("error")
    assert after["SH2"]["error"]["code"] == ac.PICTURE_FIRST and after["SH3"]["status"] == "queued" and len(env.enqueued) == 1


# --- asked for on the server -----------------------------------------------------------------------------------------------------


NEEDED = (SWITCH, "rc4_picture_from_approved_enabled", "rc4_position_review_enabled", "rc4_shot_agreement_enabled", "rc3_place_plan_enabled",
          "rc4_staging_versions_enabled", "rc3_scene_graph_enabled", "rc4_story_in_clips_enabled")


def switched(monkeypatch, on=True):
    for name in NEEDED:
        monkeypatch.setattr(get_settings(), name, on if name == SWITCH else True)


def _runs():
    """Three shots; the picture of SH2 is drawn from older words."""
    runs = route._new_plan()
    runs.storyboard = route._three_shot_storyboard("sd2", {"SH2": "S2-new"})
    runs.frames = route._three_frames()
    runs.plan["framePrompts"]["SH2"] = route._text("SH2", "S2-new")
    runs.plan["goingOn"] = {}
    return runs


@pytest.mark.asyncio
async def test_one_picture_that_is_not_ready_holds_its_own_clip_only(monkeypatch):
    switched(monkeypatch)
    runs = _runs()
    service, _ = route._service(monkeypatch, runs)
    await service.create_rc3_clip_job(route.CLIP_REQUEST, "u1")
    assert [s for s, _ in runs.upserts] == ["SH1", "SH3"]  # the chain leaves SH2 out
    for going_on, held in (({}, "SH2"), ({"SH3": "SH2"}, "SH3")):
        runs.plan["goingOn"] = going_on
        with pytest.raises(firestore.Rc3StoryboardRefused) as exc:
            await service.create_rc3_clip_job(route.CLIP_REQUEST.model_copy(update={"shot_id": held}), "u1")
        assert exc.value.reason == ac.REFUSED and "SH2" in str(exc.value)


@pytest.mark.asyncio
async def test_off_one_such_picture_holds_every_clip_as_before(monkeypatch):
    switched(monkeypatch, on=False)
    service, _ = route._service(monkeypatch, _runs())
    with pytest.raises(firestore.Rc3StoryboardRefused) as exc:
        await service.create_rc3_clip_job(route.CLIP_REQUEST, "u1")
    assert exc.value.reason == "storyboard_not_approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("on,ready,refused", [(True, False, True), (True, True, False), (False, False, False)])
async def test_the_final_video_still_waits_for_every_picture(monkeypatch, on, ready, refused):
    switched(monkeypatch, on)
    runs = _runs()
    if ready:
        runs.frames = route._three_frames({"SH2": "S2-new"})
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: runs)
    made = []

    async def create_cut(*args):
        made.append(args)
    runs.create_cut = create_cut
    service, _ = route._service(monkeypatch, runs)
    if refused:
        with pytest.raises(firestore.Rc3StoryboardRefused) as exc:
            await service.create_rc3_cut_job(cuts.request(clips=[cuts.clip("SH1")]), "u1")
        assert exc.value.reason == "storyboard_not_approved" and not made
    else:
        await service.create_rc3_cut_job(cuts.request(clips=[cuts.clip("SH1")]), "u1")
        assert made


# --- one clip, from the job to the request ------------------------------------------------------------------------------------------


def _job(monkeypatch, doc, on=True, mark="as_approved"):
    state = _chain_env(monkeypatch, kinds=("establishing", "cut_in", "cut_out"))
    switched(monkeypatch, on)
    state.runs.direction.update(copy.deepcopy(doc), directionDigest=state.runs.direction["directionDigest"],
                                assets=state.runs.direction.get("assets") or [])
    graph_digest = state.runs.direction["directionDigest"]
    state.runs.direction["sceneGraphDigest"] = graph_digest
    state.runs.run["storyPack"] = {"entities": [{"entity_id": k, "display_name": v} for k, v in KO.items()]}
    for f in state.runs.frames:
        f["approvedPicture"] = {"status": mark, "imageKey": f["imageKey"]}
    state.runs.plan = {**state.runs.plan, "goingOn": {}}
    state.job.rc3_shot_id = "SH1"
    state.runs.clips["SH1"] = {"shotId": "SH1", "status": "queued", "order": 0}
    return state


LATE = dict(entry="미나가 서 있다.")


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_clip_is_sent_the_approved_opening_and_keeps_what_it_was_told(monkeypatch):
    doc = stored([person(MINA), person(JUN, seen="later")], **LATE)
    state = _job(monkeypatch, doc)
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    sent = clips.FakeSeedance.instances[-1].submits[0][0].prompt
    line = next(x for x in sent.split("\n") if x.startswith("In frame: Jun "))
    assert cs.NOT_YET in line and [p["id"] for p in clip["approvedClip"]["later"]] == [JUN] and not clip["approvedClip"]["found"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on,mark", [(False, "as_approved"), (True, "not_used")])
async def test_off_or_with_an_older_picture_the_request_is_the_same(monkeypatch, on, mark):
    doc = stored([person(MINA), person(JUN, seen="later")], **LATE)
    sent = []
    for switch, how in ((False, "not_used"), (on, mark)):
        state = _job(monkeypatch, doc, switch, how)
        await handler.process_rc3_clip("clip-SH2")
        clip = state.runs.clips["SH1"]
        assert clip["status"] == "done", clip.get("error")
        assert clip.get("approvedClip") is None and ("approvedClip" in clip) is switch
        sent.append(clips.FakeSeedance.instances[-1].submits[0][0].model_dump())
    assert sent[0] == sent[1] and cs.NOT_YET not in sent[0]["prompt"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("fault", ["held_picture", "text"])
async def test_nothing_is_paid_for_a_clip_that_would_open_otherwise(monkeypatch, fault):
    doc = stored([person(MINA), person(JUN, seen="later")], **LATE)
    state = _job(monkeypatch, doc, mark="held" if fault == "held_picture" else "as_approved")
    if fault == "text":
        monkeypatch.setattr(cs, "staging", lambda text, *a, **k: (text, []))  # the note that he is not there yet is lost
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == (ac.PICTURE_FIRST if fault == "held_picture" else ac.HOLD)
    assert not any(s.submits for s in clips.FakeSeedance.instances) and not state.credits.rows


# --- the independent review of 2026-12-29 --------------------------------------------------------------------------------------------


LEFT_RIGHT = [{"entity_id": MINA, "screen": "left", "depth": "mid"}, {"entity_id": JUN, "screen": "right", "depth": "mid"}]


def called(monkeypatch, one, other):
    from tests import test_rc4_intent_mismatch as im
    from tests.test_rc4_shot_agreement import named
    monkeypatch.setattr(im, "named", lambda c, z=None, name=None, **e: named(c, z, {MINA: one, JUN: other}[c], **e))


@pytest.mark.parametrize("one,other", [("Min", "Min Jun"), ("Min Jun", "Min"), ("Guard", "Guard"), ("J. (Old) Kim", "J.")])
@pytest.mark.parametrize("late", [False, True])
@pytest.mark.parametrize("turned", [False, True])
def test_names_that_begin_alike_and_two_of_one_name_keep_their_own_lines(monkeypatch, one, other, late, turned):
    called(monkeypatch, one, other)
    people = [person(MINA, side="left", depth="mid"), person(JUN, seen="later") if late else person(JUN, side="right", depth="mid")]
    text, clip, names = told(stored(people, in_frame=LEFT_RIGHT[::-1] if turned else LEFT_RIGHT))
    assert ac.differs(text, clip, names) == []
    lines = [x for x in text.split("\n") if x.startswith("In frame: ")]
    assert len(lines) == 2 and sum(cs.NOT_YET in x for x in lines) == late
    assert any(x.startswith(f"In frame: {one} at screen left") and cs.NOT_YET not in x for x in lines), lines
    # ... and what would be told of the wrong one of them is still held
    bad = "\n".join(x.replace(" at screen left", " at screen right") if x.startswith(f"In frame: {one} at screen left") else x for x in text.split("\n"))
    if one != other:
        assert ac.held(ac.differs(bad, clip, names))


def record_of(doors, names, half=(), people=None):
    return {"picture": {"people": people or {}, "doors": doors, "halfOpen": list(half), "hidden": []}, "later": [], "ends": [], "others": ["O"],
            "doorNames": names, "comesBy": {}}


def test_doors_called_the_same_are_compared_together_and_a_look_is_no_state():
    two = record_of({"a": "open", "b": "closed"}, {"a": "wooden door", "b": "wooden door"})
    right = "Wooden door is closed at the start.\nWooden door is open at the start."
    assert ac.differs(right, two, {}) == []
    assert [f["code"] for f in ac.differs(right.replace("closed", "open"), two, {})] == ["door_state"]
    half = record_of({"a": "ajar", "b": "ajar"}, {"a": "wooden door", "b": "wooden door"}, half=["b"])
    made = ac.staging("Wooden door is ajar at the start.\nWooden door is ajar at the start.", half, {})
    assert made.count("half open") == 1 and ac.differs(made, half, {}) == []
    look = record_of({"a": "open"}, {"a": "front door"})
    line = "Front door (white door, its glass panel is closed by a curtain) is open at the start."
    assert ac.differs(line, look, {}) == [] and ac.held(ac.differs(line.replace("is open", "is closed"), look, {}))


def test_somebody_with_no_side_told_is_still_found():
    alone = record_of({}, {}, people={"M": {"side": None, "depth": None}})
    assert ac.differs("In frame: Mina, standing.", alone, {"M": "Mina"}) == []


def test_a_longer_name_does_not_say_the_shorter_one():
    clip = record_of({}, {})
    assert ac.contradicts("Jo Min is standing by the window.", clip, {"O": "Min", "J": "Jo Min"}) == []
    assert ac.contradicts("Min is standing by the window.", clip, {"O": "Min", "J": "Jo Min"})


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_clip_says_that_the_approved_opening_wins_over_the_words(monkeypatch, on):
    doc = stored([person(MINA, side="right"), person(JUN, side="left")], entry="미나와 준호가 나란히 서 있다.", in_frame=LEFT_RIGHT)
    state = _job(monkeypatch, doc, on)
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["status"] == "done"
    sent = clips.FakeSeedance.instances[-1].submits[0][0].prompt
    assert (cs.WINS_AS_APPROVED in sent, cs.WINS in sent) == (on, not on)
    assert ("- The clip opens on: “" in sent) is not on and "미나와 준호가 나란히 서 있다." in sent


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("fault", ["text", "picture"])
async def test_a_render_already_paid_for_is_finished_whatever_is_found(monkeypatch, fault):
    state = _job(monkeypatch, stored([person(MINA), person(JUN, seen="later")], **LATE))
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(cs, "hold" if fault == "picture" else "staging", (lambda *a: "too early") if fault == "picture" else (lambda text, *a, **k: (text, [])))
    state.runs.clips["SH1"].update(status="generating", jobId=state.job.id, seedanceTaskId="paid")
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    assert not any(s.submits for s in clips.FakeSeedance.instances) and (fault == "picture" or clip["approvedClip"]["found"])


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_who_stands_behind_a_shut_door_does_not_hold_the_clip_for_its_picture(monkeypatch):
    frame_ = [{"entity_id": MINA, "screen": "left", "depth": "fore"}, {"entity_id": JUN, "screen": "right", "depth": "mid"}]
    doc = stored([person(MINA, side="left"), person(JUN)], [("front door", "closed")], door="closed", in_frame=frame_, entry="미나가 문 앞에 서 있다.",
                 events=[ev("open", MINA, target="front_door", to="open")])
    state = _job(monkeypatch, doc)
    for f in state.runs.frames:
        f["sentPrompt"] = "Mina stands at the closed front door and listens: Jun has just knocked."
        f["notYetInPicture"] = {"imageKey": f["imageKey"], "people": [], "items": []}
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["status"] == "done", state.runs.clips["SH1"].get("error")


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_an_instruction_that_says_otherwise_is_recorded_and_holds_nothing(monkeypatch):
    state = _job(monkeypatch, stored([person(MINA), person(JUN, seen="later")], **LATE))
    state.runs.plan = copy.deepcopy(state.runs.plan)
    job = next(j for j in state.runs.plan["generation"]["jobs"] if "SH1" in str(j))
    job["provider_prompt"] = "Jun stands beside Mina as the shot opens."
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    assert [(f["code"], f["whoName"]) for f in clip["approvedClip"]["instruction"]] == [("person_too_early", "Jun")]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("bad", [False, True])
async def test_a_refused_paid_render_buys_no_other_with_a_text_that_is_held(native, monkeypatch, bad):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_story_in_clips_enabled", True)
    monkeypatch.setattr(handler.rc4_approved_clip, "of", lambda *a: record_of({}, {}))
    monkeypatch.setattr(handler.rc4_approved_clip, "differs", lambda *a: [{"code": "person_missing", "hold": True, "who": MINA}] if bad else [])
    clips.FakeSeedance.statuses = ["failed", "completed"]
    native.heard = [_native._words("도와줘")]
    native.runs.clips["SH1"].update(status="generating", seedanceTaskId="paid", jobId=native.job.id)
    await handler.process_rc3_clip(native.job.id)
    clip = native.runs.clips["SH1"]
    assert clip["status"] == ("failed" if bad else "done") and sum(len(s.submits) for s in clips.FakeSeedance.instances) == (0 if bad else 1)
    if bad:
        assert clip["error"]["code"] == ac.HOLD and "Nothing was" not in clip["error"]["message"] and clip["approvedClip"]["found"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_the_short_text_is_not_used_for_a_clip_of_the_approved_positions(monkeypatch):
    state = _job(monkeypatch, stored([person(MINA), person(JUN, seen="later")], **LATE))
    monkeypatch.setattr(handler.settings, "rc4_compact_prompt_enabled", True)
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["status"] == "done" and cs.NOT_YET in clips.FakeSeedance.instances[-1].submits[0][0].prompt


def test_doors_of_one_name_that_all_stand_alike_are_held_with_one_line_only():
    both = record_of({"a": "closed", "b": "closed"}, {"a": "front door", "b": "front door"})
    assert ac.held(ac.differs("Front door is open at the start.", both, {})) and ac.differs("Front door is closed at the start.", both, {}) == []


def test_two_of_one_name_are_not_warned_of():
    clip = {**record_of({}, {}), "later": ["L"]}
    assert ac.contradicts("Guard is standing by the gate.", clip, {"O": "Jun", "L": "Guard", "M": "Guard"}) == []


@pytest.mark.asyncio
@pytest.mark.usefixtures("rc3_project_access_allowed")
@pytest.mark.parametrize("fails", [True, False])
async def test_an_edit_is_saved_though_it_could_not_be_compared(monkeypatch, fails):
    service = route._EditService()
    service.list_frames = lambda *a: _nothing()
    monkeypatch.setattr(route.route, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(ac, "enabled", lambda _s: True)
    if fails:
        monkeypatch.setattr(ac, "warnings", lambda *a: 1 / 0)
    answer = await route.route.edit_rc3_video_prompt(route._edit_request(), route.USER)
    assert answer.prompt_revision == 1 and service.kwargs["prompt_warnings"] == {"SH1": None}


async def _nothing():
    return []


# --- the clip's last picture (stage 6D, 2026-12-29) --------------------------------------------------------------------------------


def _ending(*end, words=None, last="미나와 준호가 마주 서 있다.", **shot):
    """The first shot with who is there at its end; Jun comes in during it, by a door that stands open."""
    doc = stored([person(MINA), person(JUN, seen="later")], **{**LATE, "door": "open", **shot})
    shots = doc["direction"]["shots"]
    shots[0]["exit_state"] = last
    if words is not None:
        shots[0]["camera_movement"] = words
    data = said([person(MINA), person(JUN, seen="later")], end=[person(w, first=False, here=here) for w, here in end])
    return {**doc, pos.KEY: pos.record({"shots": shots}, [data, said()], SCRIPT_OF, None)}


@pytest.mark.parametrize("end,stay", [
    ([(MINA, True), (JUN, True)], [JUN]),
    ([(MINA, True), (JUN, False)], []),  # gone again by then: in neither picture
    ([(MINA, True)], []),                # nobody says: the sheet is sent, as before
])
def test_who_comes_in_and_stays_is_in_the_last_picture(end, stay):
    loaded = ac.loaded(_ending(*end), {}, KO, [frame()])
    assert ac.of(loaded, "SH1")["later"] == [JUN] and ac.in_the_last_picture(loaded, "SH1") == set(stay)
    assert ac.in_the_last_picture(ac.loaded(_ending(*end), {}, KO, [frame(status="not_used")]), "SH1") == set()


def test_somebody_staging_has_out_of_the_place_at_the_end_is_not_in_the_last_picture():
    doc = _ending((MINA, True), (JUN, True), events=[ev("exit", JUN)])
    assert ac.in_the_last_picture(ac.loaded(doc, {}, KO, [frame()]), "SH1") == set()


@pytest.mark.parametrize("ends_in,front,arch,seen", [
    ("flat", "closed", "open", True), ("hall", "closed", "open", False), ("hall", "open", "closed", True),
    ("stairs", "closed", "open", False),  # his own way out stands open, the door before him does not
    ("stairs", "open", "ajar", True), ("window", "closed", "open", True)])  # another part of the same room
def test_who_a_shut_door_may_stand_before_is_not_in_sight(ends_in, front, arch, seen):
    def at(jun):
        return {"characters": {MINA: {"present": True, "zone": "flat"}, JUN: {"present": True, "zone": jun}}, "openings": {"front": front, "arch": arch}}

    openings = {"front": {"between": ["flat", "hall"]}, "arch": {"between": ["hall", "stairs"]}}
    assert ac._in_sight(JUN, {"people": {MINA: {}}}, at("hall"), at(ends_in), openings) is seen


@pytest.mark.parametrize("more", [
    {"events": [ev("close", MINA, target="front_door", to="closed")]},  # shut out again: "there" is said of who is just outside too
    {"last": "준호는 화면 밖에 서 있고 미나만 보인다."}, {"last": "준호의 목소리만 들리고 미나가 고개를 든다."},
    {"last": "Mina stands alone; 준호 is no longer in frame."},
    {"last": "문틈에 준호의 그림자만 비치고 미나가 고개를 든다."}, {"last": "Mina listens; only 준호's shadow falls across the floor."},
    {"last": "문틈으로 준호의 그림자가 비친다."}, {"last": "준호의 발소리가 멈춘다."}, {"last": "문밖에서 준호의 기척이 난다."}, {"last": "유리 너머로 준호의 실루엣이 보인다."}, {"last": "준호's silhouette behind the frosted glass."},
    {"last": "미나가 고개를 든다."},  # the approved last moment does not name him: he may not be in it
])
def test_who_is_not_surely_seen_at_the_end_keeps_their_sheet(more):
    assert ac.in_the_last_picture(ac.loaded(_ending((MINA, True), (JUN, True), **more), {}, KO, [frame()]), "SH1") == set()


@pytest.mark.parametrize("last", ["미나와 준호가 그림자 속에 서 있다.", "미나와 준호가 그림자가 진 벽에 기대선다.", "Mina and 준호 stand in the shadow of the wall."])
def test_who_stands_in_a_shadow_is_seen(last):
    assert ac.in_the_last_picture(ac.loaded(_ending((MINA, True), (JUN, True), last=last), {}, KO, [frame()]), "SH1") == {JUN}


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on,last,stays,mode", [
    (True, True, True, "first_frame"), (False, True, True, "omni_reference"), (True, False, True, "omni_reference"), (True, True, False, "omni_reference")])
async def test_a_clip_somebody_comes_into_opens_on_its_picture_and_ends_on_the_last_one(monkeypatch, on, last, stays, mode):
    state = _job(monkeypatch, _ending((MINA, True), (JUN, stays)), on)
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_end_picture_enabled", last)
    made = []

    async def make(job, **kw):
        made.append([s["name"] for s in kw["sheets"]])
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    for f in state.runs.frames:
        f["references"] = [{"assetId": f"CHAR:{MINA}"}]
    state.runs.plan = copy.deepcopy(state.runs.plan)  # shared by the test files
    for j in state.runs.plan["plan"]["jobs"]:
        j["reference_ids"] = [f"CHAR:{MINA}", f"CHAR:{JUN}"]
    state.runs.direction["assetSources"] = {f"CHAR:{w}": {"imageRef": f"https://cdn/{w}.png", "name": NAMES[w]} for w in (MINA, JUN)}
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    sent = clips.FakeSeedance.instances[-1].submits[0][0]
    assert clip["frameMode"] == mode and sent.bind_frames is (mode == "first_frame")
    assert len(made) == (mode == "first_frame") and sent.image_end_url == ("https://cdn/end.png" if made else None)
    assert not made or len(made[0]) == 1 and not sent.reference_image_urls  # the late one's sheet went into the last picture only


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("words,closer,mode", [
    ("카메라가 오른쪽으로 부드럽게 수평 이동한다.", True, "omni_reference"), ("The camera pans left with Mina.", True, "omni_reference"),
    ("카메라를 고정한다.", True, "first_frame"), ("Locked-off static camera.", False, "first_frame"),
    ("미나의 얼굴로 천천히 밀고 들어간다.", True, "first_frame"), ("미나의 얼굴로 천천히 밀고 들어간다.", False, "omni_reference")])
async def test_a_camera_that_ends_elsewhere_gets_no_last_picture_and_whoever_comes_in_keeps_their_sheet(monkeypatch, words, closer, mode):
    """Test 6D: the last picture kept the framing of the first, so a camera that slid was refused every time and the clip held for good."""
    doc = _ending((MINA, True), (JUN, True), words=words)
    assert ac.in_the_last_picture(ac.loaded(doc, {}, KO, [frame()]), "SH1") == {JUN}  # but for the camera, they would be in it
    state = _job(monkeypatch, doc, True)
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_end_picture_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_end_picture_closer_enabled", closer)
    made = []

    async def make(job, **kw):
        made.append(kw["moves_closer"])
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    for f in state.runs.frames:
        f["references"] = [{"assetId": f"CHAR:{MINA}"}]
    state.runs.plan = copy.deepcopy(state.runs.plan)  # shared by the test files
    for j in state.runs.plan["plan"]["jobs"]:
        j["reference_ids"] = [f"CHAR:{MINA}", f"CHAR:{JUN}"]
    state.runs.direction["assetSources"] = {f"CHAR:{w}": {"imageRef": f"https://cdn/{w}.png", "name": NAMES[w]} for w in (MINA, JUN)}
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    sent = clips.FakeSeedance.instances[-1].submits[0][0]
    assert clip["frameMode"] == mode and bool(made) is (mode == "first_frame")
    # never without both: either their sheet goes to the video model, or they are drawn with it in the last picture
    assert bool(sent.image_end_url) is bool(made) and bool(sent.reference_image_urls) is not bool(made)
    if made:
        assert made == [words if "밀고" in words else None]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_who_comes_in_unlisted_keeps_their_sheet_where_the_clip_takes_its_pictures_references(monkeypatch):
    """With RC4_CLIP_KEYFRAME_REFS_ENABLED the list is made again of the shot's own and the picture's: Jun is in neither, only in the plan's."""
    state = _job(monkeypatch, _ending((MINA, True), (JUN, True), words="카메라가 오른쪽으로 부드럽게 수평 이동한다."), True)
    for switch in ("rc3_first_frame_mode_enabled", "rc4_end_picture_enabled", "rc4_clip_keyframe_refs_enabled"):
        monkeypatch.setattr(handler.settings, switch, True)
    for f in state.runs.frames:
        f["references"] = [{"assetId": f"CHAR:{MINA}", "imageRef": "https://cdn/m.png"}]
    state.runs.plan = copy.deepcopy(state.runs.plan)  # shared by the test files
    for j in state.runs.plan["plan"]["jobs"]:
        j["reference_ids"] = [f"CHAR:{MINA}", f"CHAR:{JUN}"]
    state.runs.direction["direction"]["shots"][0]["asset_ids"] = [f"CHAR:{MINA}"]
    state.runs.direction["assetSources"] = {f"CHAR:{w}": {"imageRef": f"https://cdn/{w}.png", "name": NAMES[w]} for w in (MINA, JUN)}
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    assert clip["frameMode"] == "omni_reference" and clip["keyframeRefs"]["own"] == [f"CHAR:{MINA}", f"CHAR:{JUN}"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("on", [True, False])
async def test_the_last_picture_is_told_and_asked_of_its_doors_only_for_a_clip_of_the_approved_positions(monkeypatch, on):
    state = _job(monkeypatch, _ending((MINA, True), (JUN, True)), on)
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_end_picture_enabled", True)
    monkeypatch.setattr(handler.rc4_end_picture, "needed", lambda *a, **k: True)
    seen, made = [], []
    door = {"key": "D", "name": "Barn door", "kind": "hinged", "where": None, "moved": True, "wasShut": True, "held": False, "state": "open", "edge": "left",
            "other": "right", "into": "here", "depth": None, "way": None, "edgeOn": False}

    async def place(*a):
        return {"record": {"rooms": [], "openings": []}, "camera": {"room": "R", "x": 0.0, "y": 0.0}}

    async def make(job, **kw):
        made.append((kw["text"](None), [q["kind"] for q in kw["questions"]], kw))
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    monkeypatch.setattr(handler, "_place_of_the_picture", place)
    monkeypatch.setattr(handler.rc4_end_picture, "doors_at_end", lambda d, k, record, camera, aspect: seen.append((camera["room"], round(aspect, 2))) or [door])
    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["status"] == "done", state.runs.clips["SH1"].get("error")
    ((told, asked, kw),) = made
    assert seen == ([("R", 1.78)] if on else [])
    assert ("Barn door already stands open" in told) is on and ("end_hinge" in asked) is on and ("end_doorway" in asked) is on
    assert ("does not vanish" in told) is on and ("end_held" in asked) is on and bool(kw["mend_words"]) is on
    assert ("WHERE EACH PERSON IS" in told) is on and ("end_where" in asked) is on and ("end_leaves" in asked) is on
    assert not on or "Barn door stands open by now" in kw["mend_words"](["x"], [])
    assert bool(kw["door_first"]) is on  # test 6D-2: the door is opened alone, before anybody is drawn into the picture
    assert not on or "Barn door stands open by now" in kw["door_first"]["text"](None) and "end_hinge" in [q["kind"] for q in kw["door_first"]["questions"]]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_a_last_picture_that_failed_after_something_was_paid_keeps_that_on_the_clip(monkeypatch):
    state = _job(monkeypatch, _ending((MINA, True), (JUN, True)), True)
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_end_picture_enabled", True)
    monkeypatch.setattr(handler.rc4_end_picture, "needed", lambda *a, **k: True)
    paid = {"imageUrl": None, "opened": {"imageKey": "door"}, "spentUsd": 0.05}

    async def make(job, **kw):
        raise handler.rc4_end_picture_draw.UnfinishedError("refused", paid)

    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == handler.rc4_end_picture.NOT_DRAWN and "refused" in clip["error"]["message"]
    assert clip["endPicture"] == paid


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("words,long,made_one", [
    ("카메라를 고정한다.", True, True), ("카메라가 오른쪽으로 이동한다.", True, False), ("카메라를 고정한다.", False, False)])
async def test_a_long_clip_gets_no_last_picture_where_its_camera_ends_elsewhere(monkeypatch, words, long, made_one):
    doc = stored([person(MINA)], in_frame=[{"entity_id": MINA, "screen": "left", "depth": "mid"}], **LATE)
    shots = doc["direction"]["shots"]
    shots[0].update(exit_state="미나가 서 있다.", camera_movement=words)
    doc = {**doc, pos.KEY: pos.record({"shots": shots}, [said([person(MINA)], end=[person(MINA, first=False)]), said()], SCRIPT_OF, None)}
    state, made = _job(monkeypatch, doc, True), []

    async def make(job, **kw):
        made.append(1)
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    for switch in ("rc3_first_frame_mode_enabled", "rc4_end_picture_enabled", "rc4_end_picture_long_enabled"):
        monkeypatch.setattr(handler.settings, switch, True)
    monkeypatch.setattr(handler.rc4_end_picture, "is_long", lambda sec: long)
    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["status"] == "done" and ac.of(ac.loaded(doc, {}, KO, [frame()]), "SH1")
    assert bool(made) is made_one


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("words", ["카메라를 고정한다.", "카메라가 오른쪽으로 이동한다."])
async def test_who_shows_only_in_part_has_their_last_picture_whatever_the_camera_does(monkeypatch, words):
    """They are sent no sheet in a close-up of a thing, so without the last picture nothing would say what they look like."""
    state, made = _job(monkeypatch, _ending((MINA, True), (JUN, True), words=words), True), []

    async def make(job, **kw):
        made.append([s["name"] for s in kw["sheets"]])
        return {"imageUrl": "https://cdn/end.png", "imageKey": "end", "wrong": [], "spentUsd": 0.0, "tries": []}

    for switch in ("rc3_first_frame_mode_enabled", "rc4_end_picture_enabled"):
        monkeypatch.setattr(handler.settings, switch, True)
    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    monkeypatch.setattr(handler.rc3_frame_prompt, "on_a_detail", lambda *a, **k: True)
    for f in state.runs.frames:
        f["references"], f[cs.DRAWN_WITHOUT] = [{"assetId": f"CHAR:{MINA}"}], {"imageKey": f["imageKey"], "people": [JUN], "items": []}
    state.runs.plan = copy.deepcopy(state.runs.plan)  # shared by the test files
    for j in state.runs.plan["plan"]["jobs"]:
        j["reference_ids"] = [f"CHAR:{MINA}", f"CHAR:{JUN}"]
    state.runs.direction["assetSources"] = {f"CHAR:{w}": {"imageRef": f"https://cdn/{w}.png", "name": NAMES[w]} for w in (MINA, JUN)}
    await handler.process_rc3_clip("clip-SH2")
    assert state.runs.clips["SH1"]["frameMode"] == "first_frame" and made == [["Jun"]]
