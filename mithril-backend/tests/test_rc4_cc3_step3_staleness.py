"""CC-3 (character consistency audit 2026-12-11, G-03 / G-15; ``rc4_step3_staleness_enabled``): a Direction whose
approved Step 3 records changed since it stored its package (E-03) feeds nothing downstream.

- the service (``app/services/rc4_step3_staleness.py``): off reads nothing; on, ``changed`` refuses with the script IDs,
  ``current`` and ``unknown`` refuse nothing; a Direction made with the planning switch off is compared too
  (``any_stored``), while E-04c's own comparison (``any_stored`` left out) is unchanged;
- every refusal point: Direction approval (409 ``step3_changed``, nothing written), the storyboard, frame, video-plan and
  clip creators (each right after the sheets check), and the cut creator (on: refused before anything is written; off:
  not even the direction is read); each job route answers 409;
- the carry-over of frames and clips copies only from a Direction built from the same approved records.

The packages are real, built through the entry point from the QA-S1 Step 3 episode (``tests/rc4_e04_support.py``).
Offline and $0: no Firestore client is made.
"""

from __future__ import annotations

import ast
import copy
import inspect
import logging
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import (
    rc3_approvals,
    rc3_clip_jobs,
    rc3_cut_jobs,
    rc3_frame_jobs,
    rc3_storyboard_jobs,
    rc3_video_request_jobs,
)
from app.config import get_settings
from app.core import rc3_step3_package as K  # noqa: N812 - as the E-04c tests name it
from app.models.job import Rc3CutJobSubmitRequest
from app.services import firestore as fs
from app.services import rc3_direction_step3, rc4_render_pins
from app.services import rc4_step3_staleness as S  # noqa: N812 - the module under test
from app.services.firestore import JobQueueService, Rc3StoryboardRefused
from app.workers.handlers import rc3_calls
from tests.test_rc4_e04_planning import package
from tests.test_rc4_e04c_direction_package import DIRECTION_DOC, RUN, planned_doc, stored_doc

APP = Path(__file__).resolve().parents[1] / "app"
SWITCH = "rc4_step3_staleness_enabled"


@pytest.fixture(autouse=True)
def no_firestore(monkeypatch):
    def refuse():
        raise AssertionError("a Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refuse)


@pytest.fixture(autouse=True)
def fresh_verdicts():
    S._VERDICTS.clear()
    yield
    S._VERDICTS.clear()


@pytest.fixture
def on(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, True)


class _Runs:
    def __init__(self, direction=None):
        self.direction = direction
        self.calls: list[str] = []

    async def get_run(self, project_id, run_id):
        self.calls.append("get_run")
        return RUN

    async def get_direction(self, project_id, run_id, direction_id):
        self.calls.append("get_direction")
        return self.direction


def _world(monkeypatch, *, built, stored, why=None, stored_error=None):
    """``package_for`` answers ``built`` (or None with ``why``); the direction's stored document is ``stored``."""
    reads = []

    async def package_for(runs, project_id, run_id):
        reads.append(("package_for", project_id, run_id))
        return (built, None) if built is not None else (None, why)

    async def get_package(project_id, run_id, direction_id):
        reads.append(("get_package", direction_id))
        if stored_error:
            raise stored_error
        return stored(direction_id) if callable(stored) else stored

    monkeypatch.setattr(rc4_render_pins, "package_for", package_for)
    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    return reads


# --- the service ---------------------------------------------------------------------------------------------------------


def test_the_switch_is_off_by_default_and_in_no_profile():
    from app.config import Settings
    from app.core import rc3_profiles

    assert Settings.model_fields[SWITCH].default is False
    assert all(SWITCH not in p for p in rc3_profiles.PROFILES.values())


@pytest.mark.asyncio
async def test_off_reads_nothing_and_refuses_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)
    reads = _world(monkeypatch, built=package(), stored=stored_doc(package("none")))
    runs = _Runs()
    assert await S.direction_status(runs, "p", "r", "d", DIRECTION_DOC) is None
    assert await S.refusal(runs, "p", "r", "d", DIRECTION_DOC) is None
    may = await S.same_records("p", "r", "d")
    assert await may("other") is True
    assert reads == [] and runs.calls == []


