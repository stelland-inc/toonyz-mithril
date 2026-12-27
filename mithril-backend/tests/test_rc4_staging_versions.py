"""Spatial ownership, stage 2F (``rc4_staging_versions_enabled``, off everywhere): a Direction's Staging has versions, the
approval names the Staging it is of, and a picture or clip made from other positions than its shot has now is not used.

Invented data only. Offline and $0. The two changes at once are in ``test_rc4_staging_versions_emulator.py``.
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import Settings, get_settings
from app.core import rc3_carry, rc3_storyboard, rc3_video, rc3_workflow
from app.core import rc4_fact_gate as gate
from app.core import rc4_staging_versions as sv
from app.services import firestore as fs
from app.services import rc3_neighbours
from app.services.rc3_final_approval_inputs import _approved_direction
from tests import test_rc3_clip_handler as _clip_harness
from tests import test_rc3_durable_runtime as _native
from tests import test_rc3_frame_handler as _frame_harness
from tests import test_rc3_state_review_answers as _answers
from tests import test_rc4_fact_gate_step6 as _step6
from tests.test_rc3_scene_graph import SHOTS, door_scene

frame_env = _frame_harness.env
clip_env = _clip_harness.env
app_env = _answers.app_env
registered = _step6.registered
env, native, lip = _clip_harness.env, _native.native, _native.lip
SWITCH = "rc4_staging_versions_enabled"
T1, T2, T3 = ("2026-12-23T10:00:00+00:00", "2026-12-23T11:00:00+00:00", "2026-12-23T12:00:00+00:00")
A, B, C = SHOTS


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, True)


def _scenes(**shot_events):
    second = door_scene()
    second["scene"]["scene_id"] = "S04"
    for shot in second["scene"]["shots"]:
        shot["shot_id"] = shot["shot_id"].replace("S03", "S04")
    return {"S03": {"graph": door_scene(**shot_events)}, "S04": {"graph": second}}


def _shots(second="BG:L2"):
    """The Direction's own shots; ``second``: where the second scene is set (the first is at ``BG:L1``)."""
    return {"shots": [{"shot_id": s.replace("S03", scene), "scene_id": scene, "asset_ids": [place]}
                      for scene, place in (("S03", "BG:L1"), ("S04", second)) for s in SHOTS]}


def _direction(scenes=None, **more):
    scenes, direction = scenes or _scenes(), more.pop("direction", None) or _shots()
    return {"status": "ready", "direction": direction, "directionDigest": "dd", "sceneGraphs": scenes,
            sv.FIELD: sv.record_for(scenes, direction), **more}


def _changed(doc, scenes, at=T2, **k):
    """The Direction after ``scenes`` were stored on it."""
    fields = sv.versioned(doc, {"sceneGraphs": scenes}, at=at, reason="test", **k)
    return {**doc, **{k: v for k, v in fields.items() if k != sv.VERSIONS}}


def _moved(where=B):
    """Eunho walks away in one shot, so that shot and those after it differ, and nothing else does."""
    return _scenes(**{where: [{"verb": "move", "actor": "C_EUNHO", "to": "room"}]})


# --- the switch ---------------------------------------------------------------------------------------------------------


def test_it_is_off_by_default_and_off_nothing_is_compared_or_added():
    assert Settings.model_fields[SWITCH].default is False
    doc = _changed(_direction(approval={"directionDigest": "dd", sv.APPROVED: "other"}), _moved())
    frame = {"shotId": B, "imageKey": "k", "drawnAt": T1, sv.STAMP: {"schema": sv.SCHEMA, "digest": "x", "imageKey": "k"}}
    assert sv.staged(doc) is None and sv.approval_stands(doc) is True
    assert sv.stamp(doc, B, "imageKey", "k") == {} and sv.asked(doc, B, "j") == {}
    assert sv.frame_stale(frame, sv.staged(doc)) is False
    plain = {"sceneGraphs": _scenes(), "directionDigest": "dd"}
    fields = {"sceneGraphs": _moved(), "checkErrors": []}
    assert sv.versioned(plain, fields, at=T2, reason="r") is fields  # a Direction that never had the record
    approval = rc3_workflow.approve_direction({**_direction()}, "dd", {"id": "u"}, strict=True, script_current=True,
                                              staging_seen="anything")
    assert sv.APPROVED not in approval


def test_off_a_direction_that_has_the_record_keeps_it_true():
    doc = _direction()
    now = _changed(doc, _moved())
    assert now[sv.FIELD] == sv.record_for(_moved(), _shots(), doc, T2) and now[sv.FIELD]["changed"] == {B: T2, C: T2}


# --- what a change marks ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("where", "marked"), [(A, {A, B, C}), (B, {B, C}), (C, {C})])
def test_a_change_marks_the_shot_it_is_in_and_those_that_follow_from_it(on, where, marked):
    before = _direction()
    events = {A: [{"verb": "open", "actor": "C_NARIN", "target": "front_door"}]} if where == A else {}
    scenes = _scenes(**{where: [*events.get(A, []), {"verb": "move", "actor": "C_EUNHO", "to": "room"}]})
    now = _changed(before, scenes)
    shots, was = now[sv.FIELD]["shots"], before[sv.FIELD]["shots"]
    assert set(shots) == set(was) and len(was) == 6
    assert {s for s in shots if shots[s] != was[s]} == marked == set(now[sv.FIELD]["changed"])  # never the other scene
    assert now[sv.FIELD]["changedAt"] == T2 and now[sv.FIELD]["digest"] != before[sv.FIELD]["digest"]


