"""RC4 SA-P4 P4-D-4a: the shared derivation (``rc3_derived``) and the readers that report their status
(``rc3_derived_inputs``).

What the golden (``test_rc3_derived_golden``) does not show on its own:
- **One derivation.** ``rc3_derived.derive``, given the inputs the strict readers report, gives exactly the derived
  fields the direction job stores, over every source, every gate combination and the input variants.
- **A4.** It gives the same result under ``PYTHONHASHSEED`` 0, 1 and 4242, each in its own process.
- **A5.** The settings inventory is pinned: the 12 flags, which ones each reader and the derivation read, and no
  settings read anywhere in their import closure.
- **A6.** Each reader reports ``ok``, ``off`` or ``failed`` and never falls back on its own; the job's wrappers keep their
  fail-open value and warning.
- **A3 (P4-C-6).** A field whose verified state cannot be read is left out, in the job's order, and reported as it
  happens.

Offline and $0."""

from __future__ import annotations

import ast
import asyncio
import copy
import hashlib
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from app.core import (
    rc3_derived,
    rc3_sound_plan,
    rc3_state_refs,
    story_abilities,
    story_checks,
    story_identity,
)
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.services import rc3_derived_inputs as inputs_
from app.workers.handlers import rc3_direction_generation as handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests import test_rc3_derived_golden as golden
from tests.test_rc3_state_v2_parity import FIX, _sources

BACKEND = Path(__file__).resolve().parents[1]
EXPECTED_FLAGS = (
    "rc3_story_timeline_enabled", "rc3_state_refs_enabled", "rc3_world_state_enabled", "rc3_world_checks_enabled",
    "rc3_identity_assets_enabled", "rc3_relationships_enabled", "rc3_abilities_enabled", "rc3_timeline_state_enabled",
    "rc3_sound_bed_enabled", "rc3_carry_forward_enabled", "rc3_entity_registry_mode", "rc3_continuity_fixes_enabled",
)
ALL_ON = golden.combos()["all-on"]


def _factories(runs: Any, variant: str):
    return (lambda: runs), (lambda: golden._Converter(variant))


async def _strict_inputs(run: dict[str, Any], flags: dict[str, Any], variant: str) -> tuple[dict[str, Any], dict]:
    """The inputs of ``derive`` as the strict readers report them, and each one's status."""
    runs, converter = _factories(golden._Runs(variant, run, {}), variant)
    world = await inputs_.world_state(runs, golden.PROJECT, flags)
    timelines, scene_world = await inputs_.scene_world(runs, golden.PROJECT, run, world.value, flags)
    abilities = await inputs_.abilities(runs, converter, golden.PROJECT, flags)
    relations = await inputs_.relations(runs, converter, golden.PROJECT, flags)
    mode = flags["rc3_entity_registry_mode"]
    main = await inputs_.ledger_facts(runs, golden.PROJECT, flags, by_entity=mode == "on")
    shadow = await inputs_.ledger_facts(runs, golden.PROJECT, flags, by_entity=True)
    reads = {"worldState": world, "sceneWorld": scene_world, "abilities": abilities, "relations": relations,
             "ledgerFacts": main, "ledgerFactsShadow": shadow}
    values = {name: read.value for name, read in reads.items()}
    return {**values, "timelines": timelines}, {name: read.status for name, read in reads.items()}


def _derived(scenes: dict[str, Any], folder: Path, flags: dict[str, Any], variant: str) -> tuple[dict, list]:
    run = golden._run_doc(golden._script(folder, scenes), variant)
    values, statuses = asyncio.run(_strict_inputs(run, flags, variant))
    assert inputs_.FAILED not in statuses.values(), statuses
    return rc3_derived.derive(run=run, direction=golden._direction(scenes), graphs=copy.deepcopy(scenes),
                              assets=copy.deepcopy(golden.ASSETS), inputs=values, flags=flags)


