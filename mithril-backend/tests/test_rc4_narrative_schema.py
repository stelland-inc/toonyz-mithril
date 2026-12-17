"""The narrative plan contract (rc4.narrative.v1): its strict schema and the checks a schema cannot make.

The fixture is a plan gpt-6.2-sol returned on 2026-12-17 for an invented six-sentence story (a lighthouse keeper, his
missing sister, the island's buyer) with a 30-second target, under ``strict_json_schema()``.
"""

import copy
import json
from pathlib import Path

import pytest

from app.services.rc4_narrative.schema import NarrativePlan, strict_json_schema, validate_plan

FIXTURE = Path(__file__).parent / "fixtures" / "rc4_narrative" / "lighthouse_30s.json"


@pytest.fixture()
def data() -> dict:
    return json.loads(FIXTURE.read_text())


def _walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def test_the_schema_is_openai_strict():
    schema = strict_json_schema()
    assert "$ref" not in json.dumps(schema) and "$defs" not in schema
    for node in _walk(schema):
        if node.get("type") == "object" and "properties" in node:
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])
        for banned in ("minimum", "maximum", "const", "default"):
            assert banned not in node


def test_the_model_plan_is_valid(data):
    plan = NarrativePlan.model_validate(data)
    assert validate_plan(plan) == []
    assert plan.climax.kind == "decision"  # a quiet choice, not the storm, is the decisive moment


def _plan(data: dict, mutate) -> list[str]:
    d = copy.deepcopy(data)
    mutate(d)
    return validate_plan(NarrativePlan.model_validate(d))


def _drop(d: dict, bid: str, carrier: str | None) -> None:
    a = d["adaptation"]
    a["kept_beat_ids"].remove(bid)
    a["dropped"].append({"beat_id": bid, "reason": "length", "function_carried_by": carrier})
    beat = next(b for b in d["beats"] if b["beat_id"] == bid)
    seconds = beat["estimated_duration_sec"]
    beat["estimated_duration_sec"] = 0
    for c in a["allocation"]:
        if bid in c["beat_ids"]:
            c["beat_ids"].remove(bid)
            c["seconds"] -= seconds
    a["total_sec"] -= seconds


def test_dropping_the_climax_is_refused(data):
    climax = data["climax"]["beat_id"]
    assert "the climax is not kept" in _plan(data, lambda d: _drop(d, climax, None))


def test_a_critical_beat_needs_a_carrier(data):
    problems = _plan(data, lambda d: _drop(d, "B005", None))
    assert "critical beat B005 dropped without a kept carrier" in problems
    carried = _plan(data, lambda d: _drop(d, "B005", "B004"))
    assert not any("B005 dropped without" in p for p in carried)


def test_the_seconds_must_reach_the_target(data):
    problems = _plan(data, lambda d: _drop(d, "B004", "B005"))
    assert any("target is 30s" in p for p in problems)  # 5 s went with the beat and nothing took them
    assert validate_plan(NarrativePlan.model_validate(data), target_duration_sec=60)[0].startswith("allocation sums")


def test_a_resolution_must_stay(data):
    def drop_resolution(d):
        for bid in d["structure"]["resolution"]:
            _drop(d, bid, d["climax"]["beat_id"])

    assert "no resolution beat is kept" in _plan(data, drop_resolution)


def test_unknown_ids_and_unplaced_beats_are_named(data):
    def bad(d):
        d["beats"][2]["causal_dependencies"] = ["B999"]
        d["adaptation"]["kept_beat_ids"].remove("B001")
        for c in d["adaptation"]["compressed"]:  # the model also lists kept beats it merges on screen
            c["beat_ids"] = [b for b in c["beat_ids"] if b != "B001"]

    problems = _plan(data, bad)
    assert "B003.causal_dependencies names unknown beat B999" in problems
    assert any("neither kept, compressed nor dropped" in p and "B001" in p for p in problems)
