"""CC-14: the Step 3 page's read of what an approval there changes later.

- ``GET /rc4-step3-impact``: 404 while CC-3's switch is off (nothing read); Step 3's own read rule before any read; the
  Direction must exist; ``status``/``changed`` are exactly CC-3's fresh verdict; ``used`` comes from the stored package.
- ``/config``'s ``step3Effects``: only with the Step 3 records page on, only the switches that are on, absent otherwise
  (the answer as before).
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_approvals
from app.api.routes import rc3_step3_records as step3_routes
from app.api.routes import rc4_step3_impact as route
from app.config import get_settings
from app.services import firestore as fs
from app.services import rc3_direction_step3
from app.services import rc4_step3_staleness as staleness

SWITCH = "rc4_step3_staleness_enabled"
USER = SimpleNamespace(uid="owner-1")
EFFECT_SWITCHES = {
    "staleness": "rc4_step3_staleness_enabled",
    "voices": "rc4_record_voices_enabled",
    "videoPlanLook": "rc4_video_plan_look_enabled",
    "labels": "rc4_record_names_enabled",
    "castIntegrity": "rc4_cast_integrity_enabled",
}


@pytest.fixture(autouse=True)
def no_firestore(monkeypatch):
    def refuse():
        raise AssertionError("a Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refuse)


# --- pure ---------------------------------------------------------------------------------------------------------------


def test_used_versions_keeps_only_whole_positive_versions_by_key():
    stored = {"versions": {"chr_b": 2, "chr_a": 3, "bad": "3", "zero": 0, "flag": True, "neg": -1, "float": 2.0}}
    assert route.used_versions(stored) == {"chr_a": 3, "chr_b": 2}
    for nothing in (None, {}, {"versions": None}, {"versions": [1, 2]}, "x"):
        assert route.used_versions(nothing) == {}


def test_used_versions_is_capped():
    assert route.MOST_RECORDS == 500
    stored = {"versions": {f"k{n:04d}": 1 for n in range(route.MOST_RECORDS + 5)}}
    assert len(route.used_versions(stored)) == route.MOST_RECORDS
    assert list(route.used_versions(stored))[-1] == "k0499"
    many = {"status": "changed", "changed": [f"k{n:04d}" for n in range(route.MOST_RECORDS + 5)]}
    assert route.answer(many, None)["changed"] == [f"k{n:04d}" for n in range(500)]


@pytest.mark.parametrize("record, expected", [
    ({"status": "changed", "changed": ["chr_b", "chr_a", "chr_a", 7]}, {"status": "changed", "changed": ["chr_a", "chr_b"]}),
    ({"status": "current", "changed": ["chr_a"]}, {"status": "current", "changed": []}),
    ({"status": "unknown", "changed": ["chr_a"], "reason": "x"}, {"status": "unknown", "changed": []}),
    ({"status": "weird"}, {"status": "unknown", "changed": []}),
    (None, {"status": "unknown", "changed": []}),
    ({"status": "changed", "changed": None}, {"status": "changed", "changed": []}),
])
def test_answer_says_cc3s_verdict_and_names_records_only_when_changed(record, expected):
    assert route.answer(record, {"versions": {"chr_a": 2}}) == {**expected, "used": {"chr_a": 2}}


# --- the route ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def world(monkeypatch):
    state = SimpleNamespace(asked=[], direction={"id": "d1"}, verdict={"status": "changed", "changed": ["chr_narin"]},
                            stored={"versions": {"chr_narin": 2, "chr_eunho": 1}}, stored_fails=False, calls=[])

    async def allowed(project_id, user, *, write):
        state.asked.append(("allowed", project_id, write))
        return f"projects/{project_id}"

    class Runs:
        async def get_direction(self, project_id, run_id, direction_id):
            state.asked.append(("direction", project_id, run_id, direction_id))
            return state.direction

    async def direction_status(runs, project_id, run_id, direction_id, direction_doc, *, fresh=False):
        state.calls.append({"direction": direction_id, "doc": direction_doc, "fresh": fresh})
        return state.verdict

    async def get_package(project_id, run_id, direction_id):
        if state.stored_fails:
            raise RuntimeError("store down")
        return state.stored

    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(step3_routes, "_allowed", allowed)
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: Runs())
    monkeypatch.setattr(staleness, "direction_status", direction_status)
    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package)
    return state


@pytest.mark.asyncio
async def test_off_the_route_is_not_there_and_reads_nothing(world, monkeypatch):
    monkeypatch.setattr(get_settings(), SWITCH, False)
    with pytest.raises(HTTPException) as err:
        await route.step3_impact(USER, "p1", "r1", "d1")
    assert err.value.status_code == 404 and err.value.detail["code"] == "step3_staleness_disabled"
    assert world.asked == [] and world.calls == []


@pytest.mark.asyncio
async def test_the_route_answers_cc3s_fresh_verdict_and_the_versions_used(world):
    assert await route.step3_impact(USER, "p1", "r1", "d1") == {
        "status": "changed", "changed": ["chr_narin"], "used": {"chr_eunho": 1, "chr_narin": 2}}
    assert world.asked == [("allowed", "p1", False), ("direction", "p1", "r1", "d1")]
    assert world.calls == [{"direction": "d1", "doc": {"id": "d1"}, "fresh": True}]


@pytest.mark.asyncio
async def test_steps_own_read_rule_comes_before_any_read(world, monkeypatch):
    async def forbidden(project_id, user, *, write):
        world.asked.append(("allowed", project_id, write))
        raise HTTPException(status_code=403, detail={"code": "forbidden"})

    monkeypatch.setattr(step3_routes, "_allowed", forbidden)
    with pytest.raises(HTTPException) as err:
        await route.step3_impact(USER, "p1", "r1", "d1")
    assert err.value.status_code == 403
    assert world.asked == [("allowed", "p1", False)] and world.calls == []


@pytest.mark.asyncio
async def test_the_real_read_rule_refuses_with_the_records_switch_off(world, monkeypatch):
    monkeypatch.undo()  # the real ``_allowed`` and settings
    monkeypatch.setattr(get_settings(), SWITCH, True)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_enabled", False)
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("read")))
    with pytest.raises(HTTPException) as err:
        await route.step3_impact(USER, "p1", "r1", "d1")
    assert err.value.status_code == 404 and err.value.detail["code"] == "step3_records_disabled"


@pytest.mark.asyncio
async def test_a_missing_direction_is_404(world):
    world.direction = None
    with pytest.raises(HTTPException) as err:
        await route.step3_impact(USER, "p1", "r1", "d1")
    assert err.value.status_code == 404 and err.value.detail["code"] == "direction_not_found"
    assert world.calls == []


@pytest.mark.asyncio
async def test_a_failed_package_read_keeps_the_verdict_without_versions(world, caplog):
    world.stored_fails = True
    with caplog.at_level("WARNING", logger=route.__name__):
        assert await route.step3_impact(USER, "p1", "r1", "d1") == {
            "status": "changed", "changed": ["chr_narin"], "used": {}}
    [entry] = [r for r in caplog.records if r.name == route.__name__]
    assert entry.levelname == "WARNING" and entry.exc_info and entry.exc_info[0] is RuntimeError
    assert entry.getMessage() == "[RC4-IMPACT] the stored package of direction d1 could not be read"


def _http(monkeypatch):
    """The router as mounted: its path, its query rules and its refusal body, over HTTP (no Firestore)."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.api.deps import get_current_user

    app = FastAPI()
    app.include_router(route.router, prefix="/api/v1")
    app.dependency_overrides[get_current_user] = lambda: USER
    return TestClient(app)


