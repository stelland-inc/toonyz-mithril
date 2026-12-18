"""Mutation triage D (2026-12-17): the gaps the run-1 survivors of ``app/services/firestore.py`` showed (the storyboard
and keyframe refusals, the frame claim, a lost or twice-delivered frame job, the storyboard job and a frame restore).

The stores are the real ones on the in-memory Firestore of ``tests/rc4_ledger_firestore.py``, through the ``world``
and ``scene`` fixtures of ``tests/test_rc3_keyframe_start.py`` (CD-106's neutral scene, invented data only). Never the
emulator, never a provider, never the network; $0.
"""
# ruff: noqa: F811 - pytest fixtures imported from tests/test_rc3_keyframe_start.py are named as test arguments

from __future__ import annotations

import copy
from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.core import rc3_auto_start, rc3_direction, rc3_staging_status, rc3_storyboard
from app.models.job import JobStatus, Rc3AutoStart, Rc3StoryboardJobSubmitRequest
from app.services import firestore as fs
from tests.test_rc3_keyframe_start import (  # noqa: F401
    BOARD,
    IDS,
    _age,
    _ask,
    _frame,
    _jobs,
    _put,
    registered,
    scene,
    sequential,
    world,
)

PROMPT = "Mina waits.\n\nDraw the moment."  # the fixture's frames: start state, a blank line, the instruction
LIVE = fs.JobQueueService.job_is_live


async def _refused(coro) -> tuple[str, str]:
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        await coro
    return refused.value.reason, str(refused.value)


def _recent(stamp) -> bool:
    return isinstance(stamp, str) and datetime.now(UTC) - datetime.fromisoformat(stamp) < timedelta(minutes=5)


def _board_parts(world):
    return world.db.get(BOARD), world.db.get("projects/p1/rc3Runs/r1"), world.db.get("projects/p1/rc3Runs/r1/directions/d1")


# --- the refusals every change to a first frame shares -------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_missing_direction_or_storyboard_is_refused_by_its_name(world):
    assert await _refused(fs.storyboard_to_draw(world.runs, "p1", "r1", "d9", "s1")) == (
        "direction_not_found", "RC3 direction d9 not found")
    assert await _refused(fs.storyboard_to_draw(world.runs, "p1", "r1", "d1", "s9")) == (
        "storyboard_not_found", "RC3 storyboard s9 not found")


@pytest.mark.asyncio
async def test_a_storyboard_that_is_not_ready_says_so(world):
    world.db.put(BOARD, {**world.db.get(BOARD), "status": "running"})
    assert await _refused(fs.storyboard_to_draw(world.runs, *IDS)) == (
        "storyboard_not_ready", "The storyboard is not ready or failed its frame check")


@pytest.mark.asyncio
async def test_a_shot_missing_from_the_direction_or_the_storyboard_is_refused(world):
    board = world.db.get(BOARD)
    board["storyboard"]["frames"].append({"shot_id": "S99", "start_state": "x", "visual_instruction": "y"})
    gone = world.open[0]
    board["storyboard"]["frames"] = [f for f in board["storyboard"]["frames"] if f["shot_id"] != gone]
    world.db.put(BOARD, board)
    for shot in ("S99", gone):
        assert await _refused(world.queue.create_rc3_frame_job(_ask(shot), "u1")) == (
            "shot_not_found", f"Shot {shot} is not in this storyboard")
        assert await _refused(world.runs.restore_frame(*IDS, shot, "old.png", "new.png")) == (
            "shot_not_found", f"Shot {shot} is not in this storyboard")
    assert _jobs(world) == []


@pytest.mark.asyncio
async def test_a_queued_frame_keeps_its_place_in_the_direction(world):
    shot = world.open[1]
    assert world.shot_ids.index(shot) > 0
    await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    assert _frame(world, shot)["order"] == world.shot_ids.index(shot)


