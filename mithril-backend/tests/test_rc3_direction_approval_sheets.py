"""S3-007 R-M1 (owner decision of 2026-11-24): the server checks a direction's sheets before it approves it.

The rule is the one every later step applies (``changed_sheets``), on every approval, whatever the switches. A sheet
that changed refuses with 409 ``sheets_changed`` and the changed asset ids; sheets that cannot be read refuse with 503
``sheets_unreadable``. Either way no approval is written. A direction with no stored snapshot (made before #1000) is
approved as before, with no sheet read.
"""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import rc3_access
from app.api.routes import rc3_approvals as route
from app.config import get_settings
from app.core import rc3_direction
from app.core import rc3_workflow as wf
from app.core.rc3_workflow import ApprovalRefusedError
from app.services import firestore as fs
from tests import rc3_sheet_pin_support as pin_support

USER = SimpleNamespace(uid="u1")
SHEET_PIN_CASES = json.loads(
    (Path(__file__).parent / "fixtures" / "rc3_sheet_pin_cases.json").read_text(encoding="utf-8")
)["cases"]

READY = {"status": "ready", "direction": {"shots": []}, "directionDigest": "x", "checkErrors": [], "scriptDigest": "s1"}
MINA = {"id": "p1", "name": "C_MINA", "category": "character", "description": "tall", "sheetDrawnAt": 100,
        "designSheetImageRef": "https://cdn/mina.png"}


def _mina_pinned(**extra):
    """A ready direction that read Mina's sheet as ``MINA`` is now."""
    built = rc3_direction.build_assets([MINA], [])
    return {**READY, "assetSources": built["assetSources"], "sheetPin": built["sheetPin"], **extra}


class _Service:
    """The run service as the approval route uses it: the run, the direction, the three sheet lists, the transaction."""

    def __init__(self, direction, props=(), backgrounds=(), *, run=None, fail=None, fail_direction=None):
        self.direction = direction
        self.props, self.backgrounds = list(props), list(backgrounds)
        self.run = {"views": {"scriptDigest": "s1"}} if run is None else run
        self.fail, self.fail_direction = fail, fail_direction
        self.reads: list[str] = []
        self.written: list[dict] = []

    def direction_ref(self, *ids):
        return ("direction", ids)

    async def get_run(self, *ids):
        return self.run

    async def get_direction(self, *ids):
        if self.fail_direction is not None:
            raise self.fail_direction
        return copy.deepcopy(self.direction)

    async def _read(self, name, rows):
        self.reads.append(name)
        if self.fail is not None:
            raise self.fail
        return [copy.deepcopy(r) for r in rows]

    async def list_character_props(self, project_id):
        # Every prop that is not an object, so a fixture prop without a category is read as the core tests read it.
        return await self._read("characters", [p for p in self.props if p.get("category") != "object"])

    async def list_object_props(self, project_id):
        return await self._read("objects", [p for p in self.props if p.get("category") == "object"])

    async def list_backgrounds(self, project_id):
        return await self._read("backgrounds", self.backgrounds)

    async def write_approval(self, ref, decide):
        if self.direction is None:
            raise ApprovalRefusedError("not_found", "The document is gone")
        approval = decide(copy.deepcopy(self.direction))
        self.written.append(approval)
        return approval


@pytest.fixture(params=[False, True], ids=["contract-off", "contract-on"])
def owner(request, monkeypatch):
    """The owner decides; the workflow contract off and on (the sheet check runs either way)."""
    monkeypatch.setattr(get_settings(), "rc3_workflow_contract_enabled", request.param)

    async def get_project(project_id):
        return {"ownerId": "u1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    return request.param


def _switches(monkeypatch, foundation, enforcement):
    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)


async def _approve(monkeypatch, service, digest="x"):
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    return await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
        project_id="p", run_id="r", direction_id="d", direction_digest=digest), USER)


