"""RC4 E3-3 (shadow only; owner decisions T-1..T-7, 2026-11-18): ``rc3_camera_shadow.shadow_for_frame`` and its wiring
into the keyframe job behind ``rc3_camera_solver_enabled``.

The shadow reads the shot's Bible room the way E1 does, solves the shot, and records ``cameraShadow`` on the frame
doc; nothing sent to the image model changes and nothing reads the record back. Offline, $0: the Bible reads go to the
in-process fake Firestore, the stamped REF graphs come from the E1 fixtures, and the job runs on the frame-handler
test fakes."""

from __future__ import annotations

import copy
import datetime
import hashlib
import json

import pytest

from app.core import rc3_camera as cam
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.services import rc3_camera_shadow as shadow
from app.workers.handlers import rc3_frame_generation as handler
from tests import rc4_e1_support as s
from tests.rc3_bible_fake_firestore import FakeFirestore
from tests.test_rc3_camera import narin_room, narin_views
from tests.test_rc3_frame_handler import FakeRuns, env  # noqa: F401
from tests.test_rc3_state_v2_episode_carry import HOME, SCRIPT, _doc, _ref

ROOT, ENV, ROOM = "series/S1", "env_test_studio", "room_test_studio"


@pytest.fixture
def readers(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def ref_doc():
    s02, s03, _ = _ref()
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


def bible(*, approved_n=("view_n",), master="view_n", root=ROOT, place=HOME, room_approval="approved"):
    room = s.bible_room()
    env_path = f"{root}/environments/{ENV}"
    docs = {
        f"{env_path}": {"envId": ENV, "placeIds": [place]},
        f"{env_path}/rooms/{ROOM}": {"roomId": ROOM, "currentVersion": 1, "approval": {"state": room_approval},
                                     "masterSelection": {"state": "selected", "viewId": master}},
        f"{env_path}/rooms/{ROOM}/versions/1": room["version"],
        f"{env_path}/views/view_w": {"viewId": "view_w", "roomId": ROOM, "faces": "W", "approval": {"state": "draft"},
                                     "imageRef": "s3://w.png"},
        f"{env_path}/views/view_other_room": {"viewId": "view_other_room", "roomId": "room_else", "faces": "W",
                                              "approval": {"state": "approved"}, "imageRef": "s3://x.png"},
    }
    for view_id in ("view_n", "view_n2"):
        docs[f"{env_path}/views/{view_id}"] = {"viewId": view_id, "roomId": ROOM, "faces": "N", "imageRef": "s3://n.png",
                                               "approval": {"state": "approved" if view_id in approved_n else "draft"}}
    return FakeFirestore(docs)


def narin_bible(approved=()):
    """나린의 자취방 at layout version 3 (E3-0, as E3-1's fixtures hold it) and its four views, as Bible docs."""
    room = narin_room()
    env_path = f"{ROOT}/environments/{room['envId']}"
    room_path = f"{env_path}/rooms/{room['roomId']}"
    docs = {env_path: {"envId": room["envId"], "placeIds": [HOME]},
            room_path: {"roomId": room["roomId"], "currentVersion": 3, "approval": {"state": "approved"},
                        "masterSelection": room["masterSelection"]},
            f"{room_path}/versions/3": room["version"]}
    for view in narin_views(approved):
        docs[f"{env_path}/views/{view['viewId']}"] = view
    return FakeFirestore(docs)


class Runs:
    def __init__(self, project=None, script=None):
        self.project = {"seriesId": "S1"} if project is None else project
        self.run = {"script": SCRIPT if script is None else script}

    async def get_project(self, project_id):
        return self.project

    async def get_run(self, project_id, run_id):
        return self.run


async def run_shadow(shot_id, db=None, runs=None, doc=None):
    return await shadow.shadow_for_frame(runs or Runs(), "p1", "r1", ref_doc() if doc is None else doc, shot_id,
                                         db=db if db is not None else bible())


def oracle(shot_id, db_kwargs=None):
    """The state the record must hold, computed straight from the fixtures (not through the service)."""
    room = {**s.bible_room(), "envId": ENV, "roomId": ROOM, "layoutVersion": 1, "approval": "approved",
            "masterSelection": {"state": "selected", "viewId": (db_kwargs or {}).get("master", "view_n")}}
    views = [d for p, d in bible(**(db_kwargs or {})).docs.items() if "/views/" in p and d["roomId"] == ROOM]
    return cam.solve(cam.first_frame(ref_doc(), shot_id), room, views)


# --- the record, on the real REF shapes ------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_bed_shot_is_solved_in_the_bible_room_and_records_what_active_mode_would_send(readers):
    rec = await run_shadow("SH004")
    assert rec["status"] == "solved" and rec["error"] is None
    assert rec["inputs"] == {"sceneId": "S02_MEETING", "placeId": HOME, "envId": ENV, "roomId": ROOM,
                             "layoutVersion": 1, "roomApproval": "approved",
                             "viewIds": ["view_n", "view_n2", "view_w"]}
    assert rec["shotState"]["camera"]["faces"] == "W" and rec["shotState"] == oracle("SH004")
    assert rec["wouldSend"]["reference"] == {"status": "VIEW_UNVERIFIED", "viewId": None, "draftViewIds": ["view_w"]}
    assert rec["wouldSend"]["visibleSet"] == cam.visible_set_block(rec["shotState"])
    assert rec["wouldSend"]["questions"] == cam.camera_questions(rec["shotState"]) != []


@pytest.mark.asyncio
@pytest.mark.parametrize("approved", [(), ("view_06c662720b0f",)])
async def test_narins_v3_room_gives_the_bed_shot_e3_1_found(approved, readers):
    """The E3-0 room through the Bible fake: the same walls and visibility E3-1's own SH004 test asserts."""
    rec = await run_shadow("SH004", db=narin_bible(approved))
    state = rec["shotState"]
    assert rec["status"] == "solved" and rec["inputs"]["layoutVersion"] == 3
    assert rec["inputs"]["viewIds"] == sorted(v["viewId"] for v in narin_views())
    assert state["walls"] == {"faced": "W", "behind": "E", "sides": ["N", "S"]}
    assert state["visibility"]["full"] == ["obj_bed"]
    assert state["visibility"]["outOfFrame"] == ["obj_air_conditioner_2", "obj_desk"]
    assert state == cam.solve(cam.first_frame(ref_doc(), "SH004"), {**narin_room(), "zones": [
        z["zoneId"] for z in narin_room()["version"]["zones"]], "connections": []}, narin_views(approved))
    if approved:
        assert rec["wouldSend"]["reference"]["status"] == "covered"
        assert rec["wouldSend"]["reference"]["viewId"] == "view_06c662720b0f"
    else:
        assert rec["wouldSend"]["reference"] == {"status": "VIEW_UNVERIFIED", "viewId": None,
                                                 "draftViewIds": ["view_06c662720b0f"]}
    assert rec["wouldSend"]["questions"] == cam.camera_questions(state) != []


@pytest.mark.asyncio
async def test_the_master_view_covers_the_door_shot(readers):
    rec = await run_shadow("SH006", db=bible(approved_n=("view_n", "view_n2"), master="view_n2"))
    assert rec["shotState"]["camera"]["faces"] == "N"
    assert rec["wouldSend"]["reference"]["viewId"] == "view_n2"  # the selected master, not the lowest ID


@pytest.mark.asyncio
async def test_an_unknown_shot_is_recorded_as_unknown_with_nothing_to_send_but_the_record(readers):
    rec = await run_shadow("SH008")
    assert rec["status"] == "unknown" and rec["shotState"]["unknown"]["code"] == "target_outside_room"
    assert rec["wouldSend"] == {"visibleSet": None, "reference": None, "questions": []}


@pytest.mark.asyncio
async def test_a_draft_room_is_solved_in_shadow_but_asks_nothing(readers):
    db = bible(room_approval="draft")
    rec = await run_shadow("SH004", db=db)
    assert rec["status"] == "solved" and rec["inputs"]["roomApproval"] == "draft"
    assert rec["wouldSend"]["questions"] == []  # E3-D6, F-2


@pytest.mark.asyncio
async def test_a_project_without_a_series_reads_its_own_bible(readers):
    rec = await run_shadow("SH004", db=bible(root="projects/p1"), runs=Runs(project={}))
    assert rec["status"] == "solved" and rec["inputs"]["roomId"] == ROOM


def _moved(scene_id, place):
    script = copy.deepcopy(SCRIPT)
    for scene in script["scenes"]:
        if scene["scene_id"] == scene_id:
            scene["location_ref"] = place
    return script


@pytest.mark.asyncio
async def test_a_place_with_no_bible_room_is_no_room(readers):
    rec = await run_shadow("SH004", runs=Runs(script=_moved("S02_MEETING", "L_ELSEWHERE")))
    assert rec["status"] == "no_room" and rec["shotState"] is None and rec["wouldSend"] is None
    assert rec["inputs"] == {"sceneId": "S02_MEETING", "placeId": "L_ELSEWHERE"}


@pytest.mark.asyncio
@pytest.mark.parametrize("run", [{}, {"script": None}, {"script": {"scenes": None}}, {"script": {"scenes": [7]}}])
async def test_a_run_without_its_script_or_scene_is_no_room(run, readers):
    runs = Runs()
    runs.run = run
    rec = await run_shadow("SH004", runs=runs)
    assert rec["status"] == "no_room" and rec["inputs"] == {"sceneId": "S02_MEETING", "placeId": None}


@pytest.mark.asyncio
async def test_each_shot_uses_its_own_scene_and_that_scene_s_place(readers):
    runs = Runs(script=_moved("S03_WARNING", "L_ELSEWHERE"))
    s02, s03 = await run_shadow("SH004", runs=runs), await run_shadow("SH010", runs=runs)
    assert (s02["status"], s02["inputs"]["sceneId"], s02["inputs"]["placeId"]) == ("solved", "S02_MEETING", HOME)
    assert (s03["status"], s03["inputs"]) == ("no_room", {"sceneId": "S03_WARNING", "placeId": "L_ELSEWHERE"})


@pytest.mark.asyncio
async def test_a_stamped_graph_without_its_readers_is_an_auditable_unknown(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    rec = await run_shadow("SH004")
    assert rec["status"] == "unknown" and rec["shotState"]["unknown"]["code"] == "state_unavailable"


# --- containment (T-4) --------------------------------------------------------------------------------------------------


class BoomError(RuntimeError):
    pass


@pytest.mark.asyncio
@pytest.mark.parametrize("where", ["project read", "run read", "bible read", "solver", "a non-JSON state"])
async def test_every_failure_stays_in_the_record(where, readers, monkeypatch):
    runs, db = Runs(), bible()

    async def boom(*a, **k):
        raise BoomError(where)

    if where == "project read":
        monkeypatch.setattr(runs, "get_project", boom)
    elif where == "run read":
        monkeypatch.setattr(runs, "get_run", boom)
    elif where == "bible read":
        monkeypatch.setattr(db, "collection", lambda *a, **k: (_ for _ in ()).throw(BoomError(where)))
    elif where == "solver":
        monkeypatch.setattr(cam, "solve", lambda *a, **k: (_ for _ in ()).throw(BoomError(where)))
    else:
        real = cam.solve
        monkeypatch.setattr(cam, "solve", lambda *a, **k: {**real(*a, **k), "when": datetime.datetime(2026, 11, 18)})
    rec = await shadow.shadow_for_frame(runs, "p1", "r1", ref_doc(), "SH004", db=db)
    assert rec["status"] == "error" and rec["shotState"] is None and rec["digest"] is None and rec["wouldSend"] is None
    assert rec["error"].startswith(("BoomError: ", "TypeError: ")) and len(rec["error"]) <= 300


@pytest.mark.asyncio
async def test_a_long_failure_is_cut_to_the_record_limit(readers, monkeypatch):
    runs = Runs()

    async def boom(*a, **k):
        raise BoomError("x" * 5000)

    monkeypatch.setattr(runs, "get_project", boom)
    rec = await run_shadow("SH004", runs=runs)
    assert rec["status"] == "error" and rec["error"] == ("BoomError: " + "x" * 5000)[:300]


@pytest.mark.asyncio
@pytest.mark.parametrize("doc", [{}, {"direction": None}, {"direction": {"shots": [None, 3]}}])
async def test_odd_inputs_never_raise(doc, readers):
    rec = await run_shadow("SH004", doc=doc)
    assert rec["status"] in ("no_room", "error")


@pytest.mark.asyncio
async def test_the_shadow_writes_nothing_to_the_bible(readers):
    db = bible()
    before = db.snapshot()
    await run_shadow("SH004", db=db)
    assert db.snapshot() == before and db.commits == 0 and db.staged == 0


# --- the digest and the record's shape -------------------------------------------------------------------------------


def test_the_digest_is_canonical_and_changes_with_the_state():
    state = {"b": [1, {"y": "é", "x": None}], "a": "x"}
    reordered = {"a": "x", "b": [1, {"x": None, "y": "é"}]}
    text = json.dumps(state, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert shadow.digest(state) == shadow.digest(reordered) == "sha256:" + hashlib.sha256(text.encode()).hexdigest()
    assert shadow.digest({**state, "a": "y"}) != shadow.digest(state)
    with pytest.raises(ValueError):
        shadow.digest({"nan": float("nan")})


def _no_nested_arrays(value, inside_list=False):
    if isinstance(value, list):
        return not inside_list and all(_no_nested_arrays(v, True) for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str) and _no_nested_arrays(v) for k, v in value.items())
    return True


@pytest.mark.asyncio
@pytest.mark.parametrize("shot_id", ["SH004", "SH006", "SH007", "SH008", "SH011"])
async def test_the_record_is_plain_json_firestore_can_store(shot_id, readers):
    rec = await run_shadow(shot_id)
    json.dumps(rec, allow_nan=False)
    assert _no_nested_arrays(rec)  # Firestore refuses an array directly inside an array
    if rec["shotState"] is not None:
        assert rec["digest"] == shadow.digest(rec["shotState"])


# --- the keyframe job (env: the frame-handler fakes) -------------------------------------------------------------------


def _request(state):
    (request, _key), = state.provider.requests
    return request.model_dump()  # every field the image model gets


CLOCK = ("drawnAt", "latencyMs")  # the only fields that differ between two identical runs


# R0 records (what the draw ran with and used): the configuration changes with the setting by construction, and the
# trace's ``room`` is the camera core's own read. Both are records like ``cameraShadow``, never sent anywhere.
R0_RECORDS = ("runConfig", "envTrace")


def _writes(state):
    return [{k: v for k, v in w.items() if k not in CLOCK + ("cameraShadow",) + R0_RECORDS} for w in state.runs.writes]


@pytest.mark.asyncio
async def test_with_the_setting_off_nothing_is_read_or_recorded(env, monkeypatch):  # noqa: F811
    calls = []

    async def spy(*a, **k):
        calls.append(a)
        return {"status": "solved"}

    monkeypatch.setattr(handler.rc3_camera_shadow, "shadow_for_frame", spy)
    assert handler.settings.rc3_camera_solver_enabled is False
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed" and calls == []
    assert not any("cameraShadow" in w for w in env.runs.writes)


@pytest.mark.asyncio
async def test_with_the_setting_on_only_the_record_is_added(env, monkeypatch):  # noqa: F811
    await handler.process_rc3_frame("frame-1")
    off_request, off_writes = _request(env), _writes(env)
    assert len(off_writes) == 2

    env.runs = FakeRuns()
    env.provider.requests.clear()
    env.uploads.clear()
    record = {"status": "solved", "digest": "sha256:x"}

    async def fake_shadow(runs, project_id, run_id, direction_doc, shot_id):
        assert (project_id, run_id, shot_id) == ("proj-1", "run-1", "SH1")
        return record

    monkeypatch.setattr(handler.rc3_camera_shadow, "shadow_for_frame", fake_shadow)
    monkeypatch.setattr(handler.settings, "rc3_camera_solver_enabled", True)
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    assert _request(env) == off_request  # the image model gets exactly what it got with the setting off
    assert _writes(env) == off_writes  # every frame-doc field but the record is the same
    with_record = [w for w in env.runs.writes if "cameraShadow" in w]
    assert len(with_record) == 1 and with_record[0]["cameraShadow"] is record and with_record[0]["status"] == "drawing"


@pytest.mark.asyncio
async def test_a_failing_shadow_never_fails_the_frame(env, monkeypatch):  # noqa: F811
    """The handler fakes have no get_project and no Bible: the shadow's own containment records the failure."""
    monkeypatch.setattr(handler.settings, "rc3_camera_solver_enabled", True)
    monkeypatch.setattr("app.services.firestore.get_db", lambda: FakeFirestore())
    result = await handler.process_rc3_frame("frame-1")
    assert result["status"] == "completed"
    record = next(w["cameraShadow"] for w in env.runs.writes if "cameraShadow" in w)
    assert record["status"] == "error" and "get_project" in record["error"]
    assert env.runs.frame["status"] == "done"


def _real_runs():
    """The frame-handler fakes carrying the stamped REF direction, the script and a project with a series."""
    runs = FakeRuns()
    runs.run = {**runs.run, "script": SCRIPT}
    runs.direction = {**ref_doc(), **runs.direction}
    runs.storyboard["storyboard"]["frames"][0]["shot_id"] = "SH004"

    async def get_project(project_id):
        return {"seriesId": "S1"}

    runs.get_project = get_project
    return runs


@pytest.mark.asyncio
async def test_on_real_shapes_the_job_sends_the_same_request_and_records_the_bed_shot(env, readers, monkeypatch):  # noqa: F811
    db = narin_bible()
    monkeypatch.setattr("app.services.firestore.get_db", lambda: db)
    env.job.rc3_shot_id = "SH004"
    env.runs = _real_runs()

    async def no_scene_text(*args, **kwargs):  # always on; this script's scenes have no beats to read
        return {}

    monkeypatch.setattr(handler, "shot_scene_text", no_scene_text)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    off_request, off_writes, off_reads = _request(env), _writes(env), db.reads
    assert off_reads == 0 and not any("cameraShadow" in w for w in env.runs.writes)  # off: no Bible read at all

    env.runs = _real_runs()
    env.provider.requests.clear()
    env.uploads.clear()
    monkeypatch.setattr(handler.settings, "rc3_camera_solver_enabled", True)
    assert (await handler.process_rc3_frame("frame-1"))["status"] == "completed"
    assert _request(env) == off_request and _writes(env) == off_writes
    record = next(w["cameraShadow"] for w in env.runs.writes if "cameraShadow" in w)
    assert record["status"] == "solved" and record["shotState"]["walls"]["faced"] == "W" and db.reads > 0
    assert record["inputs"]["roomId"] == narin_room()["roomId"]