def _drawn_before(world, shot):
    _put(world, shot, status="done", imageKey="new.png", prompt=PROMPT,
         history=[{"imageKey": "old.png", "prompt": PROMPT, "imageUrl": "https://cdn/old.png"}])


@pytest.mark.asyncio
async def test_stale_staging_refuses_a_draw_but_never_a_restore(world):
    world.monkeypatch.setattr(world.settings, "rc3_staging_guard_enabled", True)
    world.monkeypatch.setattr(rc3_staging_status, "staging_stale", lambda direction: True)
    world.monkeypatch.setattr(rc3_staging_status, "staging_overridden", lambda direction: False)
    shot = world.open[0]
    _drawn_before(world, shot)
    assert await _refused(world.queue.create_rc3_frame_job(_ask(shot), "u1")) == (
        "staging_stale", rc3_staging_status.STAGING_STALE_MESSAGE)
    assert _jobs(world) == []
    board, run, direction = _board_parts(world)
    assert fs.shot_refusal(run, direction, board, shot).reason == "staging_stale"
    assert await world.runs.restore_frame(*IDS, shot, "old.png", "new.png") == "old.png"


@pytest.mark.asyncio
async def test_a_shot_whose_direction_changed_refuses_a_draw_but_never_a_restore(world):
    shot = world.open[0]
    world.monkeypatch.setattr(rc3_storyboard, "direction_changed_shots", lambda direction, board: {shot})
    _drawn_before(world, shot)
    expected = ("shot_input_changed", "The direction shot changed after this frame was written; edit, reset or keep it")
    assert await _refused(world.queue.create_rc3_frame_job(_ask(shot), "u1")) == expected
    board, run, direction = _board_parts(world)
    refusal = fs.shot_refusal(run, direction, board, shot)
    assert (refusal.reason, str(refusal)) == expected
    assert fs.shot_refusal(run, direction, board, world.open[1]) is None
    assert await world.runs.restore_frame(*IDS, shot, "old.png", "new.png") == "old.png"


# --- the claim -------------------------------------------------------------------------------------------------------------


def test_a_drawn_frame_is_refused_a_first_drawing():
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        fs.JobQueueService.refuse_drawn({"status": "done", "imageKey": "k.png"})
    assert (refused.value.reason, str(refused.value)) == ("frame_drawn", "This shot already has a picture")
    fs.JobQueueService.refuse_drawn({"status": "done"})
    fs.JobQueueService.refuse_drawn(None)


@pytest.mark.asyncio
async def test_a_picture_stored_after_the_frame_was_read_is_kept_by_the_claim(world):
    """A first drawing reads the frame, then claims it; the picture that landed in between wins: no job is made."""
    shot = world.open[0]
    _put(world, shot, status="done", imageKey="k.png")
    before = _frame(world, shot)

    async def read_before_the_picture(*_args):
        return None

    world.monkeypatch.setattr(world.runs, "get_frame", read_before_the_picture)
    assert (await _refused(world.queue.create_rc3_frame_job(_ask(shot, only_undrawn=True), "u1")))[0] == "frame_drawn"
    assert _jobs(world) == [] and _frame(world, shot) == before


@pytest.mark.asyncio
async def test_a_drawn_shot_is_refused_as_drawn_before_its_neighbours_are_looked_at(scene):
    scene.monkeypatch.setattr(scene.settings, "rc3_neighbour_redraw_enabled", True)
    for shot in ("A", "B", "C", "D"):
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    await scene.queue.create_rc3_frame_job(_ask("A"), "u1")
    _put(scene, "A", **{**_frame(scene, "A"), "status": "drawing"})
    assert (await _refused(scene.queue.create_rc3_frame_job(_ask("B", only_undrawn=True), "u1")))[0] == "frame_drawn"
    assert (await _refused(scene.queue.create_rc3_frame_job(_ask("B"), "u1")))[0] == "neighbour_drawing"


