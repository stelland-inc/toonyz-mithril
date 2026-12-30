"""E-04c (E04B-D1 option b, E04B-D3; AC-R4, AC-E04B-6): the off-baseline, recorded on the base ``a600340b4`` before any
code of E-04c exists.

E-04c adds, behind ``rc3_step3_planning_enabled`` (off in every environment): the storyboard (05) comparing the package
it builds with the one stored for its direction (``step3Planning.directionPackage``), the Direction submit route writing
a copy of the gate's answer onto the direction (``step3Gate``), and the page config saying the switch is on. With the
switch off each of these must be exactly as on the base. For every case the fixture holds the SHA-256 of:

- the storyboard job (E-04a's harness, ``tests/test_rc4_e04_planning_off_baseline.py``: the real handler, only the
  provider, the run service and the stores faked): **every** write to the storyboard document, in order; the job's
  status calls and failures; what it returned; the 05 request (the same hashes E-04a's baseline holds); the source
  reads, the Step 3 store reads, the person checks and the stored-package reads (none);
- the Direction submit route (E-04b's harness, ``tests/test_rc3_step3_gate_route.py``): the answer, every run-service
  read and write, the gate records written, the spend checks and the queued jobs, with and without an override field;
- the page config (``GET /rc3-approvals/config``): the whole answer, with every Step 3 switch off, and with the Step 3
  foundation and records switches on but the planning switch off.

Every case first sets every setting to its own default (the shell and env files left out), so a setting another test
file left changed cannot move a hash (the storyboard's ``runConfig`` is a digest of all of them). Recorded first on the
base without that step (``9b16c449b``); re-recorded on a ``git archive`` of the base with it, after the first run in a
45-file targeted set showed the storyboard writes moving with a setting left changed by an earlier file
(``03-evidence/E1b-off-baseline-rerecorded-on-base.txt``).

Re-recording is only for a deliberate, recorded change: ``E04C_WRITE_OFF_BASELINE=1 pytest
tests/test_rc4_e04c_off_baseline.py``. Offline and $0.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.api.routes import rc3_approvals
from app.api.routes import rc3_direction_jobs as route
from app.services import rc3_direction_step3
from tests import test_rc4_e04_planning_off_baseline as base

FIXTURE = Path(__file__).parent / "fixtures" / "rc4_e04c_off_baseline.json"
WRITE = os.environ.get("E04C_WRITE_OFF_BASELINE") == "1"
BASE = "8017223a6+pd-prompts-a20735f0f+adaptation-rules-49532c4a9"  # re-recorded at the integration merge (C-12 added a setting and a
# config key since a600340b4), at the 2026-12-05 sandbox sync (the PD's 2026-12-04 prompt text and versions; sandbox's
# rc3_candidates_enabled, off, in runConfig) and at the 2026-12-06 sandbox sync (#1078 records rc4_adaptation_rules_enabled,
# off, in runConfig; the only difference, docs/audit/sync-sandbox-2026-12-06/fixture_proof/), and for CD-105 (2026-12-08:
# rc3_handoff_carry_enabled, off, in runConfig; the three storyboard 'writes' digests only, the writes without runConfig
# equal to 4cbf6cf7e's, cd105-2026-12-08/02-build-report.md), and for CD-109 (2026-12-09: rc3_step45_consistency_enabled,
# off, in runConfig; re-recorded on a git archive of 541bb508b with only app/config.py's new field, and the CD-109 tree
# with every change gives the same three storyboard 'writes' digests), and for S2-A (2026-12-09:
# rc3_step5_request_fixes_enabled, off, in runConfig; re-recorded on a git archive of 58ed32939 with only app/config.py's
# new field, and the S2-A tree with every change gives the same three storyboard 'writes' digests), and for the world
# model prototype (2026-12-10: rc3_world_model_enabled and rc3_world_guide_enabled, off, in runConfig; re-recorded on a
# git archive of b29d33faf with only app/config.py's two new fields, and the world-model tree with every change gives the
# same three storyboard 'writes' digests), and for hands off the door (2026-12-14: rc3_door_hands_off_enabled, off, in
# runConfig; re-recorded on a git archive of 2c330bcea with only app/config.py's new field, and the hands-off tree with
# every change gives the same three storyboard 'writes' digests), and at the 2026-12-16 sandbox sync (sandbox's #1120 rc3_keyframe_gate_warn_enabled and #1121 rc3_background_set_text_enabled, both
# off, in runConfig; re-recorded on a git archive of b3e78ce49 with only sandbox's app/config.py change, and the merged
# tree gives the same three storyboard 'writes' digests; the two page configs gain #1121's 'backgroundSetText' key, false,
# and without it equal b3e78ce49's digests; docs/audit/sandbox-sync-2026-12-16/fixture_proof/), and for the production
# overhaul (2026-12-18: rc4_qa_story_severity_enabled, rc4_shot_contract_enabled, rc3_story_reasoning_enabled, off, in
# runConfig; re-recorded on a git archive of 2b6443b9d with only app/config.py's three new fields, and the merged tree
# gives the same three storyboard 'writes' digests), and for the direction and storyboard audit (2026-12-19:
# rc4_cast_gate_enabled, rc4_shot_intent_enabled, rc3_story_repair_enabled, off, in runConfig; re-recorded on a git archive
# of 39ea450b4 with only this branch's app/config.py, and the branch gives the same three storyboard 'writes' digests)
# gives the same three storyboard 'writes' digests, and for the place plan (2026-12-19: rc3_place_plan_enabled, off, in
# runConfig; re-recorded on a git archive of 39ea450b4 with only app/config.py's new field, and the place-plan tree with
# every change gives the same three storyboard 'writes' digests), and for the look at a place's pictures (2026-12-20:
# rc3_room_check_enabled, off, in runConfig; re-recorded on a git archive of 484b124d9 with only app/config.py's new field,
# and the tree with every change gives the same three storyboard 'writes' digests), and for the picture model choice (2026-12-29,
# #1200: the two page configs gain the 'imageModels' key, and without it equal the digests recorded before; the same day
# 'imageModels' gained OpenAI's key flag and price, and only the two page config digests were re-recorded; 2026-12-30: it
# gained Seedream 5.5's price, and without it equals the digests recorded before)


def _sha(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def recorded() -> dict[str, Any]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _write(name: str, got: dict[str, Any]) -> None:
    data = recorded() if FIXTURE.exists() else {"base": BASE, "cases": {}}
    data["cases"][name] = got
    FIXTURE.write_text(json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def _check(name: str, got: dict[str, Any]) -> None:
    got = json.loads(json.dumps(got, ensure_ascii=False, default=str))  # tuples as the fixture holds them: lists
    if WRITE:
        _write(name, got)
        return
    assert got == recorded()["cases"][name]


def _defaults(monkeypatch) -> Any:
    """Every setting at its own default, the shell and env files left out; returns the settings object. A default that
    holds this checkout's own folder (a font or store path) holds ``<backend>`` in its place, so the record does not
    depend on where the tree is (the base is recorded in a ``git archive`` copy)."""
    from app.config import Settings, get_settings

    for name in Settings.model_fields:
        monkeypatch.delenv(name.upper(), raising=False)
    defaults = Settings(_env_file=None)
    settings = get_settings()
    here = str(Path(__file__).resolve().parents[1])
    for name in Settings.model_fields:
        value = getattr(defaults, name)
        if isinstance(value, str) and here in value:
            value = value.replace(here, "<backend>")
        monkeypatch.setattr(settings, name, value)
    return settings


# --- the storyboard job ------------------------------------------------------------------------------------------------


STORED = {"schema": "rc3.step3.package.v2", "status": "STORED", "digest": "d", "versions": {}, "packageJson": "{}"}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(base.STORYBOARD_CASES))
async def test_the_storyboard_job_is_byte_identical_to_the_off_baseline(monkeypatch, name):
    # Every setting at its own default first (the storyboard's ``runConfig`` is a digest of all of them, so a setting
    # another test file left changed would move it); the harness then pins the RC3 / RC4 switches as E-04a's does.
    _defaults(monkeypatch)
    job = base.StoryboardJob(monkeypatch, base.STORYBOARD_CASES[name])
    stored_reads: list[tuple[str, str, str]] = []

    async def get_package(project_id, run_id, direction_id):
        stored_reads.append((project_id, run_id, direction_id))
        return copy.deepcopy(STORED)

    # E-04c's own read, where it exists (absent on the base, where nothing calls it): a stored package is there to read.
    monkeypatch.setattr(rc3_direction_step3, "get_package", get_package, raising=False)
    result = await job.run()
    assert result["status"] == "completed", result
    assert stored_reads == []
    assert not any("step3Planning" in x for x in job.runs.writes)
    got = {
        "writes": _sha(job.runs.writes),
        "writeKeys": [sorted(x) for x in job.runs.writes],
        "statuses": _sha([str(s) for s in job.queue.statuses]),
        "failures": _sha(job.queue.failures),
        "result": _sha(result),
        "requests": base.hashes(job.sent),
        "reads": job.reads,
        "storeCalls": job.store.calls,
        "checks": job.checks,
        "storedReads": stored_reads,
    }
    _check(f"storyboard:{name}", got)


# --- the Direction submit route ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("override", ["none", "override", "garbage"])
@pytest.mark.parametrize("auto", [False, True])
async def test_the_direction_submit_is_byte_identical_to_the_off_baseline(monkeypatch, rc3_project_access_allowed,
                                                                          override, auto):
    from tests import test_rc3_step3_gate_route as gate_route

    _defaults(monkeypatch)
    world = gate_route.World(monkeypatch, on=False, verdict=gate_route.STOP, approvers=())
    value = {"none": None, "override": {"reason": gate_route.REASON, "ids": ["C_MIRA"]},
             "garbage": "anything at all"}[override]
    response = await route.submit_rc3_direction_job(gate_route.request(override=value, auto=auto), gate_route.OTHER)
    got = {
        "type": type(response).__name__,
        "response": _sha(response.model_dump()),
        "reads": world.reads,
        "updates": _sha(world.updates),
        "puts": _sha(world.puts),
        "verdicts": _sha(world.verdicts),
        "created": len(world.created),
        "queued": world.queued,
        "spends": world.spends,
        "failedJobs": world.failed_jobs,
    }
    _check(f"submit:{override}:{'auto' if auto else 'manual'}", got)


# --- the page config ---------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("records", [False, True])
async def test_the_page_config_is_byte_identical_to_the_off_baseline(monkeypatch, records):
    settings = _defaults(monkeypatch)
    assert settings is rc3_approvals.get_settings()
    if records:
        for name in ("rc3_step3_foundation_enabled", "rc3_step3_records_enabled"):
            monkeypatch.setattr(settings, name, True)
    assert settings.rc3_step3_planning_enabled is False
    config = await rc3_approvals.rc3_config(SimpleNamespace(uid="u1", role="user"))
    _check(f"config:{'records' if records else 'closed'}", {"keys": sorted(config), "config": _sha(config)})


def test_the_baseline_covers_what_it_says():
    """Recorded on the base: the three storyboard arms (records closed, open, open with the room block), six submits
    (no override, an override, a field that is no override; manual and automatic) and two configs."""
    data = recorded()
    assert data["base"] == BASE
    cases = data["cases"]
    assert set(cases) == {*(f"storyboard:{n}" for n in base.STORYBOARD_CASES),
                          *(f"submit:{o}:{a}" for o in ("none", "override", "garbage") for a in ("auto", "manual")),
                          "config:closed", "config:records"}
    # The storyboard's 05 request is E-04a's recorded one, and records open read the package nowhere while off.
    for name in base.STORYBOARD_CASES:
        assert cases[f"storyboard:{name}"]["requests"] == base.recorded()["cases"][name]
        assert cases[f"storyboard:{name}"]["storeCalls"] == [] and cases[f"storyboard:{name}"]["storedReads"] == []
    assert "step3Planning" not in cases["config:closed"]["keys"]
