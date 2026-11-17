"""RC4 SA-P4 N2-1 (Q7-a, Q7-b, Q7-c, Q7-d, Q7-e): ``story_state.engine_facts``, the v2 engine's ``facts`` from the
resolved W3 world state.

Condition facts only; ``permanent`` stays permanent and ``lasting`` becomes physical; temporary, scene and healing facts
never feed the engine. The text is ``condition_text`` trimmed by ``_text``. A fact goes to every ID of ``currentIds``
when the row has them, else to its ``entityId``; ``prop:`` entities never appear. Each character's list is sorted by
(lower-cased text, entryId). Pure and offline: the engine is called as it is, the W3 reader runs on an in-memory ledger
service, and nothing is wired into staging or the job (N2-2a/b)."""

from __future__ import annotations

import copy
import itertools
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_state_v2 as v2
from app.core import story_state as ss
from app.services import rc3_derived_inputs as inputs
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, graph, shot

BACKEND = Path(__file__).resolve().parents[1]


def fact(entry_id, value, *, attribute="condition", permanence="lasting", detail="", key=None):
    return {"entryId": entry_id, "projectId": "ep1", "attribute": attribute, "key": key, "value": value,
            "detail": detail, "permanence": permanence, "validFrom": {"sceneId": "S01", "shotId": "SH1"},
            "scope": "series"}


def row(entity, *facts, current_ids=None):
    out = {"entityId": entity, "name": entity, "facts": list(facts)}
    if current_ids is not None:
        out["currentIds"] = current_ids
    return out


def entry(eid, entity, value, *, project="ep1", scene="S01", status="approved", **extra):
    return {"entryId": eid, "projectId": project, "entityId": entity, "attribute": "condition", "value": value,
            "status": status, "validFrom": {"sceneId": scene, "shotId": "SH1"}, **extra}


# Earlier-episode ledger entries, as the W3 world state resolves them for episode ep2.
ENTRIES = [
    entry("legacy-arm", HOST, "injured", detail="left arm cut"),  # a legacy keyless injury: key "injury"
    entry("pd-burn", HOST, "burned hand", key="cond:burned hand", origin="pd"),
    entry("pd-blind", VISITOR, "blind in one eye", key="cond:blind in one eye", permanence="permanent"),
    entry("tmp-soaked", VISITOR, "soaked", key="cond:soaked", permanence="temporary"),
    {**entry("hair", HOST, "short hair"), "attribute": "appearance"},
    entry("bruise", VISITOR, "bruised cheek", key="cond:bruised cheek"),
    entry("bruise-healed", VISITOR, "healed", key="cond:bruised cheek", scene="S05"),
    entry("proposed", HOST, "cracked rib", key="cond:cracked rib", status="proposed"),
    entry("unresolved-heal", HOST, "healed", key=ss.UNRESOLVED_HEAL_KEY, status="proposed"),
]
RANK = {"ep1": 1}
EXPECTED = {
    HOST: [{"id": "pd-burn", "text": "burned hand", "kind": "physical"},
           {"id": "legacy-arm", "text": "left arm cut", "kind": "physical"}],
    VISITOR: [{"id": "pd-blind", "text": "blind in one eye", "kind": "permanent"}],
}


def resolved(entries=ENTRIES):
    return ss.resolve(list(entries), RANK, "ep2")


def seeded_output() -> str:
    """The facts of ``ENTRIES`` as canonical JSON (run under other hash seeds by a subprocess)."""
    return json.dumps(ss.engine_facts(resolved()), sort_keys=True, ensure_ascii=False)


# --- the mapping (Q7-a, Q7-b) -----------------------------------------------------------------------------------------


def test_the_world_state_becomes_the_engine_facts():
    assert ss.engine_facts(resolved()) == EXPECTED


def test_only_condition_facts_feed_the_engine():
    others = [fact(f"x-{a}", "something", attribute=a) for a in ss.ATTRIBUTES if a != "condition"]
    assert ss.engine_facts([row(HOST, fact("c1", "burned hand"), *others)]) == {
        HOST: [{"id": "c1", "text": "burned hand", "kind": "physical"}]}