@pytest.mark.asyncio
async def test_the_neighbour_lock_names_every_neighbour_being_drawn(scene):
    scene.monkeypatch.setattr(scene.settings, "rc3_neighbour_redraw_enabled", True)
    for shot in ("A", "B", "C", "D"):
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    for shot in ("A", "C"):
        await scene.queue.create_rc3_frame_job(_ask(shot), "u1")
        _put(scene, shot, **{**_frame(scene, shot), "status": "drawing"})
    assert await _refused(scene.queue.create_rc3_frame_job(_ask("B"), "u1")) == (
        "neighbour_drawing", "Shot A, C next to this one is being drawn; redraw this shot when it is done")


@pytest.mark.asyncio
async def test_a_frame_a_live_job_holds_is_refused_with_why(world):
    shot = world.open[0]
    await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    assert await _refused(world.queue.create_rc3_frame_job(_ask(shot), "u1")) == (
        "frame_drawing", "This shot is already queued or being drawn")


@pytest.mark.asyncio
async def test_two_claims_of_a_new_frame_refuse_the_second_with_why(world):
    shot = world.open[0]
    world.db.once(lambda _attempt: _put(world, shot, status="queued", jobId="other"))
    assert await _refused(world.queue.create_rc3_frame_job(_ask(shot), "u1")) == (
        "frame_drawing", "This shot is already queued or being drawn")


@pytest.mark.asyncio
async def test_a_redraw_the_vision_check_asks_for_carries_its_corrections_and_what_it_redraws(world):
    shot = world.open[0]
    asked = await world.queue.create_rc3_frame_job(_ask(shot), "u1", auto_redraw={
        "of": "job-0", "corrections": ["the cup is in her left hand"]})
    job = world.db.get(f"job_queue/{asked.id}")
    assert (job["rc3_qa_correction"], job["rc3_auto_redraw_of"]) == (["the cup is in her left hand"], "job-0")
    _put(world, shot, status="failed")
    asked = await world.queue.create_rc3_frame_job(_ask(shot), "u1", auto_redraw={"of": "job-1", "corrections": None})
    job = world.db.get(f"job_queue/{asked.id}")
    assert (job["rc3_qa_correction"], job["rc3_auto_redraw_of"]) == ([], "job-1")


@pytest.mark.asyncio
@pytest.mark.parametrize("place, missing", [("L_FLAT", []), ("L_NOWHERE", ["L_NOWHERE"])])
async def test_a_queued_frame_lists_only_the_places_with_no_sheet_as_missing(world, place, missing):
    """The flat (``L_FLAT``) has its sheet in the Direction's assets; a place with none is missing."""
    run = world.db.get("projects/p1/rc3Runs/r1")
    run["script"] = {"scenes": [{"scene_id": "SCENE_02", "location_ref": place, "beats": []}]}
    world.db.put("projects/p1/rc3Runs/r1", run)
    await world.queue.create_rc3_frame_job(_ask("S02_SH01"), "u1")
    assert _frame(world, "S02_SH01")["missing"] == missing


# --- whether a frame job still holds its frame --------------------------------------------------------------------------


def _ago(hours: float, tz=UTC) -> datetime:
    return (datetime.now(UTC) - timedelta(hours=hours)).astimezone(tz)


@pytest.mark.parametrize("hours, live", [(1, True), (3, False)])
def test_a_job_that_never_moved_is_timed_from_its_creation(hours, live):
    assert LIVE({"status": "generating", "created_at": _ago(hours).isoformat()}) is live


@pytest.mark.parametrize("hours, live", [(1, True), (3, False)])
def test_times_written_in_utc_with_a_z_are_read(hours, live):
    assert LIVE({"status": "generating", "updated_at": _ago(hours).isoformat().replace("+00:00", "Z")}) is live


@pytest.mark.parametrize("hours, live", [(1, True), (3, False)])
def test_a_time_with_no_zone_is_read_as_utc(hours, live):
    assert LIVE({"status": "generating", "updated_at": _ago(hours).replace(tzinfo=None).isoformat()}) is live
    assert LIVE({"status": "generating", "updated_at": _ago(hours).replace(tzinfo=None)}) is live