@pytest.mark.parametrize(("name", "change", "marked"), [
    ("the look of the scene", lambda s: s["look"].update(light="cold neon"), {A, B, C}),
    ("a place", lambda s: s["geography"]["zones"][0].update(description="a cellar"), {A, B, C}),
    ("what somebody holds from the start", lambda s: (s["entry"]["characters"][0].update(holding=[]),
                                                      s["entry"]["props"][0].update(holder=None, zone="room")), {A, B, C}),
    ("who is in one frame", lambda s: s["shots"][1]["in_frame"].pop(), {B, C}),  # C is planned from B
    ("the last camera", lambda s: s["shots"][2]["camera"].update(size="WS"), {C}),
    ("a camera with a shot after it", lambda s: s["shots"][0]["camera"].update(toward="C_EUNHO"), {A, B, C}),  # C may come back to A
    ("a cut that now runs on", lambda s: s["shots"][2].update(transition_in={"kind": "continuous"}), {C}),
])
def test_each_part_marks_the_shots_that_take_it(on, name, change, marked):
    scenes = _scenes()
    change(scenes["S03"]["graph"]["scene"])
    assert set(_changed(_direction(), scenes)[sv.FIELD]["changed"]) == marked


def test_an_answer_that_moves_nobody_marks_no_shot_and_is_another_version(on):
    scenes = _scenes()
    scenes["S03"]["stateValidation"] = {"reviewItems": [{"id": "i", "open": False}]}
    before = _direction()
    now = _changed(before, scenes)
    assert "changed" not in now[sv.FIELD] and now[sv.FIELD]["digest"] != before[sv.FIELD]["digest"]


def test_the_same_scenes_again_change_nothing(on):
    before = _direction()
    fields = sv.versioned(before, {"sceneGraphs": _scenes()}, at=T2, reason="r")
    assert fields[sv.FIELD] == before[sv.FIELD] and fields[sv.VERSIONS] == {}


def test_a_shot_that_did_not_change_keeps_its_digest_whatever_the_walk_gives_now(on, monkeypatch):
    """A release that walks scenes otherwise makes no picture stale."""
    before = _direction()
    real = sv.scene_shots
    monkeypatch.setattr(sv, "scene_shots", lambda r: {s: {**h, "digest": "new" + h["digest"]} for s, h in real(r).items()})
    now, was = _changed(before, _moved())[sv.FIELD], before[sv.FIELD]
    assert set(now["changed"]) == {B, C} and {s: d for s, d in now["shots"].items() if s not in (B, C)} == {
        s: d for s, d in was["shots"].items() if s not in (B, C)}


@pytest.mark.parametrize(("place", "marked"), [
    ("BG:L1", {C, "S04_SH010", "S04_SH030"}), ("BG:L2", {C})])
def test_a_scene_that_goes_on_at_the_same_place_is_planned_from_the_one_before(on, place, marked):
    """Its first picture follows the last one there (``rc3_storyboard.continuing_shot``), and its last may come back to that view."""
    now = _changed(_direction(direction=_shots(place)), _moved(C))
    assert set(now[sv.FIELD]["changed"]) == marked


def test_a_shot_that_may_come_back_to_a_view_is_marked_with_it(on):
    """``rc3_world_model.comes_back_to``. Whom a shot frames and where it looks may be read otherwise from its shown words
    (``rc4_shot_agreement.loaded``), so anybody who stands the same in both is enough."""
    after = _scenes()
    after["S03"]["graph"]["scene"]["shots"][0]["camera"].update(toward="C_EUNHO", size="CU")
    assert set(_changed(_direction(), after)[sv.FIELD]["changed"]) == {A, B, C}


@pytest.mark.parametrize("staged", [True, False])
def test_the_walk_back_goes_past_a_shot_nobody_staged(on, staged):
    """A shot of its own scene, whose staging failed, between the two scenes at one place."""
    direction = _shots("BG:L1")
    direction["shots"].insert(3, {"shot_id": "S9_SH010", "scene_id": "S9", "asset_ids": ["BG:L1"]})
    before, after = _scenes(), _scenes()
    if not staged:
        before["S9"] = after["S9"] = {"error": "failed"}
    after["S03"]["graph"]["scene"]["shots"][0]["camera"]["size"] = "CU"
    marked = set(_changed(_direction(before, direction=direction), after)[sv.FIELD]["changed"])
    assert {A, B, "S04_SH010"} <= marked


def test_two_shots_are_one_view_also_where_only_the_shown_words_make_them_so():
    """The words leave out whom the camera looked toward; it then looks where the other is, as the later shot does."""
    state = {"characters": {"A": {"zone": "Z1", "posture": "standing"}, "B": {"zone": "Z2", "posture": "sitting"}}}
    both = [{"entity_id": "A"}, {"entity_id": "B"}]
    first = sv._view({"camera": {"toward": "A"}, "in_frame": both}, state)
    for toward, one in (("A", True), ("Z2", True), ("B", False), ("Z1", False)):
        assert sv._may_be_one_view(first, sv._view({"camera": {"toward": toward}, "in_frame": both[1:]}, state)) is one, toward
    opens = {"camera": {"toward": "B"}, "in_frame": both[1:], "events": [{"verb": "open", "target": "D1"}]}
    assert sv._may_be_one_view(sv._view(opens, state), sv._view({"camera": {"toward": "D1"}, "in_frame": both}, state))
    elsewhere = {"characters": {"A": {"zone": "Z3"}, "B": {"zone": "Z2", "posture": "standing"}}}
    assert not sv._may_be_one_view(first, sv._view({"camera": {"toward": "A"}, "in_frame": both}, elsewhere))