def test_permanent_stays_permanent_and_lasting_is_physical():
    rows = [row(HOST, fact("a", "blind in one eye", permanence="permanent"), fact("b", "left arm cut"))]
    assert {f["id"]: f["kind"] for f in ss.engine_facts(rows)[HOST]} == {"a": "permanent", "b": "physical"}


@pytest.mark.parametrize("permanence", ["temporary", "scene", None, "forever"])
def test_no_other_permanence_feeds_the_engine(permanence):
    assert ss.engine_facts([row(HOST, fact("t", "soaked", permanence=permanence))]) == {}


@pytest.mark.parametrize("value", ["healed", "Healed.", "repaired", "intact", "none", "", "   ", None])
@pytest.mark.parametrize("key", ["cond:left arm cut", ss.UNRESOLVED_HEAL_KEY, "injury"])
def test_a_healing_fact_never_feeds_the_engine(value, key):
    assert ss.engine_facts([row(HOST, fact("h", value, key=key), fact("h2", value, key=key, permanence="permanent"))]) \
        == {}


def test_a_healed_proposed_or_temporary_fact_never_leaves_the_resolver():
    ids = {f["id"] for facts in ss.engine_facts(resolved()).values() for f in facts}
    assert ids.isdisjoint({"tmp-soaked", "hair", "bruise", "bruise-healed", "proposed", "unresolved-heal"})


def test_a_fact_with_no_text_is_left_out(monkeypatch):
    monkeypatch.setattr(ss, "condition_text", lambda fact: " . ")
    assert ss.engine_facts([row(HOST, fact("c1", "burned hand"))]) == {}


# --- the text (Q7-e) --------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("value", "detail", "text"), [
    ("injured", "left arm cut.", "left arm cut"),  # a generic legacy injury: its detail
    ("Injured.", "  Left Arm Cut ", "Left Arm Cut"),
    ("injured", "", "injured"),
    ("injured", " . ", "injured"),
    ("burned hand.", "a burn on the palm", "burned hand"),  # a PD value: the value, never the detail
    ("Broken Leg", "", "Broken Leg"),  # case kept: the engine compares by its own key
])
def test_the_text_is_condition_text_trimmed(value, detail, text):
    assert ss.engine_facts([row(HOST, fact("c1", value, detail=detail))]) == {
        HOST: [{"id": "c1", "text": text, "kind": "physical"}]}


def test_a_malformed_value_is_raised_never_read_as_no_fact():
    with pytest.raises(TypeError):
        ss.engine_facts([row(HOST, fact("c1", 42))])


# --- identity (Q7-d) --------------------------------------------------------------------------------------------------


def test_a_fact_goes_to_every_current_id_of_its_identity():
    out = ss.engine_facts([row("C_OLD", fact("c1", "burned hand"), current_ids=["C_A", "C_B"])])
    assert out == {"C_A": [{"id": "c1", "text": "burned hand", "kind": "physical"}],
                   "C_B": [{"id": "c1", "text": "burned hand", "kind": "physical"}]}


def test_without_current_ids_the_raw_entity_id_and_with_none_nobody():
    assert list(ss.engine_facts([row("C_OLD", fact("c1", "burned hand"))])) == ["C_OLD"]
    assert ss.engine_facts([row("C_OLD", fact("c1", "burned hand"), current_ids=[])]) == {}


def test_a_prop_never_appears():
    assert ss.engine_facts([row("prop:blue vase", fact("v", "cracked")),
                            row("prop:blue vase", fact("w", "cracked", attribute="item_condition"))]) == {}


# --- determinism and purity -------------------------------------------------------------------------------------------


def test_each_list_is_sorted_by_text_then_entry_id():
    facts = [fact("z", "burned hand"), fact("b", "Abrasion"), fact("y", "left arm cut"), fact("a", "abrasion"),
             fact("m", "blind in one eye", permanence="permanent")]
    out = ss.engine_facts([row(HOST, *facts)])[HOST]
    assert [(f["text"], f["id"]) for f in out] == [("abrasion", "a"), ("Abrasion", "b"), ("blind in one eye", "m"),
                                                    ("burned hand", "z"), ("left arm cut", "y")]