@pytest.mark.asyncio
async def test_changed_records_refuse_and_name_the_script_ids(monkeypatch, on):
    earlier, now = package("none"), package()
    _world(monkeypatch, built=now, stored=stored_doc(earlier))
    record = await S.direction_status(_Runs(), "p", "r", "d", planned_doc(stored_doc(earlier)))
    assert record["status"] == "changed" and record["changed"] == K.changed_records(earlier, now)
    text = await S.refusal(_Runs(), "p", "r", "d", planned_doc(stored_doc(earlier)))
    assert text is not None and "C_HAYUN" in text and "C_MIRA" in text and "C_DOGYEOM" not in text
    assert text.endswith("Make a new direction from the approved records.")


@pytest.mark.asyncio
async def test_a_direction_made_with_planning_off_is_compared_with_the_package_it_stored(monkeypatch, on):
    earlier, now = package("none"), package()
    _world(monkeypatch, built=now, stored=stored_doc(earlier))
    assert "step3Planning" not in DIRECTION_DOC
    assert (await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC))["status"] == "changed"
    # E-04c's own comparison (the storyboard's record) is unchanged: such a direction did not plan.
    assert rc4_render_pins.compare_direction_package(stored_doc(earlier), now, RUN, DIRECTION_DOC)["reason"] == (
        rc4_render_pins.NOT_PLANNED)


@pytest.mark.asyncio
async def test_the_same_records_refuse_nothing(monkeypatch, on):
    built = package()
    _world(monkeypatch, built=built, stored=stored_doc(built))
    assert (await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC))["status"] == "current"
    assert await S.refusal(_Runs(), "p", "r", "d", DIRECTION_DOC) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["no_package_now", "nothing_stored", "stored_read_raises", "not_built"])
async def test_what_is_not_known_to_have_changed_refuses_nothing(monkeypatch, on, case):
    built = package()
    kw = {"built": built, "stored": stored_doc(package("none"))}
    if case == "no_package_now":
        kw.update(built=None, why=K.NOT_OPTED_IN)
    elif case == "nothing_stored":
        kw.update(stored=None)
    elif case == "stored_read_raises":
        kw.update(stored_error=RuntimeError("down"))
    else:
        kw.update(stored={"schema": K.SCHEMA, "status": "SOURCE_UNAVAILABLE"})
    _world(monkeypatch, **kw)
    record = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert record["status"] == "unknown"
    assert await S.refusal(_Runs(), "p", "r", "d", DIRECTION_DOC) is None


def test_changed_names_and_the_message_cap():
    assert S.changed_names(None) is None
    assert S.changed_names({"status": "current", "ids": ["C_A"]}) is None
    assert S.changed_names({"status": "unknown", "ids": ["C_A"]}) is None
    assert S.changed_names({"status": "changed", "ids": ["C_A"], "changed": ["chr_a"]}) == ["C_A"]
    assert S.changed_names({"status": "changed", "ids": [], "changed": ["chr_a"]}) == ["chr_a"]
    names = [f"C_{i:02d}" for i in range(S.MOST_NAMED + 3)]
    text = S.message(names)
    assert f"C_{S.MOST_NAMED - 1:02d}" in text and f"C_{S.MOST_NAMED:02d}" not in text and "and 3 more" in text
    assert ":" not in S.message([]).split("made")[1]


@pytest.mark.asyncio
async def test_same_records_copies_only_from_a_direction_with_the_same_stored_package(monkeypatch, on):
    built, other = package(), package("none")
    docs = {"d": stored_doc(built), "same": stored_doc(built), "other": stored_doc(other), "none": None,
            "unbuilt": {"schema": K.SCHEMA, "status": "FAILED", "digest": built["digest"]}}
    reads = _world(monkeypatch, built=built, stored=lambda d: docs[d])
    may = await S.same_records("p", "r", "d")
    assert await may("d") is True
    assert await may("same") is True
    assert await may("other") is False
    assert await may("none") is False
    assert await may("unbuilt") is False
    assert await may("same") is True
    assert [r for r in reads if r == ("get_package", "same")] == [("get_package", "same")]  # read once


@pytest.mark.asyncio
async def test_same_records_with_no_package_on_either_side_copies_as_before(monkeypatch, on):
    _world(monkeypatch, built=None, stored=None)
    may = await S.same_records("p", "r", "d")
    assert await may("other") is True


# --- the refusal points --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_shared_refusal_raises_step3_changed_only_on_a_change(monkeypatch):
    async def changed(*a):
        return "changed text"

    async def nothing(*a):
        return None

    monkeypatch.setattr(S, "refusal", changed)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await fs._refuse_stale_step3(_Runs(), "p", "r", "d", {})
    assert exc.value.reason == "step3_changed" and str(exc.value) == "changed text"
    monkeypatch.setattr(S, "refusal", nothing)
    await fs._refuse_stale_step3(_Runs(), "p", "r", "d", {})