def test_a_scene_nobody_can_walk_is_not_staged_and_never_raises(on):
    for record in ({"graph": door_scene(), "error": {"message": "x"}}, {"graph": {**door_scene(), "stamp": {"stateModel": "v9"}}}):
        assert sv.shots_of({"S03": record}, _shots()) == dict.fromkeys(SHOTS, sv.NOT_STAGED)
    assert sv.shots_of({"S": None, "T": {"graph": None}}, None) == sv.shots_of(None, None) == {}


def test_scenes_written_without_their_record_are_read_again(on):
    """The record is stale (written over by something that does not know it): what is stored decides, not the record."""
    doc = {**_direction(), "sceneGraphs": _moved(B)}
    now = _changed(doc, _moved(C))
    assert set(now[sv.FIELD]["changed"]) == {B, C}


def test_a_first_change_of_an_older_direction_makes_the_record_from_what_was_stored(on):
    doc = {"sceneGraphs": _scenes(), "directionDigest": "dd", "direction": _shots()}
    fields = sv.versioned(doc, {"sceneGraphs": _moved()}, at=T2, reason="restaged")
    assert fields[sv.FIELD]["changed"] == {B: T2, C: T2}
    kept = {v["reason"]: v for v in fields[sv.VERSIONS].values()}
    assert set(kept) == {"before_change", "restaged"}  # the scene before is kept too, so there is one to go back to
    assert kept["before_change"]["content"] == doc["sceneGraphs"]["S03"]
    assert kept["restaged"]["parentVersionId"] == kept["before_change"]["versionId"]


# --- versions -----------------------------------------------------------------------------------------------------------


def test_going_back_gives_the_same_version_and_the_same_digests(on):
    first = _direction()
    second = _changed(first, _moved(), T2)
    third = _changed(second, _scenes(), T3)
    assert third[sv.FIELD]["digest"] == first[sv.FIELD]["digest"] and third[sv.FIELD]["shots"] == first[sv.FIELD]["shots"]
    assert third[sv.FIELD]["scenes"] == first[sv.FIELD]["scenes"] and third["sceneGraphs"] == first["sceneGraphs"]
    drawn_first = {"shotId": B, "imageKey": "k1", "drawnAt": T1, **sv.stamp(first, B, "imageKey", "k1")}
    assert [sv.made_state(drawn_first, B, sv.staged(d), "imageKey") for d in (first, second, third)] == [
        sv.CURRENT, sv.STALE, sv.CURRENT]


def test_a_change_made_for_another_staging_is_refused(on):
    first = _direction()
    second = _changed(first, _moved(), base=first[sv.FIELD]["digest"])
    with pytest.raises(sv.StagingChangedError):
        _changed(second, _moved(C), base=first[sv.FIELD]["digest"])


# --- the approval -------------------------------------------------------------------------------------------------------


def _approve(doc, **k):
    approval = rc3_workflow.approve_direction(doc, "dd", {"id": "u"}, strict=True, script_current=True, **k)
    return {**doc, "approval": {**approval, "approvedAt": datetime(2026, 12, 23, 10, 30, tzinfo=UTC), "via": "server",
                                "approvedBy": {"id": "owner"}}}


def test_the_approval_names_its_staging_and_falls_with_it(on):
    doc = _approve(_direction())
    assert doc["approval"][sv.APPROVED] == doc[sv.FIELD]["digest"]
    readers = (sv.approval_stands, _approved_direction, lambda d: gate.owner_approved(d, {"owner"}))
    assert all(read(doc) for read in readers)
    now = _changed(doc, _moved())
    assert now["approval"] == doc["approval"]  # never written over: it says what was approved
    assert not any(read(now) for read in readers)
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        fs._refuse_unapproved_staging(now)
    assert refused.value.reason == sv.NOT_APPROVED
    assert all(read(_approve(now, staging_seen=now[sv.FIELD]["digest"])) for read in readers) and all(read(_changed(now, _scenes(), T3)) for read in readers)


def test_positions_nobody_saw_are_not_approved(on):
    before = _direction()
    seen = before[sv.FIELD]["digest"]
    _approve(before, staging_seen=seen)
    _approve(before)  # a page that does not say
    now = _changed(before, _moved())
    for said in ({"staging_seen": seen}, {}):  # another one, or a page that does not say although it changed since
        with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
            _approve(now, **said)
        assert refused.value.code == sv.CHANGED


@pytest.mark.parametrize(("changed", "stands"), [(None, True), ("2026-12-23T10:29:00+00:00", True), (T2, False)])
def test_an_approval_that_names_none_stands_until_the_staging_changes(on, changed, stands):
    doc = _direction(approval={"directionDigest": "dd", "approvedAt": datetime(2026, 12, 23, 10, 30, tzinfo=UTC)})
    if changed:
        doc = _changed(doc, _moved(), changed)
    assert sv.approval_stands(doc) is stands
    assert sv.approval_stands({**doc, sv.FIELD: None}) is True  # a Direction without a record is not checked


