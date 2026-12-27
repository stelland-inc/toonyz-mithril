"""Shot record v2 in shadow, its service (``app/services/rc4_shot_record_v2.py``), pinned where the first tests left it
loose: which storyboard and video plan count as the newest, what is read only when a reader asks for it, the inputs as
the workers read them, the stored record's fields, the background queue's bookkeeping and the exact shape of a read.
Invented stories, an in-memory store, offline and $0.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from types import SimpleNamespace

from app.core import rc3_identity, rc3_storyboard
from app.services import rc3_world_model
from app.services import rc4_shot_record_v2 as service
from tests.test_rc4_shot_record_v2_service import (  # noqa: F401 - names and readers are autouse fixtures
    Store,
    board,
    in_process,
    names,
    readers,
    run,
    settings,
    two,
)

BOARDS = [  # undated first, the newest one failed, the newest usable one not last
    {"id": "B0", "status": "ready"},
    {"id": "B1", "createdAt": "2026-01-01", "status": "ready"},
    {"id": "B2", "createdAt": "2026-03-01", "status": "failed"},
    {"id": "B3", "createdAt": "2026-02-01", "status": "ready"},
]
PLANS = [{"id": "P0"}, {"id": "P2", "createdAt": "2026-03-01"}, {"id": "P1", "createdAt": "2026-01-01"}]


class Boards(Store):
    """A Direction with several storyboards and video plans; each plan's clip names the plan it came from."""

    def __init__(self, direction, the_board=None, boards=BOARDS, plans=()):
        super().__init__(direction, the_board)
        self.boards, self.plans, self.clips_asked = boards, list(plans), []

    async def list_storyboards(self, *ids):
        self.calls.append("list_storyboards")
        return [dict(b) for b in self.boards]

    async def list_video_plans(self, *ids):
        self.calls.append("list_video_plans")
        return [dict(p) for p in self.plans]

    async def list_clips(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        self.calls.append("list_clips")
        self.clips_asked.append(plan_id)
        return [{"shotId": "SH1", "chosenVideoKey": f"{plan_id}.mp4", "status": "done"}]


def gather(store, **kwargs):
    return run(service.gather(store, "p", "r", "d", **{"settings": settings(), **kwargs}))


# --- keys and the switch -----------------------------------------------------------------------------------------------


def test_a_record_without_a_storyboard_is_kept_under_direction():
    assert service.NO_STORYBOARD == "_direction"
    assert service.key_of(None) == "_direction" and service.key_of("B1") == "B1"


def test_settings_without_the_switch_read_as_off():
    assert service.enabled(SimpleNamespace()) is False


# --- the newest storyboard and video plan ------------------------------------------------------------------------------


def test_the_newest_storyboard_is_the_latest_dated_one_that_did_not_fail():
    inputs = gather(Boards(two(), board()))  # no storyboard asked, newest by default
    assert inputs.storyboard_id == "B3" and inputs.storyboard == board()


def test_a_storyboard_asked_for_is_kept_even_when_a_newer_one_exists():
    store = Boards(two(), board())
    assert gather(store, storyboard_id="B9").storyboard_id == "B9"
    assert "list_storyboards" not in store.calls


def test_without_any_storyboard_nothing_of_a_storyboard_is_read():
    store = Boards(two(), board(), boards=[])  # the store would hand out a board, but none is listed
    inputs = gather(store)
    assert inputs.storyboard_id is None and inputs.storyboard is None and inputs.observed == {}
    assert "get_storyboard" not in store.calls and "list_frames" not in store.calls


def test_only_failed_storyboards_count_as_none():
    inputs = gather(Boards(two(), board(), boards=[{"id": "B2", "createdAt": "2026-03-01", "status": "failed"}]))
    assert inputs.storyboard_id is None


def test_the_clips_come_from_the_newest_video_plan():
    store = Boards(two(), board(), plans=PLANS)
    inputs = gather(store, storyboard_id="B1")
    assert store.clips_asked == ["P2"]
    assert inputs.observed == {"SH1": {
        "frame": {"shotId": "SH1", "imageKey": "k.png", "drawnAt": "t1"},
        "clip": {"shotId": "SH1", "chosenVideoKey": "P2.mp4", "status": "done"}}}


def test_without_a_video_plan_no_clip_is_asked_for():
    store = Boards(two(), board())
    inputs = gather(store, storyboard_id="B1")
    assert "list_clips" not in store.calls and set(inputs.observed["SH1"]) == {"frame"}


# --- what is read and from where ---------------------------------------------------------------------------------------


def test_a_direction_given_by_the_caller_is_not_read_again():
    store = Store(None, board())
    given = two()
    inputs = gather(store, storyboard_id="B1", doc=given)
    assert inputs.direction is given and "get_direction" not in store.calls


def test_without_the_direction_there_is_nothing_to_gather():
    assert gather(Store(None, board()), storyboard_id="B1") is None


def test_a_run_given_by_the_caller_is_not_read_again():
    store = Store(two(), board())
    script = {"scenes": [{"id": "S9"}]}
    inputs = gather(store, storyboard_id="B1", run={"storyPack": {}, "script": script})
    assert inputs.script is script and "get_run" not in store.calls


def test_the_script_and_the_story_pack_come_from_the_run(monkeypatch):
    packs = []
    pack, script = {"people": ["미나", "준호"]}, {"scenes": [{"id": "S1"}]}

    class Told(Store):
        async def get_run(self, *ids):
            self.calls.append("get_run")
            return {"storyPack": pack, "script": script}

    monkeypatch.setattr(service.rc3_script, "entity_names", lambda given: packs.append(given) or {"미나": "C_MINA"})
    inputs = gather(Told(two(), board()), storyboard_id="B1")
    assert packs == [pack] and inputs.said_names == {"미나": "C_MINA"} and inputs.script is script


def test_a_run_the_store_does_not_have_reads_as_empty(monkeypatch):
    packs = []

    class NoRun(Store):
        async def get_run(self, *ids):
            return None

    monkeypatch.setattr(service.rc3_script, "entity_names", lambda given: packs.append(given) or {})
    inputs = gather(NoRun(two(), board()), storyboard_id="B1")
    assert packs == [{}] and inputs.script is None


def test_hidden_faces_are_read_only_when_a_reader_needs_them():
    class Hidden(Store):
        async def list_identity_records(self, project_id):
            self.calls.append("list_identity_records")
            return {"C_MINA": {"constraints": [{"kind": rc3_identity.FACE_HIDDEN}]}, "C_JUN": {"constraints": []}}

    off = Hidden(two(), board())
    assert gather(off, storyboard_id="B1").face_hidden == frozenset()
    assert "list_identity_records" not in off.calls
    for switch in ("rc3_identity_assets_enabled", "rc4_hidden_face_rules_enabled"):  # either reader alone is enough
        inputs = gather(Hidden(two(), board()), storyboard_id="B1", settings=settings(**{switch: True}))
        assert inputs.face_hidden == frozenset({"C_MINA"}), switch


def test_only_backgrounds_are_places_each_read_once():
    framed = board()
    framed["storyboard"]["frames"] = [
        {"shot_id": "SH1", "asset_ids": ["C:MINA", "BG:L_HALL", "BG:L_YARD", "BG:L_YARD"]},
        "not a frame", None, {"shot_id": "SH2"}]
    store = Store(two(), framed)
    inputs = gather(store, storyboard_id="B1")
    assert set(inputs.places) == {"BG:L_HALL", "BG:L_YARD"}
    assert sorted(store.places_asked) == ["BG:L_HALL", "BG:L_YARD"]


def test_the_place_plan_is_made_at_the_storyboard_s_aspect(monkeypatch):
    seen = []
    monkeypatch.setattr(rc3_world_model, "plan_for", lambda *args: seen.append(args[-1]))
    tall = board()
    tall["imageSettings"] = {"aspectRatio": "9:16"}
    gather(Store(two(), tall), storyboard_id="B1").plan_for({}, {}, "SH1", None)
    gather(Store(two(), board()), storyboard_id="B1").plan_for({}, {}, "SH1", None)
    assert seen == ["9:16", rc3_storyboard.DEFAULT_ASPECT]


# --- refresh -----------------------------------------------------------------------------------------------------------


def test_off_a_working_store_is_not_touched():
    store = Store(two(), board())
    assert run(service.refresh(store, "p", "r", "d", reason="direction", settings=settings(v2=False))) is None
    assert store.calls == [] and store.saved == {}


def test_a_missing_direction_stores_nothing_and_is_no_failure(caplog):
    store = Store(None, board())
    with caplog.at_level(logging.WARNING):
        assert run(service.refresh(store, "p", "r", "d", reason="direction", settings=settings())) is None
    assert store.saved == {} and "not built" not in caplog.text


def test_a_record_that_cannot_be_built_is_not_stored_and_is_no_failure(monkeypatch, caplog):
    async def nothing(inputs):
        return None

    monkeypatch.setattr(service, "_build", nothing)
    store = Store(two(), board())
    with caplog.at_level(logging.WARNING):
        assert run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1",
                                   settings=settings())) is None
    assert store.saved == {} and "not built" not in caplog.text