@pytest.mark.parametrize("hours, live", [(1, True), (3, False)])
def test_a_time_in_another_zone_keeps_its_zone(hours, live):
    for zone in (timezone(timedelta(hours=-5)), timezone(timedelta(hours=9))):
        assert LIVE({"status": "generating", "updated_at": _ago(hours, zone).isoformat()}) is live
        assert LIVE({"status": "generating", "updated_at": _ago(hours, zone)}) is live


# --- a frame job delivered, lost or delivered twice ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_job_the_worker_takes_is_live_again(world):
    job = await world.queue.create_rc3_frame_job(_ask(world.open[0]), "u1")
    _age(world, job.id, 3, status="pending")
    assert not LIVE(world.db.get(f"job_queue/{job.id}"))
    assert await world.queue.begin_frame_job(job.id) == "run"
    taken = world.db.get(f"job_queue/{job.id}")
    assert taken["status"] == JobStatus.PREPARING.value and _recent(taken["updated_at"]) and LIVE(taken)


@pytest.mark.asyncio
async def test_a_lost_job_whose_shot_was_started_again_is_ended_as_a_refused_request(world):
    shot = world.open[0]
    old = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _age(world, old.id, 3)
    await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    assert await world.queue.begin_frame_job(old.id) == "skip"
    ended = world.db.get(f"job_queue/{old.id}")
    assert {k: ended.get(k) for k in ("status", "error_code", "error_retryable", "error_message")} == {
        "status": "failed", "error_code": "invalid_request", "error_retryable": False,
        "error_message": "Another job draws this shot now"}
    assert _recent(ended["updated_at"]) and ended["completed_at"] == ended["updated_at"]


@pytest.mark.asyncio
async def test_a_job_whose_picture_is_stored_is_completed_now(world):
    shot = world.open[0]
    job = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _age(world, job.id, 3, status="pending")
    _put(world, shot, **{**_frame(world, shot), "status": "done", "imageKey": f"x/{job.id}.png"})
    assert await world.queue.begin_frame_job(job.id) == "drawn"
    done = world.db.get(f"job_queue/{job.id}")
    assert done["status"] == JobStatus.COMPLETED.value
    assert _recent(done["updated_at"]) and done["completed_at"] == done["updated_at"]


@pytest.mark.asyncio
async def test_a_job_that_could_not_be_queued_is_ended_with_why(world):
    job = await world.queue.create_rc3_frame_job(_ask(world.open[0]), "u1")
    assert await world.queue.end_unstarted_job(job.id, "Could not be queued: broker down")
    ended = world.db.get(f"job_queue/{job.id}")
    assert {k: ended.get(k) for k in ("status", "error_code", "error_message", "error_retryable")} == {
        "status": "failed", "error_code": "internal_error", "error_message": "Could not be queued: broker down",
        "error_retryable": False}
    assert _recent(ended["updated_at"]) and ended["completed_at"] == ended["updated_at"]


# --- the storyboard (05) job ---------------------------------------------------------------------------------------------


def _submit(world, user="u1", **over):
    ask = {"project_id": "p1", "run_id": "r1", "direction_id": "d1", **over}
    return world.queue.create_rc3_storyboard_job(Rc3StoryboardJobSubmitRequest(**ask), user)


def _direction_put(world, **fields):
    path = "projects/p1/rc3Runs/r1/directions/d1"
    world.db.put(path, {**world.db.get(path), **fields})


@pytest.mark.asyncio
async def test_a_storyboard_job_needs_its_run_and_direction(world):
    assert await _refused(_submit(world, run_id="r9")) == ("run_not_found", "RC3 run r9 not found")
    assert await _refused(_submit(world, direction_id="d9")) == ("direction_not_found", "RC3 direction d9 not found")
    approval = world.db.get("projects/p1/rc3Runs/r1/directions/d1")["approval"]
    _direction_put(world, approval={**approval, "directionDigest": "an older one"})
    assert await _refused(_submit(world)) == ("direction_not_approved", "The direction is not approved (or changed since)")


