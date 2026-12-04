"""Step 3 M0 (S3-001): the Step 3 switches are off by default, in no quality profile, and the page reads them from
the server's config. Part b of S3-004 and S3-007's enforcement (SW-1, O-10) only ever count together with the
foundation switch.
"""

import logging
from types import SimpleNamespace

import pytest

from app.api.routes import rc3_approvals as route
from app.config import Settings, get_settings
from app.core.rc3_profiles import PROFILES

USER = SimpleNamespace(uid="u1", role="user")
SWITCHES = (
    "rc3_step3_foundation_enabled",
    "rc3_step3_sheet_prompt_guard_enabled",
    "rc3_step3_sheet_pin_enforcement_enabled",
)


@pytest.mark.parametrize("name", SWITCHES)
def test_each_step3_switch_is_off_by_default(name):
    assert Settings.model_fields[name].default is False
    assert getattr(Settings(_env_file=None), name) is False


@pytest.mark.parametrize("profile", sorted(PROFILES))
def test_no_quality_profile_turns_a_step3_switch_on(profile):
    """Activation is a separate decision: no profile may carry these switches (rc3.v4 included)."""
    assert not set(SWITCHES) & set(PROFILES[profile])
    settings = Settings(_env_file=None, rc3_quality_profile=profile)
    assert all(getattr(settings, name) is False for name in SWITCHES)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("foundation", "guard", "expected_guard"),
    [(False, False, False), (False, True, False), (True, False, False), (True, True, True)],
)
async def test_the_config_says_which_step3_parts_are_on(monkeypatch, foundation, guard, expected_guard):
    monkeypatch.setattr(route.get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(route.get_settings(), "rc3_step3_sheet_prompt_guard_enabled", guard)
    config = await route.rc3_config(USER)
    assert config["step3Foundation"] is foundation
    assert config["step3SheetPromptGuard"] is expected_guard


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("foundation", "enforcement", "expected_pin"),
    [(False, False, False), (False, True, False), (True, False, False), (True, True, True)],
)
async def test_the_config_says_whether_sheet_image_pinning_is_enforced(monkeypatch, foundation, enforcement,
                                                                     expected_pin):
    """S3-007 SW-1 (O-10): ``step3SheetPin`` is the two switches ANDed; ``step3Foundation`` does not follow the new
    switch, so the information-only marks can be on without any refusal."""
    monkeypatch.setattr(route.get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(route.get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)
    config = await route.rc3_config(USER)
    assert config["step3SheetPin"] is expected_pin
    assert config["step3Foundation"] is foundation
    assert config["step3SheetPromptGuard"] is False


class _Runs:
    """The three lists ``changed_sheets`` reads, as the run service serves them."""

    def __init__(self, props, backgrounds):
        self._props, self._backgrounds = props, backgrounds

    async def list_character_props(self, project_id):
        return [p for p in self._props if p.get("category") == "character"]

    async def list_object_props(self, project_id):
        return [p for p in self._props if p.get("category") == "object"]

    async def list_backgrounds(self, project_id):
        return self._backgrounds


def _mina_direction(*, marked):
    from app.core import rc3_direction

    mina = {"id": "p1", "name": "C_MINA", "category": "character", "description": "tall", "sheetDrawnAt": 100,
            "designSheetImageRef": "https://cdn/mina.png"}
    built = rc3_direction.build_assets([mina], [])
    direction = {"assetSources": built["assetSources"], "sheetPin": built["sheetPin"], "jobId": "dir-1"}
    if marked:
        direction[rc3_direction.SHEET_PIN_IMAGE_MARK] = True
    return mina, direction


def _shadow_lines(caplog):
    return [r.getMessage() for r in caplog.records if "[RC3-SHEET-PIN] shadow" in r.getMessage()]


# (foundation, enforcement, marked) -> refused, shadow reason ("" = no shadow log)
MATRIX = [
    (False, False, False, False, ""),
    (False, False, True, False, ""),
    (False, True, False, False, ""),
    (False, True, True, False, ""),  # enforcement alone does nothing (O-10: ANDed with foundation)
    (True, False, False, False, "enforcement off"),  # shadow during the initial deployment (O-8)
    (True, False, True, False, "enforcement off"),
    (True, True, False, False, "direction not marked"),  # forward only (O-8): never refused, logged
    (True, True, True, True, ""),  # enforced
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("foundation", "enforcement", "marked", "refused", "shadow"), MATRIX)
async def test_the_switches_reach_the_server_sheet_check(monkeypatch, caplog, foundation, enforcement, marked,
                                                        refused, shadow):
    """S3-007: every refusing route goes through ``changed_sheets``. The pinned image refuses only with both switches
    on and a marked direction; with the foundation switch on otherwise, the difference is logged and nothing refused;
    with the foundation switch off nothing is computed or logged (exactly as before M0)."""
    from app.services import firestore as fs

    mina, direction = _mina_direction(marked=marked)
    replaced = {**mina, "designSheetImageRef": "https://cdn/mina-2.png"}  # the older screen: no new stamp
    cache_bust = {**mina, "designSheetImageRef": "https://cdn/mina.png?t=1763712000000"}
    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)
    caplog.set_level(logging.INFO, logger=fs.logger.name)

    assert await fs.changed_sheets(_Runs([mina], []), "proj", direction) == []
    assert await fs.changed_sheets(_Runs([cache_bust], []), "proj", direction) == []  # O-7: not a change
    assert _shadow_lines(caplog) == []
    assert await fs.changed_sheets(_Runs([replaced], []), "proj", direction) == (["CHAR:C_MINA"] if refused else [])
    lines = _shadow_lines(caplog)
    if shadow:
        assert len(lines) == 1 and "CHAR:C_MINA" in lines[0] and "dir-1" in lines[0] and shadow in lines[0]
        assert "https://" not in lines[0]  # ids only, no address
    else:
        assert lines == []


