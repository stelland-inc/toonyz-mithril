"""RC4 SA-P4 P4-D-4b (AS-14): a v4 direction's ``derivedInputs``, the fingerprint of what its derived fields were computed
from.

- **B1, coverage (R1).** Every input of P4-D-4a's inventory has an entry. Changing one input changes only its own digest,
  and changing one source the job reads changes exactly the digests of the inputs that read it.
- **B2, statuses.** A failed read is ``failed`` and a gate that is off is ``off``, each with no digest; a read the job
  made but that was never observed is ``failed``.
- **B3.** ``settings`` are the 12 flags the job ran with, and ``fields`` the derived fields it wrote, in its order.
- **B4.** v1 directions carry no fingerprint and are unchanged (``test_rc3_derived_golden``); the key stays under 4 KiB.
- **B5.** Each digest is the SHA-256 of the canonical JSON of the exact value the job used: the same after a JSON round
  trip and under ``PYTHONHASHSEED`` 0, 1 and 4242.

The job stays fail-open: a fingerprint that cannot be built is left out. Offline and $0.
"""

from __future__ import annotations

import asyncio
import copy
import datetime
import json
import logging
import math
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import rc3_derived
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.services import rc3_derived_inputs as inputs_
from app.workers.handlers import rc3_direction_generation as handler
from tests import test_rc3_derived_golden as golden
from tests.test_rc3_derived import _strict_inputs

BACKEND = Path(__file__).resolve().parents[1]
OK, FAILED, OFF = rc3_derived.OK, rc3_derived.FAILED, rc3_derived.OFF
ALL_ON = golden.combos()["all-on"]


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def _v4(combo: str = "all-on", variant: str = "populated") -> dict[str, Any]:
    return golden.run_v4_job(golden.combos()[combo], variant)[1]


def _v4_script() -> dict[str, Any]:
    by_id = {x["scene_id"]: x for x in golden.s.load("script_scenes.json")}
    return {"scenes": [by_id["S02_MEETING"], by_id["S03_WARNING"]]}


# --- the fingerprint itself -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("combo", ["all-on", "mode:shadow", "mode:off"])
def test_a_v4_direction_records_each_input_s_digest_of_the_exact_value_the_job_used(combo, registry):
    doc = _v4(combo)
    fingerprint = doc["derivedInputs"]
    flags = golden.combos()[combo]
    assert fingerprint["version"] == 1 and set(fingerprint) == {"version", "fields", "settings", "inputs"}
    assert list(fingerprint["inputs"]) == list(rc3_derived.INPUTS)  # R1: the whole P4-D-4a inventory
    run = golden._run_doc(_v4_script(), "populated")
    strict, statuses = asyncio.run(_strict_inputs(run, flags, "populated"))
    used = {**strict, "assets": golden.ASSETS, "script": run["script"],
            "timelineOverrides": run.get("sceneTimelineOverrides"), "timelineAnchors": run.get("sceneTimelineAnchors")}
    for name, entry in fingerprint["inputs"].items():
        if name == "ledgerFactsShadow" and flags["rc3_entity_registry_mode"] != "shadow":
            assert entry == {"status": OFF, "sha256": None}
            continue
        assert entry == {"status": OK, "sha256": rc3_derived.digest(used[name])}, name
    assert fingerprint["settings"] == {name: flags[name] for name in rc3_derived.FLAGS}  # B3
    assert fingerprint["fields"] == [f for f in rc3_derived.DERIVED_FIELDS if f in doc]  # B3, in the job's order
    assert len(json.dumps(fingerprint, ensure_ascii=False).encode()) < 4096  # B4


def test_v1_directions_carry_no_fingerprint(registry):
    for label, scenes in (golden._features(), golden._stamped_ref(), golden._coverage()):
        for combo in ("all-on", "mode:shadow"):
            _, doc = golden.run_job(scenes, golden.FIX, golden.combos()[combo], "populated")
            assert "derivedInputs" not in doc, (label, combo)
    assert inputs_.recorded() == {}  # nothing is kept outside a job's recording


# --- B2: statuses -----------------------------------------------------------------------------------------------------


