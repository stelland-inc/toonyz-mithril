"""Shot record v2 in shadow, its service (``app/services/rc4_shot_record_v2.py``): with the switch off nothing is read, built
or stored; on, the record is gathered from what the workers read, kept apart from version 1, written again only when it
changed, and read back with whether it is still current. Invented stories, an in-memory store, offline and $0.
"""

from __future__ import annotations

import asyncio
import contextvars
from types import SimpleNamespace

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2, rc4_frame_words
from app.core import rc4_shot_record_v2 as core
from app.services import rc4_shot_record_v2 as service
from tests.test_rc4_shot_record import JUN, MINA, SAID, document, told

SWITCHES = ("rc4_shot_record_v2_enabled", "rc4_shot_agreement_enabled", "rc3_place_plan_enabled", "rc3_keyframe_fixes_enabled",
            "rc3_step5_request_fixes_enabled", "rc3_door_hands_off_enabled", "rc4_story_in_clips_enabled",
            "rc3_shot_spec_enabled", "rc3_handoff_carry_enabled", "rc3_scene_graph_enabled",
            "rc3_step45_consistency_enabled", "rc3_performance_enabled", "rc4_hidden_face_rules_enabled",
            "rc3_identity_assets_enabled", "rc3_world_model_enabled", "rc4_fact_gate_enabled")


def settings(v2=True, **on):
    values = {name: False for name in SWITCHES}
    values.update({"rc4_shot_agreement_enabled": True, "rc3_place_plan_enabled": True, "rc3_shot_spec_enabled": True,
                   "rc3_handoff_carry_enabled": True, "rc3_scene_graph_enabled": True, "rc3_performance_enabled": True})
    values.update(on)
    values["rc4_shot_record_v2_enabled"] = v2
    return SimpleNamespace(**values)


@pytest.fixture(autouse=True)
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rc3_state_v2.register_readers()


class Store:
    """The repository calls the service makes, in memory; ``reads`` counts every call."""

    def __init__(self, direction, board=None):
        self.direction, self.board, self.saved, self.calls, self.places_asked = direction, board, {}, [], []

    def __getattr__(self, name):
        raise AssertionError(f"unexpected call {name}")

    async def get_direction(self, *ids):
        self.calls.append("get_direction")
        return self.direction

    async def get_run(self, *ids):
        self.calls.append("get_run")
        return {"storyPack": {}, "script": {"scenes": []}}

    async def list_storyboards(self, *ids):
        self.calls.append("list_storyboards")
        return [{"id": "B1", "createdAt": "2026-01-01", "status": "ready"}] if self.board else []

    async def get_storyboard(self, *ids):
        self.calls.append("get_storyboard")
        return self.board

    async def list_frames(self, *ids):
        self.calls.append("list_frames")
        return [{"shotId": "SH1", "imageKey": "k.png", "drawnAt": "t1"}]

    async def list_video_plans(self, *ids):
        self.calls.append("list_video_plans")
        return []

    async def get_world_record(self, project_id, key):
        self.calls.append("get_world_record")
        self.places_asked.append(key)
        return None

    async def list_identity_records(self, project_id):
        self.calls.append("list_identity_records")
        return {}

    async def get_shot_record_v2(self, project_id, run_id, direction_id, key):
        self.calls.append("get_shot_record_v2")
        return self.saved.get(key)

    async def put_shot_record_v2(self, project_id, run_id, direction_id, key, record):
        self.calls.append("put_shot_record_v2")
        self.saved[key] = record


class Untouchable:
    def __getattr__(self, name):
        raise AssertionError(f"read {name} with the switch off")


def two():
    return document([told("SH1", entry="미나와 준호가 마주 서 있다.", composition="미디엄 샷.", assets=("BG:L_HALL",)),
                     told("SH2", entry="문이 닫혀 있다.")])


def board(digest="sb1"):
    return {"storyboard": {"frames": [{"shot_id": "SH1", "asset_ids": ["BG:L_HALL"]}]}, "edits": [],
            "storyboardDigest": digest, rc4_frame_words.MARK: rc4_frame_words.DIRECTION, "imageSettings": {}}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def names(monkeypatch):
    monkeypatch.setattr(service.rc3_script, "entity_names", lambda pack: SAID)


# --- off ---------------------------------------------------------------------------------------------------------------


def test_off_nothing_is_read_built_or_stored():
    assert run(service.refresh(Untouchable(), "p", "r", "d", reason="direction", settings=settings(v2=False))) is None