def _calls_in(func) -> list[str]:
    tree = ast.parse(_dedent(func))
    return [n.func.id if isinstance(n.func, ast.Name) else getattr(n.func, "attr", "")
            for n in ast.walk(tree) if isinstance(n, ast.Call)]


def _dedent(func) -> str:
    import textwrap

    return textwrap.dedent(inspect.getsource(func))


@pytest.mark.parametrize("creator", [
    fs.storyboard_to_draw,  # _refuse_frame_change's storyboard-level refusals (2026-12-17: shared with the readiness)
    JobQueueService.create_rc3_storyboard_job,
    JobQueueService.create_rc3_video_request_job,
    JobQueueService.create_rc3_clip_job,
])
def test_each_creator_refuses_right_after_the_sheets_check(creator):
    src = _dedent(creator)
    calls = _calls_in(creator)
    assert calls.count("_refuse_stale_step3") == 1
    lines = [ln.strip() for ln in src.splitlines()]
    at = next(i for i, ln in enumerate(lines) if ln.startswith("await _refuse_stale_sheets("))
    assert lines[at + 1].startswith("await _refuse_stale_step3(")
    assert "direction_id" in lines[at + 1] and "run_id" in lines[at + 1]


@pytest.mark.parametrize("route", [rc3_frame_jobs, rc3_storyboard_jobs, rc3_video_request_jobs, rc3_clip_jobs])
def test_each_job_route_answers_409(route):
    assert '"step3_changed",  # CC-3' in inspect.getsource(route)


def test_a_restored_frame_refused_for_step3_is_409():
    err = rc3_frame_jobs._restore_error("step3_changed", "x")
    assert err.status_code == 409


class _CutRuns:
    def __init__(self, direction=None):
        self.direction = direction
        self.calls: list[str] = []
        self.cuts = []

    async def get_video_plan(self, *a):
        return {"plan": {"jobs": [{"job_id": "VJ-SH1", "shot_ids": ["SH1"]}]}}

    async def get_direction(self, *a):
        self.calls.append("get_direction")
        return self.direction

    async def create_cut(self, *a):
        self.cuts.append(a)


def _cut_service(monkeypatch, runs):
    written = []
    service = JobQueueService.__new__(JobQueueService)
    service._job_ref = lambda job_id: SimpleNamespace(set=_record(written))
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, written


def _record(into):
    async def set_(doc):
        into.append(doc)
    return set_


def _cut_request():
    return Rc3CutJobSubmitRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s", plan_id="plan-1",
                                  clips=[{"shot_id": "SH1", "video_key": "k/SH1.mp4"}])


@pytest.mark.asyncio
async def test_the_cut_of_a_stale_direction_is_refused_before_anything_is_written(monkeypatch, on):
    async def changed(*a):
        return "changed text"

    monkeypatch.setattr(S, "refusal", changed)
    runs = _CutRuns(direction={"id": "d"})
    service, written = _cut_service(monkeypatch, runs)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await service.create_rc3_cut_job(_cut_request(), "u1")
    assert exc.value.reason == "step3_changed" and written == [] and runs.cuts == []


@pytest.mark.asyncio
async def test_off_the_cut_reads_no_direction(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)
    runs = _CutRuns(direction={"id": "d"})
    service, written = _cut_service(monkeypatch, runs)
    await service.create_rc3_cut_job(_cut_request(), "u1")
    assert runs.calls == [] and len(written) == 1 and len(runs.cuts) == 1


@pytest.mark.asyncio
async def test_on_a_current_direction_is_cut_as_before(monkeypatch, on):
    async def nothing(*a):
        return None

    monkeypatch.setattr(S, "refusal", nothing)
    runs = _CutRuns(direction={"id": "d"})
    service, written = _cut_service(monkeypatch, runs)
    await service.create_rc3_cut_job(_cut_request(), "u1")
    assert runs.calls == ["get_direction"] and len(written) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("reason,code", [("step3_changed", 409), ("plan_not_found", 404)])