def _every_source() -> list[tuple[str, dict[str, Any]]]:
    return [*_sources(FIX), golden._coverage(), golden._features(), golden._stamped_ref()]


@pytest.fixture
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


# --- one derivation: derive() is what the job stores ------------------------------------------------------------------


@pytest.mark.parametrize("label", [label for label, _ in _every_source()])
def test_derive_gives_exactly_the_fields_the_job_stores(label, registry):
    scenes = dict(_every_source())[label]
    runs = [(combo, settings, "populated") for combo, settings in golden.combos().items()]
    runs += [(combo, golden.combos()[combo], variant) for combo in ("all-on", "mode:shadow")
             for variant in ("empty", "plain")]
    for combo, settings, variant in runs:
        result, doc = golden.run_job(scenes, FIX, settings, variant)
        fields, unavailable = _derived(scenes, FIX, settings, variant)
        stored = {f: doc[f] for f in rc3_derived.DERIVED_FIELDS if f in doc}
        assert unavailable == [] and list(fields) == list(stored), (combo, variant)  # the same fields, in order
        assert json.dumps(fields, sort_keys=True, default=str) == json.dumps(stored, sort_keys=True, default=str), (
            combo, variant)


def test_derive_on_the_v4_path_gives_what_the_v4_job_stores(registry):
    for combo in ("all-on", "mode:shadow"):
        _, doc = golden.run_v4_job(golden.combos()[combo], "populated")
        scenes = doc["sceneGraphs"]
        run = golden._run_doc({"scenes": [s for s in golden.s.load("script_scenes.json")
                                          if s["scene_id"] in scenes]}, "populated")
        values, statuses = asyncio.run(_strict_inputs(run, golden.combos()[combo], "populated"))
        fields, unavailable = rc3_derived.derive(run=run, direction=doc["direction"], graphs=scenes,
                                                 assets=golden.ASSETS, inputs=values, flags=golden.combos()[combo])
        assert unavailable == [] and fields == {f: doc[f] for f in rc3_derived.DERIVED_FIELDS if f in doc}


# --- A4: no hash-seed dependence -------------------------------------------------------------------------------------


