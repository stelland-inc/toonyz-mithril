"""Audit P0.3 (STY-06/07, UX-04/05/06; intent rc3-approvals-skip-their-own-checks).

2026-11-13/14: the PD could approve a script and a direction that failed their own checks (Approve
stayed enabled, approval was a browser write, the direction was never re-checked), a voice-over beat
(`VOICEOVER_DISABLED`) and an acting note for a listener (`ACTING_SCOPE`) were dead ends, and any
edit was refused while an old error remained. These tests hold the one rule set.
"""

import copy
import inspect
import json
import re
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_approvals as route
from app.core import rc3_direction
from app.core import rc3_workflow as wf
from app.core.rc3_workflow import ApprovalRefusedError
from app.prompts.rc3 import contracts

SCRIPT = json.loads((contracts.ROOT / "tests" / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((contracts.ROOT / "tests" / "direction_fixture.json").read_text(encoding="utf-8"))
PD = {"id": "u1", "name": "PD Lee"}


def test_every_check_code_has_a_decided_repair_path():
    """A new package code cannot appear without someone deciding how the PD gets past it."""
    source = inspect.getsource(contracts.check_script) + inspect.getsource(contracts.check_direction)
    codes = set(re.findall(r"'([A-Z][A-Z_]{4,})'", source))
    assert codes, "no codes found"
    missing = sorted(c for c in codes if c not in wf.REPAIRS)
    assert missing == []
    for code, kinds in wf.REPAIRS.items():
        assert kinds and set(kinds) <= {wf.AUTO, wf.EDIT, wf.OVERRIDE, wf.RERUN}, code
    assert wf.repairs_for("SCHEMA:$.payload.scenes") == (wf.RERUN,)


def _run(errors=(), digest="d1", status="ready"):
    return {"status": status, "views": {"scriptDigest": digest}, "checkErrors": list(errors)}


def test_a_clean_script_is_approved_by_the_server():
    approval = wf.approve_script(_run(), "d1", PD, strict=True)
    assert approval["scriptDigest"] == "d1" and approval["via"] == "server"
    assert approval["approvedBy"] == PD and approval["override"] is None


def test_a_script_with_errors_is_refused_with_its_repair_paths():
    """UX-T04."""
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_script(_run(["DUPLICATE_BEAT"]), "d1", PD, strict=True, reason="looks fine to me")
    assert refused.value.code == "check_errors"
    assert refused.value.detail()["repairs"] == {"DUPLICATE_BEAT": ["rerun"]}


def test_an_overridable_error_needs_a_reason_and_is_recorded():
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_script(_run(["UNKNOWN_SOURCE"]), "d1", PD, strict=True)
    assert refused.value.code == "override_reason_required"
    approval = wf.approve_script(_run(["UNKNOWN_SOURCE"]), "d1", PD, strict=True, reason="the citation is P012, renumbered")
    assert approval["override"] == {"codes": ["UNKNOWN_SOURCE"], "reason": "the citation is P012, renumbered"}
    assert approval["checkErrorsAtApproval"] == ["UNKNOWN_SOURCE"]


def test_without_the_contract_the_old_rule_applies():
    assert wf.approve_script(_run(["DUPLICATE_BEAT"]), "d1", PD, strict=False)["scriptDigest"] == "d1"


@pytest.mark.parametrize("run,digest,code", [
    (_run(status="running"), "d1", "run_not_ready"),
    (_run(), "d0", "script_changed"),
])
def test_a_script_that_is_not_ready_or_changed_is_refused(run, digest, code):
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_script(run, digest, PD, strict=False)
    assert refused.value.code == code


def test_a_direction_is_approved_only_when_current_and_clean():
    doc = {"status": "ready", "direction": {"shots": []}, "directionDigest": "x", "checkErrors": ["ACTING_SCOPE"]}
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_direction(doc, "x", PD, strict=True, script_current=True, reason="ten chars plus")
    assert refused.value.code == "check_errors"  # ACTING_SCOPE is repaired or edited, never overridden
    with pytest.raises(ApprovalRefusedError) as stale:
        wf.approve_direction({**doc, "checkErrors": []}, "x", PD, strict=True, script_current=False)
    assert stale.value.code == "script_changed"
    assert wf.approve_direction({**doc, "checkErrors": []}, "x", PD, strict=True, script_current=True)["directionDigest"] == "x"


def test_the_consuming_stage_accepts_only_clean_or_overridden_approvals():
    assert wf.approval_is_clean({"checkErrors": []})
    assert not wf.approval_is_clean({"checkErrors": ["UNKNOWN_SOURCE"], "approval": {"scriptDigest": "d"}})
    assert wf.approval_is_clean({"checkErrors": ["UNKNOWN_SOURCE"],
                                 "approval": {"override": {"codes": ["UNKNOWN_SOURCE"], "reason": "checked by hand"}}})
    assert not wf.approval_is_clean({"checkErrors": ["UNKNOWN_SOURCE", "UNKNOWN_EVENT"],
                                     "approval": {"override": {"codes": ["UNKNOWN_SOURCE"], "reason": "checked"}}})


def test_an_edit_is_refused_only_for_what_it_adds():
    """STY-06 / UX-05: fixing one error while another remains is accepted."""
    assert wf.edit_check(["VOICEOVER_DISABLED", "UNKNOWN_SOURCE"], ["UNKNOWN_SOURCE"]) == []
    assert wf.edit_check(["UNKNOWN_SOURCE"], ["UNKNOWN_SOURCE", "DIALOGUE_DELIVERY"]) == ["DIALOGUE_DELIVERY"]


# --- the automatic repairs ---------------------------------------------------------------------

def test_a_disallowed_voiceover_is_repaired_before_the_check():
    script = copy.deepcopy(SCRIPT)
    beats = [b for sc in script["scenes"] for b in sc["beats"]]
    spoken = next(b for b in beats if b["kind"] == "dialogue")
    spoken["delivery"] = "voiceover"
    narration = {**copy.deepcopy(spoken), "beat_id": spoken["beat_id"]}
    fixed, repairs = wf.repair_voiceover(script)
    assert repairs == [{"beatId": spoken["beat_id"], "from": "voiceover", "to": "spoken"}]
    assert all(b.get("delivery") != "voiceover" for sc in fixed["scenes"] for b in sc["beats"])

    narration["actor_refs"] = []
    lone = {"scenes": [{"scene_id": "S1", "beats": [narration]}]}
    fixed, repairs = wf.repair_voiceover(lone)
    beat = fixed["scenes"][0]["beats"][0]
    assert repairs[0]["to"] == "action" and beat["kind"] == "action" and beat["text"].startswith("“")


def test_an_acting_note_for_a_listener_is_dropped_and_the_check_passes():
    """UX-06: direction #4 of 2026-11-14 failed ACTING_SCOPE for a listener's note."""
    direction = copy.deepcopy(DIRECTION)
    shot = direction["shots"][0]
    shot["acting"].append({"actor_ref": "LISTENER", "beat_id": shot["primary_beat_ids"][0], "instruction": "듣는다"})
    assert "ACTING_SCOPE" in contracts.check_direction(direction, SCRIPT, rc3_direction_asset_ids(direction))
    fixed, dropped = wf.repair_acting_scope(direction, SCRIPT)
    assert dropped == [{"shotId": shot["shot_id"], "actorRef": "LISTENER", "beatId": shot["primary_beat_ids"][0], "why": "scope"}]
    assert "ACTING_SCOPE" not in contracts.check_direction(fixed, SCRIPT, rc3_direction_asset_ids(fixed))


def rc3_direction_asset_ids(direction):
    return sorted({a for sh in direction.get("shots") or [] for a in sh.get("asset_ids") or []})


def test_the_repairs_leave_a_clean_input_alone():
    assert wf.repair_voiceover(SCRIPT) == (SCRIPT, [])
    assert wf.repair_acting_scope(DIRECTION, SCRIPT) == (DIRECTION, [])
    assert rc3_direction  # the module the handler calls the check through


# --- the routes --------------------------------------------------------------------------------

class _Service:
    def __init__(self, doc, run=None):
        self.doc, self.run, self.written = doc, run, []

    def run_ref(self, *ids):
        return ("run", ids)

    def direction_ref(self, *ids):
        return ("direction", ids)

    async def get_run(self, *ids):
        return self.run

    async def get_direction(self, *ids):
        # S3-007 R-M1: every direction approval reads the direction for its sheet check (none pinned here: no reads).
        return self.doc

    async def write_approval(self, ref, decide):
        approval = decide(self.doc)
        self.written.append((ref, approval))
        return approval


@pytest.fixture
def strict(monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_workflow_contract_enabled", True)

    async def get_project(project_id):
        return {"ownerId": "u1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))


USER = SimpleNamespace(uid="u1")


@pytest.mark.asyncio
async def test_the_script_route_writes_the_approval(monkeypatch, strict):
    service = _Service(_run())
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    out = await route.approve_rc3_script(
        route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1", approver_name="PD Lee"), USER)
    assert out["approval"]["approvedBy"] == PD and isinstance(out["approval"]["approvedAt"], str)
    assert service.written[0][0] == ("run", ("p", "r"))


@pytest.mark.asyncio
async def test_the_script_route_refuses_with_a_typed_reason(monkeypatch, strict):
    service = _Service(_run(["VOICEOVER_DISABLED"]))
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_script(
            route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1"), USER)
    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == "check_errors"
    assert refused.value.detail["repairs"] == {"VOICEOVER_DISABLED": ["auto", "edit"]}
    assert service.written == []


# --- Audit N4: a script of an earlier story or glossary is never approved by the server ------------------------------


def _placed(monkeypatch, match):
    """The run's place against the applied story, as the Direction submit's check answers it."""
    seen = []

    async def source_match(project_id, run):
        seen.append((project_id, run))
        if isinstance(match, Exception):
            raise match
        return match

    monkeypatch.setattr(route.firestore_service, "_script_source_match", source_match)
    return seen


@pytest.mark.parametrize(
    ("why", "code", "says"),
    [
        ("story_changed", "script_source_outdated", "earlier story (story_changed)"),
        ("story_removed", "script_source_outdated", "earlier story (story_removed)"),
        ("part_changed", "script_source_outdated", "earlier story (part_changed)"),
        ("made_before_story", "script_source_outdated", "earlier story (made_before_story)"),
        ("glossary_changed", "script_glossary_outdated", "glossary changed"),
    ],
)
@pytest.mark.parametrize("contract", [True, False])
@pytest.mark.asyncio
async def test_the_script_route_refuses_a_script_of_an_earlier_story(monkeypatch, strict, contract, why, code, says):
    monkeypatch.setattr(route.get_settings(), "rc3_workflow_contract_enabled", contract)
    run = _run()
    service = _Service(run, run=run)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    seen = _placed(monkeypatch, ("outdated", why))
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_script(
            route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1", approver_name="PD Lee"), USER)
    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == code and says in refused.value.detail["message"]
    assert refused.value.detail["errors"] == []
    assert service.written == [] and seen == [("p", run)]


@pytest.mark.parametrize("match", [("current", "same"), ("unknown", "unreadable"), ("unknown", "no_record")])
@pytest.mark.asyncio
async def test_the_script_route_approves_a_current_or_unplaceable_script_as_before(monkeypatch, strict, match):
    run = _run()
    service = _Service(run, run=run)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    _placed(monkeypatch, match)
    out = await route.approve_rc3_script(
        route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1", approver_name="PD Lee"), USER)
    assert out["approval"]["scriptDigest"] == "d1" and len(service.written) == 1


@pytest.mark.asyncio
async def test_a_missing_run_is_still_answered_by_the_approval_itself(monkeypatch, strict):
    service = _Service(_run(), run=None)
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    seen = _placed(monkeypatch, ("outdated", "story_changed"))
    await route.approve_rc3_script(
        route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1", approver_name="PD Lee"), USER)
    assert seen == []  # nothing to place; write_approval decides (its own not_found in production)


@pytest.mark.asyncio
async def test_a_refused_decider_is_refused_before_the_story_is_read(monkeypatch, strict):
    async def get_project(project_id):
        return {"ownerId": "someone-else"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    run = _run()
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _Service(run, run=run))
    seen = _placed(monkeypatch, ("outdated", "story_changed"))
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_script(
            route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1"), USER)
    assert refused.value.status_code == 403 and seen == []


@pytest.mark.asyncio
async def test_the_direction_route_checks_the_script_is_current(monkeypatch, strict):
    doc = {"status": "ready", "direction": {"shots": []}, "directionDigest": "x", "checkErrors": [], "scriptDigest": "old"}
    service = _Service(doc, run={"views": {"scriptDigest": "new"}})
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
            project_id="p", run_id="r", direction_id="d", direction_digest="x"), USER)
    assert refused.value.detail["code"] == "script_changed"


@pytest.mark.asyncio
async def test_only_the_owner_or_an_admin_decides(monkeypatch, strict):
    """UX-07: any signed-in user could approve or continue any project."""
    service = _Service(_run())
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    request = route.Rc3ScriptApprovalRequest(project_id="p", run_id="r", script_digest="d1")
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_script(request, SimpleNamespace(uid="someone-else", role="user"))
    assert refused.value.status_code == 403 and refused.value.detail["code"] == "forbidden"
    assert service.written == []
    await route.approve_rc3_script(request, SimpleNamespace(uid="someone-else", role="admin"))
    assert len(service.written) == 1


@pytest.mark.asyncio
async def test_the_config_says_what_the_server_runs(monkeypatch):
    monkeypatch.setattr(route.get_settings(), "rc3_review_override_enabled", True)
    config = await route.rc3_config(USER)
    assert config["reviewOverride"] is True and "qualityProfile" in config


# --- RC4 E4a (U-E4-3 (d)): the review answers the page may offer ------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("v4", "readers", "accept"), [(False, False, False), (False, True, False), (True, False, False),
                                                       (True, True, True)])
async def test_the_config_says_whether_review_answers_and_accept_are_on_here(monkeypatch, v4, readers, accept):
    monkeypatch.setattr(route.get_settings(), "rc3_constrained_staging_v4_enabled", v4)
    monkeypatch.setattr(route.get_settings(), "rc3_state_v2_readers_enabled", readers)
    review = (await route.rc3_config(USER))["stateReview"]
    assert review["enabled"] is v4 and review["accept"] is accept
    if v4:
        from app.core import rc3_state_v2
        assert review["notAcceptable"] == sorted(rc3_state_v2.NOT_ACCEPTABLE)  # the engine's own list, never a copy
        assert "NOT_REACHABLE" in review["notAcceptable"] and "ENTRY_DEPARTURE" not in review["notAcceptable"]
    else:
        assert review["notAcceptable"] == []


def test_the_config_never_loads_the_engine_while_review_is_off_d12():
    """D-12: the engine loads only on the v4 path. In a fresh interpreter, importing the route and asking for the
    review config with v4 off leaves ``rc3_state_v2`` unloaded; asking with v4 on loads it."""
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "import sys\n"
        "from types import SimpleNamespace as N\n"
        "from app.api.routes import rc3_approvals as r\n"
        "off = r._state_review_config(N(rc3_constrained_staging_v4_enabled=False, rc3_state_v2_readers_enabled=True))\n"
        "assert off == {'enabled': False, 'accept': False, 'notAcceptable': []}, off\n"
        "assert 'app.core.rc3_state_v2' not in sys.modules\n"
        "r._state_review_config(N(rc3_constrained_staging_v4_enabled=True, rc3_state_v2_readers_enabled=False))\n"
        "assert 'app.core.rc3_state_v2' in sys.modules\n"
        "print('isolated')\n"
    )
    done = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True,
                          text=True, check=False)
    assert done.returncode == 0 and done.stdout.strip() == "isolated", (done.stdout, done.stderr)