def _expected(flags: dict[str, Any], variant: str) -> dict[str, str]:
    """What each input's status must be for a v4 job over the golden's fake services."""
    mode, world_on = flags["rc3_entity_registry_mode"], flags["rc3_world_state_enabled"]
    index_fails = variant == "fail:index" and mode == "on"
    world = OFF if not world_on else FAILED if variant == "fail:ledger" or index_fails else OK
    timelines_on = flags["rc3_timeline_state_enabled"] and flags["rc3_story_timeline_enabled"]
    anchored = variant != "plain"
    # The flashback states are read only with a world state, and only for an anchored flashback.
    scene = (OFF if not timelines_on else OK if world != OK
             else FAILED if anchored and (variant == "fail:order" or index_fails) else OK)
    abilities = (OFF if not (world_on and flags["rc3_abilities_enabled"])
                 else FAILED if variant in ("fail:abilities", "fail:glossary") else OK)
    relations = (OFF if not (world_on and flags["rc3_relationships_enabled"])
                 else FAILED if variant in ("fail:profiles", "fail:glossary") else OK)
    carry = flags["rc3_carry_forward_enabled"]
    ledger = OFF if not carry else FAILED if variant == "fail:ledger" or index_fails else OK
    shadow = (OFF if not (carry and mode == "shadow")
              else FAILED if variant in ("fail:ledger", "fail:index") else OK)
    return {"worldState": world, "sceneWorld": scene, "abilities": abilities, "relations": relations,
            "ledgerFacts": ledger, "ledgerFactsShadow": shadow, "assets": OK, "script": OK, "timelineOverrides": OK,
            "timelineAnchors": OK}


CASES = [(combo, "populated") for combo in golden.combos()]
CASES += [(combo, variant) for combo in ("all-on", "mode:shadow") for variant in golden.VARIANTS[1:]]


@pytest.mark.parametrize(("combo", "variant"), CASES)
def test_each_status_follows_its_read_and_its_gates(combo, variant, registry):
    inputs = _v4(combo, variant)["derivedInputs"]["inputs"]
    assert {name: entry["status"] for name, entry in inputs.items()} == _expected(golden.combos()[combo], variant)
    for name, entry in inputs.items():
        assert (entry["sha256"] is None) == (entry["status"] != OK), name  # only ok carries a digest
        assert entry["sha256"] is None or len(entry["sha256"]) == 64


def test_every_status_is_reached_in_the_matrix():
    seen = {(name, status) for combo, variant in CASES
            for name, status in _expected(golden.combos()[combo], variant).items()}
    for name in rc3_derived.INPUTS[:6]:
        assert {(name, OK), (name, OFF), (name, FAILED)} <= seen, name


@pytest.mark.parametrize("unobserved", ["ledger", "world"])
def test_a_read_made_but_never_observed_is_failed(unobserved, monkeypatch, registry):
    """A stand-in for the job's own reader shows nothing of what was read: fail-closed for accepting, never for the job."""

    async def no_conflicts(project_id, direction, graphs, skip=frozenset(), by_entity=False, locations=None):
        return []

    async def no_world(project_id):
        return None

    with pytest.MonkeyPatch.context() as mp:
        if unobserved == "ledger":
            mp.setattr(handler, "_ledger_conflicts", no_conflicts)
        else:
            mp.setattr(handler, "_world_state", no_world)
        result, doc = golden.run_v4_job(ALL_ON, "populated")
    assert result["status"] == "completed"
    inputs = doc["derivedInputs"]["inputs"]
    name = "ledgerFacts" if unobserved == "ledger" else "worldState"
    assert inputs[name] == {"status": FAILED, "sha256": None}

    async def some_world(project_id):
        return []

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(handler, "_world_state", some_world)
        _, doc = golden.run_v4_job(ALL_ON, "populated")
    assert doc["derivedInputs"]["inputs"]["worldState"] == {"status": OK, "sha256": rc3_derived.digest([])}


# --- B1: one input, one digest ----------------------------------------------------------------------------------------


def _base() -> tuple[dict[str, Any], dict[str, str]]:
    values = {name: {"value": name, "list": [1, 2]} for name in rc3_derived.INPUTS}
    return values, dict.fromkeys(rc3_derived.INPUTS, OK)


def test_changing_one_input_changes_only_its_own_digest():
    values, statuses = _base()
    base = rc3_derived.derived_inputs(values, statuses, ALL_ON, {"soundPlan": 1})
    assert rc3_derived.derived_inputs(copy.deepcopy(values), dict(statuses), ALL_ON, {"soundPlan": 1}) == base
    for name in rc3_derived.INPUTS:
        changed = rc3_derived.derived_inputs({**values, name: {**values[name], "list": [1, 3]}}, statuses, ALL_ON,
                                             {"soundPlan": 1})
        differ = [n for n in rc3_derived.INPUTS if changed["inputs"][n] != base["inputs"][n]]
        assert differ == [name] and {k: changed[k] for k in ("fields", "settings")} == {
            k: base[k] for k in ("fields", "settings")}
    for flag in rc3_derived.FLAGS:
        flipped = {**ALL_ON, flag: "off" if flag == "rc3_entity_registry_mode" else False}
        changed = rc3_derived.derived_inputs(values, statuses, flipped, {"soundPlan": 1})
        assert changed["inputs"] == base["inputs"] and changed["settings"][flag] != base["settings"][flag]
    assert rc3_derived.derived_inputs(values, statuses, ALL_ON, {"soundPlan": 1, "shotStates": 1})["fields"] == [
        "shotStates", "soundPlan"]