def test_without_a_storyboard_asked_the_newest_one_is_recorded():
    store = Store(two(), board())
    record = run(service.refresh(store, "p", "r", "d", reason="approval", settings=settings()))
    assert set(store.saved) == {"B1"} and record["storyboardId"] == "B1"


def test_the_stored_record_says_why_when_and_for_which_storyboard():
    store = Store(two())
    record = run(service.refresh(store, "p", "r", "d", reason="direction", settings=settings()))
    assert store.saved["_direction"] is record
    assert record["reason"] == "direction" and record["storyboardId"] is None
    assert datetime.fromisoformat(record["builtAt"]).utcoffset() is not None


def test_a_failure_is_logged_with_the_direction_the_reason_and_the_trace(caplog):
    class Broken(Store):
        async def get_direction(self, *ids):
            raise RuntimeError("store down")

    with caplog.at_level(logging.WARNING, logger=service.__name__):
        assert run(service.refresh(Broken(two()), "p", "r", "d7", reason="approval", settings=settings())) is None
    [entry] = [r for r in caplog.records if r.name == service.__name__]
    assert entry.getMessage() == "[SHOT-RECORD-V2] d7: not built (approval)" and entry.exc_info


# --- refresh_later -----------------------------------------------------------------------------------------------------


def _with_refresh(fake, body):
    async def go():
        original = service.refresh
        service.refresh = fake
        try:
            await body()
        finally:
            service.refresh = original

    run(go())


