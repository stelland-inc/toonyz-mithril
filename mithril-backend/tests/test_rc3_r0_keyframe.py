"""R0 of the room audit (owner 2026-11-19: "Approve all, build R0"): the keyframe records what it used, and refuses
what its guards forbid before anything is paid.

Offline and $0: the image model is a double; nothing reaches a provider.
"""

import pytest

from app.core import rc3_reference_budget
from app.services import rc3_places as places
from app.workers.handlers import rc3_frame_generation as handler
from tests.test_rc3_frame_handler import env  # noqa: F401  (fixture)
from tests.test_rc3_places import (
    RECORD,
    SOURCES,
    PlaceRuns,
    no_people_calls,  # noqa: F401  (fixture)
    spec,
)


@pytest.fixture(autouse=True)
def _no_scene_text(monkeypatch):
    """Scene text runs on every frame (always on since intent/1080-rc3-switches-are-too-many-to-set); these scripts have
    scenes without beats, which it reads. Nothing here is about written text."""
    async def none(*args, **kwargs):
        return {}

    monkeypatch.setattr(handler, "shot_scene_text", none)


def _set(monkeypatch, **switches):
    for name, value in switches.items():
        monkeypatch.setattr(handler.settings, name, value)


def _staged(state, stale: bool):
    state.runs.direction.update(
        direction={"shots": [{"shot_id": "SH1", "scene_id": "S1", "asset_ids": ["CHAR:P1", "BG:L1"]}]},
        sceneGraphs={"S1": {"graph": {"scene": {"scene_id": "S1"}, "shots": []}}},
        directionDigest="d2" if stale else "d1", sceneGraphDigest="d1",
    )


def _bound(state, frame_ids):
    state.runs.run["script"] = {"scenes": [{"scene_id": "S1", "location_ref": "L1"}]}
    state.runs.direction.update(
        direction={"shots": [{"shot_id": "SH1", "scene_id": "S1", "asset_ids": ["CHAR:P1", "BG:L1"]}]},
        assets=[{"asset_id": "BG:L1", "entity_ref": "L1", "kind": "background"},
                {"asset_id": "CHAR:P1", "entity_ref": "P1", "kind": "character"}],
    )
    state.runs.storyboard["storyboard"]["frames"][0]["asset_ids"] = frame_ids


@pytest.mark.asyncio
async def test_a_keyframe_records_its_configuration_and_what_it_used(env):  # noqa: F811
    env.runs.storyboard["envConfig"] = {"digest": "sha256:not-this-one"}
    await handler.process_rc3_frame("frame-1")
    frame = env.runs.frame
    assert frame["status"] == "done"
    assert frame["runConfig"]["process"] == "job" and frame["runConfig"]["sameAsStage"] is False
    trace = frame["envTrace"]
    assert trace["schema"] == 1 and trace["staging"]["status"] == "off" and trace["room"]["read"] is False
    refs = trace["references"]
    assert refs["applied"] is False and refs["max"] == 10 and refs["omitted"] == []
    assert [(r["assetId"], r["kind"], r["tier"], r["role"]) for r in refs["sent"]] == [
        ("CHAR:P1", "sheet", "mandatory", "sheet"), ("BG:L1", "background", "mandatory", "background")]
    (background,) = trace["backgrounds"]
    assert background["assetId"] == "BG:L1" and background["picture"]["source"] == "direction_pin"
    assert trace["warnings"] == []


@pytest.mark.asyncio
async def test_a_redraw_keeps_the_earlier_draw_s_trace_in_history(env):  # noqa: F811
    env.runs.frame.update(imageKey="old-key", imageUrl="https://cdn/old.png", envTrace={"schema": 1, "old": True},
                          runConfig={"digest": "old"})
    await handler.process_rc3_frame("frame-1")
    entry = env.runs.frame["history"][-1]
    assert entry["envTrace"] == {"schema": 1, "old": True} and entry["runConfig"] == {"digest": "old"}


@pytest.mark.asyncio
async def test_mandatory_references_that_do_not_fit_fail_before_anything_is_paid(env, monkeypatch):  # noqa: F811
    _set(monkeypatch, rc3_reference_integrity_enabled=True)
    monkeypatch.setattr(handler, "_provider_max", lambda: 1)
    await handler.process_rc3_frame("frame-1")
    assert env.provider.requests == []
    assert env.queue.failures and rc3_reference_budget.REFERENCE_BUDGET_EXCEEDED in env.queue.failures[-1][1]