def _perturbed(monkeypatch, what: str) -> None:
    """One source the job reads, changed."""
    if what == "earlier ledger":
        monkeypatch.setattr(golden, "LEDGER", [*golden.LEDGER, golden._fact("ep1", golden.HOST, "condition", "bruised",
                                                                            key="bruise", scope="arc")])
    elif what == "series ledger":
        monkeypatch.setattr(golden, "SERIES_ONLY", [*golden.SERIES_ONLY, golden._fact(
            "ep1", golden.VISITOR, "condition", "limping", key="leg", scope="arc")])
    elif what == "identity index":
        monkeypatch.setattr(golden, "INDEX", {"keys": {**golden.INDEX["keys"],
                                                       "ep1": {golden.HOST: "host", golden.VISITOR: "host"}}})
    elif what == "an earlier episode's own fact":  # one ep1 never supersedes, so the episode order matters
        monkeypatch.setattr(golden, "LEDGER", [*golden.LEDGER, golden._fact("ep0", golden.VISITOR, "condition",
                                                                            "freckled", key="freckles", scope="arc")])
    elif what == "episode order":
        monkeypatch.setattr(golden, "ORDER", {"order": {"ep1": 0, "ep0": 1, golden.PROJECT: 2}})
    elif what == "ability profile":
        monkeypatch.setattr(golden, "ABILITY", {**golden.ABILITY, "look": "a bright glow"})
    elif what == "relationship profile":
        monkeypatch.setattr(golden, "RELATIONSHIP", {**golden.RELATIONSHIP, "label": "mother"})
    elif what == "identity profile":
        monkeypatch.setattr(golden, "IDENTITY", {**golden.IDENTITY, "look": "golden eyes"})
    elif what == "glossary":
        monkeypatch.setattr(golden, "GLOSSARY", [{**golden.GLOSSARY[0], "variants": [
            {"id": golden.HOST}, {"id": f"{golden.HOST}_OLD"}]}, golden.GLOSSARY[1]])
    elif what == "assets":
        monkeypatch.setattr(golden, "ASSETS", [*golden.ASSETS, {"asset_id": "CHAR:X", "kind": "character",
                                                                "entity_ref": "X"}])
    else:
        real = golden._run_doc

        def run_doc(script, variant):
            run = real(copy.deepcopy(script), variant)
            if what == "script":
                run["script"]["scenes"][0]["beats"][0]["text"] += " (a changed line)"
            elif what == "overrides":
                run["sceneTimelineOverrides"] = {**run["sceneTimelineOverrides"], "S99_ELSEWHERE": "dream"}
            elif what == "anchors":
                run["sceneTimelineAnchors"] = {"S03_WARNING": {"projectId": "ep0", "sceneId": "S01"}}
            return run

        monkeypatch.setattr(golden, "_run_doc", run_doc)


# Which inputs read each source (spec §4.2), under all on (continuity fixes on: the earlier ledger) or the combination.
# The episode order ranks the flashback state's episodes: it shows once an earlier episode has a fact of its own.
REACHES = {
    "earlier ledger": ("all-on", {"worldState", "sceneWorld", "ledgerFacts"}),
    "series ledger": ("off:rc3_continuity_fixes_enabled", {"ledgerFacts"}),
    "identity index": ("all-on", {"worldState", "sceneWorld", "ledgerFacts"}),
    "episode order": ("all-on", {"sceneWorld"}),  # after "an earlier episode's own fact", in both runs
    "ability profile": ("all-on", {"abilities"}),
    "relationship profile": ("all-on", {"relations"}),
    "identity profile": ("all-on", {"relations"}),
    "glossary": ("all-on", {"abilities", "relations"}),
    "assets": ("all-on", {"assets"}),
    "script": ("all-on", {"script"}),
    "overrides": ("all-on", {"timelineOverrides"}),
    "anchors": ("all-on", {"timelineAnchors", "sceneWorld"}),
    "shadow ledger": ("mode:shadow", {"worldState", "sceneWorld", "ledgerFacts", "ledgerFactsShadow"}),
}