async def test_the_cut_route_answers_409_for_step3_only(monkeypatch, reason, code):
    class Queue:
        async def create_rc3_cut_job(self, req, uid):
            raise Rc3StoryboardRefused(reason, "no")

    async def allowed(*a, **k):
        return None

    monkeypatch.setattr(rc3_cut_jobs, "get_job_queue_service", lambda: Queue())
    for name in ("require_project_access", "require_series_of_project_access", "enforce_spend"):
        if hasattr(rc3_cut_jobs, name):
            monkeypatch.setattr(rc3_cut_jobs, name, allowed)
    with pytest.raises(HTTPException) as exc:
        await rc3_cut_jobs.submit_rc3_cut_job(_cut_request(), SimpleNamespace(uid="u1"))
    assert exc.value.status_code == code
    # Phase A review M-3: CC-3's refusal carries its code for the page; any other refusal's text as before.
    assert exc.value.detail == ({"code": "step3_changed", "message": "no"} if reason == "step3_changed" else "no")


# --- Direction approval --------------------------------------------------------------------------------------------------


class _ApprovalService:
    def __init__(self):
        self.written = []

    async def get_run(self, project_id, run_id):
        return RUN

    async def get_direction(self, project_id, run_id, direction_id):
        return {"id": direction_id}

    def direction_ref(self, *a):
        return ("ref", *a)

    async def write_approval(self, ref, fn):
        self.written.append(ref)
        return {"by": "owner"}


def _approval(monkeypatch, refusal_text):
    service = _ApprovalService()

    async def allowed(*a, **k):
        return None

    async def no_sheets(*a, **k):
        return []

    async def refusal(*a):
        return refusal_text

    monkeypatch.setattr(rc3_approvals, "require_project_decider", allowed)
    monkeypatch.setattr(rc3_approvals, "get_rc3_run_service", lambda: service)
    monkeypatch.setattr(rc3_approvals, "_changed_sheets_for_approval", no_sheets)
    monkeypatch.setattr(S, "refusal", refusal)
    request = rc3_approvals.Rc3DirectionApprovalRequest(project_id="p", run_id="r", direction_id="d",
                                                        direction_digest="dd", approver_name="Owner")
    return service, request


@pytest.mark.asyncio
async def test_a_direction_made_before_a_record_changed_is_not_approved(monkeypatch):
    service, request = _approval(monkeypatch, "changed text")
    with pytest.raises(HTTPException) as exc:
        await rc3_approvals.approve_rc3_direction(request, SimpleNamespace(uid="owner"))
    assert exc.value.status_code == 409
    assert exc.value.detail == {"code": "step3_changed", "message": "changed text", "errors": []}
    assert service.written == []


@pytest.mark.asyncio
async def test_a_current_direction_goes_on_to_be_approved(monkeypatch):
    service, request = _approval(monkeypatch, None)
    await rc3_approvals.approve_rc3_direction(request, SimpleNamespace(uid="owner"))
    assert len(service.written) == 1


# --- carry-over ----------------------------------------------------------------------------------------------------------


class _CarryRuns:
    def __init__(self):
        self.storyboards_of: list[str] = []

    async def list_directions(self, project_id, run_id):
        return [{"id": "d"}, {"id": "old"}]

    async def list_storyboards(self, project_id, run_id, direction_id):
        self.storyboards_of.append(direction_id)
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed,expected", [(True, ["d", "old"]), (False, ["d"])])
async def test_carry_reads_only_directions_built_from_the_same_records(monkeypatch, allowed, expected):
    async def same_records(project_id, run_id, direction_id):
        async def may(other):
            return other == direction_id or allowed
        return may

    monkeypatch.setattr(S, "same_records", same_records)
    runs = _CarryRuns()
    board = {"storyboard": {"frames": []}, "imageSettings": {}}
    assert await rc3_calls.carry_frames(runs, "p", "r", "d", "sb", board, {}) == []
    assert runs.storyboards_of == expected


def test_both_carry_paths_filter_by_records():
    for func in (rc3_calls.carry_frames, rc3_calls.carry_clips):
        src = _dedent(func)
        assert "may_copy = await rc4_step3_staleness.same_records(project_id, run_id, direction_id)" in src
        assert src.count("if not await may_copy(") == 1


# --- review fixes (M-1, M-2, M-3, L-1) ----------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("stored", [None, {"schema": K.SCHEMA, "status": "FAILED", "code": "X"},
                                    {"schema": K.SCHEMA, "status": "SOURCE_UNAVAILABLE"},
                                    {"schema": K.SCHEMA, "status": "FAILED", "digest": "d0"},
                                    {"schema": K.SCHEMA, "status": "STORED", "digest": None}])
async def test_m1_a_direction_with_no_built_package_builds_none_now(monkeypatch, on, stored):
    reads = _world(monkeypatch, built=package(), stored=stored)
    record = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert record["status"] == "unknown" and [r[0] for r in reads] == ["get_package"]