CASES = json.loads((Path(__file__).parent / "fixtures" / "rc4_staging_approval_cases.json").read_text())


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_the_page_and_the_backend_read_an_approval_alike(on, case):
    """The page's half is in ``rc3Runs.test.ts``, on the same cases."""
    doc = {"directionDigest": "dd", "approval": case["approval"], sv.FIELD: case["record"]}
    assert sv.approval_stands(doc) is case["stands"]


# --- pictures and clips -------------------------------------------------------------------------------------------------


def _board():
    return {"status": "ready", "storyboardDigest": "sd", "storyboard": {"frames": [
        {"shot_id": s, "start_state": "S", "visual_instruction": "V", "asset_ids": []} for s in SHOTS]}}


def _frames(doc, drawn=T1):
    return [{"shotId": s, "status": "done", "imageKey": f"k-{s}", "imageUrl": "https://x/k", "prompt": "S\n\nV", "drawnAt": drawn,
             "approval": {"imageKey": f"k-{s}"}, **sv.stamp(doc, s, "imageKey", f"k-{s}")} for s in SHOTS]


def test_only_the_changed_shots_pictures_stop_counting(on):
    before = _direction()
    frames, now = _frames(before), _changed(before, _moved())
    approved = {f["shotId"]: rc3_video.frame_approved(f, _board(), staged=sv.staged(now)) for f in frames}
    assert approved == {A: True, B: False, C: False} and sv.stale_shots(now, frames) == [B, C]
    assert rc3_video.storyboard_approved(_board(), frames, staged=sv.staged(before))
    assert not rc3_video.storyboard_approved(_board(), frames, staged=sv.staged(now))
    assert {r["shotId"] for r in rc3_video.storyboard_not_ready(_board(), frames, None, staged=sv.staged(now))} == {B, C}
    assert rc3_video.storyboard_approved(_board(), frames)  # nothing passed: as before


def test_a_picture_that_recorded_nothing_is_stale_only_when_known_to_be_older_than_the_change(on):
    now = _changed(_direction(), _moved())
    record = sv.staged(now)
    for drawn, state in ((T1, sv.STALE), (T3, sv.UNKNOWN), (None, sv.STALE), ("not a time", sv.STALE)):
        assert sv.made_state({"drawnAt": drawn}, B, record, "imageKey") == state
    assert sv.made_state({"drawnAt": T1}, A, record, "imageKey") == sv.UNKNOWN  # its shot never changed
    other = {"imageKey": "new", "drawnAt": T3, sv.STAMP: {"schema": sv.SCHEMA, "digest": "x", "imageKey": "old"}}
    assert sv.made_state(other, B, record, "imageKey") == sv.UNKNOWN  # the stamp is of another picture


def test_a_clip_is_stale_with_its_own_positions_whatever_its_picture_is(on):
    before = _direction()
    now = _changed(before, _moved())
    clip = {"shotId": B, "videoKey": "v", "drawnAt": T1, **sv.stamp(before, B, "videoKey", "v")}
    assert sv.clip_stale(clip, sv.staged(now)) and not sv.clip_stale(clip, sv.staged(before))
    assert rc3_video.clip_is_current(clip, {}, {}, {}, staged=sv.staged(now)) is False
    voiced = {**clip, "videoKey": "v2", **sv.carried(clip, "videoKey", "v2")}
    assert sv.clip_stale(voiced, sv.staged(now)) and not sv.clip_stale(voiced, sv.staged(before))
    assert sv.carried({"videoKey": "v"}, "videoKey", "v2") == {}
    assert sv.carried({**clip, "videoKey": "v9"}, "videoKey", "v2") == {sv.STAMP: None}


def test_the_take_a_cut_uses_is_compared_not_only_the_clips_last_one(on):
    before = _direction()
    now = sv.staged(_changed(before, _moved()))
    clip = {"shotId": B, "videoKey": "new", sv.STAMP: {"schema": sv.SCHEMA, "digest": now["shots"][B], "videoKey": "new"},
            "history": [{"videoKey": "old", **sv.stamp(before, B, "videoKey", "old")}, {"videoKey": "older", "drawnAt": T3}]}
    assert [sv.draw_stale(clip, key, now) for key in ("new", "old", "older", "gone")] == [False, True, False, False]
    assert sv.draw_stale(clip, "old", None) is False


def test_the_stamp_goes_with_its_picture_into_history_and_back():
    stamp = {"schema": sv.SCHEMA, "digest": "a", "imageKey": "k1"}
    first = {"status": "done", "imageKey": "k1", "imageUrl": "u1", "prompt": "P", "drawnAt": T1, sv.STAMP: stamp}
    entry = rc3_storyboard.history_entry(first)
    assert entry[sv.STAMP] == stamp and sv.STAMP not in rc3_storyboard.history_entry({**first, sv.STAMP: None})
    now = {**first, "imageKey": "k2", sv.STAMP: {**stamp, "imageKey": "k2", "digest": "b"}, "history": [entry]}
    back = rc3_storyboard.restore_frame(now, "k1", "P")
    assert back[sv.STAMP] == stamp and back["history"][-1][sv.STAMP]["digest"] == "b"
    plain = {k: v for k, v in first.items() if k != sv.STAMP}
    old = {**now, "history": [rc3_storyboard.history_entry(plain)]}
    assert rc3_storyboard.restore_frame(old, "k1", "P")[sv.STAMP] is None  # the newer picture's stamp does not stay
    never = {**plain, "imageKey": "k2", "history": [rc3_storyboard.history_entry(plain)]}
    assert sv.STAMP not in rc3_storyboard.restore_frame(never, "k1", "P")


