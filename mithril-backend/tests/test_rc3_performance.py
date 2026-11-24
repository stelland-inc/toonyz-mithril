"""Batch 4, intent rc3-performances-are-generic: lexicon, schema, rules and the PERFORMANCE block."""

import copy

import pytest

from app.core import rc3_scene_graph as sg
from app.prompts import rc3_staging as staging_prompt
from app.prompts.rc3_performance_lexicon import LEXICON, NUANCES, contrast, describe
from app.workers.handlers import rc3_clip_generation as clip_handler
from app.workers.handlers import rc3_direction_generation as direction_handler
from tests import test_rc3_clip_handler as clip_tests
from tests.test_rc3_direction_handler import _process, direction_reply, env  # noqa: F401
from tests.test_rc3_staging import staging_reply


def perf(entity_id, nuance="neutral.attentive", start=None, end=None, reacts_to=None, intent="", gaze="", role="listener", intensity=3):
    return {
        "entity_id": entity_id, "role": role, "intent": intent, "nuance": nuance,
        "start_nuance": start or nuance, "end_nuance": end or nuance,
        "intensity": intensity, "gaze": gaze, "reacts_to": reacts_to,
    }


def vanish_scene():
    """The batch 1 dream: the boy fades away while Narin watches (S01_SH070)."""
    def char(entity_id, name):
        return {
            "entity_id": entity_id, "name": name, "present": True, "zone": "meadow", "posture": "standing",
            "facing": "", "holding": [], "outfit": "", "condition": "",
        }

    return {
        "status": "ready",
        "issues": [],
        "scene": {
            "scene_id": "S01",
            "look": {"time_of_day": "day", "light": "bright sun"},
            "geography": {"zones": [{"zone_id": "meadow", "description": "a sunny meadow"}], "openings": []},
            "entry": {"characters": [char("C_BOY", "the boy"), char("C_GIRL", "Narin")], "props": [], "openings": []},
            "shots": [
                {
                    "shot_id": "SH060",
                    "camera": {"size": "MS", "angle": "eye", "move": "static", "toward": "C_BOY"},
                    "in_frame": [{"entity_id": "C_BOY", "screen": "center", "depth": "mid"}],
                    "events": [],
                    "performances": [perf("C_BOY", "smile.warm", role="speaker")],
                },
                {
                    "shot_id": "SH070",
                    "camera": {"size": "WS", "angle": "eye", "move": "static", "toward": "C_BOY"},
                    "in_frame": [
                        {"entity_id": "C_BOY", "screen": "left", "depth": "mid"},
                        {"entity_id": "C_GIRL", "screen": "right", "depth": "mid"},
                    ],
                    "events": [
                        {"verb": "disappear", "actor": "C_BOY", "target": None, "to": None, "outfit": None, "source_refs": [], "salience": "high"}
                    ],
                    "performances": [
                        perf("C_BOY", "smile.sad", role="actor"),
                        perf("C_GIRL", "neutral.attentive"),
                    ],
                },
                {
                    "shot_id": "SH080",
                    "camera": {"size": "MCU", "angle": "eye", "move": "static", "toward": "C_GIRL"},
                    "in_frame": [{"entity_id": "C_GIRL", "screen": "center", "depth": "fore"}],
                    "events": [],
                    "performances": [perf("C_GIRL", "neutral.attentive")],
                },
            ],
        },
    }


SHOTS = ["SH060", "SH070", "SH080"]
ASSETS = [
    {"asset_id": "CHAR:C_BOY", "kind": "character", "entity_ref": "C_BOY"},
    {"asset_id": "CHAR:C_GIRL", "kind": "character", "entity_ref": "C_GIRL"},
]


def codes(violations):
    return [v["code"] for v in violations]


# --- lexicon -----------------------------------------------------------------------------


def test_every_nuance_has_cues_and_a_contrast_and_look_alikes_differ():
    assert len(NUANCES) >= 50
    for name, entry in LEXICON.items():
        assert entry.cues and entry.not_cues and name.startswith(entry.family + ".")
    assert describe("laugh.sinister") != describe("laugh.genuine")
    assert "do not crinkle" in describe("laugh.sinister")
    assert contrast("laugh.sinister") == "eyes closing, head thrown back, shaking shoulders"
    assert describe("smile.masking", 2).startswith("slightly the mouth smiles but the eyes do not")
    assert describe("unknown.thing") == "unknown.thing" and contrast("unknown.thing") is None


# --- template and schema -----------------------------------------------------------------


def test_the_performance_template_adds_its_section_and_the_nuance_list():
    base = staging_prompt.ACTIVE_RC3_STAGING_PROMPT.render()
    full = staging_prompt.ACTIVE_RC3_STAGING_PERFORMANCE_PROMPT.render()
    assert full.startswith(base) and "PERFORMANCE" in full and "laugh.sinister" in full


def test_the_performance_schema_needs_salience_and_performances_the_base_does_not():
    graph = vanish_scene()
    assert staging_prompt.performance_schema_errors(graph) == []
    plain = staging_reply()
    assert staging_prompt.staging_schema_errors(plain) == []
    assert staging_prompt.performance_schema_errors(plain)  # no salience, no performances
    bad = copy.deepcopy(graph)
    bad["scene"]["shots"][0]["performances"][0]["nuance"] = "happy"
    assert staging_prompt.performance_schema_errors(bad)