@pytest.mark.asyncio
async def test_m1_one_build_per_direction_and_package_within_the_window(monkeypatch, on):
    earlier, now = package("none"), package()
    reads = _world(monkeypatch, built=now, stored=stored_doc(earlier))
    first = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    first["ids"].append("tampered")  # a caller's change never reaches the kept verdict
    second = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert second["status"] == "changed" and "tampered" not in second["ids"]
    second["ids"].append("tampered")  # nor does a change to an answer given from the window
    third = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert "tampered" not in third["ids"]
    assert [r[0] for r in reads].count("package_for") == 1
    await S.direction_status(_Runs(), "p", "r", "other", DIRECTION_DOC)  # another direction builds its own
    assert [r[0] for r in reads].count("package_for") == 2


@pytest.mark.asyncio
async def test_m1_the_window_ends(monkeypatch, on):
    built = package()
    reads = _world(monkeypatch, built=built, stored=stored_doc(built))
    clock = [100.0]
    monkeypatch.setattr(S.time, "monotonic", lambda: clock[0])
    await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    clock[0] += S.VERDICT_SECONDS - 0.5
    await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert [r[0] for r in reads].count("package_for") == 1
    clock[0] += 1.0
    await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert [r[0] for r in reads].count("package_for") == 2


@pytest.mark.asyncio
async def test_phase_review_ld_verdicts_past_their_window_are_dropped(monkeypatch, on):
    built = package()
    _world(monkeypatch, built=built, stored=stored_doc(built))
    clock = [100.0]
    monkeypatch.setattr(S.time, "monotonic", lambda: clock[0])
    await S.direction_status(_Runs(), "p", "r", "d1", DIRECTION_DOC)
    clock[0] += S.VERDICT_SECONDS - 0.5
    await S.direction_status(_Runs(), "p", "r", "d2", DIRECTION_DOC)
    assert len(S._VERDICTS) == 2  # both inside the window
    clock[0] += 1.0
    await S.direction_status(_Runs(), "p", "r", "d3", DIRECTION_DOC)
    assert sorted(k[2] for k in S._VERDICTS) == ["d2", "d3"]  # d1's window ended: dropped


@pytest.mark.asyncio
async def test_m1_a_new_stored_package_is_never_answered_from_the_old_verdict(monkeypatch, on):
    earlier, now = package("none"), package()
    docs = {"doc": stored_doc(earlier)}
    _world(monkeypatch, built=now, stored=lambda d: docs["doc"])
    assert (await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC))["status"] == "changed"
    docs["doc"] = stored_doc(now)
    assert (await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC))["status"] == "current"


@pytest.mark.asyncio
async def test_too_large_stored_package_compares_pinned_versions(monkeypatch, on):
    earlier, now = package("none"), package()
    _world(monkeypatch, built=now, stored=stored_doc(earlier, status="TOO_LARGE"))
    record = await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC)
    assert record["status"] == "changed" and record["changed"]


@pytest.mark.asyncio
async def test_m2_a_failed_read_copies_nothing(monkeypatch, on):
    built = package()

    def stored(direction_id):
        if direction_id in ("broken", "d_broken"):
            raise RuntimeError("down")
        return stored_doc(built)

    _world(monkeypatch, built=built, stored=stored)
    may = await S.same_records("p", "r", "d")
    assert await may("same") is True and await may("broken") is False
    mine_broken = await S.same_records("p", "r", "d_broken")
    assert await mine_broken("same") is False and await mine_broken("d_broken") is True
    assert S.READ_FAILED is not None


@pytest.mark.asyncio
async def test_l1_a_cut_whose_direction_cannot_be_read_goes_on(monkeypatch, on):
    class Broken(_CutRuns):
        async def get_direction(self, *a):
            raise RuntimeError("down")

    runs = Broken()
    service, written = _cut_service(monkeypatch, runs)
    await service.create_rc3_cut_job(_cut_request(), "u1")
    assert len(written) == 1


async def _allowed(*a, **k):
    return None


def _route_world(monkeypatch, module, queue):
    for name in ("require_project_access", "require_series_of_project_access", "enforce_spend"):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, _allowed)
    for name in ("storyboard_ctx", "clip_ctx", "video_ctx", "frame_ctx", "video_request_ctx"):
        if hasattr(module, name):
            monkeypatch.setattr(module, name, lambda *a, **k: None)
    monkeypatch.setattr(module, "get_job_queue_service", lambda: queue)