def test_a_picture_or_clip_is_carried_only_onto_the_same_positions():
    old = {"shotId": A, "status": "done", "imageKey": "k", "approval": {"imageKey": "k"}, "references": [], "prompt": "P",
           "inputReferences": [], "stylePrompt": "", "aspectRatio": "16:9",
           sv.STAMP: {"schema": sv.SCHEMA, "digest": "a", "imageKey": "k"}}
    new = {"shotId": A, "prompt": "P", "references": [], "stylePrompt": "", "aspectRatio": "16:9"}

    def carry(old, new):
        return bool(rc3_carry.frame_carry([new], [{"storyboardId": "sb", "shotOrder": [A], "frames": [old]}]))

    assert carry(old, {**new, "staging": "a"}) and not carry(old, {**new, "staging": "b"})
    assert carry(old, new) and carry({**old, sv.STAMP: None}, {**new, "staging": "b"})
    clip = {"shotId": A, "status": "done", "videoKey": "v", "inputReferences": [], "references": [], "spokenLine": None,
            "providerPrompt": "P", "durationSec": 5, "aspectRatio": "16:9", "frameImageKey": "k",
            sv.STAMP: {"schema": sv.SCHEMA, "digest": "a", "videoKey": "v"}}
    shot = {k: clip[k] for k in ("shotId", "providerPrompt", "durationSec", "references", "spokenLine", "aspectRatio",
                                 "frameImageKey")}
    for staging, copied in (("a", True), ("b", False)):
        assert bool(rc3_carry.clip_carry([{**shot, "staging": staging}], [{"planId": "p", "clips": [clip]}])) is copied


@pytest.mark.asyncio
async def test_a_neighbour_drawn_from_other_positions_is_not_sent(on):
    before = _direction()
    frames = {f["shotId"]: f for f in _frames(before)}

    class Runs:
        async def get_frame(self, *ids):
            return frames[ids[-1]]

        async def list_video_plans(self, *ids):
            return []

    async def download(url):
        return b"x"

    async def labels(doc):
        out = await rc3_neighbours.gather(Runs(), ("p", "r", "d", "s"), doc, _board(), B, download=download, room=4)
        return out["labels"]

    assert await labels(before) == [rc3_neighbours.LABEL_PREVIOUS, rc3_neighbours.LABEL_NEXT]
    assert await labels(_changed(before, _moved())) == [rc3_neighbours.LABEL_PREVIOUS]


# --- the jobs -----------------------------------------------------------------------------------------------------------


def _record(shots, digest="now", **more):
    return {"schema": sv.SCHEMA, "digest": digest, "shots": shots, "scenes": {}, **more}


async def _draw(env, record, approval="now"):
    env.runs.direction.update({sv.FIELD: record, "approval": {sv.APPROVED: approval}})
    return await _frame_harness.handler.process_rc3_frame("frame-1")


@pytest.mark.asyncio
async def test_a_frame_job_stamps_its_picture_and_off_writes_nothing_more(frame_env, monkeypatch):
    assert (await _draw(frame_env, _record({"SH1": "one"})))["status"] == "completed"
    assert sv.STAMP not in frame_env.runs.frame and "errorCode" not in frame_env.runs.frame
    monkeypatch.setattr(get_settings(), SWITCH, True)
    assert (await _draw(frame_env, _record({"SH1": "one"})))["status"] == "completed"
    frame = frame_env.runs.frame
    assert frame[sv.STAMP] == {"schema": sv.SCHEMA, "digest": "one", "imageKey": frame["imageKey"]}


@pytest.mark.asyncio
async def test_a_picture_drawn_while_the_positions_changed_is_stale_by_itself(frame_env, on):
    real = frame_env.provider.generate_image

    async def meanwhile(request, api_key):
        frame_env.runs.direction = {**frame_env.runs.direction, sv.FIELD: _record({"SH1": "two"}, "later")}
        return await real(request, api_key)

    frame_env.provider.generate_image = meanwhile
    await _draw(frame_env, _record({"SH1": "one"}))
    frame = {**frame_env.runs.frame, "shotId": "SH1"}
    assert frame["status"] == "done" and frame[sv.STAMP]["digest"] == "one"  # kept, it was paid for
    assert sv.frame_stale(frame, sv.staged(frame_env.runs.direction))


@pytest.mark.asyncio
async def test_a_frame_job_on_unapproved_positions_pays_for_nothing(frame_env, on):
    result = await _draw(frame_env, _record({"SH1": "one"}), approval="before")
    assert result["status"] == "failed" and frame_env.provider.requests == []
    assert frame_env.runs.frame["errorCode"] == sv.NOT_APPROVED
    await _draw(frame_env, _record({"SH1": "one"}))
    assert frame_env.runs.frame["errorCode"] is None  # an earlier refusal's code does not stay


