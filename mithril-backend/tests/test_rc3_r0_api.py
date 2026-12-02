"""R0 of the room audit (owner 2026-11-19: "Approve all, build R0"): clips, the direction edit, the frame job's
refusals, the storyboard's background repair, and the configuration stamped on stage docs.

Offline and $0: Seedance is a double; nothing reaches a provider or Firestore.
"""

import copy

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_direction_jobs as direction_route
from app.api.routes import rc3_storyboard_jobs as storyboard_route
from app.core import rc3_direction
from app.models.job import Rc3StoryboardBindingRequest
from app.services import firestore as fs
from app.workers.handlers import rc3_clip_generation as clip_handler
from tests import rc3_sheet_pin_support as pin_support
from tests.test_rc3_clip_handler import PLAN, FakeSeedance, env  # noqa: F401  (fixture)
from tests.test_rc3_direction_route import USER, _edit_request, edit_env  # noqa: F401  (fixture)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

# --- the clip ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_clip_records_its_configuration_and_the_images_seedance_gets(env):  # noqa: F811
    env.runs.plan["envConfig"] = {"digest": "sha256:stage"}
    await clip_handler.process_rc3_clip("clip-SH1")
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["runConfig"]["process"] == "job"
    trace = clip["envTrace"]
    assert trace["schema"] == 1 and trace["staging"]["status"] == "off" and trace["frameMode"] is None
    refs = trace["references"]
    assert refs["provider"] == "seedance" and refs["max"] == 9 and refs["omitted"] == []
    assert [(r.get("assetId"), r["role"]) for r in refs["sent"]] == [
        (None, "start"), ("CHAR:P1", "reference_image"), ("BG:L1", "reference_image")]


def _stale(state):
    state.runs.direction.update(direction={"shots": [{"shot_id": "SH1", "scene_id": "S1"}]},
                              sceneGraphs={"S1": {"graph": {"scene": {}}}},
                              directionDigest="d2", sceneGraphDigest="d1")


@pytest.mark.asyncio
async def test_a_clip_whose_staging_was_dropped_stops_before_seedance_with_the_guard(env, monkeypatch):  # noqa: F811
    _stale(env)
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_staging_guard_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert all(not s.submits for s in FakeSeedance.instances)
    assert env.runs.clips["SH1"]["status"] == "failed" and env.queue.failures[-1][0] == "invalid_request"


@pytest.mark.asyncio
async def test_without_the_guard_the_clip_renders_and_says_its_staging_was_dropped(env, monkeypatch):  # noqa: F811
    _stale(env)
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    staging = env.runs.clips["SH1"]["envTrace"]["staging"]
    assert env.runs.clips["SH1"]["status"] == "done"
    assert (staging["status"], staging["reason"]) == ("dropped", "stale_graph")


@pytest.mark.asyncio
async def test_a_clip_without_its_scene_background_stops_with_the_check(env, monkeypatch):  # noqa: F811
    env.runs.run["script"] = {"scenes": [{"scene_id": "S1", "location_ref": "L1"}]}
    env.runs.direction.update(direction={"shots": [{"shot_id": "SH1", "scene_id": "S1"}]},
                              assets=[{"asset_id": "BG:L1", "entity_ref": "L1", "kind": "background"}])
    env.runs.plan["plan"] = copy.deepcopy(PLAN)
    env.runs.plan["plan"]["jobs"][0]["reference_ids"] = ["CHAR:P1"]
    monkeypatch.setattr(clip_handler.settings, "rc3_background_binding_check_enabled", True)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert all(not s.submits for s in FakeSeedance.instances)
    assert env.runs.clips["SH1"]["status"] == "failed" and env.queue.failures[-1][0] == "invalid_request"
    assert clip_handler._job_error_code("SHOT_BACKGROUND_MISSING") == "invalid_request"
    assert clip_handler._job_error_code("STAGING_STALE") == "invalid_request"


