"""RC4 SA-P4 P4-D-4a (A1, A2): byte parity of every derived field the direction job stores.

Before P4-D-4a changed anything (baseline ``41a84bd5``), the whole direction job was run over every source, and these
were hashed:
- the derived fields it stores, its check errors, its status, its whole direction doc and its result;
- each input reader's own result.

P4-D-4a must reproduce every hash exactly: the derivation moved into ``rc3_derived`` and the readers into
``rc3_derived_inputs``, with the job's behaviour (fail-open included) unchanged.

**Sources.**
- The synthetic stored stagings and E1d runs (unstamped, the v1 path).
- The coverage episode (unstamped; every proposal branch).
- The REF episode stamped on the verified chain, with the v2 readers registered.
- The original sandbox exports too, when ``RC4_E1_ORIGINAL_FIXTURES`` is set (local only, never committed).
- Separately, the verified v4 staging path end to end (real ``stage_scenes`` and engine over the REF replies).

**Gate matrix (spec §7.1 A1).** Every derived gate on, every one off, each one off on its own, and the entity
registry off and in shadow.

**Input variants.** Populated, empty, each source read failing on its own, and a flashback run with an anchor.

The job is the real one: 03 and staging are fakes (staging returns the source's records), and the readers are the
job's own, over a fake run service, glossary and ledger. Offline and $0.

Regenerate only from a job whose behaviour is the accepted baseline:
    python -m tests.test_rc3_derived_golden --write
    RC4_E1_ORIGINAL_FIXTURES=<folder> python -m tests.test_rc3_derived_golden --write-original
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_state_v2 as v2
from app.core import story_abilities as sa
from app.core import story_identity as si
from app.core import story_relations as sr
from app.models.job import JobStatus
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_direction_generation as handler
from app.workers.handlers import rc3_script_generation as script_handler
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_direction_handler import FakeQueue, FakeRuns, direction_reply
from tests.test_rc3_episode_golden import _coverage
from tests.test_rc3_state_v2_episode_carry import _ref
from tests.test_rc3_state_v2_parity import FIX, ORIGINAL, _compare, _h, _sources

GOLDEN = FIX / "derived_fields_golden.json"
ORIGINAL_NAME = "derived_fields_golden_original.json"
COUNT = 5100  # every source, gate combination, input variant and output, the v4 jobs and the readers

PROJECT = "ep2"
FIELDS = ("sceneTimelines", "shotStates", "worldChecks", "identityStates", "relationshipChecks", "abilityUses",
          "abilityChecks", "timelineChecks", "soundPlan", "ledgerConflicts", "ledgerConflictsShadow")
GATES = ("rc3_story_timeline_enabled", "rc3_state_refs_enabled", "rc3_world_state_enabled", "rc3_world_checks_enabled",
         "rc3_identity_assets_enabled", "rc3_relationships_enabled", "rc3_abilities_enabled",
         "rc3_timeline_state_enabled", "rc3_sound_bed_enabled", "rc3_carry_forward_enabled",
         "rc3_continuity_fixes_enabled")
# The settings that are not derived gates, held fixed: the v1 path (no constrained staging, no S0 monitor), no
# progress timestamps, and the batch 1-2 warnings off.
FIXED = {"rc3_scene_graph_enabled": True, "rc3_constrained_staging_enabled": False,
         "rc3_constrained_staging_v4_enabled": False, "rc3_scene_state_enabled": False,
         "rc3_workflow_contract_enabled": False, "rc3_progress_enabled": False, "rc3_one_framing_enabled": False,
         "rc3_shot_budget_enabled": False, "rc3_series_assets_enabled": False, "gemini_api_key": "key"}
# "populated" runs with the last scene a flashback anchored in an earlier episode (so the flashback state, and with it
# the episode order, is read); "plain" runs with no timeline override or anchor at all.
VARIANTS = ("populated", "empty", "fail:ledger", "fail:index", "fail:order", "fail:abilities", "fail:profiles",
            "fail:glossary", "plain")


def combos() -> dict[str, dict[str, Any]]:
    """The gate matrix: all on, all off, each derived gate off on its own, and the entity registry off and shadow."""
    on = dict.fromkeys(GATES, True)
    out: dict[str, dict[str, Any]] = {"all-on": {**on, "rc3_entity_registry_mode": "on"},
                                      "all-off": {**dict.fromkeys(GATES, False), "rc3_entity_registry_mode": "off"}}
    for gate in GATES:
        out[f"off:{gate}"] = {**on, gate: False, "rc3_entity_registry_mode": "on"}
    for mode in ("off", "shadow"):
        out[f"mode:{mode}"] = {**on, "rc3_entity_registry_mode": mode}
    return out


# --- synthetic inputs (no client content) ----------------------------------------------------------------------------

GLOSSARY = [{"type": "CHARACTER", "name": "host", "variants": [{"id": HOST}]},
            {"type": "CHARACTER", "name": "visitor", "variants": [{"id": VISITOR}]}]
ABILITY = {"abilityId": sa.ability_id("host", "flight"), "ownerName": "host", "ownerKey": "host", "name": "flight",
           "look": "a pale glow", "status": "approved", "initiallyAvailable": True}
RELATIONSHIP = {"relationshipId": sr.relationship_id("visitor", "host", "parent"), "fromName": "visitor",
                "fromKey": "visitor", "toName": "host", "toKey": "host", "type": "parent", "label": "mum",
                "dynamics": "protective", "status": "approved"}
IDENTITY = {"stateId": si.identity_id("host", "the fox form"), "ownerName": "host", "ownerKey": "host",
            "kind": "possession", "label": "the fox form", "look": "amber eyes", "status": "approved"}
ASSETS = [{"asset_id": f"CHAR:{HOST}", "kind": "character", "entity_ref": HOST},
          {"asset_id": f"CHAR:{VISITOR}", "kind": "character", "entity_ref": VISITOR},
          {"asset_id": "BG:L_HOST_STUDIO_APARTMENT", "kind": "background", "entity_ref": "L_HOST_STUDIO_APARTMENT"}]


def _fact(project: str, entity: str, attribute: str, value: str, **extra: Any) -> dict[str, Any]:
    return {"entryId": f"{project}-{entity}-{attribute}-{value}", "projectId": project, "entityId": entity,
            "name": entity, "attribute": attribute, "key": None, "value": value,
            "validFrom": {"sceneId": "S01", "shotId": "S01_SH010"}, "status": "approved", **extra}


LEDGER = [
    _fact("ep1", HOST, "condition", "injured", scope="arc"),
    _fact("ep0", HOST, "condition", "healed", key="injury"),
    _fact("ep1", HOST, "outfit", "a raincoat"),
    _fact("ep1", VISITOR, "possession", "a chipped cup"),
    _fact("ep1", "prop:a blue vase", "item_condition", "destroyed", name="a blue vase"),
    _fact("ep1", "L_HOST_STUDIO_APARTMENT", "place_condition", "flooded"),
    _fact("ep1", HOST, "ability", "unavailable", key=ABILITY["abilityId"]),
    _fact("ep1", HOST, "identity_state", IDENTITY["stateId"]),
    _fact("ep1", VISITOR, "condition", "blind", key="vision", permanence="permanent", scene="S05"),
]
# What only the series ledger has (read without the continuity fixes): a later episode's fact and this episode's own.
SERIES_ONLY = [_fact("ep1", HOST, "condition", "scarred", key="scar", permanence="permanent", scope="arc"),
               _fact(PROJECT, HOST, "outfit", "a white dress")]
INDEX = {"keys": {"ep0": {HOST: "host"}, "ep1": {HOST: "host", VISITOR: "visitor"},
                  PROJECT: {HOST: "host", VISITOR: "visitor"}}}
ORDER = {"order": {"ep0": 0, "ep1": 1, PROJECT: 2}}


class _Runs(FakeRuns):
    """The run service the job and its readers use, with every read the derived fields depend on."""

    def __init__(self, variant: str, run: dict[str, Any], direction_doc: dict[str, Any]):
        super().__init__()
        self.variant, self.run, self.doc = variant, run, direction_doc

    def _read(self, source: str, value: Any) -> Any:
        if self.variant == f"fail:{source}":
            raise RuntimeError(f"{source} down")
        return copy.deepcopy(value) if self.variant != "empty" else type(value)() if value is not None else None

    async def list_earlier_ledger(self, project_id):
        return self._read("ledger", LEDGER)

    async def list_series_ledger(self, project_id):
        return self._read("ledger", [*LEDGER, *SERIES_ONLY])

    async def entity_index(self, project_id):
        return self._read("index", INDEX)

    async def previous_episode(self, project_id):
        # RC4 SA-P4 P4-C-7c-4 (D4a): the v4 job with carry-forward and the registry on reads the previous episode
        # before 03; this synthetic episode has none, so it opens released (no_predecessor) and stages as before.
        return None

    async def get_project(self, project_id):
        # RC4 SA-P4 P4-C-7c-4 (D4a, D6): with the story timeline off the previous episode is the project's
        # predecessorId; this synthetic project has none.
        return {}

    async def episode_order(self, project_id):
        return self._read("order", ORDER)

    async def list_abilities(self, project_id):
        return self._read("abilities", [ABILITY])

    async def list_profiles(self, project_id, name, id_field):
        return self._read("profiles", [RELATIONSHIP] if name == "relationships" else [IDENTITY])


class _Converter:
    def __init__(self, variant: str):
        self.variant = variant

    async def get_data(self, project_id):
        if self.variant == "fail:glossary":
            raise RuntimeError("glossary down")
        return {"glossary": [] if self.variant == "empty" else copy.deepcopy(GLOSSARY)}


# --- the job ---------------------------------------------------------------------------------------------------------


def _features() -> tuple[str, dict[str, Any]]:
    """A hand-written unstamped episode (no client content) that the series' abilities, identity states and
    relationships reach: a known and an unknown ability used, one used after it is lost, an identity switch, and a
    parent who calls their child by a parent's word. Quiet first and last scenes take the unanchored and the
    anchored flashback."""
    intro = graph("F00_INTRO", [char(HOST, "z_kerb")], [shot("FS00", [], kind="scene_change")], zones={"z_kerb": "the kerb"})
    home = graph("F01_HOME", [char(HOST, "z_bed", outfit="pyjamas"), char(VISITOR, "z_door", outfit="dark coat")], [
        shot("FS01", [ev("use_ability", HOST, detail=ABILITY["abilityId"], refs=["P1"]),
                      ev("use_ability", HOST, detail="telekinesis", refs=["P1"]),
                      ev("switch_identity", HOST, detail=IDENTITY["stateId"], refs=["P1"]),
                      ev("change_outfit", HOST, outfit="a red scarf", refs=["P1"])], kind="scene_change"),
    ], zones={"z_bed": "the narrow bed", "z_door": "inside the front door"})
    street = graph("F02_STREET", [char(HOST, "z_kerb"), char(VISITOR, "z_kerb")], [
        shot("FS02", [ev("lose_ability", HOST, detail=ABILITY["abilityId"], refs=["P2"]),
                      ev("use_ability", HOST, detail=ABILITY["abilityId"], refs=["P2"])], kind="scene_change"),
    ], zones={"z_kerb": "the kerb"})
    street["scene"]["shots"][0]["performances"] = [{"entity_id": VISITOR, "line": {"addressee": HOST}}]
    street["scene"]["shots"][0]["primary_beat_ids"] = ["FB02"]
    later = graph("F03_LATER", [char(HOST, "z_kerb")], [shot("FS03", [], kind="scene_change")], zones={"z_kerb": "the kerb"})
    return "features", {"F00_INTRO": {"graph": intro}, "F01_HOME": {"graph": home}, "F02_STREET": {"graph": street},
                        "F03_LATER": {"graph": later}}


FEATURE_BEATS = {"F02_STREET": [{"beat_id": "FB02", "kind": "dialogue", "actor_refs": [VISITOR], "text": "엄마, wait."}]}


def _script(folder: Path, scenes: dict[str, Any]) -> dict[str, Any]:
    by_id = {x.get("scene_id"): x for x in json.loads((folder / "script_scenes.json").read_text())}
    return {"scenes": [by_id.get(sid) or {"scene_id": sid, "location_ref": "L_HOST_STUDIO_APARTMENT",
                                          "time_context": "", "beats": FEATURE_BEATS.get(sid, [])}
                       for sid in sorted(scenes)]}


def _direction(scenes: dict[str, Any]) -> dict[str, Any]:
    every = [a["asset_id"] for a in ASSETS]
    return {"shots": [{"shot_id": x.get("shot_id"), "scene_id": sid, "asset_ids": every,
                       **({"primary_beat_ids": x["primary_beat_ids"]} if x.get("primary_beat_ids") else {})}
                      for sid in sorted(scenes)
                      for x in ((scenes[sid].get("graph") or {}).get("scene") or {}).get("shots") or []]}


def _run_doc(script: dict[str, Any], variant: str) -> dict[str, Any]:
    run = {"brief": {"package_version": "RC3"}, "storyPack": {"entities": [], "locations": [], "events": [],
                                                              "unknowns": []},
           "script": script, "views": {"story": "story text", "screenplay": "s", "scriptDigest": "sd"},
           "model": {"provider": "gemini", "model": "gemini-test-pro"}, "approval": {"scriptDigest": "sd"}}
    if variant != "plain":
        first, last = script["scenes"][0]["scene_id"], script["scenes"][-1]["scene_id"]
        run["sceneTimelineOverrides"] = {first: "flashback", last: "flashback"}
        run["sceneTimelineAnchors"] = {last: {"projectId": "ep1", "sceneId": "S09"}}
    return run


def _patch(mp: pytest.MonkeyPatch, settings: dict[str, Any], runs: _Runs, variant: str) -> None:
    job = SimpleNamespace(id="dir-1", project_id=PROJECT, rc3_run_id="run-1", status=JobStatus.PENDING,
                          cancellation_requested=False)
    queue = FakeQueue(job)

    async def upload(key, payload, **_):
        return None

    async def nothing(project_id):
        return None

    for name, value in {**FIXED, **settings}.items():
        mp.setattr(handler.settings, name, value)
    mp.setattr(handler, "get_job_queue_service", lambda: queue)
    mp.setattr(handler, "get_rc3_run_service", lambda: runs)
    mp.setattr(script_handler, "get_rc3_run_service", lambda: runs)
    mp.setattr("app.services.firestore.get_id_converter_service", lambda: _Converter(variant))
    mp.setattr(rc3_calls, "upload_json_object", upload)
    mp.setattr(handler, "bind_job_context", lambda job: None)
    mp.setattr(handler, "get_llm_provider", lambda provider_id: None)
    mp.setattr(handler, "_opening_state", nothing)  # W0's opening is a staging input, never a derived one
    mp.setattr(sg, "_V2_READERS", {})
    v2.register_readers()  # as the worker-startup hook does; unstamped graphs never dispatch


def run_job(scenes: dict[str, Any], folder: Path, settings: dict[str, Any], variant: str) -> tuple[dict, dict]:
    """``(result, direction doc)`` of one whole direction job whose staging returns ``scenes``."""
    direction = _direction(scenes)
    with pytest.MonkeyPatch.context() as mp:
        runs = _Runs(variant, _run_doc(_script(folder, scenes), variant), {"assets": copy.deepcopy(ASSETS),
                                                                          "status": "running"})
        _patch(mp, settings, runs, variant)

        async def call_stage(recorder, **kwargs):
            return direction_reply()

        async def stage_scenes(**kwargs):
            return copy.deepcopy(scenes)

        mp.setattr(handler, "call_stage", call_stage)
        mp.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        mp.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
        mp.setattr(handler.rc3_direction, "direction_payload", lambda run: {})
        mp.setattr(handler.rc3_staging, "stage_scenes", stage_scenes)
        result = asyncio.run(handler.process_rc3_direction("dir-1"))
        return result, copy.deepcopy(runs.doc)


V4_ON = ("rc3_scene_graph_enabled", "rc3_constrained_staging_enabled", "rc3_constrained_staging_v4_enabled",
         "rc3_workflow_contract_enabled", "rc3_state_v2_readers_enabled")


def run_v4_job(settings: dict[str, Any], variant: str) -> tuple[dict, dict]:
    """The verified v4 path end to end: the REF S02 and S03 replies through the real ``stage_scenes`` and engine."""
    rooms = s.load("bible_rooms.json")
    by_id = {x["scene_id"]: x for x in s.load("script_scenes.json")}
    script = {"scenes": [by_id["S02_MEETING"], by_id["S03_WARNING"]]}
    graphs = {"S02_MEETING": s.ref_s02(), "S03_WARNING": s.ref_s03()}
    if variant == "review":  # a move to an unmapped zone: a review item the engine never accepts, on both attempts
        graphs["S03_WARNING"]["scene"]["shots"][0]["events"].append(ev("move", HOST, to="z_nowhere", refs=["P0074"]))
    every = [a["asset_id"] for a in ASSETS]
    direction = {"shots": [{**x, "scene_id": sid, "asset_ids": every} for sid in graphs
                           for x in sg._scene(graphs[sid])["shots"]]}
    with pytest.MonkeyPatch.context() as mp:
        runs = _Runs(variant, _run_doc(script, variant), {"assets": copy.deepcopy(ASSETS), "status": "running"})
        _patch(mp, settings, runs, variant)
        for name in V4_ON:
            mp.setattr(handler.settings, name, True)

        async def bible(project_id):
            return copy.deepcopy(rooms), False

        async def call_stage(recorder, **kwargs):
            if kwargs["stage"] == "rc3_direction":
                return direction_reply()
            scene_id = kwargs["file_name"][len("03s_staging_"):-len(".json")].rsplit("_a", 1)[0]
            return copy.deepcopy(graphs[scene_id])

        mp.setattr(handler, "_bible_room_read", bible)
        mp.setattr(handler, "call_stage", call_stage)
        mp.setattr(handler.rc3_direction, "link_asset_ids", lambda *a, **k: copy.deepcopy(direction))
        mp.setattr(handler.rc3_direction, "run_check_direction", lambda *a, **k: [])
        mp.setattr(handler.rc3_direction, "direction_payload", lambda run: {})
        result = asyncio.run(handler.process_rc3_direction("dir-1"))
        return result, copy.deepcopy(runs.doc)


def _baseline_doc(doc: dict) -> dict:
    """A2: the direction doc but for what v4 added after this baseline, each pinned by its own tests: P4-D-4b's
    derivedInputs (test_rc3_derived_fingerprint), P4-E E3c's stateEnforcement and the summary's enforcement block
    (C-12b; test_rc3_direction_enforcement), and P4-C-7c-4's stateOpening and the summary's opening part (D4a;
    test_rc3_direction_opening), and R0's records of what the job ran with and read (runConfig, roomResolution,
    bindingDetails; test_rc3_r0_core, test_rc3_r0_api), and sandbox's #1027 S1 shotBeats (merged 2026-11-24;
    test_rc3_direction_core). Every other key of every doc stays byte-identical to the baseline."""
    out = {k: v for k, v in doc.items() if k not in ("derivedInputs", "stateEnforcement", "stateOpening",
                                                       "runConfig", "roomResolution", "bindingDetails",
                                                       "shotBeats")}
    if isinstance(out.get("stateValidationSummary"), dict):
        out["stateValidationSummary"] = {k: v for k, v in out["stateValidationSummary"].items()
                                         if k not in ("enforcement", "opening")}
    return out


def _hash_doc(out: dict[str, str], key: str, result: dict, doc: dict) -> None:
    for field in FIELDS:
        out[f"{key}:{field}"] = _h(doc[field]) if field in doc else "absent"
    out[f"{key}:checkErrors"] = _h(doc.get("checkErrors"))
    out[f"{key}:status"] = str(doc.get("status"))
    out[f"{key}:doc"] = _h(_baseline_doc(doc))
    out[f"{key}:result"] = _h(result)


def _stamped_ref() -> tuple[str, dict[str, Any]]:
    s02, s03, _ = _ref()
    return "stamped-ref", {"S02_MEETING": {"graph": s02}, "S03_WARNING": {"graph": s03}}


def _readers(out: dict[str, str]) -> None:
    """Each input reader's own result, under the variants and the gates that change it."""
    script = _script(FIX, _stamped_ref()[1])
    for combo in ("all-on", "all-off", "mode:off", "mode:shadow", "off:rc3_story_timeline_enabled"):
        for variant in VARIANTS:
            with pytest.MonkeyPatch.context() as mp:
                run = _run_doc(script, variant)
                runs = _Runs(variant, run, {})
                _patch(mp, combos()[combo], runs, variant)

                async def read():
                    world = await handler._world_state(PROJECT)
                    return {"world": world, "timeline": await handler._timeline_state(PROJECT, run, world),
                            "as_of": await script_handler._world_states_as_of(
                                PROJECT, {"S03_WARNING": {"projectId": "ep1", "sceneId": "S09"},
                                          "S02_MEETING": {"start": True}}),
                            "abilities": await handler._ability_inputs(PROJECT),
                            "relations": await handler._relation_inputs(PROJECT)}

                for name, value in asyncio.run(read()).items():
                    out[f"readers:{combo}:{variant}:{name}"] = _h(value)


