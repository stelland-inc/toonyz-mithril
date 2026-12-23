"""``exportFree`` in /rc3-approvals/config: the export asks about money only where it can make paid sound."""
from types import SimpleNamespace

import pytest

from app.api.routes import rc3_approvals


@pytest.mark.asyncio
@pytest.mark.parametrize("graph,bed,vocal,free", [
    (True, False, False, True),
    (True, True, False, False),
    (True, False, True, False),
    (False, True, True, True),  # neither layer runs without the scene graph
])
async def test_export_is_free_only_while_no_paid_sound_can_run(monkeypatch, graph, bed, vocal, free):
    settings = rc3_approvals.get_settings()
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", graph)
    monkeypatch.setattr(settings, "rc3_sound_bed_enabled", bed)
    monkeypatch.setattr(settings, "rc3_vocal_layer_enabled", vocal)
    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    assert config.get("exportFree", False) is free