def test_off_no_background_refresh_is_started():
    service.refresh_later(Untouchable(), "p", "r", "d", reason="storyboard_edit", settings=settings(v2=False))  # no loop needed
    assert not service._RUNNING


def test_the_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields["rc4_shot_record_v2_enabled"].default is False
    assert service.enabled(settings(v2=False)) is False and service.enabled(settings()) is True


# --- on ----------------------------------------------------------------------------------------------------------------


def test_on_the_record_is_stored_apart_from_v1_under_its_storyboard():
    store = Store(two(), board())
    record = run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    assert record["schema"] == core.SCHEMA and record["reason"] == "storyboard" and record["storyboardId"] == "B1"
    assert set(store.saved) == {"B1"} and "shotRecord" not in store.direction  # never on the Direction (v1's field)
    assert store.saved["B1"]["shots"]["SH1"]["observed"]["frame"]["made"] is True
    assert record["authority"] == "shadow"


def test_without_a_storyboard_the_record_is_the_direction_s():
    store = Store(two())
    run(service.refresh(store, "p", "r", "d", reason="direction", settings=settings()))
    assert set(store.saved) == {service.NO_STORYBOARD}
    assert "list_frames" not in store.calls


def test_the_same_inputs_are_not_written_twice():
    store = Store(two(), board())
    run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    store.calls.clear()
    run(service.refresh(store, "p", "r", "d", reason="approval", storyboard_id="B1", settings=settings()))
    assert "put_shot_record_v2" not in store.calls and store.saved["B1"]["reason"] == "storyboard"


def test_a_current_record_is_not_planned_again(monkeypatch):
    store = Store(two(), board())
    run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    monkeypatch.setattr(service, "_build", lambda inputs: pytest.fail("built again with every source the same"))
    assert run(service.refresh(store, "p", "r", "d", reason="approval", storyboard_id="B1", settings=settings()))
    store.board = board(digest="sb2")
    monkeypatch.setattr(service, "_build", lambda inputs: core.build(inputs))
    assert run(service.refresh(store, "p", "r", "d", reason="storyboard_edit", storyboard_id="B1",
                               settings=settings()))["reason"] == "storyboard_edit"


def test_building_never_registers_the_v2_readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})  # a process started with rc3_state_v2_readers_enabled off
    service._build(core.Inputs(direction=two(), readers=core.Readers.of(settings())))
    assert sg._V2_READERS == {}  # a stamped graph stays unreadable for the workers of this process


def test_the_places_of_the_storyboard_s_frames_are_read_too():
    framed = board()
    framed["storyboard"]["frames"][0]["asset_ids"] = ["BG:L_YARD"]  # a binding repair: a place its shot does not list
    store = Store(two(), framed)
    run(service.gather(store, "p", "r", "d", storyboard_id="B1", settings=settings()))
    assert {"BG:L_HALL", "BG:L_YARD"} <= set(store.places_asked)


def test_edits_while_a_refresh_runs_give_one_more_refresh_with_the_latest_reason():
    seen = []

    async def slow(*args, reason, **kwargs):
        seen.append(reason)
        await asyncio.sleep(0.01)

    async def go():
        original = service.refresh
        service.refresh = slow
        try:
            for why in ("storyboard_edit", "storyboard_binding", "storyboard_edit_2"):
                service.refresh_later(Store(two()), "p", "r", "d", reason=why, storyboard_id="B1", settings=settings())
            while service._RUNNING:
                await asyncio.gather(*list(service._RUNNING.values()))
                await asyncio.sleep(0)
        finally:
            service.refresh = original

    run(go())
    assert seen == ["storyboard_edit", "storyboard_edit_2"] and not service._RUNNING and not service._AGAIN


def test_asks_for_one_direction_run_one_at_a_time_and_each_storyboard_gets_its_latest():
    seen, now = [], {"running": 0, "most": 0}

    async def slow(*args, storyboard_id, reason, settings, **kwargs):
        now["running"] += 1
        now["most"] = max(now["most"], now["running"])
        seen.append((storyboard_id, reason, settings.marker))
        await asyncio.sleep(0.01)
        now["running"] -= 1

    async def go():
        original = service.refresh
        service.refresh = slow
        try:  # an approval (no storyboard: the newest) and card edits on two storyboards, all while the first runs
            for board_id, why, marker in (("B1", "storyboard_edit", 1), (None, "approval", 2), ("B2", "storyboard", 3),
                                          ("B1", "storyboard_binding", 4)):
                service.refresh_later(Store(two()), "p", "r", "d", reason=why, storyboard_id=board_id,
                                      settings=SimpleNamespace(**vars(settings()), marker=marker))
            while service._RUNNING:
                await asyncio.gather(*list(service._RUNNING.values()))
                await asyncio.sleep(0)
        finally:
            service.refresh = original

    run(go())
    assert now["most"] == 1 and not service._RUNNING and not service._AGAIN
    assert seen == [("B1", "storyboard_edit", 1), (None, "approval", 2), ("B2", "storyboard", 3),
                    ("B1", "storyboard_binding", 4)]  # in the order they waited, each with its own latest ask


