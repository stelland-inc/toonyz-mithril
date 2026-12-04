"""Step 4 blocking: the page's tests run on a plan the server really gives (``src/lib/rc3/__fixtures__/blockingPlan.json``).

The page cannot import the backend, so the contract between them is a file: this test keeps it equal to what the plan is
now, and the page's tests read it. To write it again after a deliberate change:
``WRITE_BLOCKING_FIXTURE=1 python -m pytest tests/test_rc3_blocking_fixture.py``. Synthetic; $0."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from app.core import rc3_blocking as blocking
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from tests import rc3_blocking_support as t

FIXTURE = Path(__file__).resolve().parents[2] / "src" / "lib" / "rc3" / "__fixtures__" / "blockingPlan.json"


@pytest.fixture
def content(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    stored, script = t.sample()
    return {"codes": sorted(blocking.CODES), "groups": sorted(blocking.GROUPS), "plan": blocking.plan(stored, script, t.ROOMS)}


def test_the_page_s_fixture_is_what_the_server_gives(content):
    if os.environ.get("WRITE_BLOCKING_FIXTURE"):
        FIXTURE.parent.mkdir(parents=True, exist_ok=True)
        FIXTURE.write_text(json.dumps(content, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    assert json.loads(FIXTURE.read_text(encoding="utf-8")) == content


def test_the_sample_has_findings_and_both_kinds_of_room(content):
    plan = content["plan"]
    assert [s["layout"]["source"] for s in plan["scenes"]] == ["room", "staging"]
    assert sorted((f["code"], f["shotId"]) for f in plan["findings"]) == [
        ("AXIS_CROSSED", "S01_SH06"), ("BEHIND_CLOSED_DOOR", "S02_SH01"), ("FACE_HIDDEN", "S01_SH04"),
        ("MOVES_WHILE_SEATED", "S01_SH07")]