@pytest.mark.asyncio
async def test_with_integrity_off_the_budget_is_only_measured(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler, "_provider_max", lambda: 1)
    await handler.process_rc3_frame("frame-1")
    assert len(env.provider.requests) == 1
    assert env.runs.frame["envTrace"]["references"]["applied"] is False


@pytest.mark.asyncio
async def test_a_stale_staging_is_refused_with_the_guard_and_recorded_without_it(env, monkeypatch):  # noqa: F811
    _staged(env, stale=True)
    _set(monkeypatch, rc3_scene_graph_enabled=True, rc3_staging_guard_enabled=True)
    await handler.process_rc3_frame("frame-1")
    assert env.provider.requests == [] and "STAGING_STALE" in env.queue.failures[-1][1]

    env.queue.failures.clear()
    _set(monkeypatch, rc3_staging_guard_enabled=False)
    await handler.process_rc3_frame("frame-1")
    staging = env.runs.frame["envTrace"]["staging"]
    assert len(env.provider.requests) == 1 and env.queue.failures == []
    assert staging == {"status": "dropped", "reason": "stale_graph", "expectedDigest": "d2", "actualDigest": "d1",
                       "sceneId": "S1"}
    assert "STAGING_NOT_SENT" in env.runs.frame["envTrace"]["warnings"]


@pytest.mark.asyncio
async def test_an_overridden_stale_staging_is_drawn(env, monkeypatch):  # noqa: F811
    _staged(env, stale=True)
    env.runs.direction["approval"] = {"directionDigest": "d2",
                                      "override": {"reason": "positions are fine", "codes": ["STAGING_STALE"]}}
    _set(monkeypatch, rc3_scene_graph_enabled=True, rc3_staging_guard_enabled=True)
    await handler.process_rc3_frame("frame-1")
    assert len(env.provider.requests) == 1


@pytest.mark.asyncio
async def test_a_frame_without_its_scene_background_is_refused_with_the_check(env, monkeypatch):  # noqa: F811
    _bound(env, ["CHAR:P1"])
    _set(monkeypatch, rc3_background_binding_check_enabled=True)
    await handler.process_rc3_frame("frame-1")
    assert env.provider.requests == [] and "FRAME_BACKGROUND_MISSING" in env.queue.failures[-1][1]

    env.queue.failures.clear()
    _set(monkeypatch, rc3_background_binding_check_enabled=False)
    await handler.process_rc3_frame("frame-1")
    binding = env.runs.frame["envTrace"]["binding"]
    assert len(env.provider.requests) == 1
    assert binding == {"place": "L1", "expected": "BG:L1", "found": [], "status": "missing",
                       "code": "BACKGROUND_MISSING"}


@pytest.mark.asyncio
async def test_a_bound_frame_records_its_binding(env, monkeypatch):  # noqa: F811
    _bound(env, ["CHAR:P1", "BG:L1"])
    _set(monkeypatch, rc3_background_binding_check_enabled=True)
    await handler.process_rc3_frame("frame-1")
    assert env.runs.frame["envTrace"]["binding"]["status"] == "ok" and len(env.provider.requests) == 1


# --- the picture choice (place sets) ----------------------------------------------------------------------------------


def _angles(desk_people=None, desk_base=None):
    desk = {"angle": "view:desk", "rc3View": True, "description": "desk corner", "imageRef": "https://cdn/desk.png",
            "faces": "left", **({"peopleCheck": desk_people} if desk_people else {}),
            **({"baseImageRef": desk_base} if desk_base else {})}
    return [{"angle": "medium", "imageRef": "https://cdn/master.png"}, desk]


@pytest.mark.asyncio
async def test_a_stale_plate_is_skipped_with_integrity_and_recorded_either_way(no_people_calls):  # noqa: F811
    angles = _angles(desk_base="https://cdn/older-master.png")
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, angles), None, "p", SOURCES, spec())
    assert out["BG:L1"]["imageRef"] == "https://cdn/desk.png" and choice["BG:L1"]["stalePlates"] == ["desk"]
    assert choice["BG:L1"]["staleSent"] is True
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, angles), None, "p", SOURCES, spec(), integrity=True)
    assert out["BG:L1"]["imageRef"] != "https://cdn/desk.png" and choice["BG:L1"]["stalePlates"] == ["desk"]
    assert "staleSent" not in choice["BG:L1"]