# --- the direction edit -----------------------------------------------------------------------------------------------


def _staged(edit_env):  # noqa: F811
    edit_env.doc.update(sceneGraphs={"S1": {"graph": {}}}, sceneGraphDigest=edit_env.doc["directionDigest"])


@pytest.mark.asyncio
async def test_an_edit_of_staged_shots_carries_stale_staging_with_the_guard(edit_env, monkeypatch):  # noqa: F811
    _staged(edit_env)
    staged = edit_env.doc["sceneGraphDigest"]
    monkeypatch.setattr(direction_route.get_settings(), "rc3_staging_guard_enabled", True)
    await direction_route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert edit_env.kwargs["check_errors"] == ["STAGING_STALE"]
    assert edit_env.kwargs["staging_stale"]["actualDigest"] == staged
    assert edit_env.kwargs["staging_stale"]["expectedDigest"] != staged


@pytest.mark.asyncio
async def test_without_the_guard_the_stale_staging_is_only_recorded(edit_env):  # noqa: F811
    _staged(edit_env)
    await direction_route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert "check_errors" not in edit_env.kwargs and edit_env.kwargs["staging_stale"]["since"]


@pytest.mark.asyncio
async def test_stale_staging_alone_never_makes_a_direction_uneditable(edit_env, monkeypatch):  # noqa: F811
    _staged(edit_env)
    edit_env.doc["checkErrors"] = ["STAGING_STALE"]
    monkeypatch.setattr(direction_route.get_settings(), "rc3_staging_guard_enabled", True)
    await direction_route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert edit_env.kwargs["check_errors"] == ["STAGING_STALE"]
    edit_env.doc["checkErrors"] = ["UNKNOWN_ASSET"]
    with pytest.raises(HTTPException) as exc:
        await direction_route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert exc.value.detail["code"] == "direction_not_editable"


@pytest.mark.asyncio
async def test_an_unstaged_direction_edit_records_no_staging_and_still_records_its_binding(edit_env):  # noqa: F811
    await direction_route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert "staging_stale" not in edit_env.kwargs and "check_errors" not in edit_env.kwargs
    # the fixture's places have no background sheet: recorded (D8), never an error
    assert {d["code"] for d in edit_env.kwargs["binding_details"]} == {"PLACE_WITHOUT_BACKGROUND"}


def test_the_direction_check_adds_binding_errors_only_with_the_switch(monkeypatch):
    monkeypatch.setattr(rc3_direction.contracts, "check_direction", lambda d, s, ids: [])
    direction = {"shots": [{"shot_id": "SH1", "scene_id": "S1", "asset_ids": ["CHAR:A"]}]}
    script = {"scenes": [{"scene_id": "S1", "location_ref": "L1"}]}
    assets = [{"asset_id": "BG:L1", "entity_ref": "L1", "kind": "background"}]
    assert rc3_direction.run_check_direction(direction, script, assets) == []
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc3_background_binding_check_enabled", True)
    assert rc3_direction.run_check_direction(direction, script, assets) == ["SHOT_BACKGROUND_MISSING"]


# --- the frame job's refusals -----------------------------------------------------------------------------------------

RUN = {"script": {"scenes": [{"scene_id": "S1", "location_ref": "L1"}]}}


def _direction(**fields):
    return {"direction": {"shots": [{"shot_id": "SH1", "scene_id": "S1"}]}, "directionDigest": "d1",
            "assets": [{"asset_id": "BG:L1", "entity_ref": "L1", "kind": "background"}], **fields}


def _storyboard(ids, **fields):
    return {"storyboard": {"frames": [{"shot_id": "SH1", "asset_ids": ids}]}, **fields}