def test_a_cancelled_refresh_starts_nothing_more():
    async def forever(*args, **kwargs):
        await asyncio.sleep(10)

    async def go():
        original = service.refresh
        service.refresh = forever
        try:
            service.refresh_later(Store(two()), "p", "r", "d", reason="direction", settings=settings())
            service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings())
            task = service._RUNNING[("p", "r", "d")]
            task.cancel()  # the loop closing
            await asyncio.gather(task, return_exceptions=True)
            await asyncio.sleep(0)
        finally:
            service.refresh = original

    run(go())
    assert not service._RUNNING and not service._AGAIN


def test_a_refresh_asked_where_it_cannot_start_is_logged_never_raised(caplog):
    service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard_edit", settings=settings())  # no running loop
    assert not service._RUNNING and "no refresh started" in caplog.text


def test_builds_run_one_at_a_time_on_their_own_thread(monkeypatch):
    import threading
    import time

    original, names, now = service._build, set(), {"running": 0, "most": 0}
    guard = threading.Lock()

    def spy(inputs):
        with guard:
            now["running"] += 1
            now["most"] = max(now["most"], now["running"])
        names.add(threading.current_thread().name)
        time.sleep(0.02)
        with guard:
            now["running"] -= 1
        return original(inputs)

    monkeypatch.setattr(service, "_build", spy)

    async def go():
        return await asyncio.gather(*(service.refresh(Store(two(), board()), "p", "r", f"d{i}", reason="storyboard",
                                                      storyboard_id="B1", settings=settings()) for i in range(3)))

    assert all(run(go()))
    assert now["most"] == 1 and all(name.startswith("shot-record-v2") for name in names)


def test_a_read_says_whether_the_record_is_still_current():
    store = Store(two(), board())
    run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    now = run(service.read(store, "p", "r", "d", "B1", settings=settings()))
    assert now["current"] is True and now["staleBecause"] == []
    store.board = board(digest="sb2")  # a person edited a card; no refresh ran
    later = run(service.read(store, "p", "r", "d", "B1", settings=settings()))
    assert later["current"] is False and "storyboardDigest" in later["staleBecause"]
    off = run(service.read(store, "p", "r", "d", "B1", settings=settings(rc3_world_model_enabled=True)))
    assert "readers" in off["staleBecause"]


def test_a_project_with_no_v2_record_reads_as_missing_never_current():
    store = Store(two(), board())
    assert run(service.read(store, "p", "r", "d", "B1", settings=settings())) == {
        "record": None, "current": False, "staleBecause": ["missing"]}


def test_a_failure_is_logged_and_never_raised(caplog):
    class Broken(Store):
        async def get_direction(self, *ids):
            raise RuntimeError("store down")

    assert run(service.refresh(Broken(two()), "p", "r", "d", reason="direction", settings=settings())) is None
    assert "not built" in caplog.text


def test_a_background_refresh_runs_in_a_fresh_context():
    marker = contextvars.ContextVar("marker", default="fresh")
    seen = []

    async def spy(*args, **kwargs):
        seen.append(marker.get())

    async def go():
        marker.set("job")
        original = service.refresh
        service.refresh = spy
        try:
            service.refresh_later(Store(two()), "p", "r", "d", reason="storyboard_edit", settings=settings())
            await asyncio.gather(*list(service._RUNNING.values()))
        finally:
            service.refresh = original

    run(go())
    assert seen == ["fresh"] and not service._RUNNING


def test_the_people_and_names_come_from_the_run():
    store = Store(two(), board())
    record = run(service.refresh(store, "p", "r", "d", reason="storyboard", storyboard_id="B1", settings=settings()))
    assert {c["who"] for c in record["shots"]["SH1"]["state"]["start"]["cast"]} == {MINA, JUN}