def _clip_with(env, monkeypatch, shots, approval="now", stamps="one", **clip):
    env.runs.plan = {**env.runs.plan, "audioMode": "silent_draft"}
    env.runs.direction.update({sv.FIELD: _record(shots), "approval": {sv.APPROVED: approval}})
    for frame in env.runs.frames:
        frame[sv.STAMP] = {"schema": sv.SCHEMA, "digest": stamps, "imageKey": frame["imageKey"]}
    env.runs.clips["SH1"].update(clip)
    return _clip_harness.handler.process_rc3_clip(env.job.id)


SAME = dict.fromkeys(("SH1", "SH2", "SH3"), "one")


@pytest.mark.asyncio
async def test_a_clip_job_stamps_its_video(clip_env, on, monkeypatch):
    await _clip_with(clip_env, monkeypatch, SAME)
    clip = clip_env.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    assert clip[sv.STAMP] == {"schema": sv.SCHEMA, "digest": "one", "videoKey": clip["videoKey"]}


@pytest.mark.asyncio
async def test_off_a_clip_job_writes_and_refuses_nothing_more(clip_env, monkeypatch):
    await _clip_with(clip_env, monkeypatch, {**SAME, "SH2": "two"}, approval="before")
    clip = clip_env.runs.clips["SH1"]
    assert clip["status"] == "done" and not {sv.STAMP, sv.ASKED} & set(clip)


@pytest.mark.asyncio
@pytest.mark.parametrize(("shots", "approval", "code"), [
    (SAME, "before", sv.NOT_APPROVED), ({**SAME, "SH2": "two"}, "now", _clip_harness.handler.STORYBOARD_CHANGED)])
async def test_a_clip_job_on_changed_positions_pays_for_nothing(clip_env, on, monkeypatch, shots, approval, code):
    clip_env.job.rc3_chain = True
    await _clip_with(clip_env, monkeypatch, shots, approval)
    assert clip_env.runs.clips["SH1"]["error"]["code"] == code and _clip_harness.FakeSeedance.instances == []
    assert clip_env.queue.failures[-1][0] == "invalid_request"
    assert clip_env.runs.clips["SH2"]["status"] == "failed" and clip_env.enqueued == []  # its queue stops with it


@pytest.mark.asyncio
@pytest.mark.parametrize(("asked", "digest"), [({"digest": "old", "jobId": "clip-SH1"}, "old"),
                                               ({"digest": "old", "jobId": "another"}, None), (None, None)])
async def test_a_paid_render_is_finished_and_keeps_what_it_was_asked_with(clip_env, on, monkeypatch, asked, digest):
    monkeypatch.setattr(_clip_harness.handler.settings, "rc3_durable_runtime_enabled", True)
    await _clip_with(clip_env, monkeypatch, SAME, "before", "old", status="generating", seedanceTaskId="task-old",
                     jobId=clip_env.job.id, **{sv.ASKED: asked})
    clip = clip_env.runs.clips["SH1"]
    assert clip["status"] == "done", clip.get("error")
    assert _clip_harness.FakeSeedance.instances[0].submits == []
    assert (clip[sv.STAMP] or {}).get("digest") == digest
    if digest:
        assert sv.clip_stale({**clip, "shotId": "SH1"}, sv.staged(clip_env.runs.direction))


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize(("switch", "approved", "asked", "status"), [
    (True, "old", "old", "done"), (True, "new", "old", "done"), (True, "old", None, "done"),
    (True, "new", "new", "failed"), (False, "old", "old", "done")])
