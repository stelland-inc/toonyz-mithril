"""GD-2 (coordinator decision CD-76 b), off-baseline: what E-04's planning read sends, recorded on the **base** before
any code of GD-2 exists.

GD-2 makes E-04's storyboard look (``rc3_step3_planning.look_of``, behind ``rc3_step3_planning_enabled``) state an
approved gender in C-06's words. Everything else must stay exactly as the base made it:

- **switch off** (every setting at its own default, E-04c's ``_defaults``): every Direction (03), staging and storyboard
  (05) request of every E-04 off-baseline case, with records that **hold an approved gender** (``tests/rc4_e04_support``
  worlds ``female`` and ``gender_only``), the planning record never written, and the package the direction stores;
- **switch on, records without a gender** (worlds ``main``, ``none``; C4's episodes ``pending`` and ``suggested``, whose
  gender never counts): every request and every planning record, and the three planning blocks;
- **switch on, Direction and staging** (decision GD2-2: they state behaviour and the outfit, never a look) with records
  that hold a gender: every 03 and staging request and their planning record, and the two blocks;
- **switch on, a look of nothing but a gender** (C-06's ``gender_only`` rule): world ``gender_only``'s storyboard
  request, C4's ``gender_only`` and ``gender_face`` episodes' looks, and world ``gender_costume``'s look in the scene that
  changes the outfit (only the gender would be left: decision GD2-3).

The fixture (``fixtures/e04_gender_off_baseline.json``) holds the SHA-256 of each part. Written with
``E04_GENDER_BASELINE_WRITE=<path>`` on a ``git archive`` of the base with only this file and the support's worlds
added. Offline and $0.

Recorded again on 2026-12-19 on a ``git archive`` of 4f458e939 (where the writer first gave the old file byte for byte)
with only two deliberate changes copied in: ``model_text`` sends a Korean-only value as typed (owner decision), and the
planning record's ``sent`` is a list of maps (Firestore refuses a list inside a list).
"""

from __future__ import annotations

import concurrent.futures
import copy
import hashlib
import json
import os
from pathlib import Path

import pytest

from app.core import rc3_step3_package as K
from app.core import rc3_step3_planning as P
from tests import rc4_e04_support as w
from tests import test_identity_gender as c4
from tests import test_rc4_e04_planning_off_baseline as base
from tests.test_rc3_direction_handler import env  # noqa: F401 - env is a fixture
from tests.test_rc4_e04c_off_baseline import _defaults
from tests.test_rc4_render_c06_approved_look import script as c06_script
from tests.test_rc4_render_off_baseline import _norm

GOLDEN = Path(__file__).parent / "fixtures" / "e04_gender_off_baseline.json"
WRITE = os.environ.get("E04_GENDER_BASELINE_WRITE")
BASE = "d7ff5c6e6+pd-prompts-a20735f0f"  # re-recorded at the 2026-12-05 sandbox sync: only the PD's 2026-12-04 prompt text and versions moved
# PV12-F3 (2026-12-06): re-recorded on the slice base 44f79e546 with only the marks wording changed; HEAD writes the same.
BASE = f"{BASE}+pv12-f3"
# CD-104 (2026-12-08): re-recorded on 6f823e57d. Only the 03 reading call moved, in the 12 Direction cases of the two
# reading arms: its system text (the watcher craft bullet) and meta.prompt_version v4.step3-v1 -> v5.step3-v1, checked
# call by call against the base 21950b0d3. Nothing else changed.
BASE = f"{BASE}+cd104"
# 12-18 (Gemini 4 Neon, 2b6443b9d): re-recorded on 2b6443b9d, where Direction (03, its editor and staging) is fixed
# on gemini-4-neon whatever the run's model; only the model of those requests moved (and the hashes holding it).
BASE = f"{BASE}+neon-2b6443b9d"
OUT: dict[str, dict[str, str]] = {}
ON = ("rc3_step3_planning_enabled",)
SCRIPT = {"scenes": [w.E4_S1, w.E4_S2]}

# (world, switch on): which jobs are recorded. Off: every case, records with a gender. On: everything for the worlds
# without a gender and for ``gender_only``; only Direction and staging for ``female`` (its storyboard is GD-2's change).
JOBS = {
    ("female", False): ("direction", "storyboard"),
    ("gender_only", False): ("direction", "storyboard"),
    ("main", True): ("direction", "storyboard"),
    ("none", True): ("direction", "storyboard"),
    ("gender_only", True): ("direction", "storyboard"),
    ("female", True): ("direction",),
}
C4_EPISODES = ("pending", "suggested", "female", "veiled", "blind", "state_only", "gender_only", "gender_face")
# C4 episodes whose storyboard is the base's: no counting gender, or a look of nothing but a gender.
C4_SAME_LOOK = ("pending", "suggested", "gender_only", "gender_face")