class _Refusing:
    def __getattr__(self, name):
        async def create(*a, **k):
            raise Rc3StoryboardRefused("step3_changed", "changed text")
        return create


@pytest.mark.asyncio
@pytest.mark.parametrize("module,submit", [
    (rc3_frame_jobs, "submit_rc3_frame_job"),
    (rc3_storyboard_jobs, "submit_rc3_storyboard_job"),
    (rc3_video_request_jobs, "submit_rc3_video_request_job"),
    (rc3_clip_jobs, "submit_rc3_clip_job"),
])
async def test_m3_each_job_route_answers_409_and_queues_nothing(monkeypatch, module, submit):
    _route_world(monkeypatch, module, _Refusing())
    request = SimpleNamespace(project_id="p", run_id="r", direction_id="d", storyboard_id="s", plan_id="pl",
                              shot_id="SH1", lane=True, redraw_following=False)
    with pytest.raises(HTTPException) as exc:
        await getattr(module, submit)(request, SimpleNamespace(uid="u1"))
    assert exc.value.status_code == 409
    assert "changed text" in str(exc.value.detail)


@pytest.mark.asyncio
async def test_m3_a_restore_refused_for_step3_is_409(monkeypatch):
    class Runs:
        async def restore_frame(self, *a):
            raise Rc3StoryboardRefused("step3_changed", "changed text")

    monkeypatch.setattr(rc3_frame_jobs, "require_project_access", _allowed)
    monkeypatch.setattr(rc3_frame_jobs, "get_rc3_run_service", lambda: Runs())
    request = SimpleNamespace(project_id="p", run_id="r", direction_id="d", storyboard_id="s", shot_id="SH1",
                              image_key="k", base_image_key="b")
    with pytest.raises(HTTPException) as exc:
        await rc3_frame_jobs.restore_rc3_frame(request, SimpleNamespace(uid="u1"))
    assert exc.value.status_code == 409 and exc.value.detail["code"] == "step3_changed"


class _ClipCarryRuns(_CarryRuns):
    async def list_frames(self, *a):
        return []


@pytest.mark.asyncio
@pytest.mark.parametrize("allowed,expected", [(True, ["d", "old"]), (False, ["d"])])
async def test_m3_carry_clips_reads_only_directions_built_from_the_same_records(monkeypatch, allowed, expected):
    from app.workers.handlers import rc3_lipsync

    async def same_records(project_id, run_id, direction_id):
        async def may(other):
            return other == direction_id or allowed
        return may

    async def voice_context(project_id):
        return {}, {}, {}

    monkeypatch.setattr(S, "same_records", same_records)
    monkeypatch.setattr(rc3_lipsync, "read_voice_context", voice_context)
    runs = _ClipCarryRuns()
    got = await rc3_calls.carry_clips(runs, "p", "r", "d", "sb", "plan", {"plan": {"jobs": []}}, RUN,
                                      {"direction": {}}, [], {})
    assert got == [] and runs.storyboards_of == expected


@pytest.mark.asyncio
async def test_m3_switch_off_the_shared_refusal_reads_nothing(monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)
    reads = _world(monkeypatch, built=package(), stored=stored_doc(package("none")))
    await fs._refuse_stale_step3(_Runs(), "p", "r", "d", {})
    assert reads == []


@pytest.mark.asyncio
async def test_m2_with_no_package_here_a_direction_that_cannot_be_read_is_not_copied(monkeypatch, on):
    def stored(direction_id):
        if direction_id == "broken":
            raise RuntimeError("down")
        return None

    _world(monkeypatch, built=None, stored=stored)
    may = await S.same_records("p", "r", "d")
    assert await may("unbuilt_too") is True and await may("broken") is False


# --- Phase A phase-end mutation follow-up (campaign 20261212T001302 on 037ff496d) --------------------------------------------


def test_followup_the_switch_is_read_from_the_settings_given():
    assert S.enabled(SimpleNamespace(rc4_step3_staleness_enabled=True)) is True
    assert S.enabled(SimpleNamespace()) is False  # a settings object without the switch: off


def test_followup_the_message_names_at_most_twelve():
    names = [f"C_{n:02d}" for n in range(13)]
    assert S.MOST_NAMED == 12
    assert S.message(names) == ("An approved character or item in Step 3 changed after this direction was made: "
                                + ", ".join(names[:12]) + " and 1 more. Make a new direction from the approved records.")
    assert S.message([]) == ("An approved character or item in Step 3 changed after this direction was made. Make a new "
                             "direction from the approved records.")


