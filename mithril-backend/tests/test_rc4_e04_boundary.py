"""PV12b-F1 / F2 / F3 in the direction job: the job stages with ``V4Staging.boundary`` and ``V4Staging.items`` (the run's
StoryPack entity IDs, ``rc3_staging.story_entities``) exactly when it stages with ``refine``: ``rc3_step3_planning_enabled``,
the v4 path and Step 3 planning that sends something. Off, or with nothing approved, or on the v1 path: never.

The job is real (the E-04 off-baseline harness); only the provider is a recording fake. Offline and $0."""

from __future__ import annotations

import pytest

from app.core import rc3_staging
from tests.test_rc4_e04_refinement import INJURED_CASE, ON, _run, staged  # noqa: F401 - staged is a fixture

XFAIL = pytest.mark.xfail(strict=True, reason="PV12b-F1/F2/F3: not built yet (xfail-first)")


@pytest.fixture
def packs(monkeypatch):
    got = []
    real = getattr(rc3_staging, "story_entities", None)

    def spy(pack):
        got.append(pack)
        return frozenset({"I_SPY", "C_SPY"})

    monkeypatch.setattr(rc3_staging, "story_entities", spy, raising=False)
    return got


@pytest.mark.asyncio
@XFAIL
async def test_the_job_crosses_boundaries_exactly_when_it_refines(monkeypatch, staged, packs):  # noqa: F811
    await _run(monkeypatch, on=ON)
    await _run(monkeypatch)
    await _run(monkeypatch, on=ON, world="none")
    assert [(v4.refine, v4.boundary) for v4 in staged] == [(True, True), (False, False), (False, False)]
    [pack] = packs  # read once, from the run the job read: its StoryPack
    assert isinstance(pack, dict) and "entities" in pack
    assert staged[0].items == frozenset({"I_SPY", "C_SPY"})
    assert staged[1].items == frozenset() and staged[2].items == frozenset()


@pytest.mark.asyncio
async def test_the_v1_path_never_crosses(monkeypatch, staged, packs):  # noqa: F811
    await _run(monkeypatch, case={**INJURED_CASE, "path": "constrained"}, on=ON)
    assert staged == [None] and packs == []