@pytest.mark.asyncio
async def test_a_direction_approved_over_its_check_errors_is_refused_with_them(world):
    _direction_put(world, checkErrors=["E_ONE", "E_TWO"])
    assert await _refused(_submit(world)) == ("direction_checks_failed", "The direction fails its checks: E_ONE, E_TWO")
    assert [j for j in _jobs(world) if j["type"] == "rc3_storyboard"] == []


@pytest.mark.asyncio
async def test_a_storyboard_is_drawn_in_the_style_chosen_for_the_project(world):
    """G7 (2026-12-19): the page sends the project's style, the one its sheets are drawn in."""
    job = await _submit(world, project_style="Ink wash, muted colours")
    board = world.db.get(f"projects/p1/rc3Runs/r1/directions/d1/storyboards/{job.id}")
    assert (board["imageSettings"]["stylePrompt"], board["imageSettings"]["stylePromptSource"]) == (
        "Ink wash, muted colours", "project")


@pytest.mark.asyncio
async def test_shots_whose_beats_changed_are_named(world):
    world.monkeypatch.setattr(rc3_direction, "beats_changed", lambda direction, script: ["S02_SH01", "S03_SH01"])
    assert await _refused(_submit(world)) == (
        "shot_input_changed",
        "The script changed after these shots were written; edit, reset or keep them: S02_SH01, S03_SH01")


@pytest.mark.asyncio
async def test_a_storyboard_job_starts_an_empty_running_storyboard_in_the_brief_s_style(world):
    run = world.db.get("projects/p1/rc3Runs/r1")
    world.db.put("projects/p1/rc3Runs/r1", {**run, "brief": {"style": "Soft ink and wash."}})
    job = await _submit(world)
    stored = world.db.get(f"job_queue/{job.id}")
    assert isinstance(stored["created_at"], str) and stored["type"] == "rc3_storyboard"
    board = world.db.get(f"projects/p1/rc3Runs/r1/directions/d1/storyboards/{job.id}")
    assert board["imageSettings"]["stylePrompt"] == "Soft ink and wash."
    assert board["imageSettings"]["stylePromptSource"] == "brief"
    assert {k: board.get(k, "absent") for k in ("status", "storyboard", "issues", "checkErrors", "storyboardDigest",
                                                 "calls", "error", "jobId", "createdBy", "autoStart")} == {
        "status": "running", "storyboard": None, "issues": [], "checkErrors": [], "storyboardDigest": None,
        "calls": [], "error": None, "jobId": job.id, "createdBy": "u1", "autoStart": "absent"}


@pytest.mark.asyncio
async def test_an_auto_start_is_refused_when_a_storyboard_already_covers_the_version(world):
    digest = world.direction["directionDigest"]
    assert await _refused(_submit(world, auto=Rc3AutoStart(trigger="direction_approval"))) == (
        "already_exists", "A storyboard already covers this version")
    key = rc3_auto_start.lock_key("storyboard", "d1", digest)
    lock = await world.runs.get_auto_start("p1", "r1", key)
    assert (lock["status"], lock["jobId"]) == ("skipped", "s1")


@pytest.mark.asyncio
async def test_an_auto_start_claims_its_version_once_and_says_who_approved(world):
    world.db.put(BOARD, {**world.db.get(BOARD), "status": "failed"})
    direction = world.db.get("projects/p1/rc3Runs/r1/directions/d1")
    job = await _submit(world, auto=Rc3AutoStart(trigger="direction_approval"))
    board = world.db.get(f"projects/p1/rc3Runs/r1/directions/d1/storyboards/{job.id}")
    assert board["autoStart"] == rc3_auto_start.auto_start_record("direction_approval", direction["approval"])
    lock = await world.runs.get_auto_start("p1", "r1", rc3_auto_start.lock_key("storyboard", "d1",
                                                                               direction["directionDigest"]))
    assert (lock["status"], lock["jobId"]) == ("started", job.id)
    assert await _refused(_submit(world, auto=Rc3AutoStart(trigger="direction_approval"))) == (
        "already_started", "The storyboard was already auto-started for this version")