@pytest.mark.asyncio
@pytest.mark.parametrize("stored,reason", [(None, rc4_render_pins.MISSING),
                                           ({"status": "FAILED"}, rc4_render_pins.NOT_BUILT)])
async def test_followup_an_unknown_record_word_for_word(monkeypatch, on, stored, reason):
    _world(monkeypatch, built=package(), stored=stored)
    assert await S.direction_status(_Runs(), "p", "r", "d", DIRECTION_DOC) == {
        "status": rc4_render_pins.UNKNOWN, "changed": [], "ids": [], "reason": reason, "more": 0}


@pytest.mark.asyncio
async def test_followup_a_package_that_cannot_be_built_says_why(monkeypatch, on):
    built = package()
    _world(monkeypatch, built=None, why="NOT_OPTED_IN", stored=stored_doc(built))
    runs = _Runs()
    record = await S.direction_status(runs, "p", "r", "d", DIRECTION_DOC)
    assert record["reason"] == "NOT_OPTED_IN" and record["status"] == rc4_render_pins.UNKNOWN and runs.calls == []


@pytest.mark.asyncio
async def test_followup_a_run_or_direction_that_reads_as_nothing_is_still_compared(monkeypatch, on):
    built = package()
    _world(monkeypatch, built=built, stored=stored_doc(built))

    class NoRun(_Runs):
        async def get_run(self, project_id, run_id):
            return None

    record = await S.direction_status(NoRun(), "p", "r", "d", None)
    assert record["status"] in (rc4_render_pins.CURRENT, rc4_render_pins.CHANGED)  # compared, never "could not"