def derive_digest() -> str:
    """One digest of ``derive`` over every source and gate combination (the v2 readers registered)."""
    out = {}
    for label, scenes in _every_source():
        for combo, settings in golden.combos().items():
            out[f"{label}:{combo}"] = _derived(scenes, FIX, settings, "populated")
    return hashlib.sha256(json.dumps(out, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def test_derive_does_not_depend_on_the_hash_seed(registry):
    here = derive_digest()
    code = ("from app.core import rc3_state_v2 as v2; v2.register_readers(); "
            "from tests.test_rc3_derived import derive_digest; print(derive_digest())")
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed


# --- A5: the settings inventory ---------------------------------------------------------------------------------------


class _Recording(dict):
    """Flags that record which ones are read."""

    def __init__(self, values):
        super().__init__(values)
        self.read: set[str] = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)


def test_the_flags_are_exactly_the_inventoried_settings():
    assert rc3_derived.FLAGS == EXPECTED_FLAGS

    class Settings:
        asked: list[str] = []

        def __getattr__(self, name):
            self.asked.append(name)
            return True

    probe = Settings()
    assert rc3_derived.flags_from(probe) == dict.fromkeys(EXPECTED_FLAGS, True)
    assert probe.asked == list(EXPECTED_FLAGS)  # nothing else is read from a settings object


def test_each_reader_and_the_derivation_read_only_their_own_flags(registry):
    label, scenes = golden._features()
    run = golden._run_doc(golden._script(FIX, scenes), "populated")
    runs, converter = _factories(golden._Runs("populated", run, {}), "populated")
    expected = {
        "world_state": {"rc3_world_state_enabled", "rc3_entity_registry_mode"},
        "world_states_as_of": {"rc3_story_timeline_enabled", "rc3_entity_registry_mode"},
        "scene_world": {"rc3_timeline_state_enabled", "rc3_story_timeline_enabled", "rc3_entity_registry_mode"},
        "abilities": {"rc3_abilities_enabled", "rc3_world_state_enabled"},
        "relations": {"rc3_relationships_enabled", "rc3_world_state_enabled"},
        "ledger_facts": {"rc3_continuity_fixes_enabled", "rc3_world_state_enabled"},
        "derive": {"rc3_story_timeline_enabled", "rc3_state_refs_enabled", "rc3_world_state_enabled",
                   "rc3_world_checks_enabled", "rc3_identity_assets_enabled", "rc3_sound_bed_enabled",
                   "rc3_carry_forward_enabled", "rc3_entity_registry_mode"},
    }
    calls = {
        "world_state": lambda f: inputs_.world_state(runs, golden.PROJECT, f),
        "world_states_as_of": lambda f: inputs_.world_states_as_of(runs, golden.PROJECT, {"F03_LATER": {
            "projectId": "ep1", "sceneId": "S09"}}, f),
        "scene_world": lambda f: inputs_.scene_world(runs, golden.PROJECT, run, [], f),
        "abilities": lambda f: inputs_.abilities(runs, converter, golden.PROJECT, f),
        "relations": lambda f: inputs_.relations(runs, converter, golden.PROJECT, f),
        "ledger_facts": lambda f: inputs_.ledger_facts(runs, golden.PROJECT, f, by_entity=True),
    }
    seen = {}
    for name, call in calls.items():
        flags = _Recording(ALL_ON)
        result = asyncio.run(call(flags))
        assert (result[1] if isinstance(result, tuple) else result).status == inputs_.OK, name
        seen[name] = flags.read
    flags = _Recording(ALL_ON)
    values, _ = asyncio.run(_strict_inputs(run, dict(ALL_ON), "populated"))
    rc3_derived.derive(run=run, direction=golden._direction(scenes), graphs=scenes, assets=golden.ASSETS,
                       inputs=values, flags=flags)
    seen["derive"] = flags.read
    assert seen == expected
    assert set().union(*seen.values()) == set(EXPECTED_FLAGS)  # every inventoried setting is read somewhere


def _closure(start: list[str]) -> tuple[set[str], list[str]]:
    """The ``app`` modules ``start`` imports (at any depth, any import form), and those that read settings."""
    seen, todo, readers = set(), list(start), []
    while todo:
        mod = todo.pop()
        if mod in seen:
            continue
        seen.add(mod)
        path = BACKEND / (mod.replace(".", "/") + ".py")
        if not path.exists():
            continue
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app"):
                if node.module == "app.config":
                    readers.append(mod)
                for alias in node.names:
                    sub = f"{node.module}.{alias.name}"
                    todo.append(sub if (BACKEND / (sub.replace(".", "/") + ".py")).exists() else node.module)
            elif isinstance(node, ast.Import):
                todo.extend(a.name for a in node.names if a.name.startswith("app"))
            elif isinstance(node, ast.Name) and node.id == "get_settings":
                readers.append(mod)
            elif (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "settings"
                  and node.attr.startswith("rc3_")):
                readers.append(mod)  # a module-level ``settings.rc3_*`` read (``flags_from``'s getattr is the one way)
    return seen, sorted(set(readers))


def test_nothing_the_derivation_or_its_readers_import_reads_settings():
    seen, readers = _closure(["app.core.rc3_derived", "app.services.rc3_derived_inputs"])
    assert readers == []
    assert {"app.core.rc3_state_refs", "app.core.story_checks", "app.core.rc3_ledger", "app.core.rc3_scene_graph",
            "app.core.story_state"} <= seen  # the closure is the real one
    assert "app.core.rc3_state_v2" not in seen  # the engine stays behind its two allowed importers


# --- A6: the readers report their status ------------------------------------------------------------------------------


class _Boom:
    def __getattr__(self, name):
        async def fail(*args, **kwargs):
            raise RuntimeError(f"{name} down")

        return fail


def _broken_factory():
    raise RuntimeError("service unreachable")


READERS = {
    "world_state": (lambda r, c, f: inputs_.world_state(r, "p", f), "rc3_world_state_enabled"),
    "abilities": (lambda r, c, f: inputs_.abilities(r, c, "p", f), "rc3_abilities_enabled"),
    "relations": (lambda r, c, f: inputs_.relations(r, c, "p", f), "rc3_relationships_enabled"),
    "world_states_as_of": (lambda r, c, f: inputs_.world_states_as_of(r, "p", {"S1": {"start": True}}, f), None),
    "ledger_facts": (lambda r, c, f: inputs_.ledger_facts(r, "p", f, by_entity=True), None),
}


@pytest.mark.parametrize("name", list(READERS))
def test_each_reader_reports_ok_off_and_failed_and_never_falls_back(name):
    call, gate = READERS[name]
    runs, converter = _factories(golden._Runs("populated", {}, {}), "populated")
    ok = asyncio.run(call(runs, converter, dict(ALL_ON)))
    assert ok.status == inputs_.OK and ok.error is None and ok.value is not None
    if gate:
        off = asyncio.run(call(runs, converter, {**ALL_ON, gate: False}))
        assert (off.status, off.value, off.error) == (inputs_.OFF, None, None)
    for broken_runs, broken_converter in ((lambda: _Boom(), converter), (_broken_factory, converter),
                                          (runs, lambda: _Boom())):
        failed = asyncio.run(call(broken_runs, broken_converter, dict(ALL_ON)))
        if name in ("world_state", "world_states_as_of", "ledger_facts") and broken_converter is not converter:
            assert failed.status == inputs_.OK  # these never reach the glossary
            continue
        assert failed.status == inputs_.FAILED and failed.value is None and isinstance(failed.error, RuntimeError)


def test_the_flashback_states_report_a_failed_read_and_their_gates():
    runs, _ = _factories(golden._Runs("fail:ledger", {}, {}), "fail:ledger")
    run = golden._run_doc(golden._script(FIX, golden._features()[1]), "populated")
    timelines, read = asyncio.run(inputs_.scene_world(runs, "p", run, [], dict(ALL_ON)))
    assert timelines and read.status == inputs_.FAILED and read.value is None
    assert asyncio.run(inputs_.scene_world(runs, "p", run, None, dict(ALL_ON)))[1] == inputs_.Read(None, inputs_.OK)
    off = {**ALL_ON, "rc3_timeline_state_enabled": False}
    assert asyncio.run(inputs_.scene_world(runs, "p", run, [], off)) == (None, inputs_.Read(None, inputs_.OFF))
    assert asyncio.run(inputs_.world_states_as_of(runs, "p", {}, dict(ALL_ON))) == inputs_.Read({}, inputs_.OK)


def test_a_stamped_failure_is_never_a_failed_ledger_read(monkeypatch):
    monkeypatch.setattr(rc3_derived, "ledger_facts", lambda *a, **k: (_ for _ in ()).throw(sg.StampedGraphError("x")))
    runs, _ = _factories(golden._Runs("populated", {}, {}), "populated")
    with pytest.raises(sg.StampedGraphError):
        asyncio.run(inputs_.ledger_facts(runs, "p", dict(ALL_ON), by_entity=False))


WRAPPERS = {
    "world_state": (lambda: script_handler._world_state("p"), None, "[RC3-SCRIPT] could not resolve the world state of p"),
    "as_of": (lambda: script_handler._world_states_as_of("p", {"S1": {"start": True}}), None,
              "[RC3-SCRIPT] could not resolve flashback states of p"),
    "abilities": (lambda: handler._ability_inputs("p"), {"profiles": [], "owners": {}},
                  "[RC3-DIRECTION] could not read the abilities of p"),
    "relations": (lambda: handler._relation_inputs("p"), {"relationships": [], "identities": [], "keys": {}, "owners": {}},
                  "[RC3-DIRECTION] could not read the relationships of p"),
    "ledger": (lambda: handler._ledger_conflicts("p", {"shots": []}, {}), [],
               "[RC3-DIRECTION] could not check the series ledger for p"),
}


@pytest.mark.parametrize("name", list(WRAPPERS))
def test_the_job_s_wrappers_stay_fail_open_with_their_warning(name, monkeypatch, caplog):
    call, fallback, message = WRAPPERS[name]
    for settings in (handler.settings, script_handler.settings):
        for flag, value in ALL_ON.items():
            monkeypatch.setattr(settings, flag, value)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: _Boom())
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: _Boom())
    with caplog.at_level(logging.WARNING):
        assert asyncio.run(call()) == fallback
    warned = [r for r in caplog.records if r.levelno == logging.WARNING and r.getMessage() == message]
    assert len(warned) == 1 and isinstance(warned[0].exc_info[1], RuntimeError)


