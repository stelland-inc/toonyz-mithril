"""RC4 SA-P4 P4-C-6 (owner decisions QPC6-1 to QPC6-7): the direction worker on a stamped scene state it cannot read.

A derived field whose verified state cannot be read (``StampedGraphError``) is left out, never stored empty; the
direction keeps its paid staging, goes to ``review`` with one blocking ``state_unavailable:<field>`` check error per
field, and the job completes. The ledger checks (main and shadow) never turn such a failure into ``[]``. Any other
stamped failure that reaches the job fails it with ``state_unavailable``; every other error behaves as before. The
reader's detail goes to the ERROR log only. Stamped graphs reach the worker through a stubbed staging pass here, as
the staging integration (P4-C-7) will produce them."""

import copy
import json
import logging

import pytest

from app.config import get_settings
from app.core import (
    rc3_ledger,
    rc3_review,
    rc3_sound_plan,
    rc3_state_refs,
    rc3_workflow,
    story_abilities,
    story_checks,
    story_identity,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.models.job import JobStatus
from app.runtime.errors import STATE_UNAVAILABLE
from app.workers.handlers import rc3_direction_generation as handler
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401 - env is a fixture
from tests.test_rc3_direction_route import _refusal, edit_env  # noqa: F401 - edit_env is a fixture
from tests.test_rc3_state_v2_episode_carry import _doc, _ref
from tests.test_rc3_state_v2_readers_b2 import _passthrough
from tests.test_rc4_p4f_closure import FACT, PROFILES

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

FIELDS = ("shotStates", "worldChecks", "identityStates", "abilityUses", "abilityChecks", "soundPlan")
LEDGER = ("ledgerConflicts", "ledgerConflictsShadow")
APART = ("sceneTimelines", "timelineChecks", "relationshipChecks")  # they read no verified state
SYSTEMIC = ["missing reader", "unknown state model", "malformed entry", "incomplete reader context",
            "unknown release"]
UNWALKED = ["ENGINE_ERROR S03", "ROOM_UNAVAILABLE S03"]
APPROVER = {"id": "u1", "name": "PD"}
REASON = "approved anyway for the test"


@pytest.fixture
def registry(monkeypatch):
    """An empty v2 registry for this test; ``registry()`` registers every reader (as the worker-startup hook would)."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    return lambda: v2.register_readers()


def _stamped(case: str, monkeypatch) -> dict:
    """The REF episode's S02 and S03 stamped on the verified chain, with one way of being unreadable."""
    s02, s03, episode = _ref()
    if case in UNWALKED:
        s03 = v2.scene_record(s.ref_s03(), _passthrough(case.split()[0], episode["scenes"][0]["effectiveExit"],
                                                        monkeypatch))["graph"]
    s02, s03 = copy.deepcopy(s02), copy.deepcopy(s03)
    for g in (s02, s03):
        if case == "unknown state model":
            g["stamp"]["stateModel"] = "rc9"
        elif case == "malformed entry":
            g["stamp"]["reader"]["entry"]["characters"][HOST] = "x"
        elif case == "incomplete reader context":
            del g["stamp"]["reader"]["release"]
        elif case == "unknown release":
            g["stamp"]["reader"]["release"] = "rc9"
    return _doc(("S02_MEETING", s02), ("S03_WARNING", s03))


def _arrange(env, monkeypatch, doc, *, check_errors=()):  # noqa: F811
    """Every gate of a derived field on; staging (stubbed) gives ``doc``'s graphs; one approved fact to check."""
    for name, value in (("rc3_scene_graph_enabled", True), ("rc3_state_refs_enabled", True),
                        ("rc3_world_state_enabled", True), ("rc3_world_checks_enabled", True),
                        ("rc3_sound_bed_enabled", True), ("rc3_carry_forward_enabled", True),
                        ("rc3_story_timeline_enabled", True), ("rc3_entity_registry_mode", "shadow"),
                        ("rc3_continuity_fixes_enabled", False), ("rc3_scene_state_enabled", False),
                        ("rc3_constrained_staging_enabled", False), ("rc3_workflow_contract_enabled", False)):
        monkeypatch.setattr(handler.settings, name, value)

    async def stage_scenes(**kwargs):
        return copy.deepcopy(doc["sceneGraphs"])

    async def world_state(project_id):
        return []

    async def timeline_state(project_id, run, world):
        return {}, None

    async def nothing(project_id):
        return None

    async def abilities(project_id):
        return {"profiles": PROFILES, "owners": {}}

    async def relations(project_id):
        return {"relationships": [], "identities": [], "keys": {}, "owners": {}}

    async def ledger(project_id):
        return [{**FACT, "status": "approved"}]

    async def no_entries(project_id):
        return []

    monkeypatch.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)
    monkeypatch.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(doc["direction"]))
    monkeypatch.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: list(check_errors))
    for name, fake in (("_world_state", world_state), ("_timeline_state", timeline_state),
                       ("_opening_state", nothing), ("_ability_inputs", abilities), ("_relation_inputs", relations)):
        monkeypatch.setattr(handler, name, fake)
    env.runs.list_series_ledger = ledger
    env.runs.list_earlier_ledger = ledger
    env.runs.list_ledger = no_entries
    env.runs.entity_index = nothing
    failures = []

    async def fail_job(job_id, code, message, retryable=False):
        failures.append((code, message, retryable))

    env.queue.fail_job = fail_job
    return failures