@pytest.mark.asyncio
async def test_followup_a_failed_comparison_is_logged_with_its_trace(monkeypatch, on, caplog):
    built = package()
    _world(monkeypatch, built=built, stored=stored_doc(built))

    def broken(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(rc4_render_pins, "compare_direction_package", broken)
    with caplog.at_level(logging.WARNING, logger=S.logger.name):
        record = await S.direction_status(_Runs(), "p", "r", "d9", DIRECTION_DOC)
    assert record["reason"] == rc4_render_pins.STORED_READ_FAILED
    assert [(r.getMessage(), bool(r.exc_info)) for r in caplog.records] == [
        ("[RC4-STALE] the Step 3 records of direction d9 could not be compared", True)]


@pytest.mark.asyncio
async def test_followup_a_stored_digest_read_word_for_word(monkeypatch, on, caplog):
    built = package()
    docs = {"ok": stored_doc(built), "none": {"status": "FAILED"}, "empty": {**stored_doc(built), "digest": ""},
            "number": {**stored_doc(built), "digest": 7}}

    def stored(direction_id):
        if direction_id == "broken":
            raise RuntimeError("down")
        return docs[direction_id]

    _world(monkeypatch, built=built, stored=stored)
    assert await S.stored_digest("p", "r", "ok") == docs["ok"]["digest"]
    for d in ("none", "empty", "number"):
        assert await S.stored_digest("p", "r", d) is None
    with caplog.at_level(logging.WARNING, logger=S.logger.name):
        assert await S.stored_digest("p", "r", "broken") is S.READ_FAILED
    assert [(r.getMessage(), bool(r.exc_info)) for r in caplog.records] == [
        ("[RC4-STALE] the stored package of direction broken could not be read", True)]


@pytest.mark.asyncio
async def test_followup_two_unreadable_directions_never_count_as_the_same(monkeypatch, on):
    """Review M-2's rule, at its edge: when both reads fail, the two failures are not "the same package"."""
    def stored(direction_id):
        raise RuntimeError("down")

    _world(monkeypatch, built=package(), stored=stored)
    may = await S.same_records("p", "r", "d_broken")
    assert await may("other_broken") is False


# --- Phase A review M-3: the job routes say step3_changed with its code -----------------------------------------------------


def test_m3_the_refusal_detail_carries_the_code_only_for_step3_changed():
    assert S.http_detail("step3_changed", "text") == {"code": "step3_changed", "message": "text"}
    assert S.http_detail("sheets_changed", "text") == "text"


@pytest.mark.asyncio
@pytest.mark.parametrize("module_name,submit,request_of", [
    ("rc3_frame_jobs", "submit_rc3_frame_job", "frame"), ("rc3_clip_jobs", "submit_rc3_clip_job", "clip")])
@pytest.mark.parametrize("reason", ["step3_changed", "sheets_changed"])
async def test_m3_the_frame_and_clip_routes_answer_with_the_code(monkeypatch, module_name, submit, request_of, reason):
    import importlib

    module = importlib.import_module(f"app.api.routes.{module_name}")
    creator = "create_rc3_frame_job" if request_of == "frame" else "create_rc3_clip_job"

    class Queue:
        async def fn(self, req, uid):
            raise Rc3StoryboardRefused(reason, "words")

    setattr(Queue, creator, Queue.fn)

    async def allowed(*a, **k):
        return None

    monkeypatch.setattr(module, "get_job_queue_service", lambda: Queue())
    for name in dir(module):
        if name.startswith(("require_", "enforce_")) or name in ("check_provider_ready", "ensure_ready"):
            monkeypatch.setattr(module, name, allowed)
    import inspect

    sig = inspect.signature(getattr(module, submit))
    request_type = sig.parameters[next(iter(sig.parameters))].annotation
    if isinstance(request_type, str):
        request_type = getattr(module, request_type)
    fields = {k: ("x" if f.annotation is str else None) for k, f in request_type.model_fields.items() if f.is_required()}
    body = request_type.model_construct(**fields)
    with pytest.raises(HTTPException) as exc:
        await getattr(module, submit)(body, SimpleNamespace(uid="u1"))
    assert exc.value.status_code == 409
    assert exc.value.detail == ({"code": "step3_changed", "message": "words"} if reason == "step3_changed" else "words")


# --- a first approval that states nothing (2026-12-19: approving a phone asked for a new, paid direction) -----------------


def _first_approval(change=lambda entry, earlier, now: None):
    """Two packages that differ only in that one record was waiting for its approval and now has a first version with no fact."""
    now = package()
    key = next(m["recordKey"] for s in now["scenes"].values() for m in s["cast"] if m["recordKey"] in now["entries"])
    entry = now["entries"][key]
    entry.update(version=1, facts={}, states={}, visibility={}, omitted=[], sheet={"cardId": "card1"})
    for scene in now["scenes"].values():
        for member in scene["cast"]:
            if member["recordKey"] == key:
                member.update(approved=True, states=[], visibility=[])
    now["notApproved"] = [m for m in now["notApproved"] if m["recordKey"] != key]
    earlier = copy.deepcopy(now)
    earlier["entries"].pop(key)
    earlier["notApproved"].append({"id": None, "paragraph": None, "reason": "NOT_APPROVED", "recordKey": key, "stateKey": None})
    for held in [v for v in earlier["lookup"].values() if v["recordKey"] == key] + [
            m for s in earlier["scenes"].values() for m in s["cast"] if m["recordKey"] == key]:
        held["approved"] = False
    change(entry, earlier, now)
    for built in (earlier, now):
        built["digest"] = K.digest(built)
    return key, earlier, now


def _status(earlier, now, doc=DIRECTION_DOC):
    return rc4_render_pins.compare_direction_package(stored_doc(earlier), now, RUN, doc, any_stored=True)["status"]


def test_an_approval_that_states_nothing_new_keeps_the_direction():
    key, earlier, now = _first_approval()
    assert K.changed_records(earlier, now) == [key] and K.only_approved(earlier, now, key)
    assert _status(earlier, now) == "current"


@pytest.mark.parametrize("change", [
    lambda entry, earlier, now: entry.update(facts={"shared.colour": {"en": "black"}}),
    lambda entry, earlier, now: entry.update(omitted=["look.colour"]),
    lambda entry, earlier, now: entry.update(version=2),  # approved, changed and approved again
    lambda entry, earlier, now: earlier["notApproved"][-1].update(reason="NO_RECORD"),
    lambda entry, earlier, now: next(m for s in now["scenes"].values() for m in s["cast"]
                                     if m["recordKey"] == entry["recordKey"]).update(states=["st_1"]),
])
def test_an_approval_that_brings_anything_still_asks_for_a_new_direction(change):
    key, earlier, now = _first_approval(change)
    assert not K.only_approved(earlier, now, key) and _status(earlier, now) == "changed"


def test_an_approval_of_another_sheet_still_asks_for_a_new_direction():
    key, earlier, now = _first_approval()
    script_id = next(i for i, v in now["lookup"].items() if v["recordKey"] == key)

    def made_with(card):
        return {**DIRECTION_DOC, "assetSources": {f"ITEM:{script_id}": {"docId": card}}}

    assert _status(earlier, now, made_with("card1")) == "current"
    assert _status(earlier, now, made_with("card0")) == "changed"