def test_the_result_never_depends_on_the_input_order():
    expected = ss.engine_facts(resolved())
    sample = [e for e in ENTRIES if e["entryId"] in ("legacy-arm", "pd-burn", "pd-blind", "bruise", "bruise-healed")]
    for order in itertools.permutations(sample):
        assert ss.engine_facts(resolved(order)) == ss.engine_facts(resolved(sample))
    rows = resolved()
    for order in itertools.permutations(rows):
        assert ss.engine_facts([{**r, "facts": list(reversed(r["facts"]))} for r in order]) == expected


def test_the_rows_are_never_changed():
    rows = resolved()
    before = copy.deepcopy(rows)
    out = ss.engine_facts(rows)
    assert rows == before
    out[HOST][0]["text"] = "changed"
    assert rows == before and ss.engine_facts(rows) == EXPECTED


def test_the_result_is_json_safe():
    out = ss.engine_facts(resolved())
    assert json.loads(json.dumps(out)) == out
    assert ss.engine_facts(None) == {} and ss.engine_facts([]) == {}


def test_the_result_is_the_same_under_every_hash_seed():
    here = seeded_output()
    code = "from tests.test_story_state_engine_facts import seeded_output; print(seeded_output())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed


# --- with the engine, as it is (no wiring: N2-2a/b) -------------------------------------------------------------------


def evaluate(host_conditions=()):
    g = graph("S02_MEETING", [char(HOST, "z_door", conditions=[dict(c) for c in host_conditions]),
                              char(VISITOR, "z_door")], [shot("SH001", kind="scene_change")])
    res = v2.evaluate_scene(s.scene_input(g, "S02_MEETING"), None, facts=ss.engine_facts(resolved()))
    assert "ENGINE_ERROR" not in [f["rule"] for f in res["findings"]]
    return res


def parts(res, cid):
    return [(p["text"], p["kind"], p.get("source")) for p in res["effectiveExit"]["characters"][cid]["conditions"]]


def test_the_facts_establish_their_parts_at_the_scene_s_entry():
    res = evaluate()
    assert parts(res, HOST) == [("burned hand", "physical", {"fact": "pd-burn"}),
                                ("left arm cut", "physical", {"fact": "legacy-arm"})]
    assert parts(res, VISITOR) == [("blind in one eye", "permanent", {"fact": "pd-blind"})]
    assert not [i for i in res["reviewItems"] if str(i.get("attribute") or "").startswith("condition")]


def test_a_differently_worded_staged_part_goes_to_review_and_the_fact_stays():
    res = evaluate([{"text": "a bandaged left arm", "kind": "physical"}])
    assert parts(res, HOST) == [("burned hand", "physical", {"fact": "pd-burn"}),
                                ("left arm cut", "physical", {"fact": "legacy-arm"})]
    items = [(i["entity"], i["rules"]) for i in res["reviewItems"] if str(i.get("attribute") or "").startswith("condition")]
    assert items == [(HOST, ["PHYSICAL_WITHOUT_EVIDENCE"])]


class Ledger:
    """A project's two ledger reads, in memory: the earlier episodes' (what the W3 world state reads) and the whole
    series' (``ledgerFacts`` reads it with the continuity fixes off), which includes later episodes."""

    def __init__(self, earlier, series):
        self.earlier, self.series, self.series_read = earlier, series, False

    async def list_earlier_ledger(self, project_id):
        return copy.deepcopy(self.earlier)

    async def list_series_ledger(self, project_id):
        self.series_read = True
        return copy.deepcopy(self.series)


@pytest.mark.asyncio
async def test_later_episode_facts_never_reach_the_engine():
    later = entry("later-scar", HOST, "scarred jaw", project="ep3", key="cond:scarred jaw")
    ledger = Ledger(earlier=list(ENTRIES), series=[*ENTRIES, later])
    read = await inputs.world_state(lambda: ledger, "ep2", {"rc3_world_state_enabled": True,
                                                            "rc3_entity_registry_mode": "off"})
    assert read.status == inputs.OK and not ledger.series_read  # Q7-c: W3, never the series ledger
    facts = ss.engine_facts(read.value)
    assert facts == EXPECTED and "later-scar" not in {f["id"] for out in facts.values() for f in out}