async def test_the_fact_gate_does_not_throw_a_paid_render_away_for_changed_positions(
        monkeypatch, registered, switch, approved, asked, status):
    """Review of 2026-12-23, finding 1. Held for another reason than the positions, it is stopped as before."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE

    state = _step6._clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=approved == "old" or not switch)
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(get_settings(), SWITCH, switch)
    state.runs.direction["approval"][sv.APPROVED] = approved
    state.runs.direction[sv.FIELD] = _record({"S02_SH02": "new"}, "new")
    if approved == "new":  # held for the keyframe: it did not pass the gate
        for frame in state.runs.frames:
            frame["factGate"] = None
    state.runs.clips["S02_SH02"].update(
        status="generating", seedanceTaskId="task-old", jobId=state.job.id, factGate={"status": gate.PASS},
        **{sv.ASKED: asked and {"schema": sv.SCHEMA, "digest": asked, "jobId": state.job.id}})
    await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["S02_SH02"]
    assert clip["status"] == status, clip.get("error")
    assert all(i.submits == [] for i in _clip_harness.FakeSeedance.instances)  # nothing more is paid for
    if switch and status == "done":
        assert clip["factGate"] == {"status": gate.PASS, "videoKey": clip["videoKey"]}  # its own, of the positions it has
        assert (clip[sv.STAMP] or {}).get("digest") == asked


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("changed", [True, False])
async def test_a_render_asked_for_with_other_positions_is_only_finished(monkeypatch, registered, changed):
    """Review of 2026-12-23, round 2: no other stop, no last picture made for it, nothing rewritten, and its video is never
    kept as what the new positions' request makes."""
    from app.workers.handlers import rc3_clip_generation as handler
    from tests.test_rc4_fact_gate import SCENE_PACKAGE

    state, drawn, uploads, looked = _step6._clip(monkeypatch, "S02_SH02", (SCENE_PACKAGE, None), passed=True), [], [], []
    checked = []
    for check in ("_check_clip", "_check_story"):  # paid: never of a video against positions it was not made from
        monkeypatch.setattr(handler, check, _recorder(checked))
    for name in ("rc3_durable_runtime_enabled", "rc4_story_in_clips_enabled", "rc4_end_picture_enabled",
                 "rc3_first_frame_mode_enabled", "rc3_clip_reuse_enabled", "rc3_visual_qa_enabled"):
        monkeypatch.setattr(handler.settings, name, True)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(handler.rc3_video, "frame_mode", lambda *a, **k: (handler.rc3_video.FIRST_FRAME, None))
    monkeypatch.setattr(handler.rc4_clip_story, "block", lambda *a, **k: "STORY: Mina opens the door")
    monkeypatch.setattr(handler.rc4_clip_story, "hold", lambda *a, **k: "it already shows Jun" if changed else None)
    monkeypatch.setattr(handler.rc4_end_picture, "needed", lambda *a, **k: True)
    monkeypatch.setattr(handler, "upload_json_object", _recorder(uploads))
    monkeypatch.setattr(handler, "_keep_for_reuse", _recorder(looked))

    async def make(*a, **k):
        drawn.append(1)
        return {"imageUrl": "https://last", "imageKey": "last", "madeFrom": "m", "wrong": []}

    async def reuse(*a):
        looked.append(a)

    monkeypatch.setattr(handler.rc4_end_picture_draw, "make", make)
    state.runs.get_clip_reuse = reuse
    state.job.rc3_chain = {"clips": []}
    digest = "new" if not changed else "old"
    state.runs.direction["approval"][sv.APPROVED] = digest
    state.runs.direction[sv.FIELD] = _record({"S02_SH02": "new"}, "new")
    asked = {"sentPrompt": "as asked", "stagingBlock": "then", "endPicture": {"imageKey": "first"}}
    state.runs.clips["S02_SH02"].update(status="generating", seedanceTaskId="task-old", jobId=state.job.id, **asked, **{
        sv.ASKED: {"schema": sv.SCHEMA, "digest": digest, "jobId": state.job.id}})
    await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["S02_SH02"]
    assert clip["status"] == "done", clip.get("error")
    assert all(i.submits == [] for i in _clip_harness.FakeSeedance.instances)
    assert clip[sv.STAMP]["digest"] == digest and _stale_now(clip, state.runs.direction) is changed
    requests = [key for key, *_ in uploads if key.endswith("/clip-SH1.json")]
    assert [bool(drawn), bool(looked), bool(requests), bool(checked)] == [not changed] * 4
    assert ({k: clip[k] for k in asked} == asked) is changed


def _stale_now(clip, direction):
    return sv.draw_stale({**clip, "shotId": "S02_SH02"}, clip["videoKey"], sv.staged(direction))


def _recorder(calls):
    async def record(*a, **k):
        calls.append(a)
    return record


@pytest.mark.asyncio
@pytest.mark.rc4_audio
@pytest.mark.parametrize("changed", [False, True])
async def test_a_render_taken_up_again_pays_for_no_other_one(native, monkeypatch, changed):
    """The task on Seedance was refused for its audio. The render without it is a new one: only for the positions approved."""
    handler = _clip_harness.handler
    monkeypatch.setattr(handler.settings, "rc3_durable_runtime_enabled", True)
    monkeypatch.setattr(get_settings(), SWITCH, True)
    _clip_harness.FakeSeedance.statuses = ["failed", "completed"]
    native.heard = [_native._words("도와줘")]
    native.runs.direction.update({sv.FIELD: _record(SAME), "approval": {sv.APPROVED: "before" if changed else "now"}})
    native.runs.clips["SH1"].update(status="generating", seedanceTaskId="task-old", jobId=native.job.id, **{
        sv.ASKED: {"schema": sv.SCHEMA, "digest": "old" if changed else "one", "jobId": native.job.id}})
    await handler.process_rc3_clip(native.job.id)
    clip = native.runs.clips["SH1"]
    assert len(_clip_harness.FakeSeedance.instances[0].submits) == (0 if changed else 1)
    assert (clip["status"], (clip.get("error") or {}).get("code")) == (
        ("failed", sv.NOT_APPROVED) if changed else ("done", None))


@pytest.mark.asyncio
@pytest.mark.parametrize("stale", [True, False])
async def test_no_voice_is_paid_for_a_clip_of_other_positions(monkeypatch, on, stale):
    from app.workers.handlers import rc3_clip_generation as handler

    now = "now" if not stale else "other"
    direction = {"directionDigest": "dd", sv.FIELD: _record({B: now}, "s"), "approval": {sv.APPROVED: "s"}}
    clip = {"shotId": B, "videoKey": "v", sv.STAMP: {"schema": sv.SCHEMA, "digest": "now", "videoKey": "v"}}

    async def get(value):
        return value

    runs = SimpleNamespace(get_direction=lambda *a: get(direction), get_video_plan=lambda *a: get({"plan": {"jobs": []}}),
                           list_clips=lambda *a: get([clip]))
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    with pytest.raises(handler.ClipStopped) as stopped:
        await handler._revoice_in(SimpleNamespace(id="j"), ("p", "r", "d", "s"), "plan", B, "/tmp", None)
    assert stopped.value.code == (handler.SHOT_INPUT_CHANGED if stale else "revoice_unavailable")


