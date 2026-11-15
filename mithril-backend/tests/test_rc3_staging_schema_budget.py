"""QA Q1 finding (intent rc3-staging-schema-too-large): Gemini refused the full-gate staging schema.

On 2026-11-14 every staging call with all QA gates on failed with "the specified schema produces a
constraint that has too many states for serving". A probe per gate combination found the trigger:
the V2 line fields together with the W5 ``nuance_path`` (each alone was accepted). The path now
sends its nuance as a string and its time unbounded; the lexicon and the 0..1 range are enforced in
code. These free tests keep the schema inside what Gemini accepted, and check the code-side guard.
"""

import json

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc3_voice_performance as vp
from app.prompts import rc3_staging as sp
from app.prompts.rc3_performance_lexicon import NUANCES, known_path

# Measured on the schema of performance + transitions + voice + world + ability and identity verbs,
# which Gemini 2.5 Pro accepted on 2026-11-14 (scripts/probe_staging_schema.py). Raise only after a probe.
ACCEPTED_ENUM_VALUES = 302
ACCEPTED_DEPTH = 18
FULL = {"performance": True, "transitions": True, "voice": True, "world": True, "expression": True,
        "dream_enter": True, "abilities": True, "identities": True}


def size(schema):
    enum_values, depth_max = 0, 0

    def walk(node, depth):
        nonlocal enum_values, depth_max
        depth_max = max(depth_max, depth)
        if isinstance(node, dict):
            enum_values += len(node.get("enum") or [])
            for value in node.values():
                walk(value, depth + 1)
        elif isinstance(node, list):
            for value in node:
                walk(value, depth + 1)

    walk(schema, 0)
    return enum_values, depth_max


def test_the_full_gate_schema_stays_inside_what_gemini_accepted():
    _template, schema, _validator = sp.staging_bundle(**FULL)
    enum_values, depth = size(schema)
    assert enum_values <= ACCEPTED_ENUM_VALUES and depth <= ACCEPTED_DEPTH, (enum_values, depth)
    path = (schema["properties"]["scene"]["properties"]["shots"]["items"]["properties"]["performances"]["items"]
            ["properties"]["nuance_path"]["items"]["properties"])
    assert path["nuance"] == {"type": "string"} and path["at"] == {"type": "number"}
    assert len(json.dumps(schema)) < 12_000


# SA-P3: the constrained full-gate schemas, measured (``scripts/probe_staging_schema.py`` has not run on them). Both are
# ABOVE the 302 enum values Gemini accepted on 2026-11-14 (v3: + cross, reblock; v4: + block, unblock, set_condition):
# an unresolved compatibility risk, not a pass. Only a probe, under its own budget authorization, may move these numbers.
CONSTRAINED_MEASURED = {"v3": {"enum_values": 304, "depth": 18, "chars": 10_633},
                        "v4": {"enum_values": 307, "depth": 18, "chars": 11_671}}


@pytest.mark.parametrize("version", ["v3", "v4"])
def test_the_constrained_full_gate_schemas_are_measured_and_their_risk_recorded(version):
    gate = {"constrained": True} if version == "v3" else {"constrained_v4": True}
    _template, schema, _validator = sp.staging_bundle(**FULL, **gate)
    enum_values, depth = size(schema)
    measured = CONSTRAINED_MEASURED[version]
    assert (enum_values, depth, len(json.dumps(schema))) == (measured["enum_values"], measured["depth"], measured["chars"])
    assert depth <= ACCEPTED_DEPTH and len(json.dumps(schema)) < 12_000
    assert enum_values > ACCEPTED_ENUM_VALUES  # recorded as unprobed: see CONSTRAINED_MEASURED


def test_unknown_or_out_of_range_path_steps_are_reported_and_dropped():
    path = [{"nuance": "neutral.calm", "at": -0.2, "cue": ""}, {"nuance": "joy.unknown", "at": 0.5, "cue": "x"},
            {"nuance": "fear.dread", "at": 1.4, "cue": "the news"}]
    kept = known_path(path)
    assert [(s["nuance"], s["at"]) for s in kept] == [("neutral.calm", 0.0), ("fear.dread", 1.0)]
    assert known_path(None) == [] and known_path([{"nuance": "fear.dread", "at": True}])[0]["at"] is None
    assert "neutral.calm" in NUANCES and "fear.dread" in NUANCES

    graph = {"scene": {"scene_id": "SC1", "entry": {"characters": [], "props": [], "openings": []},
                       "geography": {"zones": [], "openings": []},
                       "shots": [{"shot_id": "SH1", "in_frame": [], "events": [], "performances": [
                           {"entity_id": "P1", "nuance": "neutral.calm", "start_nuance": "neutral.calm",
                            "end_nuance": "fear.dread", "intensity": 3, "nuance_path": path}]}]}}
    found = [v for v in sg.check_performance(graph) if v["code"] == "NUANCE_PATH"]
    assert len(found) == 1 and "outside the list: joy.unknown" in found[0]["message"]
    block = sg.compile_performance(graph, "SH1", {"P1": "Mira"})
    assert "joy.unknown" not in block
    delivery = vp.compile_line("그게… 무슨 말이야. 아빠는 죽었다고 했잖아.", graph["scene"]["shots"][0]["performances"][0],
                               voice_id="v1", model="m")
    assert all(s["nuance"] in NUANCES for s in delivery.segments)