def derived_outputs(folder: Path = FIX, sources: list[tuple[str, dict[str, Any]]] | None = None) -> dict[str, str]:
    """Every hash of the golden: the jobs over every source, the v4 jobs, and the readers."""
    out: dict[str, str] = {}
    every = [*(sources if sources is not None else _sources(folder)), _coverage(), _features(), _stamped_ref()]
    matrix = combos()
    for label, scenes in every:
        for combo, settings in matrix.items():
            _hash_doc(out, f"{label}:{combo}:populated", *run_job(scenes, folder, settings, "populated"))
        for combo in ("all-on", "mode:shadow"):
            for variant in VARIANTS[1:]:
                _hash_doc(out, f"{label}:{combo}:{variant}", *run_job(scenes, folder, matrix[combo], variant))
    if sources is None:  # the synthetic golden only: the v4 path and the readers use no stored data
        for combo in ("all-on", "all-off", "mode:shadow"):
            for variant in ("populated", "empty", "fail:ledger", "plain", "review"):
                _hash_doc(out, f"v4-job:{combo}:{variant}", *run_v4_job(matrix[combo], variant))
        _readers(out)
    return out


def _original_sources() -> list[tuple[str, dict[str, Any]]]:
    return _sources(Path(ORIGINAL), label_of=lambda key: key[:8])