@pytest.mark.asyncio
async def test_a_state_sheet_is_never_replaced_by_a_plate(no_people_calls):  # noqa: F811
    sources = {**SOURCES, "BG:L1": {**SOURCES["BG:L1"], "imageRef": "https://cdn/burnt.png", "stateKey": "burnt"}}
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, _angles()), None, "p", sources, spec(),
                                                integrity=True, locked=frozenset({"BG:L1"}))
    assert out["BG:L1"]["imageRef"] == "https://cdn/burnt.png" and choice["BG:L1"]["reason"] == "state_sheet"


@pytest.mark.asyncio
async def test_a_picture_with_people_falls_back_to_the_same_background_s_master(monkeypatch):
    calls = []

    async def people_check(runs, job, project_id, image_ref, image=None, *, check_now=True, record=None):
        calls.append((image_ref, check_now))
        return {"status": "fail" if "desk" in image_ref else "pass"}

    monkeypatch.setattr(places, "people_check", people_check)
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, _angles()), None, "p", SOURCES, spec(),
                                                integrity=True)
    assert out["BG:L1"]["imageRef"] == "https://cdn/master.png"
    assert choice["BG:L1"]["fallback"] == {"from": "desk", "reason": "people_check_failed"}
    assert choice["BG:L1"]["people"] == "pass" and choice["BG:L1"]["reason"] == "people_fallback"
    assert calls == [("https://cdn/desk.png", True), ("https://cdn/master.png", False)]  # the master: cache only
    # integrity off: the failed picture is still sent, and only recorded
    calls.clear()
    out, choice, _ = await places.place_sources(PlaceRuns(RECORD, _angles()), None, "p", SOURCES, spec())
    assert out["BG:L1"]["imageRef"] == "https://cdn/desk.png" and choice["BG:L1"]["people"] == "fail"
    assert "fallback" not in choice["BG:L1"] and calls == [("https://cdn/desk.png", True)]


# --- golden: a room keyframe's whole trace ------------------------------------------------------------------------------

GOLDEN_ROOM_TRACE = {
    "schema": 1,
    "staging": {"status": "sent", "reason": None, "expectedDigest": "dd", "actualDigest": "dd", "sceneId": None},
    "room": {"read": True, "readBy": "camera_shadow", "envId": "env1", "roomId": "room1", "layoutVersion": 3,
             "approval": "approved"},
    "backgrounds": [{"assetId": "BG:L1", "backgroundDocId": "b1", "place": "L1", "sceneLocationRef": None,
                     "placeRecord": {"version": None, "updatedBy": None, "readFromCurrent": None},
                     "picture": {"source": "direction_pin", "view": "medium", "imageRef": "https://cdn/a.png",
                                 "peopleCheck": "pass", "stale": False, "skippedStale": [], "replaced": []}}],
    "set": {"kind": "placed", "recordAssetId": "BG:L1", "recordVersion": None},
    "binding": {"place": None, "expected": None, "found": [], "status": "no_sheet", "code": None},
    "references": {"provider": None, "max": 10, "anchors": 0, "budget": 10, "applied": False, "omitted": [],
                   "sent": [{"slot": 0, "assetId": "CHAR:P1", "kind": "sheet", "tier": "mandatory", "role": "sheet",
                             "imageRef": "https://cdn/p1.png"},
                            {"slot": 1, "assetId": "BG:L1", "kind": "background", "tier": "mandatory",
                             "role": "background", "imageRef": "https://cdn/a.png"}]},
    "warnings": [],
}


@pytest.mark.asyncio
async def test_golden_a_placed_room_keyframe_s_whole_trace(env, monkeypatch):  # noqa: F811
    from tests.test_rc3_room_rules_w1 import _keyframe_env

    async def people(*a, **k):
        return {"status": "pass"}

    monkeypatch.setattr(places, "people_check", people)
    # the image model's name is a context value another test may have set; this double draws with none
    monkeypatch.setattr(handler, "IMAGE_MODEL_USED", type("NoModel", (), {"get": lambda self: None})())
    _keyframe_env(env, monkeypatch, {"status": "solved", "shotState": {"walls": {"faced": "N"}},
                                     "inputs": {"envId": "env1", "roomId": "room1", "layoutVersion": 3,
                                                "roomApproval": "approved"}})
    await handler.process_rc3_frame("frame-1")
    assert env.runs.frame["envTrace"] == GOLDEN_ROOM_TRACE