async def _refused(monkeypatch, service, digest="x") -> HTTPException:
    with pytest.raises(HTTPException) as refused:
        await _approve(monkeypatch, service, digest)
    return refused.value


# --- the core rule ------------------------------------------------------------------------------------------------


def test_approve_direction_refuses_changed_sheets_and_names_them():
    approver = {"id": "u1", "name": "PD"}
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_direction(dict(READY), "x", approver, strict=False, script_current=True,
                             changed_sheets=["CHAR:C_MINA", "BG:L_CAFE"])
    assert refused.value.code == "sheets_changed"
    assert refused.value.detail()["sheets"] == ["CHAR:C_MINA", "BG:L_CAFE"]
    # No change, or no list at all (every caller before R-M1): approved as before.
    for changed in ([], None):
        assert wf.approve_direction(dict(READY), "x", approver, strict=False, script_current=True,
                                    changed_sheets=changed)["directionDigest"] == "x"


def test_only_a_sheets_refusal_carries_a_sheets_key():
    assert "sheets" not in ApprovalRefusedError("direction_changed", "The direction changed").detail()
    assert "sheets" not in ApprovalRefusedError("check_errors", "Fix it", ["DUPLICATE_ACTOR"]).detail()
    assert "sheets" not in wf.sheets_unreadable_refusal().detail()


def test_approve_direction_refuses_unreadable_sheets_after_the_direction_s_own_checks():
    approver = {"id": "u1", "name": "PD"}
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_direction(dict(READY), "x", approver, strict=False, script_current=True, sheets_unreadable=True)
    assert refused.value.code == wf.SHEETS_UNREADABLE == "sheets_unreadable"
    with pytest.raises(ApprovalRefusedError) as refused:
        wf.approve_direction(dict(READY), "older", approver, strict=False, script_current=True, sheets_unreadable=True)
    assert refused.value.code == "direction_changed"


# --- the route ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(("foundation", "enforcement"), [(False, False), (True, True)])
async def test_a_redescribed_sheet_refuses_the_approval_whatever_the_switches(monkeypatch, owner, foundation,
                                                                            enforcement):
    """Owner decision 1: every approval is checked, also with both Step 3 switches off."""
    _switches(monkeypatch, foundation, enforcement)
    service = _Service(_mina_pinned(), [{**MINA, "description": "short"}])
    refused = await _refused(monkeypatch, service)
    assert refused.status_code == 409
    assert refused.detail["code"] == "sheets_changed"
    assert refused.detail["sheets"] == ["CHAR:C_MINA"]
    assert service.written == []


@pytest.mark.asyncio
async def test_a_redrawn_sheet_refuses_the_approval(monkeypatch, owner):
    service = _Service(_mina_pinned(), [{**MINA, "sheetDrawnAt": 200}])
    refused = await _refused(monkeypatch, service)
    assert (refused.status_code, refused.detail["code"], refused.detail["sheets"]) == (409, "sheets_changed",
                                                                                     ["CHAR:C_MINA"])
    assert service.written == []


@pytest.mark.asyncio
async def test_current_sheets_are_approved_after_reading_them(monkeypatch, owner):
    service = _Service(_mina_pinned(), [MINA])
    out = await _approve(monkeypatch, service)
    assert out["approval"]["directionDigest"] == "x"
    assert len(service.written) == 1
    assert service.reads == ["characters", "objects", "backgrounds"]


@pytest.mark.asyncio
async def test_a_direction_without_a_snapshot_is_approved_as_before_with_no_sheet_read(monkeypatch, owner):
    """Owner decision 5: a direction made before #1000 stores no snapshot; it is approved without a read, so even
    sheet lists that cannot be read do not stop it."""
    service = _Service(dict(READY), [{**MINA, "description": "short"}], fail=RuntimeError("must not be read"))
    out = await _approve(monkeypatch, service)
    assert out["approval"]["directionDigest"] == "x"
    assert service.reads == []


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError("Firestore down"), TimeoutError("deadline"), KeyError("props")])
async def test_sheets_that_cannot_be_read_refuse_with_503_and_write_nothing(monkeypatch, owner, error):
    """Owner decision 4: fail closed."""
    service = _Service(_mina_pinned(), [MINA], fail=error)
    refused = await _refused(monkeypatch, service)
    assert refused.status_code == 503
    assert refused.detail["code"] == "sheets_unreadable"
    assert "sheets" not in refused.detail
    assert service.written == []


