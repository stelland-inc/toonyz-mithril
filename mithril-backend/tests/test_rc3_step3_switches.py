"""Step 3 M0 (S3-001): the Step 3 switches are off by default, in no quality profile, and the page reads them from
the server's config. Part b of S3-004 only ever counts together with the foundation switch.
"""

from types import SimpleNamespace

import pytest

from app.api.routes import rc3_approvals as route
from app.config import Settings, get_settings
from app.core.rc3_profiles import PROFILES

USER = SimpleNamespace(uid="u1", role="user")
SWITCHES = ("rc3_step3_foundation_enabled", "rc3_step3_sheet_prompt_guard_enabled")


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


@pytest.mark.asyncio
@pytest.mark.parametrize(("on", "expected"), [(False, []), (True, ["CHAR:C_MINA"])])
async def test_the_switch_reaches_the_server_sheet_check(monkeypatch, on, expected):
    """S3-007: the server's sheets-changed check (every refusing route goes through ``changed_sheets``) compares the
    pinned image exactly when the Step 3 switch is on."""
    from app.core import rc3_direction
    from app.services import firestore as fs

    mina = {"id": "p1", "name": "C_MINA", "category": "character", "description": "tall", "sheetDrawnAt": 100,
            "designSheetImageRef": "https://cdn/mina.png"}
    built = rc3_direction.build_assets([mina], [])
    direction = {"assetSources": built["assetSources"], "sheetPin": built["sheetPin"]}
    replaced = {**mina, "designSheetImageRef": "https://cdn/mina-2.png"}  # the older screen: no new stamp
    monkeypatch.setattr(get_settings(), "rc3_step3_foundation_enabled", on)
    assert await fs.changed_sheets(_Runs([mina], []), "proj", direction) == []
    assert await fs.changed_sheets(_Runs([replaced], []), "proj", direction) == expected