def _state_codes(doc: dict) -> list[str]:
    return [c for c in doc.get("checkErrors") or [] if c.startswith(f"{STATE_UNAVAILABLE}:")]


def _left_out_logs(caplog) -> dict[str, str]:
    """``{field: reader detail}`` from the worker's ERROR lines."""
    out = {}
    for r in caplog.records:
        if r.levelno == logging.ERROR and "was left out:" in r.getMessage():
            field = r.getMessage().split(", so ", 1)[1].split(" was left out:", 1)[0]
            out[field] = str(r.exc_info[1]) if r.exc_info else ""
    return out


def _assert_review(env, result, failures, failed, caplog):  # noqa: F811
    doc = env.runs.doc
    assert result["status"] == "completed" and result["direction_status"] == "review"
    assert env.queue.statuses[-1] == JobStatus.COMPLETED and failures == []
    assert doc["status"] == "review"
    assert _state_codes(doc) == [f"{STATE_UNAVAILABLE}:{f}" for f in failed]  # one blocking code per field
    for field in failed:
        assert field not in doc, field  # left out, never [] or {}
    for field in (*FIELDS, *LEDGER, *APART):
        if field not in failed:
            assert field in doc, field
    assert doc["sceneGraphs"] and doc["direction"] and doc["directionDigest"]  # the paid staging is kept
    assert "_stateUnavailable" not in doc
    logged = _left_out_logs(caplog)
    assert sorted(logged) == sorted(failed) and all(logged.values())
    text = json.dumps(doc, ensure_ascii=False, default=str)
    assert not [d for d in logged.values() if d in text]  # the reader's detail stays in the log (QPC6-3)


# --- the job: healthy, systemic and unwalked stamped states ---------------------------------------------------------


@pytest.mark.asyncio
async def test_a_healthy_stamped_direction_is_ready_with_every_field(env, monkeypatch, registry, caplog):  # noqa: F811
    registry()
    doc = _stamped("healthy", monkeypatch)
    failures = _arrange(env, monkeypatch, doc)
    result = await _process(env, [direction_reply()])
    stored = env.runs.doc
    assert result["direction_status"] == "ready" and stored["status"] == "ready" and failures == []
    assert _state_codes(stored) == [] and all(f in stored for f in (*FIELDS, *LEDGER, *APART))
    assert stored["soundPlan"] == rc3_sound_plan.plan_from_graphs(doc["direction"], doc["sceneGraphs"])
    assert stored["ledgerConflicts"] and "_stateUnavailable" not in stored
    assert _left_out_logs(caplog) == {}


@pytest.mark.parametrize("case", SYSTEMIC)
@pytest.mark.asyncio
async def test_a_systemic_stamped_failure_sends_the_direction_to_review(env, monkeypatch, registry, caplog, case):  # noqa: F811
    if case != "missing reader":
        registry()
    else:
        monkeypatch.setattr(sg, "_V2_READERS", {})
    failures = _arrange(env, monkeypatch, _stamped(case, monkeypatch))
    with caplog.at_level(logging.INFO):
        result = await _process(env, [direction_reply()])
    _assert_review(env, result, failures, [*FIELDS, *LEDGER], caplog)


@pytest.mark.parametrize("case", UNWALKED)
@pytest.mark.asyncio
async def test_an_unwalked_scene_sends_the_direction_to_review(env, monkeypatch, registry, caplog, case):  # noqa: F811
    """The accepted consequence: the event readers fail closed on an unwalked scene; the ledger check does not."""
    registry()
    failures = _arrange(env, monkeypatch, _stamped(case, monkeypatch))
    with caplog.at_level(logging.INFO):
        result = await _process(env, [direction_reply()])
    _assert_review(env, result, failures, list(FIELDS), caplog)
    assert env.runs.doc["ledgerConflicts"]  # the check ran and found the fact's conflict


# --- one field at a time ----------------------------------------------------------------------------------------------