def test_a_draw_that_would_lose_its_staging_is_refused_unless_overridden(monkeypatch):
    monkeypatch.setattr(fs.settings, "rc3_scene_graph_enabled", True)
    stale = _direction(sceneGraphDigest="d0")
    fs._refuse_unsafe_draw(RUN, stale, _storyboard(["BG:L1"]), "SH1")  # guard off: nothing refused
    monkeypatch.setattr(fs.settings, "rc3_staging_guard_enabled", True)
    with pytest.raises(fs.Rc3StoryboardRefused) as exc:
        fs._refuse_unsafe_draw(RUN, stale, _storyboard(["BG:L1"]), "SH1")
    assert exc.value.reason == "staging_stale"
    overridden = {**stale, "approval": {"directionDigest": "d1",
                                        "override": {"reason": "ok as it is", "codes": ["STAGING_STALE"]}}}
    fs._refuse_unsafe_draw(RUN, overridden, _storyboard(["BG:L1"]), "SH1")
    fs._refuse_unsafe_draw(RUN, _direction(sceneGraphDigest="d1"), _storyboard(["BG:L1"]), "SH1")


def test_a_draw_without_its_scene_background_is_refused_unless_marked(monkeypatch):
    fs._refuse_unsafe_draw(RUN, _direction(), _storyboard([]), "SH1")  # check off: nothing refused
    monkeypatch.setattr(fs.settings, "rc3_background_binding_check_enabled", True)
    with pytest.raises(fs.Rc3StoryboardRefused) as exc:
        fs._refuse_unsafe_draw(RUN, _direction(), _storyboard([]), "SH1")
    assert exc.value.reason == "background_binding"
    marked = _storyboard([], bindingExceptions={"SH1": {"kind": "no_background", "reason": "a black card"}})
    fs._refuse_unsafe_draw(RUN, _direction(), marked, "SH1")
    fs._refuse_unsafe_draw(RUN, _direction(), _storyboard(["BG:L1"]), "SH1")


# --- the storyboard's background repair -------------------------------------------------------------------------------


class _BindingService:
    def __init__(self, frame_ids, check_errors, frame=None):
        frame_doc = {"shot_id": "SH1", "asset_ids": frame_ids, "start_state": "s", "visual_instruction": "v"}
        self.run = {"script": RUN["script"], "views": {"scriptDigest": "s0"}}
        self.direction = {**_direction(), "scriptDigest": "s0"}
        self.direction["assets"] = [*self.direction["assets"],
                                    {"asset_id": "CHAR:A", "entity_ref": "A", "kind": "character"}]
        self.doc = {"status": "ready", "storyboard": {"frames": [frame_doc]}, "storyboardDigest": "b0",
                    "directionDigest": "d1", "checkErrors": check_errors, "providerProfile": {"reference_limit": 10}}
        self.frame = frame or {}
        self.calls = []

    async def get_run(self, *ids):
        return self.run

    async def get_direction(self, *ids):
        return self.direction

    async def get_storyboard(self, *ids):
        return self.doc

    async def get_frame(self, *ids):
        return self.frame

    async def apply_storyboard_edit(self, *args, **kwargs):
        # (project, run, direction, storyboard, base digest, new storyboard, new digest, records, editor, reason)
        self.calls.append((args, kwargs))
        return len(args[7])


def _binding_request(action="use_scene_background", reason=None):
    return Rc3StoryboardBindingRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="b",
                                       base_digest="b0", shot_id="SH1", action=action, reason=reason,
                                       editor={"id": "u1", "name": "PD"})


@pytest.fixture
def binding_env(monkeypatch):
    async def no_changes(service, project_id, direction):
        return []

    monkeypatch.setattr(storyboard_route, "changed_sheets", no_changes)
    monkeypatch.setattr("app.core.rc3_script.validate", lambda kind, payload: [])
    monkeypatch.setattr("app.core.rc3_script.direction_is_current", lambda run, direction: True)
    monkeypatch.setattr(fs.settings, "rc3_background_binding_check_enabled", True)

    def install(service):
        monkeypatch.setattr(storyboard_route, "get_rc3_run_service", lambda: service)
        return service

    return install


