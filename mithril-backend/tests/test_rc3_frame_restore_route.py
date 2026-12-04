"""#1019 — POST /rc3-frame-jobs/restore: route codes and the service transaction."""

import copy
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_frame_jobs as route
from app.core import rc3_storyboard as core
from app.models.job import Rc3FrameRestoreRequest
from app.services import firestore as fs
from app.services.firestore import Rc3RunService, Rc3StoryboardRefused
from tests import rc3_sheet_pin_support as pin_support

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

USER = SimpleNamespace(uid="u1")
STORY_FRAME = {"shot_id": "SH1", "start_state": "Start.", "visual_instruction": "Draw it."}
TEXT = core.frame_prompt(STORY_FRAME)


def request(**overrides):
    base = dict(
        project_id="p", run_id="r", direction_id="d", storyboard_id="s", shot_id="SH1",
        image_key="old", base_image_key="cur",
    )
    return Rc3FrameRestoreRequest(**{**base, **overrides})


def frame_doc():
    return {
        "status": "done", "imageKey": "cur", "imageUrl": "cur-url", "drawnAt": "t2",
        "costUsd": 0.05, "prompt": TEXT, "imagePrompt": TEXT, "approval": {"imageKey": "cur"},
        "history": [
            {"imageKey": "old", "imageUrl": "old-url", "drawnAt": "t1", "prompt": TEXT, "costUsd": 0.04},
            {"imageKey": "older", "imageUrl": "o", "drawnAt": "t0", "prompt": "Other text"},
        ],
    }


class _Snap:
    def __init__(self, data):
        self.exists = data is not None
        self._data = data

    def to_dict(self):
        return copy.deepcopy(self._data)


class _Ref:
    def __init__(self, name, data, on_get=None):
        self.name, self.data, self.on_get = name, data, on_get

    async def get(self, transaction=None):
        if self.on_get:
            self.on_get()
        return _Snap(self.data)


class _Txn:
    def __init__(self):
        self.updates = []

    def update(self, ref, fields):
        self.updates.append((ref.name, fields))


def make_service(monkeypatch, frame=None, storyboard=None, on_frame_get=None):
    frame = frame_doc() if frame is None else frame
    storyboard = {"storyboard": {"frames": [STORY_FRAME]}} if storyboard is None else storyboard
    txn = _Txn()
    service = Rc3RunService.__new__(Rc3RunService)
    service.db = SimpleNamespace(transaction=lambda: txn)
    service._storyboard_ref = lambda *a: _Ref("storyboard", storyboard)
    service._frame_ref = lambda *a: _Ref("frame", frame, on_frame_get)

    async def no_refusal(*args):
        return None

    monkeypatch.setattr(fs, "_refuse_frame_change", no_refusal)
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda fn: (lambda t: fn(t)))
    return service, txn, frame


async def restore(service, **overrides):
    r = request(**overrides)
    return await service.restore_frame(
        r.project_id, r.run_id, r.direction_id, r.storyboard_id, r.shot_id,
        r.image_key, r.base_image_key,
    )


@pytest.mark.asyncio
async def test_success_swaps_in_one_write_and_leaves_approval_alone(monkeypatch):
    service, txn, _ = make_service(monkeypatch)

    assert await restore(service) == "old"

    (name, fields), = txn.updates
    assert name == "frame"
    assert fields["imageKey"] == "old" and fields["imageUrl"] == "old-url"
    assert [e["imageKey"] for e in fields["history"]] == ["older", "cur"]
    assert "approval" not in fields and "references" not in fields


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["queued", "drawing"])
async def test_queued_or_drawing_frame_is_busy(monkeypatch, status):
    frame = frame_doc() | {"status": status}
    service, txn, _ = make_service(monkeypatch, frame=frame)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await restore(service)
    assert exc.value.reason == "frame_busy" and txn.updates == []


@pytest.mark.asyncio
async def test_frame_that_turned_queued_inside_the_transaction_is_refused(monkeypatch):
    holder = {}

    def turn_queued():
        holder["frame"]["status"] = "queued"

    service, txn, frame = make_service(monkeypatch, on_frame_get=turn_queued)
    holder["frame"] = frame
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await restore(service)
    assert exc.value.reason == "frame_busy" and txn.updates == []


@pytest.mark.asyncio
async def test_other_image_on_the_frame_is_frame_changed(monkeypatch):
    service, txn, _ = make_service(monkeypatch)
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await restore(service, base_image_key="stale")
    assert exc.value.reason == "frame_changed" and txn.updates == []