INJECT = {
    "shotStates": (rc3_state_refs, "shot_states"),
    "worldChecks": (story_checks, "world_checks"),
    "identityStates": (story_identity, "by_shot"),
    "abilityUses": (story_abilities, "uses"),
    "abilityChecks": (story_abilities, "checks"),
    "soundPlan": (rc3_sound_plan, "plan_from_graphs"),
}


def _inject(monkeypatch, field, error):
    """``field``'s computation raises ``error``; everything else runs on the healthy stamped graphs."""
    if field in LEDGER:
        original = handler._ledger_conflicts

        async def conflicts(project_id, direction, graphs, skip=frozenset(), by_entity=False, locations=None):
            if by_entity == (field == "ledgerConflictsShadow"):
                raise error
            return await original(project_id, direction, graphs, skip, by_entity=by_entity, locations=locations)

        monkeypatch.setattr(handler, "_ledger_conflicts", conflicts)
        return

    def boom(*args, **kwargs):
        raise error

    module, name = INJECT[field]
    monkeypatch.setattr(module, name, boom)


@pytest.mark.parametrize("field", [*FIELDS, *LEDGER])
@pytest.mark.asyncio
async def test_each_field_left_out_has_its_own_blocking_code(env, monkeypatch, registry, caplog, field):  # noqa: F811
    registry()
    failures = _arrange(env, monkeypatch, _stamped("healthy", monkeypatch))
    _inject(monkeypatch, field, sg.StampedGraphError(f"injected: {field} unreadable"))
    with caplog.at_level(logging.INFO):
        result = await _process(env, [direction_reply()])
    _assert_review(env, result, failures, [field], caplog)
    assert _left_out_logs(caplog) == {field: f"injected: {field} unreadable"}


@pytest.mark.asyncio
async def test_a_package_review_stays_review_and_keeps_its_errors(env, monkeypatch, registry):  # noqa: F811
    registry()
    _arrange(env, monkeypatch, _stamped("healthy", monkeypatch), check_errors=["UNKNOWN_ASSET"])
    _inject(monkeypatch, "soundPlan", sg.StampedGraphError("injected"))
    result = await _process(env, [direction_reply("review")])
    doc = env.runs.doc
    assert result["direction_status"] == "review" and doc["status"] == "review" and doc["issues"]
    assert doc["checkErrors"] == ["UNKNOWN_ASSET", f"{STATE_UNAVAILABLE}:soundPlan"]


@pytest.mark.parametrize("field", list(FIELDS))
@pytest.mark.asyncio
async def test_any_other_failure_in_a_derived_field_still_fails_the_job(env, monkeypatch, registry, field):  # noqa: F811
    """Only ``StampedGraphError`` is caught per field (a ledger read error stays fail-open: the test below)."""
    registry()
    failures = _arrange(env, monkeypatch, _stamped("healthy", monkeypatch))
    _inject(monkeypatch, field, RuntimeError("boom"))
    result = await _process(env, [direction_reply()])
    assert result["status"] == "failed" and env.runs.doc["status"] == "failed"
    assert failures == [("internal_error", "RuntimeError: boom", False)]
    assert JobStatus.COMPLETED not in env.queue.statuses


@pytest.mark.asyncio
async def test_a_stamped_failure_outside_the_fields_fails_with_state_unavailable(env, monkeypatch, caplog):  # noqa: F811
    """QPC6-4: never ``internal_error``, never retried, and the detail stays out of the direction doc."""
    failures = _arrange(env, monkeypatch, _stamped("healthy", monkeypatch))

    async def stage_scenes(**kwargs):
        raise sg.StampedGraphError("walk: reader detail xyz")

    monkeypatch.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)
    with caplog.at_level(logging.INFO):
        result = await _process(env, [direction_reply()])
    doc = env.runs.doc
    assert result["status"] == "failed" and doc["status"] == "failed"
    assert doc["error"] == {"stage": None, "message": handler.STATE_UNAVAILABLE_MESSAGE}
    assert failures == [(STATE_UNAVAILABLE, handler.STATE_UNAVAILABLE_MESSAGE, False)]
    assert "reader detail xyz" not in json.dumps(doc, ensure_ascii=False, default=str)
    assert any(r.levelno == logging.ERROR and "reader detail xyz" in r.getMessage() for r in caplog.records)
    assert JobStatus.COMPLETED not in env.queue.statuses


@pytest.mark.asyncio
async def test_an_unstamped_direction_is_unchanged(env, monkeypatch, registry):  # noqa: F811
    """Unstamped graphs never dispatch: with or without readers, the direction is ready with every field."""
    doc = _doc(("S02_MEETING", s.ref_s02()), ("S03_WARNING", s.ref_s03()))
    stored = []
    for register in (False, True):
        monkeypatch.setattr(sg, "_V2_READERS", {})
        if register:
            registry()
        env.runs.doc = {"assets": [], "status": "running"}
        _arrange(env, monkeypatch, doc)
        result = await _process(env, [direction_reply()])
        assert result["direction_status"] == "ready" and _state_codes(env.runs.doc) == []
        assert all(f in env.runs.doc for f in (*FIELDS, *LEDGER, *APART))
        stored.append({k: env.runs.doc[k] for k in (*FIELDS, *LEDGER, *APART, "status", "checkErrors", "sceneGraphs")})
    assert stored[0] == stored[1]
    assert stored[0]["soundPlan"] == rc3_sound_plan.plan_from_graphs(doc["direction"], doc["sceneGraphs"])


