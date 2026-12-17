"""Starting a storyboard's keyframes (2026-12-17, ``app/services/rc3_keyframe_start.py``).

The original failure: a storyboard that landed ready queued a paid keyframe for every shot by itself, and so did
continuing one from review, held shots included. Now only a person starts keyframes, for the shots and the price they
confirmed. The stores are the real ones on an in-memory Firestore (``rc4_ledger_firestore``); the facts are read by the
real fact gate on its own scene (tests/test_rc4_fact_gate.py), whose hallway shots are held because the hallway has no
approved place. No provider, no network."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.core import rc4_fact_gate as g
from app.core.credit_limit import FRAME_USD
from app.models.job import (
    JobStatus,
    Rc3FrameJobSubmitRequest,
    Rc3FramesReadinessRequest,
    Rc3FramesStartRequest,
)
from app.services import firestore as fs
from app.services import rc3_keyframe_start as keyframes
from app.services import rc4_fact_gate as gate_service
from tests import rc4_ledger_firestore as fake
from tests.test_rc4_fact_gate import (  # noqa: F401
    HALLWAY_SHOWN,
    SCENE_PACKAGE,
    _scene,
    registered,
    use_places,
)

IDS = ("p1", "r1", "d1", "s1")
BOARD = "projects/p1/rc3Runs/r1/directions/d1/storyboards/s1"
DIGEST = "board-1"


@pytest.fixture
def world(monkeypatch, registered):  # noqa: F811
    """One ready storyboard of the gate's scene, in the real stores. The place and package reads are replaced (they have
    tests of their own); ``world.rooms`` is what they answer, so a test can approve the hallway."""
    db = fake.FakeLedgerFirestore()
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    queue, runs = (cls.__new__(cls) for cls in (fs.JobQueueService, fs.Rc3RunService))
    queue.db = runs.db = db
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    settings = get_settings()
    for name, value in {
        "rc4_fact_gate_enabled": True, "rc3_keyframe_fixes_enabled": True, "rc3_handoff_carry_enabled": True,
        "rc3_scene_graph_enabled": True, "rc3_sequential_keyframes_enabled": False, "rc3_world_model_enabled": False,
        "rc3_background_binding_check_enabled": False, "rc3_qa_calibration_enabled": False,
        "rc4_picture_pins_enabled": False, "rc4_visual_facts_enabled": False, "rc3_visual_qa_enabled": False,
    }.items():
        monkeypatch.setattr(settings, name, value)

    direction = _scene()
    rooms = use_places(direction)
    direction["approval"]["directionDigest"] = direction["directionDigest"]
    shot_ids = [s["shot_id"] for s in direction["direction"]["shots"]]
    frames = [{"shot_id": s["shot_id"], "asset_ids": [a for a in s["asset_ids"]], "start_state": "Mina waits.",
               "visual_instruction": "Draw the moment."} for s in direction["direction"]["shots"]]
    state = SimpleNamespace(db=db, queue=queue, runs=runs, settings=settings, direction=direction, rooms=rooms,
                            package=(SCENE_PACKAGE, None), shot_ids=shot_ids, paid=[], enqueued=[], monkeypatch=monkeypatch,
                            open=[s for s in shot_ids if s not in HALLWAY_SHOWN])

    async def package(*_args):
        return state.package

    async def places(project_id, strict=False):
        assert strict  # a place read that fails must hold the shots, never read as "no places"
        return state.rooms

    async def sources(_runs, _project_id, direction_doc):
        return copy.deepcopy(direction_doc["assetSources"])

    monkeypatch.setattr(gate_service, "package", package)
    monkeypatch.setattr(gate_service, "approved_places", places)
    monkeypatch.setattr(keyframes, "live_asset_sources", sources)
    db.put("projects/p1", {"ownerId": "u1"})
    db.put("projects/p1/rc3Runs/r1", {"script": {"scenes": []}, "scriptDigest": direction.get("scriptDigest")})
    db.put("projects/p1/rc3Runs/r1/directions/d1", direction)
    record = gate_service.storyboard_shots(direction, built=SCENE_PACKAGE, refused=None,
                                           sources=direction["assetSources"], frames=frames, keyframe_fixes=True,
                                           rooms=rooms)
    db.put(BOARD, {"status": "ready", "checkErrors": [], "storyboardDigest": DIGEST, "storyboard": {"frames": frames},
                   "directionDigest": direction["directionDigest"], "factGate": record})
    return state


def _frame(world, shot_id):
    return world.db.get(f"{BOARD}/frames/{shot_id}")


def _put(world, shot_id, **fields):
    world.db.put(f"{BOARD}/frames/{shot_id}", {"order": world.shot_ids.index(shot_id), **fields})


def _jobs(world) -> list[dict]:
    return [doc for path in sorted(world.db.docs) if path[0] == "job_queue" and (doc := world.db.get("/".join(path)))]


def _drawn_jobs(world) -> list[str]:
    return sorted(j["rc3_shot_id"] for j in _jobs(world))


async def _readiness(world):
    return await keyframes.readiness(world.queue, world.runs, *IDS)


async def _start(world, shots, digest=DIGEST, user="u1", pay=None):
    async def book(count):
        world.paid.append(count)

    async def enqueue(job_id):
        world.enqueued.append(job_id)

    return await keyframes.start(world.queue, world.runs, user, *IDS, digest, list(shots), pay=pay or book,
                                 enqueue=enqueue)


def _state(readiness, shot_id):
    return next(s for s in readiness["shots"] if s["shotId"] == shot_id)


# --- readiness -----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_readiness_tells_ready_from_held_with_reasons_and_the_price(world):
    before = copy.deepcopy(world.db.docs)
    found = await _readiness(world)
    assert {s["shotId"] for s in found["shots"] if s["state"] == "held"} == HALLWAY_SHOWN
    assert [s["shotId"] for s in found["shots"] if s["state"] == "ready"] == world.open and world.open
    assert found["counts"] == {"ready": len(world.open), "held": len(HALLWAY_SHOWN), "drawn": 0, "drawing": 0}
    assert found["estimateUsd"] == pytest.approx(FRAME_USD * len(world.open)) and found["frameUsd"] == FRAME_USD
    assert found["storyboardDigest"] == DIGEST
    reasons = _state(found, "S03_SH02")["reasons"]
    place = next(r for r in reasons if r["code"] == g.PLACE_NOT_APPROVED)
    assert place["step"] == "step3" and place["message"] and place["shots"] == ["S03_SH02"]
    assert all(s["reasons"] == [] for s in found["shots"] if s["state"] == "ready")
    assert world.db.docs.keys() == before.keys() and _jobs(world) == [] and world.paid == []  # reads only


@pytest.mark.asyncio
async def test_readiness_counts_drawn_and_drawing_shots_apart(world):
    drawn, drawing, *rest = world.open
    _put(world, drawn, status="done", imageKey="k.png")
    _put(world, drawing, status="queued", jobId="live")
    world.db.put("job_queue/live", (await _job(world, "live")))
    found = await _readiness(world)
    assert _state(found, drawn)["state"] == "drawn" and _state(found, drawing)["state"] == "drawing"
    assert found["counts"]["ready"] == len(rest) and found["estimateUsd"] == pytest.approx(FRAME_USD * len(rest))


async def _job(world, job_id, status="generating", chain=False):
    """A frame job's document as the store writes it."""
    job = world.queue._rc3_job(fs.JobType.RC3_FRAME, Rc3FrameJobSubmitRequest(
        project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1", shot_id="x"), "u1",
        rc3_storyboard_id="s1", rc3_shot_id="x", rc3_chain=chain)
    return {**job.model_dump(mode="json"), "id": job_id, "status": status}


@pytest.mark.asyncio
async def test_a_failed_shot_or_one_on_a_finished_job_is_ready_again(world):
    failed, lost = world.open[:2]
    _put(world, failed, status="failed", jobId="old", error="x")
    _put(world, lost, status="queued", jobId="gone")  # its job no longer exists
    found = await _readiness(world)
    assert _state(found, failed)["state"] == _state(found, lost)["state"] == "ready"


@pytest.mark.asyncio
@pytest.mark.parametrize("broken", ["package", "places", "gate"])
async def test_facts_that_cannot_be_checked_hold_every_shot(world, broken):
    async def fails(*_a, **_k):
        raise RuntimeError("store")

    def fails_now(*_a, **_k):
        raise RuntimeError("gate")

    if broken == "package":
        world.package = (None, "READ_FAILED")
    elif broken == "places":
        world.monkeypatch.setattr(gate_service, "approved_places", fails)
    else:
        world.monkeypatch.setattr(gate_service, "storyboard_shots", fails_now)
    found = await _readiness(world)
    assert found["counts"]["ready"] == 0 and found["estimateUsd"] == 0
    assert all(s["reasons"] for s in found["shots"])
    with pytest.raises(keyframes.ReadinessChanged):
        await _start(world, world.open)
    assert _jobs(world) == [] and world.paid == []


@pytest.mark.asyncio
async def test_a_picture_the_worker_would_not_send_holds_the_shot_before_it_is_paid(world):
    """The worker's picture check runs here too, so a shot is not started only to fail in the worker."""
    real = gate_service.pictures

    def refused(direction, record, candidates, **kw):
        checked, approved = real(direction, record, candidates, **kw)
        if record["shotId"] == world.open[0]:
            checked = {**checked, "status": g.HELD, "findings": [*checked["findings"], g._finding(
                g.PICTURE_NOT_APPROVED, "step3", "CHAR:C_MINA", "The picture is not the approved one.")]}
        return checked, approved

    world.monkeypatch.setattr(gate_service, "pictures", refused)
    found = await _readiness(world)
    assert _state(found, world.open[0])["state"] == "held"
    assert [r["code"] for r in _state(found, world.open[0])["reasons"]] == [g.PICTURE_NOT_APPROVED]
    assert found["counts"]["ready"] == len(world.open) - 1


@pytest.mark.asyncio
async def test_a_record_that_changed_since_the_text_was_written_is_held_as_stale(world):
    package = copy.deepcopy(SCENE_PACKAGE)
    package["pins"]["records"]["chr_m"] = {"version": 2, "digest": "new"}
    world.package = (package, None)
    found = await _readiness(world)
    stale = [s for s in found["shots"] if any(r["code"] == g.STALE for r in s["reasons"])]
    assert stale and all(s["state"] == "held" for s in stale)


@pytest.mark.asyncio
async def test_with_the_fact_gate_off_every_undrawn_shot_is_ready(world):
    world.monkeypatch.setattr(world.settings, "rc4_fact_gate_enabled", False)
    found = await _readiness(world)
    assert found["counts"]["ready"] == len(world.shot_ids)


@pytest.mark.asyncio
async def test_a_shot_its_own_rules_refuse_is_held_with_that_reason(world):
    refused = fs.Rc3StoryboardRefused("background_binding", "Shot has the wrong background")
    world.monkeypatch.setattr(keyframes, "shot_refusal", lambda run, d, sb, shot: refused if shot == world.open[0] else None)
    found = await _readiness(world)
    assert _state(found, world.open[0])["reasons"] == [
        {"code": "background_binding", "message": "Shot has the wrong background"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [{"status": "review"}, {"checkErrors": ["X"]}, {"storyboard": None}])
async def test_a_storyboard_that_is_not_ready_has_no_readiness(world, change):
    world.db.put(BOARD, {**world.db.get(BOARD), **change})
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        await _readiness(world)
    assert refused.value.reason == "storyboard_not_ready"


@pytest.mark.parametrize("facts, redraws, qa, kinds, expected", [
    (True, 2, True, "staging", 2), (False, 2, True, "staging", 1), (False, 2, False, "staging", 0),
    (False, 2, True, "", 0)])
def test_what_automatic_redraws_could_add(world, facts, redraws, qa, kinds, expected):
    from app.workers.handlers import rc4_visual_facts_check

    world.monkeypatch.setattr(rc4_visual_facts_check, "enabled", lambda: facts)
    for name, value in (("rc4_visual_facts_max_redraws", redraws), ("rc3_visual_qa_enabled", qa),
                        ("rc3_visual_qa_redraw_kinds", kinds)):
        world.monkeypatch.setattr(world.settings, name, value)
    assert keyframes.max_auto_redraws() == expected


# --- starting --------------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_start_queues_exactly_the_confirmed_shots_for_the_person_who_started(world):
    chosen = world.open[:2]
    result = await _start(world, chosen, user="u7")
    assert result == {"queued": chosen, "waiting": [], "skipped": [], "failed": []}
    assert world.paid == [2] and _drawn_jobs(world) == sorted(chosen) and len(world.enqueued) == 2
    assert {j["user_id"] for j in _jobs(world)} == {"u7"}
    assert all(_frame(world, s)["status"] == "queued" and _frame(world, s)["jobId"] for s in chosen)
    assert all(_frame(world, s) is None for s in world.open[2:])  # not asked for, not touched


@pytest.mark.asyncio
async def test_held_shots_are_marked_with_their_reasons_and_never_queued(world):
    await _start(world, world.open)
    assert not HALLWAY_SHOWN & set(_drawn_jobs(world))
    held = _frame(world, "S03_SH02")
    assert (held["status"], held["waitingFor"], held["jobId"], held["error"]) == ("queued", "facts", None, None)
    assert held["factGate"]["status"] == g.HELD
    assert g.PLACE_NOT_APPROVED in {f["code"] for f in held["factGate"]["findings"]}


@pytest.mark.asyncio
async def test_starting_again_draws_nothing_twice(world):
    await _start(world, world.open)
    again = await _start(world, world.open)
    assert again == {"queued": [], "waiting": [], "skipped": world.open, "failed": []}
    assert _drawn_jobs(world) == sorted(world.open) and world.paid == [len(world.open)]


@pytest.mark.asyncio
async def test_a_drawn_shot_is_never_redrawn_by_start(world):
    drawn = world.open[0]
    _put(world, drawn, status="done", imageKey="k.png", approval={"imageKey": "k.png"})
    result = await _start(world, world.open)
    assert result["skipped"] == [drawn] and drawn not in _drawn_jobs(world)
    assert _frame(world, drawn)["imageKey"] == "k.png" and _frame(world, drawn)["approval"] == {"imageKey": "k.png"}


@pytest.mark.asyncio
async def test_a_shot_drawn_between_the_check_and_the_claim_is_skipped(world):
    """The claim looks again inside its transaction: the picture that arrived meanwhile is kept, no job is created."""
    shot = world.open[0]

    async def pay(count):
        _put(world, shot, status="done", imageKey="k.png")

    result = await _start(world, [shot], pay=pay)
    assert result == {"queued": [], "waiting": [], "skipped": [shot], "failed": []} and _jobs(world) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("calibration", [False, True])
@pytest.mark.parametrize("sequential", [False, True])
async def test_two_simultaneous_starts_make_one_job_per_shot(world, calibration, sequential):
    """Both calls read the storyboard before either writes (the barrier is at the spend check), with the QA calibration
    switch off as well: the claim is one transaction either way."""
    world.monkeypatch.setattr(world.settings, "rc3_qa_calibration_enabled", calibration)
    world.monkeypatch.setattr(world.settings, "rc3_sequential_keyframes_enabled", sequential)
    both = asyncio.Barrier(2)

    async def pay(count):
        await both.wait()

    first, second = await asyncio.gather(_start(world, world.open, pay=pay), _start(world, world.open, pay=pay))
    jobs = _drawn_jobs(world)
    assert len(jobs) == len(set(jobs)) == len(world.enqueued)
    assert sorted(first["queued"] + second["queued"]) == jobs and not first["failed"] + second["failed"]
    if not sequential:
        assert jobs == sorted(world.open)


@pytest.mark.asyncio
async def test_two_claims_of_a_new_frame_leave_one_job(world):
    """The frame does not exist yet, so nothing conflicts on the read: creating it is what refuses the second."""
    shot = world.open[0]

    def other_wins(_db):
        _put(world, shot, status="queued", jobId="other")

    world.db.once(other_wins)
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        await world.queue.create_rc3_frame_job(Rc3FrameJobSubmitRequest(
            project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1", shot_id=shot), "u1")
    assert refused.value.reason == "frame_drawing" and _jobs(world) == []
    assert _frame(world, shot)["jobId"] == "other"


@pytest.mark.asyncio
async def test_a_shot_that_became_held_is_refused_with_the_new_readiness(world):
    ready = await _readiness(world)
    assert _state(ready, world.open[0])["state"] == "ready"
    world.package = (None, "NOT_OPTED_IN")  # the facts are no longer readable
    with pytest.raises(keyframes.ReadinessChanged) as changed:
        await _start(world, world.open)
    assert changed.value.readiness["counts"]["held"] == len(world.shot_ids)
    assert _jobs(world) == [] and world.paid == [] and _frame(world, world.open[0]) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("digest, shots", [("other", None), (None, None), (DIGEST, ["S03_SH02"]), (DIGEST, ["NO_SHOT"])])
async def test_a_changed_text_or_an_unready_shot_starts_nothing(world, digest, shots):
    with pytest.raises(keyframes.ReadinessChanged):
        await _start(world, [world.open[0], *(shots or [])], digest=digest)
    assert _jobs(world) == [] and world.paid == []


@pytest.mark.asyncio
async def test_a_balance_that_does_not_cover_them_writes_nothing(world):
    async def pay(count):
        raise HTTPException(status_code=402)

    with pytest.raises(HTTPException):
        await _start(world, world.open, pay=pay)
    assert _jobs(world) == [] and all(_frame(world, s) is None for s in world.shot_ids)


@pytest.mark.asyncio
async def test_fixing_the_facts_makes_only_the_newly_ready_shots_startable(world):
    await _start(world, world.open)
    real = gate_service.storyboard_shots

    def hallway_approved(direction, **kw):
        record = real(direction, **kw)
        record["shots"]["S03_SH02"] = {"status": g.PASS, "findings": [], "versions": {}}
        return record

    world.monkeypatch.setattr(gate_service, "storyboard_shots", hallway_approved)
    found = await _readiness(world)
    assert [s["shotId"] for s in found["shots"] if s["state"] == "ready"] == ["S03_SH02"]
    assert found["estimateUsd"] == pytest.approx(FRAME_USD)
    result = await _start(world, ["S03_SH02"])
    assert result["queued"] == ["S03_SH02"] and world.paid == [len(world.open), 1]
    frame = _frame(world, "S03_SH02")
    assert frame["jobId"] and frame["waitingFor"] is None  # it waits for nothing any more


@pytest.mark.asyncio
async def test_a_frame_that_cannot_be_queued_is_shown_failed_and_the_others_are_drawn(world):
    real, broken = world.queue.create_rc3_frame_job, world.open[0]

    async def create(request, user_id, auto_redraw=None):
        if request.shot_id == broken:
            raise RuntimeError("no")
        return await real(request, user_id)

    world.queue.create_rc3_frame_job = create
    result = await _start(world, world.open)
    assert result["failed"] == [broken] and result["queued"] == world.open[1:]
    assert _frame(world, broken)["status"] == "failed" and "Could not queue" in _frame(world, broken)["error"]


@pytest.mark.asyncio
async def test_a_job_the_broker_does_not_take_is_ended_so_the_shot_can_be_started_again(world):
    shot = world.open[0]

    async def down(_job_id):
        raise RuntimeError("broker")

    async def book(_count):
        return None

    result = await keyframes.start(world.queue, world.runs, "u1", *IDS, DIGEST, [shot], pay=book, enqueue=down)
    assert result["failed"] == [shot] and [j["status"] for j in _jobs(world)] == ["failed"]
    assert _state(await _readiness(world), shot)["state"] == "ready"


# --- one after another ------------------------------------------------------------------------------------------------------


@pytest.fixture
def sequential(world):
    world.monkeypatch.setattr(world.settings, "rc3_sequential_keyframes_enabled", True)
    return world


async def _finish(world, shot_id, *, redraw=False, image=True):
    """The worker's end of one frame: its picture is stored, its job is done, and the chain goes on."""
    from app.workers.handlers import rc3_frame_generation as handler

    frame = _frame(world, shot_id)
    job = await world.queue.get_job(frame["jobId"])
    _put(world, shot_id, **{**frame, "status": "done" if image else "failed", **({"imageKey": f"{shot_id}.png"} if image else {})})
    world.db.put(f"job_queue/{job.id}", {**world.db.get(f"job_queue/{job.id}"), "status": JobStatus.COMPLETED.value})

    async def enqueue(job_id):
        world.enqueued.append(job_id)

    world.monkeypatch.setattr(handler, "enqueue_frame", enqueue)
    await handler._start_next_frame(job, world.runs, world.queue)


def _queued_now(world):
    live = {j["id"]: j["rc3_shot_id"] for j in _jobs(world) if j["status"] not in ("completed", "failed")}
    return [live[i] for i in world.enqueued if i in live]


@pytest.mark.asyncio
async def test_each_scene_starts_with_its_first_confirmed_shot_and_the_rest_wait(sequential):
    world = sequential
    result = await _start(world, world.open)
    chains = keyframes.chains(world.direction["direction"], world.shot_ids)
    heads = [next(s for s in chain if s in world.open) for chain in chains if set(chain) & set(world.open)]
    assert result["queued"] == heads and result["waiting"] == [s for s in world.open if s not in heads]
    for shot in result["waiting"]:
        assert (_frame(world, shot)["waitingFor"], _frame(world, shot)["jobId"]) == ("previous_shot", None)
    assert world.paid == [len(world.open)]
    assert all(j["rc3_chain"] for j in _jobs(world))
    found = await _readiness(world)  # waiting behind a live chain counts as being drawn, not as ready to pay for again
    assert found["counts"]["ready"] == 0 and found["counts"]["drawing"] == len(world.open)


@pytest.mark.asyncio
async def test_the_chain_draws_every_started_shot_once_and_never_a_held_one(sequential):
    world = sequential
    await _start(world, world.open)
    while live := _queued_now(world):
        await _finish(world, live[0])
    assert _drawn_jobs(world) == sorted(world.open) and len(world.enqueued) == len(world.open)
    assert all(_frame(world, s)["waitingFor"] == "facts" for s in HALLWAY_SHOWN)


SCENE = ["A", "B", "C", "D"]


@pytest.fixture
def scene(sequential):
    """Four shots of one scene, no fact holds of their own: ``held`` is what the stored gate says."""
    world = sequential
    world.direction["direction"]["shots"] = [{**world.direction["direction"]["shots"][0], "shot_id": s} for s in SCENE]
    frames = [{"shot_id": s, "asset_ids": [], "visual_instruction": "x"} for s in SCENE]
    world.db.put("projects/p1/rc3Runs/r1/directions/d1", world.direction)
    world.shot_ids, world.held = SCENE, set()

    def gate(direction, **kw):
        shots = {s: {"status": g.HELD if s in world.held else g.PASS, "versions": {}, "findings": [
            g._finding(g.PLACE_NOT_APPROVED, "step3", "zone", "Not approved.")] if s in world.held else []} for s in SCENE}
        return {"status": g.HELD if world.held else g.PASS, "held": sorted(world.held), "shots": shots, "tasks": []}

    async def pictures(runs, project_id, direction, frame, record, **kw):
        return record

    def store(held=()):
        world.held = set(held)
        world.db.put(BOARD, {**world.db.get(BOARD), "storyboard": {"frames": frames}, "factGate": gate(None)})

    world.monkeypatch.setattr(gate_service, "storyboard_shots", gate)
    world.monkeypatch.setattr(keyframes, "_with_pictures", pictures)
    world.store = store
    store()
    return world


@pytest.mark.asyncio
async def test_the_chain_passes_over_a_held_shot_to_the_next_one(scene):
    scene.store(held=["B"])
    result = await _start(scene, ["A", "C", "D"])
    assert result["queued"] == ["A"] and result["waiting"] == ["C", "D"]
    for shot in ("A", "C", "D"):
        assert _queued_now(scene) == [shot]
        await _finish(scene, shot)
    assert _queued_now(scene) == [] and _drawn_jobs(scene) == ["A", "C", "D"]
    assert _frame(scene, "B")["waitingFor"] == "facts" and _frame(scene, "B")["jobId"] is None


@pytest.mark.asyncio
async def test_a_failed_shot_does_not_stop_the_shots_behind_it(scene):
    await _start(scene, SCENE)
    await _finish(scene, "A", image=False)
    assert _queued_now(scene) == ["B"]


@pytest.mark.asyncio
async def test_the_chain_never_draws_a_shot_nobody_started(scene):
    await _start(scene, ["A", "C"])
    await _finish(scene, "A")
    assert _queued_now(scene) == ["C"] and _frame(scene, "B") is None
    await _finish(scene, "C")
    assert _queued_now(scene) == [] and _frame(scene, "D") is None


@pytest.mark.asyncio
async def test_a_shot_held_while_it_waited_is_not_queued(scene):
    """B passed when it was started. Before its turn its facts are held (the storyboard was checked again): it is marked
    held and the chain goes on to C."""
    await _start(scene, ["A", "B", "C"])
    scene.store(held=["B"])
    await _finish(scene, "A")
    assert _queued_now(scene) == ["C"] and _frame(scene, "B")["waitingFor"] == "facts"


@pytest.mark.asyncio
async def test_a_redraw_from_here_never_redraws_a_held_shot(scene):
    for shot in SCENE:
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    scene.store(held=["B"])
    await scene.queue.create_rc3_frame_job(Rc3FrameJobSubmitRequest(
        project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1", shot_id="A", redraw_following=True), "u1")
    await _finish(scene, "A")
    assert _drawn_jobs(scene) == ["A", "C"] and _frame(scene, "B")["imageKey"] == "B.png"


@pytest.mark.asyncio
async def test_shots_whose_chain_was_lost_can_be_started_again(scene):
    """The drawing job ended without going on (the worker died): the shots behind it are ready again, not stuck."""
    await _start(scene, SCENE)
    job = _jobs(scene)[0]
    scene.db.put(f"job_queue/{job['id']}", {**job, "status": "failed"})
    found = await _readiness(scene)
    assert found["counts"] == {"ready": 4, "held": 0, "drawn": 0, "drawing": 0}
    assert (await _start(scene, SCENE))["queued"] == ["A"]


@pytest.mark.asyncio
async def test_shots_started_behind_a_running_chain_wait_for_it(scene):
    await _start(scene, ["A"])
    result = await _start(scene, ["B", "C"])
    assert result == {"queued": [], "waiting": ["B", "C"], "skipped": [], "failed": []} and _drawn_jobs(scene) == ["A"]
    await _finish(scene, "A")
    assert _queued_now(scene) == ["B"]


@pytest.mark.asyncio
async def test_a_single_redraw_carries_nobody(scene):
    """A lone redraw of A does not go on to the next shot, so B must be queued itself, not left waiting for ever."""
    _put(scene, "A", status="done", imageKey="A.png")
    await scene.queue.create_rc3_frame_job(Rc3FrameJobSubmitRequest(
        project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1", shot_id="A"), "u1")
    assert (await _start(scene, ["B", "C"]))["queued"] == ["B"]


def _ask(shot, **over):
    return Rc3FrameJobSubmitRequest(project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1", shot_id=shot,
                                    **over)


@pytest.mark.asyncio
async def test_while_a_drawn_picture_is_checked_its_chain_still_owns_the_shots_behind_it(scene):
    """The worker writes the frame ``done``, then checks it (and may redraw it) under the same job. The page reads the
    readiness again at that very moment: the shots behind it are not ready to pay for again, and B waits for the check."""
    await _start(scene, SCENE)
    _put(scene, "A", **{**_frame(scene, "A"), "status": "done", "imageKey": "A.png"})
    found = await _readiness(scene)
    assert found["counts"] == {"ready": 0, "held": 0, "drawn": 1, "drawing": 3} and found["estimateUsd"] == 0
    assert (await _start(scene, ["B", "C", "D"]))["queued"] == [] and _drawn_jobs(scene) == ["A"]
    assert scene.paid == [4]


async def _redraw_from(scene, shot):
    await scene.queue.create_rc3_frame_job(_ask(shot, redraw_following=True), "u1")
    while waiting := [j["rc3_shot_id"] for j in _jobs(scene) if j["status"] == "pending"]:
        await _finish(scene, waiting[0])


@pytest.mark.asyncio
async def test_a_redraw_from_here_draws_no_shot_nobody_asked_for(scene):
    for shot in "AC":
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    await _redraw_from(scene, "A")
    assert _drawn_jobs(scene) == ["A", "C"] and _frame(scene, "B") is None and _frame(scene, "D") is None


@pytest.mark.asyncio
async def test_a_redraw_from_here_ends_with_its_scene_and_a_first_drawing_goes_on(scene):
    shots = scene.direction["direction"]["shots"]
    for shot in shots[2:]:
        shot["scene_id"] = "SC_NEXT"  # in the same place, so a first drawing goes on into it
    scene.db.put("projects/p1/rc3Runs/r1/directions/d1", scene.direction)
    scene.monkeypatch.setattr(scene.settings, "rc3_world_model_enabled", True)
    assert keyframes.follower(scene.direction["direction"], "B", False) == "C"
    for shot in SCENE:
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    await _redraw_from(scene, "A")
    assert _drawn_jobs(scene) == ["A", "B"]


@pytest.mark.asyncio
async def test_a_shot_started_behind_a_redraw_that_will_not_reach_it_is_queued_itself(scene):
    shots = scene.direction["direction"]["shots"]
    for shot in shots[2:]:
        shot["scene_id"] = "SC_NEXT"
    scene.db.put("projects/p1/rc3Runs/r1/directions/d1", scene.direction)
    scene.monkeypatch.setattr(scene.settings, "rc3_world_model_enabled", True)
    _put(scene, "A", status="done", imageKey="A.png")
    await scene.queue.create_rc3_frame_job(_ask("A", redraw_following=True), "u1")
    result = await _start(scene, ["B", "C", "D"])
    assert (result["queued"], result["waiting"]) == (["C"], ["B", "D"])


@pytest.mark.asyncio
async def test_a_refused_redraw_leaves_a_good_picture_as_it_is(scene):
    """B's direction changed after its text was written: the chain passes over it. Its approved picture stays."""
    for shot in SCENE:
        _put(scene, shot, status="done", imageKey=f"{shot}.png", approval={"imageKey": f"{shot}.png"})
    before, real = _frame(scene, "B"), fs._refuse_changed_shot

    def changed(direction, storyboard, shot_id):
        if shot_id == "B":
            raise fs.Rc3StoryboardRefused("shot_input_changed", "changed")
        return real(direction, storyboard, shot_id)

    scene.monkeypatch.setattr(fs, "_refuse_changed_shot", changed)
    await _redraw_from(scene, "A")
    assert _frame(scene, "B") == before and _drawn_jobs(scene) == ["A", "C", "D"]


@pytest.mark.asyncio
async def test_a_waiting_shot_that_is_refused_says_why(scene):
    await _start(scene, ["A", "B", "C"])
    real = fs._refuse_changed_shot

    def changed(direction, storyboard, shot_id):
        if shot_id == "B":
            raise fs.Rc3StoryboardRefused("shot_input_changed", "the direction changed")
        return real(direction, storyboard, shot_id)

    scene.monkeypatch.setattr(fs, "_refuse_changed_shot", changed)
    await _finish(scene, "A")
    frame = _frame(scene, "B")
    assert (frame["status"], frame["error"], frame["waitingFor"]) == ("failed", "the direction changed", None)
    assert _queued_now(scene) == ["C"]


@pytest.mark.asyncio
async def test_the_waiting_shots_are_committed_money(scene):
    from app.services import rc3_inflight

    class Query:
        def where(self, *_a):
            return self

        async def stream(self):
            for job in _jobs(scene):
                if job["status"] in rc3_inflight.UNFINISHED:
                    yield SimpleNamespace(id=job["id"], to_dict=lambda job=job: job)

    scene.monkeypatch.setattr(rc3_inflight, "get_db", lambda: SimpleNamespace(collection=lambda _name: Query()))
    scene.monkeypatch.setattr(rc3_inflight, "get_rc3_run_service", lambda: scene.runs)
    await _start(scene, SCENE)
    assert await rc3_inflight.committed_usd("u1") == pytest.approx(4 * FRAME_USD)
    await _finish(scene, "A")
    assert await rc3_inflight.committed_usd("u1") == pytest.approx(3 * FRAME_USD)

    async def unreadable(*_a):
        raise RuntimeError("no")

    scene.monkeypatch.setattr(scene.runs, "list_frames", unreadable)
    assert await rc3_inflight.committed_usd("u1") == pytest.approx(FRAME_USD)  # fail-open, as before


# --- a job that is lost, or delivered twice ----------------------------------------------------------------------------------


def _age(world, job_id, hours, **fields):
    from datetime import UTC, datetime, timedelta

    at = (datetime.now(UTC) - timedelta(hours=hours)).isoformat()
    world.db.put(f"job_queue/{job_id}", {**world.db.get(f"job_queue/{job_id}"), "created_at": at, "updated_at": at, **fields})


@pytest.mark.asyncio
@pytest.mark.parametrize("status, hours, fields, live", [
    ("pending", 0.1, {}, True), ("generating", 1.9, {}, True), ("generating", 2.1, {}, False),
    ("pending", 2.1, {}, False), ("failed", 0.1, {}, False), ("cancelled", 0.1, {}, False), ("completed", 0.1, {}, False),
    ("generating", 2.1, {"updated_at": "2999-01-01T00:00:00Z"}, True),  # a worker that still beats
])
@pytest.mark.parametrize("frame_status", ["queued", "drawing"])
async def test_only_a_live_job_holds_its_shot(world, status, hours, fields, live, frame_status):
    shot = world.open[0]
    job = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _put(world, shot, **{**_frame(world, shot), "status": frame_status})
    _age(world, job.id, hours, status=status, **fields)
    assert _state(await _readiness(world), shot)["state"] == ("drawing" if live else "ready")
    if live:
        with pytest.raises(fs.Rc3StoryboardRefused) as refused:
            await world.queue.create_rc3_frame_job(_ask(shot), "u1")
        assert refused.value.reason == "frame_drawing"
    else:
        assert (await _start(world, [shot]))["queued"] == [shot] and _frame(world, shot)["jobId"] != job.id


@pytest.mark.asyncio
async def test_a_job_with_no_times_and_one_that_is_gone(world):
    assert fs.JobQueueService.job_is_live({"status": "pending"}) and not fs.JobQueueService.job_is_live(None)
    assert fs.JobQueueService.job_is_live({"status": "pending", "updated_at": "not a time"})
    _put(world, world.open[0], status="drawing", jobId="gone")
    assert _state(await _readiness(world), world.open[0])["state"] == "ready"


@pytest.mark.asyncio
async def test_a_delivered_job_is_taken_once(world):
    job = await world.queue.create_rc3_frame_job(_ask(world.open[0]), "u1")
    taken = await asyncio.gather(world.queue.begin_frame_job(job.id), world.queue.begin_frame_job(job.id))
    assert sorted(taken) == ["run", "skip"]
    assert world.db.get(f"job_queue/{job.id}")["status"] == JobStatus.PREPARING.value
    for status in ("generating", "completed", "failed", "cancelled"):
        _age(world, job.id, 0, status=status)
        assert await world.queue.begin_frame_job(job.id) == "skip"
        assert world.db.get(f"job_queue/{job.id}")["status"] == status
    _age(world, job.id, 0, status="pending")  # the runtime scheduled it again
    assert await world.queue.begin_frame_job(job.id) == "run"
    assert await world.queue.begin_frame_job("no-such-job") == "run"  # its handler says it is not found


@pytest.mark.asyncio
async def test_a_lost_job_that_turns_up_late_does_not_draw_over_the_new_one(world):
    shot = world.open[0]
    old = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _age(world, old.id, 3)
    await _start(world, [shot])
    frame = _frame(world, shot)
    assert frame["jobId"] != old.id and await world.queue.begin_frame_job(old.id) == "skip"
    ended = world.db.get(f"job_queue/{old.id}")
    assert (ended["status"], ended["error_message"]) == ("failed", "Another job draws this shot now")
    assert _frame(world, shot) == frame and await world.queue.begin_frame_job(frame["jobId"]) == "run"


@pytest.mark.asyncio
async def test_a_picture_stored_before_the_worker_died_is_not_drawn_again(world):
    """The worker died while it checked a stored picture and the runtime put the job back to pending. Its picture is the
    result: drawing again would pay twice and replace, under the same key, a picture somebody may have approved."""
    shot = world.open[0]
    job = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    key = f"rc3/p1/r1/storyboard/s1/frames/{shot}/{job.id}.png"
    stored = {**_frame(world, shot), "status": "done", "imageKey": key, "approval": {"imageKey": key}}
    _put(world, shot, **stored)
    assert await world.queue.begin_frame_job(job.id) == "drawn"
    assert world.db.get(f"job_queue/{job.id}")["status"] == JobStatus.COMPLETED.value and _frame(world, shot) == stored
    assert await world.queue.begin_frame_job(job.id) == "skip"  # its chain goes on once


@pytest.mark.asyncio
@pytest.mark.parametrize("over", [{"status": "drawing"}, {"imageKey": "rc3/frames/an-earlier-job.png"}])
async def test_a_retry_with_no_picture_of_its_own_draws(world, over):
    shot = world.open[0]
    job = await world.queue.create_rc3_frame_job(_ask(shot), "u1")
    _put(world, shot, **{**_frame(world, shot), "status": "done", "imageKey": f"x/{job.id}.png", **over})
    assert await world.queue.begin_frame_job(job.id) == "run"


@pytest.mark.asyncio
@pytest.mark.parametrize("taken, ran, went_on", [("run", ["j1"], []), ("drawn", [], ["j1"]), ("skip", [], [])])
async def test_the_task_runs_only_a_job_it_took(monkeypatch, taken, ran, went_on):
    from app.workers import rc3_job_access, tasks
    from app.workers.handlers import rc3_frame_generation as handler

    did, chained = [], []

    async def may_run(_job_id):
        return True

    async def begin(_job_id):
        return taken

    async def run(job_id):
        did.append(job_id)
        return {"job_id": job_id, "status": "completed"}

    async def go_on(job_id):
        chained.append(job_id)

    monkeypatch.setattr(rc3_job_access, "may_run", may_run)
    monkeypatch.setattr(handler, "process_rc3_frame", run)
    monkeypatch.setattr(handler, "go_on_after_frame", go_on)
    monkeypatch.setattr(fs, "get_job_queue_service", lambda: SimpleNamespace(begin_frame_job=begin))
    result = await tasks.process_rc3_frame_job.original_func("j1")
    assert (did, chained, result["status"]) == (ran, went_on, "completed" if ran else "skipped")


@pytest.mark.asyncio
@pytest.mark.parametrize("chain, sequential_on, queued", [(True, True, ["B"]), (False, True, []), (True, False, [])])
async def test_the_chain_goes_on_after_a_stored_picture(scene, chain, sequential_on, queued):
    from app.workers.handlers import rc3_frame_generation as handler

    async def enqueue(job_id):
        scene.enqueued.append(job_id)

    scene.monkeypatch.setattr(handler, "enqueue_frame", enqueue)
    scene.monkeypatch.setattr(handler, "get_job_queue_service", lambda: scene.queue)
    scene.monkeypatch.setattr(handler, "get_rc3_run_service", lambda: scene.runs)
    await _start(scene, ["A", "B"])
    job_id = _frame(scene, "A")["jobId"]
    _put(scene, "A", **{**_frame(scene, "A"), "status": "done", "imageKey": f"x/{job_id}.png"})
    scene.db.put(f"job_queue/{job_id}", {**scene.db.get(f"job_queue/{job_id}"), "rc3_chain": chain})
    assert await scene.queue.begin_frame_job(job_id) == "drawn"
    scene.monkeypatch.setattr(scene.settings, "rc3_sequential_keyframes_enabled", sequential_on)
    await handler.go_on_after_frame(job_id)
    await handler.go_on_after_frame("no-such-job")
    assert _queued_now(scene) == queued


@pytest.mark.asyncio
@pytest.mark.parametrize("age, lost", [(0.1, False), (3, True)])
async def test_a_lost_redraw_of_a_drawn_shot_frees_it_and_its_neighbours(scene, age, lost):
    """Its job died, so the frame says "drawing" for ever. After two hours the page is told which job is gone, the shot
    beside it may be redrawn, and an earlier picture of it may be put back."""
    from app.core import rc3_storyboard

    scene.monkeypatch.setattr(scene.settings, "rc3_neighbour_redraw_enabled", True)
    for shot in SCENE:
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    job = await scene.queue.create_rc3_frame_job(_ask("B"), "u1")
    _put(scene, "B", **{**_frame(scene, "B"), "status": "drawing"})
    _age(scene, job.id, age, status="generating")
    found = _state(await _readiness(scene), "B")
    assert (found["state"], found.get("lostJobId")) == (("drawn", job.id) if lost else ("drawing", None))
    assert "lostJobId" not in _state(await _readiness(scene), "A")
    scene.monkeypatch.setattr(rc3_storyboard, "frame_prompt", lambda _frame: "the text")
    scene.monkeypatch.setattr(rc3_storyboard, "restore_frame", lambda *a, **kw: {"status": "done", "imageKey": "old.png"})
    if lost:
        assert await scene.runs.restore_frame(*IDS, "B", "old.png", "B.png") == "old.png"
        _put(scene, "B", **{**_frame(scene, "B"), "status": "drawing", "jobId": job.id})
        assert await scene.queue.create_rc3_frame_job(_ask("A"), "u1")
    else:
        for refused_as, ask in (("frame_busy", scene.runs.restore_frame(*IDS, "B", "old.png", "B.png")),
                                ("neighbour_drawing", scene.queue.create_rc3_frame_job(_ask("A"), "u1"))):
            with pytest.raises(fs.Rc3StoryboardRefused) as refused:
                await ask
            assert refused.value.reason == refused_as


@pytest.mark.asyncio
async def test_a_queue_error_after_a_worker_took_the_job_does_not_end_it(world):
    """The message arrived and the answer was lost. Ending the job would free the shot for a second paid picture."""
    shot = world.open[0]
    job = await world.queue.create_rc3_frame_job(_ask(shot), "u1")

    async def enqueue(job_id):
        assert await world.queue.begin_frame_job(job_id) == "run"
        raise ConnectionError("reply lost")

    assert await keyframes.enqueue_or_end(world.queue, world.runs, IDS, shot, job.id, enqueue) is None
    assert world.db.get(f"job_queue/{job.id}")["status"] == JobStatus.PREPARING.value
    assert _frame(world, shot)["status"] == "queued" and _state(await _readiness(world), shot)["state"] == "drawing"


@pytest.mark.asyncio
async def test_the_fact_checks_redraw_that_cannot_be_queued_leaves_the_picture_to_the_owner(world):
    from app.workers.handlers import rc3_frame_generation as handler
    from app.workers.handlers import rc4_visual_facts_check as check

    async def down(_job_id):
        raise ConnectionError("the queue is down")

    world.monkeypatch.setattr(handler, "enqueue_frame", down)
    world.monkeypatch.setattr(fs, "get_job_queue_service", lambda: world.queue)
    shot = world.open[0]
    _put(world, shot, status="done", imageKey="first.png", jobId="j0")
    with pytest.raises(ConnectionError):  # check_frame then records "owner review"
        await check._queue_redraw(SimpleNamespace(id="j0", user_id="u1"), (*IDS, shot), ["fix it"])
    frame = _frame(world, shot)
    assert (frame["status"], frame["imageKey"]) == ("done", "first.png") and [j["status"] for j in _jobs(world)] == ["failed"]


@pytest.mark.asyncio
async def test_a_chain_leaves_another_chains_shots_and_goes_on_to_its_own(scene):
    """B is redrawn "from here" and that ends with its scene. A's chain must still reach C and D in the next scene."""
    for shot in scene.direction["direction"]["shots"][2:]:
        shot["scene_id"] = "SC_NEXT"
    scene.db.put("projects/p1/rc3Runs/r1/directions/d1", scene.direction)
    scene.monkeypatch.setattr(scene.settings, "rc3_world_model_enabled", True)
    _put(scene, "B", status="done", imageKey="B.png")
    await _start(scene, ["A", "C", "D"])
    await scene.queue.create_rc3_frame_job(_ask("B", redraw_following=True), "u1")
    await _finish(scene, "A")
    assert _queued_now(scene) == ["C"]
    await _finish(scene, "C")
    assert _queued_now(scene) == ["D"] and _drawn_jobs(scene) == ["A", "B", "C", "D"]


# --- a held shot, whoever asks -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_drawing_one_held_shot_is_refused_and_one_whose_facts_were_fixed_is_not(world):
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        await keyframes.refuse_held(world.runs, *IDS, "S03_SH02")
    assert refused.value.reason == "shot_held" and str(refused.value)
    await keyframes.refuse_held(world.runs, *IDS, world.open[0])  # not held: left to the worker's gate

    async def passes(runs, p, r, d, sb, shots):
        return {s: {"shotId": s, "status": g.PASS, "findings": []} for s in shots}

    world.monkeypatch.setattr(keyframes, "fact_shots", passes)
    await keyframes.refuse_held(world.runs, *IDS, "S03_SH02")


# --- the routes --------------------------------------------------------------------------------------------------------------


@pytest.fixture
def routes(world):
    from app.api.routes import rc3_frame_jobs as route

    async def allowed(*_args):
        return None

    async def spend(uid, job_type, context=None):
        world.paid.append((uid, job_type, context))

    class Task:
        async def kiq(self, job_id):
            world.enqueued.append(job_id)

    for name, value in (("require_project_access", allowed), ("require_series_of_project_access", allowed),
                        ("enforce_spend", spend), ("get_job_queue_service", lambda: world.queue),
                        ("get_rc3_run_service", lambda: world.runs), ("process_rc3_frame_job", Task())):
        world.monkeypatch.setattr(route, name, value)
    world.route = route
    return world


USER = SimpleNamespace(uid="u1")
WHERE = dict(project_id="p1", run_id="r1", direction_id="d1", storyboard_id="s1")


@pytest.mark.asyncio
async def test_the_routes_answer_readiness_and_start_what_was_confirmed(routes):
    found = await routes.route.rc3_frames_readiness(Rc3FramesReadinessRequest(**WHERE), USER)
    ready = [s["shotId"] for s in found["shots"] if s["state"] == "ready"]
    assert ready == routes.open and routes.paid == []
    started = await routes.route.start_rc3_frames(
        Rc3FramesStartRequest(**WHERE, storyboard_digest=found["storyboardDigest"], shot_ids=ready), USER)
    assert started["queued"] == ready and routes.paid == [("u1", "rc3_frame", {"count": len(ready)})]
    assert len(routes.enqueued) == len(ready)


@pytest.mark.asyncio
async def test_the_start_route_answers_409_with_the_readiness_now(routes):
    with pytest.raises(HTTPException) as refused:
        await routes.route.start_rc3_frames(
            Rc3FramesStartRequest(**WHERE, storyboard_digest="old", shot_ids=routes.open), USER)
    detail = refused.value.detail
    assert refused.value.status_code == 409 and detail["code"] == "readiness_changed" and detail["message"]
    assert detail["readiness"]["storyboardDigest"] == DIGEST and routes.paid == [] and _jobs(routes) == []


@pytest.mark.asyncio
async def test_a_storyboard_that_is_not_ready_is_409_on_both_routes(routes):
    routes.db.put(BOARD, {**routes.db.get(BOARD), "status": "review"})
    for call in (routes.route.rc3_frames_readiness(Rc3FramesReadinessRequest(**WHERE), USER),
                 routes.route.start_rc3_frames(
                     Rc3FramesStartRequest(**WHERE, storyboard_digest=DIGEST, shot_ids=routes.open), USER)):
        with pytest.raises(HTTPException) as refused:
            await call
        assert refused.value.status_code == 409


@pytest.mark.asyncio
async def test_submitting_one_held_shot_is_409_before_any_spend(routes):
    with pytest.raises(HTTPException) as refused:
        await routes.route.submit_rc3_frame_job(Rc3FrameJobSubmitRequest(**WHERE, shot_id="S03_SH02"), USER)
    assert refused.value.status_code == 409 and routes.paid == [] and _jobs(routes) == []


def test_start_needs_shots():
    with pytest.raises(ValueError):
        Rc3FramesStartRequest(**WHERE, storyboard_digest=DIGEST, shot_ids=[])


# --- the videos behind a held shot -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_storyboard_with_an_undrawn_held_shot_cannot_go_to_video(world):
    """Partial readiness never reaches the paid video steps: they need every shot's approved picture."""
    from app.models.job import Rc3VideoRequestJobSubmitRequest

    for shot in world.open:
        _put(world, shot, status="done", imageKey=f"{shot}.png",
             approval={"imageKey": f"{shot}.png", "storyboardDigest": DIGEST})
    _put(world, "S03_SH02", status="queued", waitingFor="facts", jobId=None)
    with pytest.raises(fs.Rc3StoryboardRefused) as refused:
        await world.queue.create_rc3_video_request_job(
            Rc3VideoRequestJobSubmitRequest(**WHERE, budget_usd=1.0), "u1")
    assert refused.value.reason == "storyboard_not_approved"


@pytest.mark.asyncio
@pytest.mark.parametrize("picture", [None, "old.png"])
async def test_a_queue_that_is_down_leaves_the_shot_free_and_its_picture_shown(routes, picture):
    class Down:
        async def kiq(self, _job_id):
            raise RuntimeError("redis is down")

    shot = routes.open[0]
    if picture:
        _put(routes, shot, status="done", imageKey=picture)
    routes.monkeypatch.setattr(routes.route, "process_rc3_frame_job", Down())
    with pytest.raises(HTTPException) as refused:
        await routes.route.submit_rc3_frame_job(_ask(shot), USER)
    assert refused.value.status_code == 503 and "Nothing was drawn or charged" in refused.value.detail
    frame = _frame(routes, shot)
    assert [j["status"] for j in _jobs(routes)] == ["failed"]
    assert (frame["status"], frame.get("imageKey")) == (("done", picture) if picture else ("failed", None))
    assert _state(await _readiness(routes), shot)["state"] == ("drawn" if picture else "ready")


@pytest.mark.asyncio
async def test_a_redraw_from_here_is_checked_against_the_balance_for_every_picture(scene, routes):
    for shot in "ABD":
        _put(scene, shot, status="done", imageKey=f"{shot}.png")
    await routes.route.submit_rc3_frame_job(_ask("A", redraw_following=True), USER)
    await routes.route.submit_rc3_frame_job(_ask("D"), USER)
    assert scene.paid == [(USER.uid, "rc3_frame", {"count": 3}), (USER.uid, "rc3_frame", None)]