def test_the_wrappers_give_none_with_their_gates_off(monkeypatch):
    for settings in (handler.settings, script_handler.settings):
        for flag in EXPECTED_FLAGS:
            monkeypatch.setattr(settings, flag, "off" if flag == "rc3_entity_registry_mode" else False)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: _Boom())
    monkeypatch.setattr(script_handler, "get_rc3_run_service", lambda: _Boom())

    async def every():
        return [await handler._world_state("p"), await script_handler._world_state("p"),
                await handler._ability_inputs("p"), await handler._relation_inputs("p"),
                await handler._timeline_state("p", {"script": {"scenes": []}}, [])]

    assert asyncio.run(every()) == [None, None, None, None, (None, None)]


# --- A3: P4-C-6, field by field and in order --------------------------------------------------------------------------

INJECT = {
    "shotStates": (rc3_state_refs, "shot_states"),
    "worldChecks": (story_checks, "world_checks"),
    "identityStates": (story_identity, "by_shot"),
    "abilityUses": (story_abilities, "uses"),
    "abilityChecks": (story_abilities, "checks"),
    "soundPlan": (rc3_sound_plan, "plan_from_graphs"),
}


def test_every_unreadable_field_is_left_out_in_the_job_s_order_and_reported_as_it_happens(monkeypatch, registry):
    label, scenes = golden._features()
    run = golden._run_doc(golden._script(FIX, scenes), "populated")
    values, _ = asyncio.run(_strict_inputs(run, dict(ALL_ON), "populated"))
    for field, (module, name) in INJECT.items():
        monkeypatch.setattr(module, name, lambda *a, _f=field, **k: (_ for _ in ()).throw(sg.StampedGraphError(_f)))
    real = rc3_derived.ledger_conflicts
    monkeypatch.setattr(rc3_derived, "ledger_conflicts",
                        lambda *a, **k: (_ for _ in ()).throw(sg.StampedGraphError("ledger")))
    told = []
    fields, unavailable = rc3_derived.derive(
        run=run, direction=golden._direction(scenes), graphs=scenes, assets=golden.ASSETS, inputs=values,
        flags={**ALL_ON, "rc3_entity_registry_mode": "shadow"}, left_out=lambda f, e: told.append((f, str(e))))
    expected = [*INJECT, "ledgerConflicts", "ledgerConflictsShadow"]
    assert unavailable == expected and [f for f, _ in told] == expected
    assert [e for _, e in told[:6]] == list(INJECT)  # each with its own reader's detail
    assert set(fields) == {"sceneTimelines", "relationshipChecks", "timelineChecks"}  # they read no verified state
    monkeypatch.setattr(rc3_derived, "ledger_conflicts", real)
    monkeypatch.setattr(rc3_state_refs, "shot_states", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(RuntimeError):  # any other failure propagates: the job fails, as before
        rc3_derived.derive(run=run, direction=golden._direction(scenes), graphs=scenes, assets=golden.ASSETS,
                           inputs=values, flags=dict(ALL_ON))
