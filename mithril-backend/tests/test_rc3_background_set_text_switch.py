"""#1121 step 1: ``backgroundSetText`` in /rc3-approvals/config follows ``rc3_background_set_text_enabled`` (off by default)."""
from types import SimpleNamespace

import pytest

from app.api.routes import rc3_approvals


def test_the_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields["rc3_background_set_text_enabled"].default is False


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_config_follows_the_switch(monkeypatch, on):
    monkeypatch.setattr(rc3_approvals.get_settings(), "rc3_background_set_text_enabled", on)
    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    assert config["backgroundSetText"] is on