@pytest.mark.asyncio
async def test_a_storyboard_and_a_plan_job_on_unapproved_positions_call_no_model(on, monkeypatch):
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_state_v2 as v2
    from app.workers.handlers import rc3_storyboard_generation, rc3_video_request_generation
    from tests import test_cd106_shot_facts_off_baseline as cd106

    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    board, plan = cd106.storyboard_job(monkeypatch, ()), None
    for state, run in ((board, lambda: rc3_storyboard_generation.process_rc3_storyboard("sb-1")),
                       (plan, lambda: rc3_video_request_generation.process_rc3_video_request("plan-1"))):
        state = state or cd106.video_job(monkeypatch, True, False)
        direction = getattr(state.runs, "direction", None)
        if direction is None:
            direction = await state.runs.get_direction()
        direction.update({sv.FIELD: _record({}), "approval": {sv.APPROVED: "before"}})

        async def same(*_a, doc=direction):
            return doc

        monkeypatch.setattr(state.runs, "get_direction", same)
        result = await run()
        assert result["status"] == "failed" and result["error"] == sv.NOT_APPROVED_MESSAGE and state.sent == []
        assert [w for w in state.runs.writes if w.get("status") == "failed"][-1]["errorCode"] == sv.NOT_APPROVED


# --- the store ----------------------------------------------------------------------------------------------------------


def _versions(db):
    return {p[-1]: d for p, d in db.docs.items() if p[:-1] == (*_answers.DIRECTION, "sceneVersions")}


@pytest.mark.asyncio
async def test_a_review_answer_keeps_the_versions_and_the_record_in_the_same_write(app_env, on):
    doc = await _answers._store(app_env, await _answers._staged())
    first = _answers._open(doc)[0]
    await _answers.route.answer_rc3_state_review(_answers._request(first), _answers.OWNER)
    stored = app_env.db.docs[_answers.DIRECTION]
    record = stored[sv.FIELD]
    assert "sceneVersions" not in stored and record["scenes"] == sv.record_for(stored["sceneGraphs"], stored["direction"])["scenes"]
    versions = _versions(app_env.db)
    assert {v["reason"] for v in versions.values()} == {"before_change", "state_review"}
    now = versions[record["scenes"]["S03_WARNING"]]
    assert now["content"] == stored["sceneGraphs"]["S03_WARNING"] and now["answerId"]
    assert "changed" not in record  # who stands where did not change: no picture is touched
    assert app_env.db.transactions[-1].writes[-1][0] == "update"


@pytest.mark.asyncio
async def test_off_a_review_answer_writes_what_it_wrote_before(app_env):
    doc = await _answers._store(app_env, await _answers._staged())
    await _answers.route.answer_rc3_state_review(_answers._request(_answers._open(doc)[0]), _answers.OWNER)
    assert _versions(app_env.db) == {} and sv.FIELD not in app_env.db.docs[_answers.DIRECTION]


@pytest.mark.asyncio
async def test_change_staging_writes_all_or_nothing(app_env, on):
    app_env.db.docs[_answers.DIRECTION] = _direction(approval={"directionDigest": "dd"})
    base = app_env.db.docs[_answers.DIRECTION][sv.FIELD]["digest"]

    def to(scenes, base=base):
        return lambda doc: sv.versioned(doc, {"sceneGraphs": scenes, "checkErrors": []}, at=T2, reason="restaged", base=base)

    await app_env.service.change_staging("p", "r", "d", to(_moved()))
    after = copy.deepcopy(app_env.db.docs)
    assert after[_answers.DIRECTION]["sceneGraphs"] == _moved() and len(_versions(app_env.db)) == 1
    for decide, error in ((to(_moved(C)), sv.StagingChangedError), (lambda d: {"approval": {}}, ValueError),
                          (lambda d: {"sceneGraphs": {}}, ValueError)):
        with pytest.raises(error):
            await app_env.service.change_staging("p", "r", "d", decide)
    assert app_env.db.docs == after


@pytest.mark.asyncio
async def test_a_first_staging_keeps_every_scene_and_a_failed_store_keeps_the_staging(monkeypatch):
    from app.workers.handlers import rc3_direction_generation as handler

    kept: list = []

    async def put(p, r, d, versions):
        kept.append(versions)

    runs, scenes = SimpleNamespace(put_scene_versions=put), _scenes()
    assert await handler._staging_versions(runs, "p", "r", "d", {"sceneGraphs": scenes}, _shots()) == {} and kept == []  # off
    monkeypatch.setattr(get_settings(), SWITCH, True)
    out = await handler._staging_versions(runs, "p", "r", "d", {"sceneGraphs": scenes}, _shots())
    assert out == {sv.FIELD: sv.record_for(scenes, _shots())} and set(kept[0]) == set(out[sv.FIELD]["scenes"].values())
    assert {v["parentVersionId"] for v in kept[0].values()} == {None}
    assert await handler._staging_versions(runs, "p", "r", "d", {}, _shots()) == {}
    assert await handler._staging_versions(SimpleNamespace(), "p", "r", "d", {"sceneGraphs": scenes}, _shots()) == {}  # fail-open