def test_over_http_the_path_the_query_rules_and_the_refusal_body(world, monkeypatch):
    client = _http(monkeypatch)
    ok = client.get("/api/v1/rc4-step3-impact", params={"project_id": "p1", "run_id": "r1", "direction_id": "d1"})
    assert ok.status_code == 200 and ok.json()["status"] == "changed"
    assert client.get("/api/v1/rc4-step3-impact/x", params={"project_id": "p1", "run_id": "r1",
                                                            "direction_id": "d1"}).status_code == 404
    assert client.get("/api/v1/rc4-step3-impact", params={"project_id": "p", "run_id": "r1",
                                                          "direction_id": "d1"}).status_code == 200
    for project_id in ("", "p" * 129):
        bad = client.get("/api/v1/rc4-step3-impact", params={"project_id": project_id, "run_id": "r1", "direction_id": "d1"})
        assert bad.status_code == 422
    assert client.get("/api/v1/rc4-step3-impact", params={"project_id": "p" * 128, "run_id": "r1",
                                                          "direction_id": "d1"}).status_code == 200
    world.direction = None
    missing = client.get("/api/v1/rc4-step3-impact", params={"project_id": "p1", "run_id": "r1", "direction_id": "d1"})
    assert missing.status_code == 404
    assert missing.json()["detail"] == {"code": "direction_not_found", "message": "No such direction"}
    monkeypatch.setattr(get_settings(), SWITCH, False)
    off = client.get("/api/v1/rc4-step3-impact", params={"project_id": "p1", "run_id": "r1", "direction_id": "d1"})
    assert off.json()["detail"] == {"code": "step3_staleness_disabled",
                                    "message": "Step 3 staleness is off for this deployment"}