@pytest.mark.asyncio
async def test_unknown_shot_in_the_transaction_is_not_found(monkeypatch):
    service, txn, _ = make_service(monkeypatch, storyboard={"storyboard": {"frames": []}})
    with pytest.raises(Rc3StoryboardRefused) as exc:
        await restore(service)
    assert exc.value.reason == "shot_not_found" and txn.updates == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "image_key, code", [("nope", "entry_not_found"), ("older", "entry_older_text")]
)
async def test_core_refusals_write_nothing(monkeypatch, image_key, code):
    service, txn, _ = make_service(monkeypatch)
    with pytest.raises(core.Rc3FrameRestoreError) as exc:
        await restore(service, image_key=image_key)
    assert exc.value.code == code and txn.updates == []


@pytest.mark.asyncio
async def test_storyboard_edited_after_the_entry_was_drawn_makes_it_older_text(monkeypatch):
    edited = {
        "storyboard": {"frames": [{**STORY_FRAME, "visual_instruction": "Draw it differently."}]}
    }
    service, txn, _ = make_service(monkeypatch, storyboard=edited)
    with pytest.raises(core.Rc3FrameRestoreError) as exc:
        await restore(service)
    assert exc.value.code == "entry_older_text" and txn.updates == []


class _RouteService:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    async def restore_frame(self, *args):
        self.calls.append(args)
        if self.error:
            raise self.error
        return args[5]


@pytest.mark.asyncio
async def test_route_returns_the_restored_key(monkeypatch):
    service = _RouteService()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    response = await route.restore_rc3_frame(request(), USER)
    assert response.image_key == "old"
    assert service.calls[0] == ("p", "r", "d", "s", "SH1", "old", "cur")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error, status, code",
    [
        (Rc3StoryboardRefused("direction_not_found", "x"), 404, "direction_not_found"),
        (Rc3StoryboardRefused("storyboard_not_found", "x"), 404, "storyboard_not_found"),
        (Rc3StoryboardRefused("shot_not_found", "x"), 404, "shot_not_found"),
        (Rc3StoryboardRefused("storyboard_not_ready", "x"), 409, "storyboard_not_ready"),
        (Rc3StoryboardRefused("script_changed", "x"), 409, "script_changed"),
        (Rc3StoryboardRefused("sheets_changed", "x"), 409, "sheets_changed"),
        (Rc3StoryboardRefused("direction_changed", "x"), 409, "direction_changed"),
        (Rc3StoryboardRefused("frame_busy", "x"), 409, "frame_busy"),
        (Rc3StoryboardRefused("frame_changed", "x"), 409, "frame_changed"),
        (core.Rc3FrameRestoreError("entry_not_found"), 422, "entry_not_found"),
        (core.Rc3FrameRestoreError("entry_older_text"), 422, "entry_older_text"),
    ],
)
async def test_route_maps_each_code(monkeypatch, error, status, code):
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _RouteService(error))
    with pytest.raises(HTTPException) as exc:
        await route.restore_rc3_frame(request(), USER)
    assert exc.value.status_code == status and exc.value.detail["code"] == code


# --- S3-007: the pinned image (owner decisions O-7..O-10) ----------------------------------


def make_checked_service(monkeypatch, direction_fields, address):
    """``make_service`` with the real ``_refuse_frame_change``, so the restore runs the sheet check."""
    frame = frame_doc()
    storyboard = {"status": "ready", "checkErrors": [], "storyboard": {"frames": [STORY_FRAME]}}
    direction = {"direction": {"shots": [{"shot_id": "SH1"}]}, **pin_support.pin(direction_fields)}
    txn = _Txn()
    service = Rc3RunService.__new__(Rc3RunService)
    service.db = SimpleNamespace(transaction=lambda: txn)
    service._storyboard_ref = lambda *a: _Ref("storyboard", storyboard)
    service._frame_ref = lambda *a: _Ref("frame", frame)

    async def get_run(*ids):
        return {"views": {"scriptDigest": "s0"}}

    async def get_direction(*ids):
        return direction

    async def get_storyboard(*ids):
        return storyboard

    service.get_run, service.get_direction, service.get_storyboard = get_run, get_direction, get_storyboard
    pin_support.image_docs(service, address)
    monkeypatch.setattr("app.core.rc3_script.direction_is_current", lambda run, direction: True)
    monkeypatch.setattr(fs.firestore, "async_transactional", lambda fn: (lambda t: fn(t)))
    return service, txn


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_restore_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    pin_support.enforce(monkeypatch)
    service, txn = make_checked_service(monkeypatch, fields, address)
    if refused:
        with pytest.raises(Rc3StoryboardRefused) as exc:
            await restore(service)
        assert exc.value.reason == "sheets_changed" and txn.updates == []
    else:
        assert await restore(service) == "old"
        (name, _fields), = txn.updates
        assert name == "frame"