@pytest.mark.rc4_audio
def test_the_derived_fields_are_byte_identical_to_the_baseline():
    golden = json.loads(GOLDEN.read_text())
    _compare(golden, derived_outputs())
    assert len(golden) == COUNT


@pytest.mark.skipif(not ORIGINAL, reason="original sandbox exports are local only (RC4_E1_ORIGINAL_FIXTURES)")
def test_the_derived_fields_on_the_original_sandbox_data_are_byte_identical():
    folder = Path(ORIGINAL)
    golden = json.loads((folder / ORIGINAL_NAME).read_text())
    _compare(golden, derived_outputs(folder, _original_sources()))


def test_the_baseline_is_not_vacuous():
    """Every derived field is present and non-trivial somewhere, absent somewhere, and the inputs change it."""
    golden = json.loads(GOLDEN.read_text())
    for field in FIELDS:
        values = {v for k, v in golden.items() if k.endswith(f":{field}")}
        assert "absent" in values and len(values - {"absent"}) >= 2, field
    # Every input variant (the empty inputs, each failing read, the flashback run) changes some source's direction.
    suffix = ":all-on:populated:doc"
    labels = sorted(k[: -len(suffix)] for k in golden if k.endswith(suffix) and not k.startswith("v4-job"))
    for variant in VARIANTS[1:]:
        assert any(golden[f"{label}{suffix}"] != golden[f"{label}:all-on:{variant}:doc"] for label in labels), variant
    # Every gate combination changes some source's direction.
    for combo in combos():
        if combo != "all-on":
            assert any(golden[f"{label}{suffix}"] != golden[f"{label}:{combo}:populated:doc"] for label in labels), combo
    # The v4 path stores its review codes, and its derived fields follow the gates.
    assert golden["v4-job:all-on:review:checkErrors"] != golden["v4-job:all-on:populated:checkErrors"]
    assert golden["v4-job:all-on:populated:shotStates"] != golden["v4-job:all-off:populated:shotStates"]


if __name__ == "__main__":
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(derived_outputs(), indent=1, sort_keys=True) + "\n")
        print(f"wrote {GOLDEN}")
    if "--write-original" in sys.argv:
        target = Path(ORIGINAL) / ORIGINAL_NAME
        target.write_text(json.dumps(derived_outputs(Path(ORIGINAL), _original_sources()), indent=1,
                                     sort_keys=True) + "\n")
        print(f"wrote {target}")