@pytest.mark.parametrize("what", list(REACHES))
def test_each_source_reaches_exactly_the_digests_of_the_inputs_that_read_it(what, monkeypatch, registry):
    combo, expected = REACHES[what]
    if what == "episode order":
        _perturbed(monkeypatch, "an earlier episode's own fact")
    before = _v4(combo)["derivedInputs"]
    _perturbed(monkeypatch, "earlier ledger" if what == "shadow ledger" else what)
    after = _v4(combo)["derivedInputs"]
    assert all(e["status"] == OK for name, e in after["inputs"].items() if name != "ledgerFactsShadow" or
               combo == "mode:shadow")
    changed = {name for name in rc3_derived.INPUTS if after["inputs"][name] != before["inputs"][name]}
    assert changed == expected
    assert after["settings"] == before["settings"]


def test_every_input_is_reached_by_some_source():
    assert set().union(*(names for _, names in REACHES.values())) == set(rc3_derived.INPUTS)


# --- B5: canonical, stable digests ------------------------------------------------------------------------------------


def test_a_digest_is_the_canonical_json_of_the_value():
    when = datetime.datetime(2026, 11, 16, 10, 0, tzinfo=datetime.UTC)
    assert rc3_derived.digest({"b": (1, 2), "a": {3, 1}}) == rc3_derived.digest({"a": [1, 3], "b": [1, 2]})
    assert rc3_derived.digest({"at": when}) == rc3_derived.digest({"at": when.isoformat()})
    assert rc3_derived.digest("나린") == rc3_derived.digest(json.loads(json.dumps("나린")))
    assert rc3_derived.digest([1, 2]) != rc3_derived.digest([2, 1]) and rc3_derived.digest(1) != rc3_derived.digest("1")
    import hashlib

    assert rc3_derived.digest({"b": 1, "a": "é"}) == hashlib.sha256('{"a":"é","b":1}'.encode()).hexdigest()


@pytest.mark.parametrize("bad", [math.nan, math.inf, {1: "x"}, object()], ids=["nan", "inf", "int key", "object"])
def test_a_value_with_no_canonical_form_is_recorded_failed(bad):
    values, statuses = _base()
    fingerprint = rc3_derived.derived_inputs({**values, "worldState": [bad]}, statuses, ALL_ON, {})
    assert fingerprint["inputs"]["worldState"] == {"status": FAILED, "sha256": None}
    assert all(e["status"] == OK for name, e in fingerprint["inputs"].items() if name != "worldState")


def test_the_job_s_values_keep_their_digests_through_a_json_round_trip(registry):
    run = golden._run_doc(_v4_script(), "populated")
    strict, _ = asyncio.run(_strict_inputs(run, golden.combos()["mode:shadow"], "populated"))
    for name, value in strict.items():
        assert rc3_derived.digest(value) == rc3_derived.digest(json.loads(json.dumps(value))), name


def fingerprints() -> str:
    """The v4 job's fingerprints over the gate matrix, as one JSON line (the v2 readers registered)."""
    return json.dumps({combo: _v4(combo)["derivedInputs"] for combo in golden.combos()}, sort_keys=True)


def test_the_fingerprints_do_not_depend_on_the_hash_seed(registry):
    here = fingerprints()
    code = ("from app.core import rc3_state_v2 as v2; v2.register_readers(); "
            "from tests.test_rc3_derived_fingerprint import fingerprints; print(fingerprints())")
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed


# --- the job stays fail-open; the recording is per job ----------------------------------------------------------------


def test_a_fingerprint_that_cannot_be_built_is_left_out_and_the_job_completes(monkeypatch, registry, caplog):
    def boom(*args, **kwargs):
        raise RuntimeError("fingerprint boom")

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(rc3_derived, "derived_inputs", boom)
        with caplog.at_level(logging.ERROR):
            result, doc = golden.run_v4_job(ALL_ON, "populated")
    assert result["status"] == "completed" and "derivedInputs" not in doc and "shotStates" in doc
    assert any("could not be fingerprinted" in r.getMessage() for r in caplog.records if r.levelno == logging.ERROR)


def test_each_job_keeps_only_its_own_reads():
    class Runs:
        def __init__(self, project):
            self.project = project

        async def list_earlier_ledger(self, project_id):
            await asyncio.sleep(0)  # the two jobs interleave here
            return [golden._fact("ep0", golden.HOST, "condition", f"marked by {self.project}", key="mark",
                                 scope="arc")]

    async def job(project):
        with inputs_.recording() as reads:
            await inputs_.world_state(lambda: Runs(project), project, {**ALL_ON, "rc3_entity_registry_mode": "off"})
            await asyncio.sleep(0)
            seen = inputs_.recorded()
        assert inputs_.recorded() == {}  # closed with its job: nothing is kept after it
        return reads["worldState"].value, seen

    async def both():
        return await asyncio.gather(job("ep-a"), job("ep-b"))

    (a, reads_a), (b, reads_b) = asyncio.run(both())
    assert a != b and reads_a["worldState"].value == a and reads_b["worldState"].value == b
    assert inputs_.recorded() == {}