# --- the ledger check itself ------------------------------------------------------------------------------------------


class _Ledger:
    def __init__(self, raises=False):
        self.raises = raises

    async def list_series_ledger(self, project_id):
        if self.raises:
            raise RuntimeError("firestore down")
        return [{**FACT, "status": "approved"}]

    async def list_ledger(self, project_id):
        return []

    async def entity_index(self, project_id):
        return None


@pytest.mark.parametrize("by_entity", [False, True], ids=["main", "shadow"])
@pytest.mark.parametrize("world", [False, True], ids=["v1-facts", "w3-facts"])
@pytest.mark.asyncio
async def test_the_ledger_check_raises_a_stamped_failure_and_stays_fail_open_otherwise(monkeypatch, by_entity, world):
    for name, value in (("rc3_continuity_fixes_enabled", False), ("rc3_world_state_enabled", world)):
        monkeypatch.setattr(handler.settings, name, value)
    monkeypatch.setattr(sg, "_V2_READERS", {})  # no reader: the stamped graphs cannot be read
    doc = _stamped("missing reader", monkeypatch)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: _Ledger())
    with pytest.raises(sg.StampedGraphError):
        await handler._ledger_conflicts("p", doc["direction"], doc["sceneGraphs"], by_entity=by_entity)
    v2.register_readers()
    found = await handler._ledger_conflicts("p", doc["direction"], doc["sceneGraphs"], by_entity=by_entity)
    assert [c["code"] for c in found] == ["LEDGER_CONDITION"]
    assert found == rc3_ledger.contradictions([FACT], doc["direction"], doc["sceneGraphs"])
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: _Ledger(raises=True))
    assert await handler._ledger_conflicts("p", doc["direction"], doc["sceneGraphs"], by_entity=by_entity) == []


# --- the gates: a direction left in review is never approved, edited or continued ------------------------------------


@pytest.mark.asyncio
async def test_a_direction_in_review_is_never_approved_or_continued(env, monkeypatch, registry):  # noqa: F811
    monkeypatch.setattr(sg, "_V2_READERS", {})
    _arrange(env, monkeypatch, _stamped("missing reader", monkeypatch))
    await _process(env, [direction_reply()])
    doc = copy.deepcopy(env.runs.doc)
    codes = _state_codes(doc)
    assert codes and all(rc3_workflow.repairs_for(c) == (rc3_workflow.RERUN,) for c in codes)
    assert not any(rc3_workflow.overridable(c) for c in codes)
    for strict in (True, False):  # the workflow contract on and off
        with pytest.raises(rc3_workflow.ApprovalRefusedError) as refused:
            rc3_workflow.approve_direction(doc, doc["directionDigest"], APPROVER, strict=strict, script_current=True,
                                           reason=REASON)
        assert refused.value.code == "direction_not_ready"
    assert rc3_review.refusal(rc3_review.KIND_DIRECTION, doc) == rc3_review.HAS_CHECK_ERRORS
    assert not rc3_workflow.approval_is_clean(doc)  # the storyboard gate (contract on), had it been approved
    # Why both are needed: "ready" with the codes passes a contract-off approval, and "review" without them could be
    # continued by the review override.
    assert rc3_workflow.approve_direction({**doc, "status": "ready"}, doc["directionDigest"], APPROVER, strict=False,
                                          script_current=True)
    with pytest.raises(rc3_workflow.ApprovalRefusedError):
        rc3_workflow.approve_direction({**doc, "status": "ready"}, doc["directionDigest"], APPROVER, strict=True,
                                       script_current=True, reason=REASON)
    assert rc3_review.refusal(rc3_review.KIND_DIRECTION, {**doc, "checkErrors": []}) is None


@pytest.mark.parametrize("contract", [False, True], ids=["contract-off", "contract-on"])
@pytest.mark.asyncio
async def test_a_direction_in_review_is_never_edited(edit_env, monkeypatch, contract):  # noqa: F811
    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", contract)
    edit_env.doc.update({"status": "review", "checkErrors": [f"{STATE_UNAVAILABLE}:shotStates"]})
    exc = await _refusal(edit_env)
    assert exc.status_code == 409 and exc.detail["code"] == "direction_not_editable"