@pytest.mark.asyncio
async def test_the_repair_writes_the_scene_background_and_clears_the_error(binding_env):
    service = binding_env(_BindingService(["CHAR:A"], ["FRAME_BACKGROUND_MISSING"]))
    response = await storyboard_route.bind_rc3_storyboard_background(_binding_request(), USER)
    (args, kwargs), = service.calls
    assert args[5]["frames"][0]["asset_ids"] == ["CHAR:A", "BG:L1"]
    assert kwargs["binding"]["checkErrors"] == [] and kwargs["binding"]["bindingExceptions"] == {}
    assert response.edits_appended == 1 and response.storyboard_digest == args[6]
    assert args[7] == [{"kind": "binding", "shotId": "SH1", "field": "asset_ids", "action": "use_scene_background",
                        "before": ["CHAR:A"], "after": ["CHAR:A", "BG:L1"]}]


@pytest.mark.asyncio
async def test_marking_no_background_records_the_reason(binding_env):
    service = binding_env(_BindingService(["CHAR:A"], ["FRAME_BACKGROUND_MISSING"]))
    await storyboard_route.bind_rc3_storyboard_background(
        _binding_request("mark_no_background", "a black title card"), USER)
    (_args, kwargs), = service.calls
    assert kwargs["binding"]["checkErrors"] == []
    assert kwargs["binding"]["bindingExceptions"]["SH1"]["reason"] == "a black title card"


@pytest.mark.asyncio
@pytest.mark.parametrize("errors,frame,code", [
    (["FRAME_COVERAGE_OR_ORDER"], None, "storyboard_not_editable"),  # another error: not a binding repair
    (["FRAME_BACKGROUND_MISSING"], {"imageKey": "k", "approval": {"imageKey": "k"}}, "frame_approved"),
])
async def test_a_repair_is_refused_where_it_does_not_belong(binding_env, errors, frame, code):
    binding_env(_BindingService(["CHAR:A"], errors, frame))
    with pytest.raises(HTTPException) as exc:
        await storyboard_route.bind_rc3_storyboard_background(_binding_request(), USER)
    assert exc.value.detail["code"] == code


@pytest.mark.asyncio
@pytest.mark.parametrize(("fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_the_repair_with_the_image_pin_enforced(monkeypatch, fields, address, refused):
    """S3-007: the background repair runs the real sheet check (not the ``binding_env`` stand-in)."""
    monkeypatch.setattr("app.core.rc3_script.validate", lambda kind, payload: [])
    monkeypatch.setattr("app.core.rc3_script.direction_is_current", lambda run, direction: True)
    monkeypatch.setattr(fs.settings, "rc3_background_binding_check_enabled", True)
    pin_support.enforce(monkeypatch)
    service = _BindingService(["CHAR:A"], ["FRAME_BACKGROUND_MISSING"])
    service.direction.update(pin_support.pin(fields))
    pin_support.image_docs(service, address)
    monkeypatch.setattr(storyboard_route, "get_rc3_run_service", lambda: service)
    if refused:
        with pytest.raises(HTTPException) as exc:
            await storyboard_route.bind_rc3_storyboard_background(_binding_request(), USER)
        assert exc.value.status_code == 409 and exc.value.detail["code"] == "sheets_changed"
        assert service.calls == []
    else:
        response = await storyboard_route.bind_rc3_storyboard_background(_binding_request(), USER)
        assert response.edits_appended == 1 and len(service.calls) == 1


# --- the configuration stamped on stage docs ---------------------------------------------------------------------------


def test_a_new_stage_doc_gets_its_configuration_once():
    stamped = fs._with_profile({"status": "running"})
    assert stamped["qualityProfile"]["name"] and stamped["envConfig"]["schema"] == 1
    assert stamped["envConfig"]["process"] == "creator" and stamped["envConfig"]["digest"].startswith("sha256:")
    assert fs._with_profile(stamped) is stamped  # stamped once