def test_off_no_refresh_is_started_inside_a_running_loop():
    calls = []

    async def spy(*args, **kwargs):
        calls.append(kwargs)

    async def body():
        service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard_edit", settings=settings(v2=False))
        assert not service._RUNNING
        await asyncio.sleep(0.01)

    _with_refresh(spy, body)
    assert calls == []


def test_a_background_refresh_without_a_storyboard_asks_for_the_newest():
    calls = []

    async def spy(*args, **kwargs):
        calls.append(kwargs["storyboard_id"])

    async def body():
        service.refresh_later(Store(two()), "p", "r", "d", reason="approval", settings=settings())
        await asyncio.gather(*list(service._RUNNING.values()))

    _with_refresh(spy, body)
    assert calls == [None]


def test_a_cancelled_refresh_starts_none_of_the_waiting_ones():
    calls = []

    async def forever(*args, **kwargs):
        calls.append(kwargs["reason"])
        await asyncio.sleep(10)

    async def body():
        service.refresh_later(Store(two()), "p", "r", "d", reason="direction", settings=settings())
        service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings())
        task = service._RUNNING[("p", "r", "d")]
        await asyncio.sleep(0)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await asyncio.sleep(0)
        assert not service._RUNNING and not service._AGAIN

    _with_refresh(forever, body)
    assert calls == ["direction"]


def test_the_queue_is_emptied_before_the_last_waiting_refresh_runs():
    waiting = []

    async def spy(*args, **kwargs):
        waiting.append(("p", "r", "d") in service._AGAIN)
        await asyncio.sleep(0.01)

    async def body():
        service.refresh_later(Store(two()), "p", "r", "d", reason="direction", settings=settings())
        service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings())
        while service._RUNNING:
            await asyncio.gather(*list(service._RUNNING.values()))
            await asyncio.sleep(0)

    _with_refresh(spy, body)
    assert waiting == [True, False] and not service._AGAIN


def test_a_refresh_that_cannot_start_is_logged_with_the_direction_the_reason_and_the_trace(caplog):
    with caplog.at_level(logging.WARNING, logger=service.__name__):
        service.refresh_later(Store(two()), "p", "r", "d7", reason="storyboard_edit", settings=settings())
    [entry] = [r for r in caplog.records if r.name == service.__name__]
    assert entry.getMessage() == "[SHOT-RECORD-V2] d7: no refresh started (storyboard_edit)" and entry.exc_info


# --- read --------------------------------------------------------------------------------------------------------------


def test_a_read_gives_exactly_the_record_and_whether_it_is_current():
    store = Store(two(), board())
    run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    assert run(service.read(store, "p", "r", "d", "B1", settings=settings())) == {
        "record": store.saved["B1"], "current": True, "staleBecause": []}


def test_the_direction_s_own_record_stays_current_when_a_storyboard_is_made_later():
    store = Store(two())
    run(service.refresh(store, "p", "r", "d", reason="direction", settings=settings()))
    assert run(service.read(store, "p", "r", "d", settings=settings()))["current"] is True
    store.board = board()  # a storyboard is made; the record without one is read as it is, never as the newest's
    assert run(service.read(store, "p", "r", "d", settings=settings()))["current"] is True


def test_a_record_whose_direction_is_gone_reads_as_stale_for_the_direction():
    store = Store(two(), board())
    run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    store.direction = None
    assert run(service.read(store, "p", "r", "d", "B1", settings=settings())) == {
        "record": store.saved["B1"], "current": False, "staleBecause": ["direction"]}