def _hash(value) -> str:
    return hashlib.sha256(json.dumps(_norm(value), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _check(key: str, part: str, value) -> None:
    digest = _hash(value)
    if WRITE:
        OUT.setdefault(key, {})[part] = digest
        return
    assert digest == json.loads(GOLDEN.read_text())["scenarios"][key][part], (key, part)


def _planning(writes) -> list:
    return [x["step3Planning"] for x in writes if "step3Planning" in x]


def world_package(name: str):
    e = w.world(name)
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        read = pool.submit(e.read).result()
    return K.build(read, episode=w.PROJECT_ID, script=copy.deepcopy(SCRIPT), paragraphs=w.paragraphs())


@pytest.mark.asyncio
@pytest.mark.parametrize("world,on,case", [(wo, on, c) for (wo, on), kinds in JOBS.items() if "direction" in kinds
                                           for c in base.DIRECTION_CASES])
async def test_direction_and_staging_requests_are_the_base_s(env, monkeypatch, world, on, case):  # noqa: F811
    settings = _defaults(monkeypatch)
    monkeypatch.setattr(settings, "gemini_api_key", "key")  # the handler fixture's fake key, which the defaults clear
    job = base.DirectionJob(env, monkeypatch, base.DIRECTION_CASES[case], on=ON if on else (), world=world)
    result = await job.run()
    assert result["status"] == "completed", result
    got = base.hashes(job.sent)
    planning = _planning(env.runs.writes)
    if not on:
        assert planning == [], "the switch off writes no planning record"
        if case in base.recorded()["cases"]:  # E-04's own off-baseline: a gender changes nothing with the switch off
            assert got == base.recorded()["cases"][case]
    _check(f"direction:{world}:{'on' if on else 'off'}:{case}", "requests", got)
    _check(f"direction:{world}:{'on' if on else 'off'}:{case}", "planning", planning)
    _check(f"direction:{world}:{'on' if on else 'off'}:{case}", "stored", [p[3] for p in job.puts])


@pytest.mark.asyncio
@pytest.mark.parametrize("world,on,case", [(wo, on, c) for (wo, on), kinds in JOBS.items() if "storyboard" in kinds
                                           for c in base.STORYBOARD_CASES])
async def test_storyboard_requests_are_the_base_s(monkeypatch, world, on, case):
    _defaults(monkeypatch)
    job = base.StoryboardJob(monkeypatch, base.STORYBOARD_CASES[case], on=ON if on else (), world=world)
    result = await job.run()
    assert result["status"] == "completed", result
    got = base.hashes(job.sent)
    planning = _planning(job.runs.writes)
    if not on:
        assert planning == [] and got == base.recorded()["cases"][case]
    _check(f"storyboard:{world}:{'on' if on else 'off'}:{case}", "requests", got)
    _check(f"storyboard:{world}:{'on' if on else 'off'}:{case}", "planning", planning)


@pytest.mark.parametrize("world", ["main", "none", "female", "gender_only", "gender_costume"])
def test_the_planning_blocks_are_the_base_s(world):
    built = world_package(world)
    out = {"outfits": P.outfits_block(built, SCRIPT), "direction": P.direction_block(built, SCRIPT)}
    if world in ("main", "none", "gender_only"):
        out["storyboard"] = {"+".join(h) or "-": P.storyboard_block(built, SCRIPT, h) for h in ((), ("C_HAYUN",))}
    if world == "gender_costume":
        # GD2-3: the scene changes her outfit (no costume words), so only the gender would be left: no look, as at base.
        out["look_E4_S2"] = [P.look_of(built, "C_HAYUN", "E4_S2", h) for h in (False, True)]
    _check(f"blocks:{world}", "blocks", out)


@pytest.mark.parametrize("name", C4_EPISODES)
def test_c4_episodes_plan_as_the_base(name):
    built = c4.package(name, "P0001")
    story = c06_script("P0001")
    out = {"outfits": P.outfits_block(built, story), "direction": P.direction_block(built, story)}
    if name in C4_SAME_LOOK:
        out["storyboard"] = {"+".join(h) or "-": P.storyboard_block(built, story, h) for h in ((), ("C_HAYUN",))}
        out["look"] = [P.look_of(built, "C_HAYUN", "SC1", h) for h in (False, True)]
    _check(f"c4:{name}", "blocks", out)


def test_every_setting_at_its_default(monkeypatch):
    settings = _defaults(monkeypatch)
    _check("settings", "defaults", {"rc3_step3_planning_enabled": settings.rc3_step3_planning_enabled,
                                    "rc4_approved_look_text_enabled": settings.rc4_approved_look_text_enabled,
                                    "rc4_sheet_from_record_enabled": settings.rc4_sheet_from_record_enabled})


def test_zz_the_baseline_covers_every_scenario():
    keys = {f"{kind}:{wo}:{'on' if on else 'off'}:{c}" for (wo, on), kinds in JOBS.items() for kind in kinds
            for c in (base.DIRECTION_CASES if kind == "direction" else base.STORYBOARD_CASES)}
    keys |= {f"blocks:{x}" for x in ("main", "none", "female", "gender_only", "gender_costume")}
    keys |= {f"c4:{x}" for x in C4_EPISODES} | {"settings"}
    if WRITE:
        Path(WRITE).write_text(json.dumps({"base": BASE, "scenarios": OUT}, indent=1, sort_keys=True) + "\n")
        return
    golden = json.loads(GOLDEN.read_text())
    assert golden["base"] == BASE
    assert set(golden["scenarios"]) == keys