@pytest.mark.asyncio
async def test_a_direction_that_cannot_be_read_refuses_with_503_and_writes_nothing(monkeypatch, owner):
    """The sheet check needs the direction: when even that read fails, nothing is approved (fail closed)."""
    service = _Service(_mina_pinned(), [MINA], fail_direction=RuntimeError("Firestore down"))
    refused = await _refused(monkeypatch, service)
    assert (refused.status_code, refused.detail["code"]) == (503, "sheets_unreadable")
    assert service.written == [] and service.reads == []


@pytest.mark.asyncio
async def test_unreadable_sheets_do_not_hide_the_direction_s_own_refusal(monkeypatch, owner):
    """Review finding A1: a direction refused anyway says why, even while the sheets cannot be read."""
    down = RuntimeError("Firestore down")
    refused = await _refused(monkeypatch, _Service(_mina_pinned(), [MINA], fail=down), digest="older")
    assert (refused.status_code, refused.detail["code"]) == (409, "direction_changed")
    refused = await _refused(monkeypatch, _Service(_mina_pinned(status="running"), [MINA], fail=down))
    assert (refused.status_code, refused.detail["code"]) == (409, "direction_not_ready")
    refused = await _refused(monkeypatch, _Service(_mina_pinned(scriptDigest="s0"), [MINA], fail=down))
    assert (refused.status_code, refused.detail["code"]) == (409, "script_changed")


@pytest.mark.asyncio
async def test_a_v4_direction_whose_sheets_changed_is_refused_too(monkeypatch, owner):
    """Review finding A4: a v4 direction is approved strictly; its sheets are checked like any other."""
    service = _Service(_mina_pinned(stateValidationSummary={"version": 1}), [{**MINA, "description": "short"}])
    refused = await _refused(monkeypatch, service)
    assert (refused.status_code, refused.detail["code"], refused.detail["sheets"]) == (409, "sheets_changed",
                                                                                     ["CHAR:C_MINA"])
    assert service.written == []


@pytest.mark.asyncio
async def test_someone_who_may_not_decide_is_refused_before_any_sheet_is_read(monkeypatch, owner):
    """Review finding A5: a v4 direction is decided by its owner or an admin (K-7). Anyone else gets 403 first: no
    sheet read, no sheet ids."""
    service = _Service(_mina_pinned(stateValidationSummary={"version": 1}), [{**MINA, "description": "short"}])
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.approve_rc3_direction(route.Rc3DirectionApprovalRequest(
            project_id="p", run_id="r", direction_id="d", direction_digest="x"), SimpleNamespace(uid="other", role="user"))
    assert refused.value.status_code == 403
    assert service.reads == [] and service.written == []


@pytest.mark.asyncio
async def test_changed_sheets_are_refused_before_check_errors_are_judged(monkeypatch, owner):
    """Review finding A5: with the workflow contract, a direction whose sheets changed is refused for them, not asked
    for an override reason; with current sheets the check errors refuse as before."""
    if not owner:
        pytest.skip("check errors block only with the workflow contract")
    errors = {"checkErrors": ["DUPLICATE_ACTOR"]}
    refused = await _refused(monkeypatch, _Service(_mina_pinned(**errors), [{**MINA, "description": "short"}]))
    assert refused.detail["code"] == "sheets_changed"
    refused = await _refused(monkeypatch, _Service(_mina_pinned(**errors), [MINA]))
    assert refused.detail["code"] == "check_errors"


