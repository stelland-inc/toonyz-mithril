"""S2-A mutation remediation for ``app/core/rc3_state_v2.py``'s own lines (campaign on 688669d22). Neutral synthetic
scenes from ``tests/test_s2a_request_fixes.py``. Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import test_s2a_request_fixes as t


@pytest.fixture
def registered(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _nameless_gate_doc() -> dict:
    """The garden scenes with a gate staging gives no words for (and no Bible room): a door with no name."""
    gate = {"o_gate": ("z_garden", "z_street", "")}
    original = t.GATE
    try:
        t.GATE = gate
        return t.garden()["doc"]
    finally:
        t.GATE = original


@pytest.mark.parametrize("on", [False, True])
def test_a_blocked_door_with_no_name_gets_no_sentence(registered, on):
    from app.core import rc3_step5_request_fixes as fx

    doc = _nameless_gate_doc()
    with fx.applied(on):
        facts = t._facts(doc)
    # the engine applied the block (Ida stands by the gate at B3's start), but nothing can name the gate: no sentence
    state = v2.walk_v2(doc["sceneGraphs"]["SC_B"]["graph"])[0][2]
    assert state["openingsV2"]["o_gate"] == {"position": "ajar", "blockedBy": t.IDA}
    assert facts["B2"]["during_shot_after_start_frame"] == []
