"""#1120 step 1: ``keyframeWarn`` is on only with the CD-109 gate's three switches and the warn switch all on."""
from types import SimpleNamespace

import pytest

from app.api.routes import rc3_approvals
from app.core import rc3_video

SWITCHES = (
    "rc3_step45_consistency_enabled",
    "rc3_handoff_carry_enabled",
    "rc3_scene_graph_enabled",
    "rc3_keyframe_gate_warn_enabled",
)


def test_the_warn_switch_is_off_by_default():
    from app.config import Settings

    assert Settings.model_fields["rc3_keyframe_gate_warn_enabled"].default is False


@pytest.mark.asyncio
@pytest.mark.parametrize("off", [None, *SWITCHES])
async def test_keyframe_warn_is_true_only_with_all_four_switches_on(monkeypatch, off):
    settings = rc3_approvals.get_settings()
    for name in SWITCHES:
        monkeypatch.setattr(settings, name, name != off)
    assert rc3_video._warn_gate() is (off is None)
    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    assert config.get("keyframeWarn", False) is (off is None)
