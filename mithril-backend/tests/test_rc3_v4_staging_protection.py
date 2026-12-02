"""RC4 SA-P4 P4-C-7b-1: the protections that exist before any v4 direction can be produced.

B1: ``rc3_constrained_staging_v4_enabled``, off by default and in no quality profile. B2: a Settings check, after the
profile is applied, refuses it unless the workflow contract, the scene graph, constrained staging and the v2 readers
are all on (spec F7). B8: a v4 direction (one carrying a ``stateValidationSummary``) is never edited or reset, refused
with 409 at the route and again inside the edit transaction."""

import copy

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.config import V4_STAGING_PREREQUISITES, Settings
from app.core import rc3_profiles
from app.services.firestore import V4_NOT_EDITABLE_MESSAGE, Rc3DirectionEditRefused
from tests.test_rc3_direction_route import USER, _apply, _edit_request, dir_service, edit_env, route  # noqa: F401

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

ALL_ON = {name: True for name in V4_STAGING_PREREQUISITES}
SUMMARY = {"status": "accepted", "reviewScenes": [], "unstagedScenes": [], "rejectedRepairs": [], "staleAnswers": []}


# --- B1, B2: the setting and the startup check -----------------------------------------------------------------------


def test_the_setting_is_off_by_default_and_in_no_profile():
    assert Settings().rc3_constrained_staging_v4_enabled is False
    assert not any("rc3_constrained_staging_v4_enabled" in profile for profile in rc3_profiles.PROFILES.values())
    assert V4_STAGING_PREREQUISITES == ("rc3_workflow_contract_enabled", "rc3_scene_graph_enabled",
                                        "rc3_constrained_staging_enabled", "rc3_state_v2_readers_enabled")


def test_v4_with_every_prerequisite_is_accepted():
    s = Settings(rc3_constrained_staging_v4_enabled=True, **ALL_ON)
    assert s.rc3_constrained_staging_v4_enabled and all(getattr(s, name) for name in V4_STAGING_PREREQUISITES)


@pytest.mark.parametrize("missing", V4_STAGING_PREREQUISITES)
def test_v4_without_any_one_prerequisite_is_refused_at_startup(missing):
    with pytest.raises(ValidationError, match=missing):
        Settings(rc3_constrained_staging_v4_enabled=True, **{**ALL_ON, missing: False})


def test_v4_with_nothing_else_names_every_missing_prerequisite():
    with pytest.raises(ValidationError) as refused:
        Settings(rc3_constrained_staging_v4_enabled=True)
    assert all(name in str(refused.value) for name in V4_STAGING_PREREQUISITES)


def test_without_v4_nothing_is_required():
    assert Settings(**{name: False for name in V4_STAGING_PREREQUISITES}).rc3_constrained_staging_v4_enabled is False


def test_the_check_runs_after_the_profile_so_its_switches_count():
    explicit = {"rc3_constrained_staging_enabled": True, "rc3_state_v2_readers_enabled": True}
    s = Settings(rc3_quality_profile="rc3.v4", rc3_constrained_staging_v4_enabled=True, **explicit)
    assert s.rc3_workflow_contract_enabled and s.rc3_scene_graph_enabled  # from the profile
    with pytest.raises(ValidationError, match="rc3_workflow_contract_enabled"):
        Settings(rc3_quality_profile="rc3.v4", rc3_constrained_staging_v4_enabled=True,
                 rc3_workflow_contract_enabled=False, **explicit)
    with pytest.raises(ValidationError, match="rc3_scene_graph_enabled"):
        Settings(rc3_quality_profile="legacy", rc3_constrained_staging_v4_enabled=True,
                 rc3_workflow_contract_enabled=True, **explicit)


def test_the_environment_alone_cannot_turn_v4_on_without_its_prerequisites(monkeypatch):
    monkeypatch.setenv("RC3_CONSTRAINED_STAGING_V4_ENABLED", "true")
    with pytest.raises(ValidationError, match="rc3_constrained_staging_v4_enabled"):
        Settings()
    for name in V4_STAGING_PREREQUISITES:
        monkeypatch.setenv(name.upper(), "true")
    assert Settings().rc3_constrained_staging_v4_enabled is True


# --- B8: a v4 direction is never edited or reset ---------------------------------------------------------------------


@pytest.mark.parametrize("contract", [False, True], ids=["contract-off", "contract-on"])
@pytest.mark.parametrize("change", [dict(fields={"purpose": "new purpose"}), dict(reset="all", shot_id=None),
                                    dict(reset="shot", fields=None)], ids=["edit", "reset-all", "reset-shot"])
@pytest.mark.asyncio
async def test_the_route_refuses_an_edit_or_reset_of_a_v4_direction_with_409(edit_env, monkeypatch, contract, change):  # noqa: F811
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", contract)
    edit_env.doc["stateValidationSummary"] = copy.deepcopy(SUMMARY)
    with pytest.raises(HTTPException) as refused:
        await route.edit_rc3_direction(_edit_request(edit_env, **change), USER)
    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == "direction_not_editable"
    assert refused.value.detail["message"] == V4_NOT_EDITABLE_MESSAGE
    assert edit_env.calls == []  # nothing reached the transaction


@pytest.mark.asyncio
async def test_the_route_still_edits_a_direction_without_a_summary(edit_env):  # noqa: F811
    response = await route.edit_rc3_direction(_edit_request(edit_env), USER)
    assert response.edits_appended == 1 and len(edit_env.calls) == 1


@pytest.mark.parametrize("summary", [SUMMARY, {**SUMMARY, "status": "review", "reviewScenes": ["S03"]}, {}])
@pytest.mark.asyncio
async def test_the_transaction_refuses_a_v4_direction_whatever_the_route_saw(dir_service, summary):  # noqa: F811
    dir_service.ref.data["stateValidationSummary"] = copy.deepcopy(summary)
    before = copy.deepcopy(dir_service.ref.data)
    with pytest.raises(Rc3DirectionEditRefused) as refused:
        await _apply(dir_service)
    assert refused.value.reason == "direction_not_editable" and str(refused.value) == V4_NOT_EDITABLE_MESSAGE
    assert dir_service.ref.data == before  # nothing written


@pytest.mark.asyncio
async def test_the_transaction_still_edits_a_direction_without_a_summary(dir_service):  # noqa: F811
    assert await _apply(dir_service) == 1 and dir_service.ref.data["directionDigest"] == "d1"