# --- rules -------------------------------------------------------------------------------


def test_a_witness_who_does_not_react_to_a_vanishing_is_an_error():
    violations = sg.check(vanish_scene(), SHOTS, ASSETS)
    assert codes(violations) == ["MISSING_REACTION"]
    assert violations[0]["shot_id"] == "SH070" and "C_GIRL" in violations[0]["message"]


def test_a_reaction_in_the_same_shot_or_the_next_is_enough():
    same = vanish_scene()
    same["scene"]["shots"][1]["performances"][1] = perf("C_GIRL", "surprise.shock", start="neutral.attentive", reacts_to="SH070#0")
    assert sg.check(same, SHOTS, ASSETS) == []
    following = vanish_scene()
    following["scene"]["shots"][2]["performances"][0] = perf("C_GIRL", "fear.dread", start="surprise.shock", reacts_to="SH070#0")
    assert codes(sg.check(following, SHOTS, ASSETS)) == []


def test_everyone_in_frame_performs():
    graph = vanish_scene()
    graph["scene"]["shots"][1]["performances"] = [perf("C_BOY", "smile.sad")]
    found = codes(sg.check(graph, SHOTS, ASSETS))
    assert "NO_PERFORMANCE" in found


def test_an_emotion_that_jumps_with_nothing_in_between_is_a_warning():
    graph = vanish_scene()
    graph["scene"]["shots"][1]["events"] = []  # nothing happens in SH070 now
    graph["scene"]["shots"][1]["performances"][0] = perf("C_BOY", "smile.sad", start="smile.warm")  # a shift inside the shot
    graph["scene"]["shots"][2]["performances"] = [perf("C_GIRL", "laugh.genuine", start="laugh.genuine")]
    found = sg.check(graph, SHOTS, ASSETS)
    assert codes(found) == ["EMOTION_JUMP"] and found[0]["level"] == "warning"


def test_without_performances_no_performance_rule_applies():
    graph = vanish_scene()
    for shot in graph["scene"]["shots"]:
        shot.pop("performances")
    assert sg.check(graph, SHOTS, ASSETS) == []


# --- PERFORMANCE block -------------------------------------------------------------------


def test_performance_block_names_cues_shift_intent_gaze_and_contrast():
    graph = vanish_scene()
    graph["scene"]["shots"][1]["performances"][1] = perf(
        "C_GIRL", "surprise.shock", start="neutral.attentive", end="surprise.shock",
        reacts_to="SH070#0", intent="hold on to the promise", gaze="C_BOY", intensity=4,
    )
    block = sg.compile_performance(graph, "SH070", {})
    lines = block.splitlines()
    assert lines[0] == "PERFORMANCE (keep exactly):"
    assert lines[1].startswith("the boy: clearly small smile with the inner eyebrows raised")
    assert lines[2] == (
        "Narin: strongly eyes on the speaker, small nods, mouth closed, face relaxed but engaged, "
        "shifting to strongly eyes wide, jaw dropped, body frozen mid-movement, breath held; "
        "looking at the boy. Intent: hold on to the promise. Not a smile."
    )
    assert sg.compile_performance(vanish_scene(), "NOPE", {}) is None


# --- handlers ----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_with_the_gate_the_staging_call_asks_for_performances(env, monkeypatch):  # noqa: F811
    monkeypatch.setattr(direction_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(direction_handler.settings, "rc3_performance_enabled", True)

    async def no_source(run):
        return []

    monkeypatch.setattr(direction_handler, "_source_paragraphs", no_source)
    reply = vanish_scene()
    reply["scene"]["scene_id"] = "SC1"
    reply["scene"]["shots"] = [reply["scene"]["shots"][0]]
    reply["scene"]["shots"][0]["shot_id"] = "SH1"
    await _process(env, [direction_reply(), reply])

    staging_call = env.provider.calls[1]
    assert "PERFORMANCE" in staging_call["system_instruction"]
    assert "performances" in str(staging_call["schema"])
    assert env.runs.doc["sceneGraphs"]["SC1"]["error"] is None


@pytest.mark.asyncio
async def test_clip_prompt_gets_performance_after_staging_only_with_the_gate(monkeypatch):
    state = clip_tests.env.__wrapped__(monkeypatch)
    graph = staging_reply("SC1", ("SH1", "SH2", "SH3"))
    for shot in graph["scene"]["shots"]:
        shot["performances"] = [perf("P1", "anger.suppressed", intent="keep calm", gaze="back_door")]
    state.runs.direction.update(
        {"directionDigest": "dd", "sceneGraphDigest": "dd", "sceneGraphs": {"SC1": {"graph": graph, "violations": [], "error": None}}}
    )
    monkeypatch.setattr(clip_handler.settings, "rc3_scene_graph_enabled", True)
    monkeypatch.setattr(clip_handler.settings, "rc3_performance_enabled", True)

    await clip_handler.process_rc3_clip("clip-SH1")

    prompt = clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
    assert prompt.index("STAGING (keep exactly):") < prompt.index("PERFORMANCE (keep exactly):")
    assert "Mira: clearly jaw clenched, lips pressed thin" in prompt

    monkeypatch.setattr(clip_handler.settings, "rc3_performance_enabled", False)
    await clip_handler.process_rc3_clip("clip-SH1")
    assert "PERFORMANCE" not in clip_tests.FakeSeedance.instances[-1].submits[0][0].prompt