# --- putting an earlier picture back ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("cast_on", [False, True])
async def test_a_restore_puts_the_earlier_picture_back_with_its_own_people_only_under_the_cast_switch(world, cast_on):
    world.monkeypatch.setattr(world.settings, "rc4_cast_integrity_enabled", cast_on)
    shot = world.open[0]
    _put(world, shot, status="done", imageKey="new.png", prompt=PROMPT, history=[
        {"imageKey": "old.png", "prompt": PROMPT, "imageUrl": "https://cdn/old.png", "references": ["ref-old"]}])
    assert await world.runs.restore_frame(*IDS, shot, "old.png", "new.png") == "old.png"
    frame = _frame(world, shot)
    assert (frame["status"], frame["imageKey"], frame["imageUrl"]) == ("done", "old.png", "https://cdn/old.png")
    assert [e["imageKey"] for e in frame["history"]] == ["new.png"]
    assert (frame.get("castImageKey"), frame.get("references")) == (("old.png", ["ref-old"]) if cast_on else (None, None))


@pytest.mark.asyncio
async def test_a_restore_over_a_picture_that_changed_is_refused(world):
    shot = world.open[0]
    _drawn_before(world, shot)
    before = _frame(world, shot)
    assert await _refused(world.runs.restore_frame(*IDS, shot, "old.png", "other.png")) == (
        "frame_changed", "The first frame changed since it was loaded")
    assert _frame(world, shot) == before


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "drawing"])
async def test_a_restore_while_a_live_job_draws_the_shot_is_refused(world, status):
    shot = world.open[0]
    await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _put(world, shot, **{**_frame(world, shot), "status": status, "imageKey": "new.png", "prompt": PROMPT,
                         "history": [{"imageKey": "old.png", "prompt": PROMPT}]})
    assert await _refused(world.runs.restore_frame(*IDS, shot, "old.png", "new.png")) == (
        "frame_busy", "This shot is being drawn")


@pytest.mark.asyncio
async def test_a_frame_said_to_be_drawn_by_no_job_is_busy_and_one_whose_job_is_gone_is_not(world):
    shot = world.open[0]
    _drawn_before(world, shot)
    _put(world, shot, **{**_frame(world, shot), "status": "drawing"})
    assert await _refused(world.runs.restore_frame(*IDS, shot, "old.png", "new.png")) == (
        "frame_busy", "This shot is being drawn")
    _put(world, shot, **{**_frame(world, shot), "jobId": "a-job-that-is-gone"})
    assert await world.runs.restore_frame(*IDS, shot, "old.png", "new.png") == "old.png"


@pytest.mark.asyncio
async def test_a_shot_taken_out_of_the_storyboard_after_the_check_is_not_restored(world):
    """The refusals read the storyboard first; the transaction reads it again, and the shot is no longer in it."""
    shot = world.open[0]
    _drawn_before(world, shot)
    checked = copy.deepcopy(world.db.get(BOARD))

    async def as_checked(*_args):
        return copy.deepcopy(checked)

    board = world.db.get(BOARD)
    board["storyboard"]["frames"] = [f for f in board["storyboard"]["frames"] if f["shot_id"] != shot]
    world.db.put(BOARD, board)
    world.monkeypatch.setattr(world.runs, "get_storyboard", as_checked)
    before = _frame(world, shot)
    assert await _refused(world.runs.restore_frame(*IDS, shot, "old.png", "new.png")) == (
        "shot_not_found", f"Shot {shot} is not in this storyboard")
    assert _frame(world, shot) == before