@pytest.mark.asyncio
async def test_unknown_and_current_name_no_record(world):
    world.verdict = {"status": "unknown", "changed": [], "reason": "missing"}
    world.stored = None
    assert await route.step3_impact(USER, "p1", "r1", "d1") == {"status": "unknown", "changed": [], "used": {}}
    world.verdict = {"status": "current", "changed": []}
    world.stored = {"versions": {"chr_narin": 3}}
    assert await route.step3_impact(USER, "p1", "r1", "d1") == {"status": "current", "changed": [], "used": {"chr_narin": 3}}


def test_the_route_is_mounted_behind_the_rc3_gate():
    from app.api import rc3_gate

    assert route.router in rc3_gate.RC3_ROUTERS


def test_ids_are_path_safe():
    """A run or direction ID names a store path segment: no slash or dot can reach it."""
    import inspect

    params = inspect.signature(route.step3_impact).parameters
    for name in ("run_id", "direction_id"):
        pattern = params[name].default.metadata[0].pattern
        assert pattern == route._ID
    import re

    assert re.fullmatch(route._ID, "abc_DEF-123") and not re.fullmatch(route._ID, "a/b") and not re.fullmatch(route._ID, "..")


# --- the page config ----------------------------------------------------------------------------------------------------


def _records(monkeypatch, on=True):
    s = get_settings()
    for name in ("rc3_step3_foundation_enabled", "rc3_step3_records_enabled", "rc3_shot_spec_enabled"):
        monkeypatch.setattr(s, name, on)
    for switch in EFFECT_SWITCHES.values():
        monkeypatch.setattr(s, switch, False)
    return s


@pytest.mark.asyncio
async def test_all_off_the_config_has_no_step3_effects(monkeypatch):
    _records(monkeypatch)
    assert "step3Effects" not in await rc3_approvals.rc3_config(USER)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(EFFECT_SWITCHES))
async def test_each_switch_on_is_said_alone(monkeypatch, name):
    s = _records(monkeypatch)
    monkeypatch.setattr(s, EFFECT_SWITCHES[name], True)
    assert (await rc3_approvals.rc3_config(USER))["step3Effects"] == {name: True}


@pytest.mark.asyncio
async def test_every_switch_on_is_said(monkeypatch):
    s = _records(monkeypatch)
    for switch in EFFECT_SWITCHES.values():
        monkeypatch.setattr(s, switch, True)
    assert (await rc3_approvals.rc3_config(USER))["step3Effects"] == {name: True for name in EFFECT_SWITCHES}


@pytest.mark.asyncio
@pytest.mark.parametrize("off", ["rc3_step3_foundation_enabled", "rc3_step3_records_enabled"])
async def test_without_the_records_page_nothing_is_said(monkeypatch, off):
    s = _records(monkeypatch)
    for switch in EFFECT_SWITCHES.values():
        monkeypatch.setattr(s, switch, True)
    monkeypatch.setattr(s, off, False)
    assert "step3Effects" not in await rc3_approvals.rc3_config(USER)


def test_the_effects_helper_answers_an_empty_dict_with_the_records_page_off(monkeypatch):
    s = _records(monkeypatch, on=False)
    for switch in EFFECT_SWITCHES.values():
        monkeypatch.setattr(s, switch, True)
    assert rc3_approvals._step3_effects(s) == {}
    s = _records(monkeypatch)
    assert rc3_approvals._step3_effects(s) == {}


@pytest.mark.asyncio
async def test_review_m3_cast_integrity_is_said_only_with_the_shot_spec(monkeypatch):
    s = _records(monkeypatch)
    monkeypatch.setattr(s, "rc4_cast_integrity_enabled", True)
    monkeypatch.setattr(s, "rc4_record_voices_enabled", True)
    monkeypatch.setattr(s, "rc3_shot_spec_enabled", False)
    assert (await rc3_approvals.rc3_config(USER))["step3Effects"] == {"voices": True}
    monkeypatch.setattr(s, "rc4_record_voices_enabled", False)
    assert "step3Effects" not in await rc3_approvals.rc3_config(USER)