@pytest.mark.asyncio
async def test_a_description_change_is_refused_whatever_the_marker_and_is_not_a_shadow_line(monkeypatch, caplog):
    """The pre-M0 check is untouched by S3-007: a re-described sheet refuses, marked or not, and is not logged as an
    image difference."""
    from app.services import firestore as fs

    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", True)
    caplog.set_level(logging.INFO, logger=fs.logger.name)
    for marked in (False, True):
        mina, direction = _mina_direction(marked=marked)
        both = {**mina, "description": "short", "designSheetImageRef": "https://cdn/mina-2.png"}
        assert await fs.changed_sheets(_Runs([both], []), "proj", direction) == ["CHAR:C_MINA"]
    assert _shadow_lines(caplog) == []


class _ApprovalRuns(_Runs):
    """``_Runs`` plus what the direction approval route reads and writes (S3-007 R-M1)."""

    def __init__(self, props, direction):
        super().__init__(props, [])
        self.direction, self.written = direction, []

    def direction_ref(self, *ids):
        return ("direction", ids)

    async def get_run(self, *ids):
        return {"views": {}}

    async def get_direction(self, *ids):
        return dict(self.direction)

    async def write_approval(self, ref, decide):
        approval = decide(dict(self.direction))
        self.written.append(approval)
        return approval


@pytest.mark.asyncio
@pytest.mark.parametrize(("foundation", "enforcement", "marked", "refused", "shadow"), MATRIX)
async def test_the_switches_reach_the_direction_approval(monkeypatch, foundation, enforcement, marked, refused,
                                                        shadow):
    """S3-007 R-M1 (owner decision of 2026-11-24): the approval runs the same check, so the switch matrix answers the
    same there: a replaced picture refuses the approval only with both switches on and a marked direction; a
    re-described sheet refuses it in every row."""
    from fastapi import HTTPException

    from app.api import rc3_access

    async def get_project(project_id):
        return {"ownerId": "u1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))
    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
    monkeypatch.setattr(get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)
    mina, pinned = _mina_direction(marked=marked)
    direction = {**pinned, "status": "ready", "direction": {"shots": []}, "directionDigest": "x", "checkErrors": []}
    request = route.Rc3DirectionApprovalRequest(project_id="p", run_id="r", direction_id="d", direction_digest="x")
    owner = SimpleNamespace(uid="u1", role="user")
    for sheet, refuses in (
        ({**mina, "designSheetImageRef": "https://cdn/mina-2.png"}, refused),  # the older screen: no new stamp
        ({**mina, "description": "short"}, True),  # the pre-M0 rule: whatever the switches
    ):
        runs = _ApprovalRuns([sheet], direction)
        monkeypatch.setattr(route, "get_rc3_run_service", lambda runs=runs: runs)
        if refuses:
            with pytest.raises(HTTPException) as answer:
                await route.approve_rc3_direction(request, owner)
            assert (answer.value.status_code, answer.value.detail["code"]) == (409, "sheets_changed")
            assert answer.value.detail["sheets"] == ["CHAR:C_MINA"] and runs.written == []
        else:
            await route.approve_rc3_direction(request, owner)
            assert len(runs.written) == 1


def test_sheet_pin_enforced_is_the_two_switches_anded(monkeypatch):
    from app.services import firestore as fs

    for foundation in (False, True):
        for enforcement in (False, True):
            monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", foundation)
            monkeypatch.setattr(get_settings(), "rc3_step3_sheet_pin_enforcement_enabled", enforcement)
            assert fs.sheet_pin_enforced() is (foundation and enforcement)