@pytest.mark.asyncio
async def test_the_direction_and_its_script_are_checked_before_the_sheets(monkeypatch, owner):
    """A direction that changed, is not ready or was made on an earlier script keeps its own refusal."""
    changed = [{**MINA, "description": "short"}]
    refused = await _refused(monkeypatch, _Service(_mina_pinned(), changed), digest="older")
    assert refused.detail["code"] == "direction_changed" and "sheets" not in refused.detail
    refused = await _refused(monkeypatch, _Service(_mina_pinned(scriptDigest="s0"), changed))
    assert refused.detail["code"] == "script_changed"
    refused = await _refused(monkeypatch, _Service(_mina_pinned(status="running"), changed))
    assert refused.detail["code"] == "direction_not_ready"


@pytest.mark.asyncio
async def test_a_gone_direction_is_answered_by_the_approval_itself(monkeypatch, owner):
    service = _Service(None, [MINA], fail=RuntimeError("must not be read"))
    refused = await _refused(monkeypatch, service)
    assert refused.status_code == 404 and refused.detail["code"] == "not_found"
    assert service.reads == []


@pytest.mark.asyncio
async def test_the_approval_uses_the_check_every_later_step_uses(monkeypatch, owner):
    """Owner decision 2: no second rule; the route asks ``changed_sheets`` itself."""
    seen = []

    async def downstream_check(runs, project_id, direction):
        seen.append((project_id, direction["directionDigest"]))
        return ["ITEM:I_ORB"]

    monkeypatch.setattr(fs, "changed_sheets", downstream_check)
    service = _Service(_mina_pinned(), [MINA])
    refused = await _refused(monkeypatch, service)
    assert refused.detail["sheets"] == ["ITEM:I_ORB"]
    assert seen == [("p", "x")]
    assert service.written == []


@pytest.mark.asyncio
@pytest.mark.parametrize(("direction_fields", "address", "refused"), pin_support.ROUTE_CASES)
async def test_the_shared_route_cases_with_both_switches_on(monkeypatch, owner, direction_fields, address, refused):
    """The cases every refusing route runs (S3-007): a marked direction is refused for a new address, never for a
    cache-busting ``?t=`` (O-7); an unmarked one is never refused for its image (O-8)."""
    pin_support.enforce(monkeypatch)
    service = pin_support.image_docs(_Service({**READY, **pin_support.pin(direction_fields)}), address)
    if refused:
        answer = await _refused(monkeypatch, service)
        assert (answer.status_code, answer.detail["code"], answer.detail["sheets"]) == (409, "sheets_changed",
                                                                                      ["CHAR:A"])
        assert service.written == []
    else:
        assert (await _approve(monkeypatch, service))["approval"]["directionDigest"] == "x"


@pytest.mark.asyncio
@pytest.mark.parametrize("case", SHEET_PIN_CASES, ids=[c["name"] for c in SHEET_PIN_CASES])
async def test_every_shared_sheet_pin_case_answers_as_the_check_does(monkeypatch, owner, case):
    """Owner decision 2: the shared fixture's answers (``expected``; ``expectedPinned`` for a marked direction with
    both switches on) decide the approval too: refused with exactly those ids, or approved."""
    for marked, enforced in ((False, False), (True, True)):
        _switches(monkeypatch, enforced, enforced)
        fields = copy.deepcopy(case["direction"])
        if marked:
            fields[rc3_direction.SHEET_PIN_IMAGE_MARK] = True
        expected = case.get("expectedPinned", case["expected"]) if marked else case["expected"]
        service = _Service({**READY, **fields}, case["props"], case["backgrounds"])
        if expected:
            answer = await _refused(monkeypatch, service)
            assert (answer.detail["code"], answer.detail["sheets"]) == ("sheets_changed", expected)
            assert service.written == []
        else:
            assert (await _approve(monkeypatch, service))["approval"]["directionDigest"] == "x"
