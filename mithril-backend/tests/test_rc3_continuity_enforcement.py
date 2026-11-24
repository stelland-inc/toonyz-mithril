"""RC4 SA-P4 P4-E E3a: one scene's evaluation under the enforcement stages (replayed demotion; owner decisions PE-1,
PE-3, PE-6, PE-8, PE-9, E3a-1 to E3a-3, Q11). Acceptance E-AC7, E3a's part of E-AC8, PE-6 and PE-8.

``rc3_continuity_calibration.enforce`` runs the engine's ``evaluate_scene`` once with the owner's answers and, when
items no longer gate, again with in-memory demotion answers; the engine records what those apply with provenance
"demoted". Nothing calls ``enforce`` yet (E3b replay, E3c staging). Offline and $0: synthetic scenes, the real engine and
a fake engine for the paths a real scene cannot reach."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot
from tests.test_rc3_continuity_calibration import BACKEND
from tests.test_rc3_state_v2_episode_entry import (
    BAG_WORN,
    PHONE_IN_BAG,
    _entry,
    _host,
    _open,
    _visitor,
)

PHONE, UMBRELLA, DOOR = "I_HOST_PHONE", "p_umbrella", "obj_door"
S1 = cal.S1
EVERY = dict.fromkeys(cal.DEMOTABLE, S1)


def canon(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, default=str)


def prop(pid, holder=None, zone=None):
    return {"prop_id": pid, "description": f"the {pid}", "zone": None if holder else zone, "holder": holder,
            "condition": ""}


def door(state="closed"):
    return [{"opening_id": DOOR, "state": state}]


def first(*, phone=None, host_zone="z_desk", posture="sitting"):
    return graph("S02_MEETING", [char(HOST, host_zone, posture=posture), char(VISITOR, None, present=False)],
                 [shot("S1_SH1")], props=[phone or prop(PHONE, HOST)], openings=door())


def second(characters=None, props=None, shots=None, openings=None):
    return graph("S03_WARNING", characters or [char(HOST, "z_desk", posture="sitting"), char(VISITOR, None, present=False)],
                 shots or [shot("S2_SH1")], props=[prop(PHONE, HOST)] if props is None else props,
                 openings=openings or door())


class Counting:
    """The engine's evaluate_scene, counting its calls."""

    def __init__(self, evaluate=v2.evaluate_scene):
        self.evaluate, self.calls = evaluate, []

    def __call__(self, scene, inherited, **kwargs):
        self.calls.append(sorted((kwargs.get("answers") or {}).keys()))
        return self.evaluate(scene, inherited, **kwargs)


def inputs(scene2, scene1=None):
    """S03's scene input and what it inherits: S02's verified exit."""
    inherited = v2.evaluate_scene(s.scene_input(scene1 or first(), "S02_MEETING", release="all"), None)["effectiveExit"]
    return s.scene_input(scene2, "S03_WARNING", release="none"), inherited


def run(scene2, scene1=None, *, enforcement=None, answers=None, evaluate=None):
    scene, inherited = inputs(scene2, scene1)
    counting = evaluate or Counting()
    return cal.enforce(counting, scene, inherited, answers=answers, enforcement=enforcement), counting


def provs(result, item_id):
    """Every provenance entry the walk wrote for ``item_id``: the effective entry, each shot state and the exit."""
    out = {}
    for state in [result["reader"]["entry"], *result["states"], result["effectiveExit"]]:
        for key, p in ((state or {}).get("prov") or {}).items():
            if (p.get("evidence") or {}).get("item") == item_id:
                out[key] = p
    return out


def item_of(result, **where):
    return next(i for i in result["reviewItems"] if all(i.get(k) == v for k, v in where.items()))


def owner_record(item, answer="accept_staged"):
    return v2.build_answer_record(item, answer, reason="the owner checked the scene", by={"uid": "owner-1"},
                                  at="2026-11-16T10:00:00Z", direction_digest="d0")


def assert_demoted(result, item, keys):
    """The item took its demotion answer: closed, marked, a STATE_DEMOTED finding and warning, no review code; each of
    ``keys`` has provenance "demoted" with the demotion's answer ID and no reason."""
    answer = item["answer"]
    assert answer["mechanism"] == cal.DEMOTION and answer["provenance"] == cal.DEMOTED and answer["by"] is None
    assert not item["open"] and not answer["stale"]
    assert item["demoted"] == {"stage": S1, "rules": cal.counted_rules(item), "answerId": answer["answerId"]}
    written = provs(result, item["id"])
    assert set(keys) <= set(written), (sorted(written), keys)
    for key in keys:
        assert written[key] == {"provenance": "demoted", "evidence": {"answerId": answer["answerId"], "item": item["id"]}}
    assert all(p["provenance"] == "demoted" for p in written.values())
    assert all("owner_instruction" not in canon(p) for p in written.values())
    warned = [f for f in result["findings"] if f["rule"] == cal.STATE_DEMOTED and f["evidence"]["item"] == item["id"]]
    assert len(warned) == 1 and warned[0]["level"] == "record"
    assert any(v["code"] == cal.STATE_DEMOTED and v["level"] == "warning" for v in result["violations"])
    codes = v2.check_error_codes([result])  # only open items give codes: a demoted item gives none
    assert codes == v2.check_error_codes([{**result, "reviewItems": [i for i in result["reviewItems"]
                                                                     if i["id"] != item["id"]]}])
    assert not any(cal.STATE_DEMOTED in c for c in codes)


# --- E-AC7: provenance "demoted" for every attribute class ----------------------------------------------------------

CLASSES = {
    # name: (S03 graph, S02 graph or None, enforcement rule, item selector, provenance keys)
    "zone": (lambda: second([char(HOST, "z_window", posture="sitting"), char(VISITOR, None, present=False)]), None,
             "CT23", {"attribute": "zone"}, [f"c:{HOST}:zone"]),
    "posture": (lambda: second([char(HOST, "z_desk", posture="standing"), char(VISITOR, None, present=False)]), None,
                "CT07", {"attribute": "posture"}, [f"c:{HOST}:posture"]),
    "presence": (lambda: second([char(HOST, "z_desk", posture="sitting"), char(VISITOR, "z_door", present=True)]), None,
                 "ENTRY_DEPARTURE", {"attribute": "presence"}, [f"c:{VISITOR}:presence"]),
    "interaction": (lambda: second([char(HOST, "z_desk", posture="sitting", interaction="reads"),
                                    char(VISITOR, None, present=False)]), None,
                    "ENTRY_DEPARTURE", {"attribute": "interaction"}, [f"c:{HOST}:interaction"]),
    "opening": (lambda: second(openings=door("open")), None, "ENTRY_DEPARTURE", {"attribute": "opening"},
                [f"o:{DOOR}"]),
    "prop location": (lambda: second(props=[prop(PHONE, zone="z_desk")]), None, "CT25", {"entity": PHONE},
                      [f"p:{PHONE}:location"]),
    "prop presence (dropped)": (lambda: second(props=[]), None, "CT25", {"entity": PHONE}, [f"p:{PHONE}:presence"]),
    "new prop": (lambda: second(props=[prop(PHONE, HOST), prop(UMBRELLA, zone="z_desk")]), None,
                 "NEW_PROP_IN_CONTINUOUS_ENTRY", {"entity": UMBRELLA}, [f"p:{UMBRELLA}:presence"]),
    "event": (lambda: second(props=[prop(PHONE, zone="z_desk")], shots=[shot("S2_SH1", [ev("pick_up", HOST, target=PHONE)])]),
              lambda: first(phone=prop(PHONE, zone="z_desk")), "CHANGE_WITHOUT_SOURCE", {"verb": "pick_up"},
              ["event:S2_SH1:0"]),
    "reblock": (lambda: second(shots=[shot("S2_SH1"), shot("S2_SH2", [ev("reblock", None, characters=[
                    {"entity_id": HOST, "zone": "z_bed", "posture": "standing", "facing": "the window"}])])]), None,
                "REBLOCK_WITHOUT_REASON", {"verb": "reblock"},
                [f"c:{HOST}:zone", f"c:{HOST}:posture", f"c:{HOST}:movement", f"c:{HOST}:facing"]),
}


@pytest.mark.parametrize("name", list(CLASSES))
def test_a_demoted_value_is_applied_with_provenance_demoted(name):
    scene2, scene1, rule, where, keys = CLASSES[name]
    base, _ = run(scene2(), scene1() if scene1 else None)
    item = item_of(base, **where)
    assert item["open"] and cal.counted_rules(item) == [rule] and not provs(base, item["id"])
    result, counting = run(scene2(), scene1() if scene1 else None, enforcement={rule: S1})
    assert len(counting.calls) == 2 and counting.calls[1] == [item["id"]]
    assert_demoted(result, item_of(result, **where), keys)


def test_a_demoted_value_reaches_the_effective_state():
    zone, _ = run(CLASSES["zone"][0](), enforcement={"CT23": S1})
    assert zone["effectiveExit"]["characters"][HOST]["zone"] == "z_window" and zone["status"] == "accepted"
    held, _ = run(CLASSES["prop location"][0](), enforcement={"CT25": S1})
    assert held["effectiveExit"]["props"][PHONE]["holder"] is None and held["effectiveExit"]["props"][PHONE]["zone"] == "z_desk"
    picked, _ = run(CLASSES["event"][0](), CLASSES["event"][1](), enforcement={"CHANGE_WITHOUT_SOURCE": S1})
    assert picked["effectiveExit"]["props"][PHONE]["holder"] == HOST


def test_an_episode_opening_s_contradicted_containment_is_demoted_with_provenance_demoted():
    phone_in_hand = {**PHONE_IN_BAG, "holder": HOST, "carry": "hand", "contained_in": None}
    base, opening, scene = _open([_host(), _visitor()], (BAG_WORN, phone_in_hand))
    item = next(i for i in base["reviewItems"] if i["open"])
    assert cal.counted_rules(item) == ["ENTRY_DEPARTURE"]
    result = cal.enforce(v2.evaluate_scene, scene, opening["state"], enforcement={"ENTRY_DEPARTURE": S1})
    assert_demoted(result, next(i for i in result["reviewItems"] if i["id"] == item["id"]), [f"p:{PHONE}:location"])
    assert _entry(result)["props"][PHONE]["holder"] == HOST


# --- the owner's answer: unchanged, and it always wins (PE-6) --------------------------------------------------------


@pytest.mark.parametrize(("name", "expected"), [
    ("zone", {"provenance": "reblock", "reason": "owner_instruction"}),
    ("posture", {"provenance": "reblock", "reason": "owner_instruction"}),
    ("presence", {"provenance": "owner", "reason": None}),
    ("opening", {"provenance": "owner", "reason": None}),
    ("prop location", {"provenance": "owner", "reason": None}),
    ("event", {"provenance": "owner", "reason": None}),
])
def test_an_owner_accept_keeps_its_provenance_and_wins_over_a_demotion(name, expected):
    scene2, scene1, rule, where, keys = CLASSES[name]
    base, _ = run(scene2(), scene1() if scene1 else None)
    record = owner_record(item_of(base, **where))
    alone, _ = run(scene2(), scene1() if scene1 else None, answers={record["itemId"]: record})
    demoting, counting = run(scene2(), scene1() if scene1 else None, answers={record["itemId"]: record},
                             enforcement={rule: S1})
    assert canon(demoting) == canon(alone) and len(counting.calls) == 1  # nothing left to demote: one pass
    item = item_of(demoting, **where)
    assert item["answer"]["answerId"] == record["answerId"] and "demoted" not in item
    for key in keys:
        written = provs(demoting, item["id"])[key]
        assert written["provenance"] == expected["provenance"]
        assert written["evidence"].get("reason") == expected["reason"]
    assert cal.STATE_DEMOTED not in canon(demoting["findings"])


@pytest.mark.parametrize("answer", ["keep_inherited", "restage"])
def test_an_owner_s_keep_or_restage_wins_over_a_demotion(answer):
    scene2 = CLASSES["zone"][0]
    base, _ = run(scene2())
    record = owner_record(item_of(base, attribute="zone"), answer)
    result, counting = run(scene2(), answers={record["itemId"]: record}, enforcement={"CT23": S1})
    item = item_of(result, attribute="zone")
    assert len(counting.calls) == 1 and item["answer"]["answerId"] == record["answerId"] and "demoted" not in item
    assert result["effectiveExit"]["characters"][HOST]["zone"] == "z_desk"
    assert item["open"] is (answer == "restage")


def test_pass_2_keeps_the_owner_s_answers_beside_the_demotions():
    scene2 = second([char(HOST, "z_window", posture="standing"), char(VISITOR, None, present=False)])
    base, _ = run(scene2)
    record = owner_record(item_of(base, attribute="zone"), "keep_inherited")
    result, counting = run(scene2, answers={record["itemId"]: record}, enforcement={"CT23": S1, "CT07": S1})
    posture = item_of(result, attribute="posture")
    assert counting.calls == [[record["itemId"]], sorted([record["itemId"], posture["id"]])]
    zone = item_of(result, attribute="zone")
    assert zone["answer"]["answerId"] == record["answerId"] and not zone["open"] and "demoted" not in zone
    assert_demoted(result, posture, [f"c:{HOST}:posture"])
    host = result["effectiveExit"]["characters"][HOST]
    assert (host["zone"], host["posture"]) == ("z_desk", "standing")


def test_a_stale_owner_answer_still_wins_and_its_item_gates():
    old, _ = run(CLASSES["zone"][0]())
    record = owner_record(item_of(old, attribute="zone"))  # bound to z_window
    moved = second([char(HOST, "z_bed", posture="sitting"), char(VISITOR, None, present=False)])
    result, counting = run(moved, answers={record["itemId"]: record}, enforcement={"CT23": S1})
    item = item_of(result, attribute="zone")
    assert len(counting.calls) == 1 and item["answer"]["stale"] and item["open"] and "demoted" not in item
    assert any(c.endswith(":CT23") for c in v2.check_error_codes([result]))


# --- what is never demoted -------------------------------------------------------------------------------------------


def test_excluded_and_never_demotable_items_never_get_a_demotion_answer():
    scene2 = second(
        [char(HOST, "ext_z_door", posture="sitting", conditions=[{"text": "a cut on the arm", "kind": "physical"}]),
         char(VISITOR, None, present=False)],
        shots=[shot("S2_SH1", [ev("move", HOST, to="z_nowhere", refs=["P0074"]),
                               ev("put_down", HOST, target=UMBRELLA, to="z_bed", refs=["P0074"]),
                               ev("injure", HOST, target=HOST, detail="a bruise")])],
        props=[prop(PHONE, HOST)])
    base, _ = run(scene2)
    result, _ = run(scene2, enforcement=EVERY)
    never = [i for i in result["reviewItems"] if cal.excluded(i) or set(i["rules"]) - cal.DEMOTABLE]
    rules = {r for i in never for r in i["rules"]}
    assert {"SIDE_CHANGE", "ZONE_UNMAPPED", "PHYSICAL_WITHOUT_EVIDENCE"} <= rules  # the fixture reaches them
    assert any(i.get("verb") == "injure" for i in never) and any(set(i["rules"]) & cal.NEVER_ACCEPTABLE for i in never)
    for item in never:
        assert item["open"] and "demoted" not in item and (item.get("answer") or {}).get("mechanism") != cal.DEMOTION
    assert {i["id"] for i in never} <= {i["id"] for i in base["reviewItems"] if i["open"]}


def test_a_stage_other_than_s1_or_an_empty_map_runs_the_engine_once_and_changes_nothing():
    for name, (scene2, scene1, rule, _where, _keys) in CLASSES.items():
        scene, inherited = inputs(scene2(), scene1() if scene1 else None)
        direct = v2.evaluate_scene(copy.deepcopy(scene), copy.deepcopy(inherited))
        for enforcement in (None, {}, {rule: cal.S2}, {"CT07" if rule != "CT07" else "CT23": S1}):
            counting = Counting()
            result = cal.enforce(counting, copy.deepcopy(scene), copy.deepcopy(inherited), enforcement=enforcement)
            assert len(counting.calls) == 1 and canon(result) == canon(direct), (name, enforcement)


# --- PE-8: an item first seen in pass 2 gates ------------------------------------------------------------------------


def test_an_item_first_seen_in_pass_2_is_never_demoted_and_gates():
    # The door is left closed; staging opens it at the entry and a sourced "open" follows. Pass 1 keeps the door closed,
    # so "open" is fine. Demoting the opening departure leaves the door open, so in pass 2 "open" changes nothing: a new
    # ALREADY_OPEN item that is not demoted, gates, and keeps the scene in review.
    scene2 = second([char(HOST, "z_door", posture="standing"), char(VISITOR, None, present=False)],
                    shots=[shot("S2_SH1", [ev("open", HOST, target=DOOR, refs=["P0074"])])], openings=door("open"))
    scene1 = first(host_zone="z_door", posture="standing")
    base, _ = run(scene2, scene1)
    result, counting = run(scene2, scene1, enforcement={"ENTRY_DEPARTURE": S1})
    assert len(counting.calls) == 2
    new = [i for i in result["reviewItems"] if i["id"] not in {b["id"] for b in base["reviewItems"]}]
    assert new and all(i["open"] and "demoted" not in i and not i.get("answer") for i in new)
    assert "ALREADY_OPEN" in {r for i in new for r in i["rules"]} and result["status"] == "review"
    assert_demoted(result, item_of(result, attribute="opening"), [f"o:{DOOR}"])


# --- the paths a real scene cannot reach (a fake engine) ---------------------------------------------------------------


def _item(item_id, rules, *, answer=None, open_=True, inherited="a", staged="b"):
    return {"id": item_id, "scene": "S", "kind": "departure", "entity": HOST, "attribute": "zone", "rules": list(rules),
            "inherited": inherited, "staged": staged, "answers": list(v2.ANSWERS), "answer": answer, "open": open_}


class Fake:
    """A fake engine: ``script(answers) -> review items``; an item takes the answer it is given unless told otherwise."""

    def __init__(self, script):
        self.script, self.calls = script, []

    def __call__(self, scene, inherited, *, answers, **kwargs):
        self.calls.append(sorted(answers))
        items = self.script(answers)
        return {"sceneId": "S", "status": "review" if any(i["open"] for i in items) else "accepted", "findings": [],
                "violations": [], "reviewItems": items, "states": [], "effectiveExit": None, "answers": [],
                "reader": {"answers": dict(answers)}}


def test_a_demotion_whose_item_gates_in_pass_2_is_withdrawn():
    # Pass 2 gives x a SIDE_CHANGE (C-3) and y keeps CT25: x's demotion is withdrawn and the scene evaluated again.
    def script(answers):
        x = _item("x", ["ENTRY_DEPARTURE", "CT23"] + (["SIDE_CHANGE"] if "y" in answers else []),
                  answer=answers.get("x"), open_="x" not in answers)
        y = _item("y", ["CT25"], answer=answers.get("y"), open_="y" not in answers)
        return [x, y]

    fake = Fake(script)
    result = cal.enforce(fake, {}, None, enforcement={"CT23": S1, "CT25": S1})
    assert fake.calls == [[], ["x", "y"], ["y"]]
    x, y = result["reviewItems"]
    assert "demoted" not in x and y["demoted"]["rules"] == ["CT25"]
    assert [f["evidence"]["item"] for f in result["findings"] if f["rule"] == cal.STATE_DEMOTED] == ["y"]


def test_when_every_demotion_is_withdrawn_the_first_pass_stands():
    def script(answers):
        return [_item("x", ["CT23"] + (["SIDE_CHANGE"] if "x" in answers else []), answer=answers.get("x"),
                      open_="x" not in answers)]

    fake = Fake(script)
    result = cal.enforce(fake, {}, None, enforcement={"CT23": S1})
    assert fake.calls == [[], ["x"]] and result["reviewItems"][0]["open"] and not result["findings"]


def test_e3a_3_a_demotion_answer_stale_in_pass_2_reopens_its_item_and_is_not_marked():
    def script(answers):
        given = answers.get("x")
        stale = {**given, "stale": True} if given else None
        return [_item("x", ["CT23"], answer=stale, open_=True)]

    fake = Fake(script)
    result = cal.enforce(fake, {}, None, enforcement={"CT23": S1})
    item = result["reviewItems"][0]
    assert fake.calls == [[], ["x"]] and item["open"] and item["answer"]["stale"] and "demoted" not in item
    assert not result["findings"] and not result["violations"]


def test_e3a_3_the_engine_marks_a_demotion_bound_to_other_values_stale_keeps_it_applied_and_reopens_the_item():
    scene, inherited = inputs(CLASSES["zone"][0]())
    item = item_of(v2.evaluate_scene(scene, inherited), attribute="zone")
    other = cal.demotion_answer({**item, "staged": "z_bed"})  # made for values the item no longer has
    result = v2.evaluate_scene(scene, inherited, answers={item["id"]: other})
    taken = item_of(result, attribute="zone")
    assert taken["answer"]["stale"] and taken["open"]
    assert result["effectiveExit"]["characters"][HOST]["zone"] == "z_window"  # applied, as any stale accept (AS-19)


def test_a_demotion_answer_is_deterministic_and_bound_to_its_values():
    item = _item("x", ["ENTRY_DEPARTURE", "CT23"], inherited={"zone": "z_desk"}, staged={"zone": "z_window"})
    one, two = cal.demotion_answer(item), cal.demotion_answer(copy.deepcopy(item))
    assert one == two and one["answerId"].startswith("demotion-")
    assert one["demotedRules"] == ["CT23"] and one["rules"] == ["ENTRY_DEPARTURE", "CT23"]
    assert (one["inheritedValue"], one["stagedValue"], one["effectiveValue"]) == ({"zone": "z_desk"},
                                                                                 {"zone": "z_window"},
                                                                                 {"zone": "z_window"})
    assert one["inheritedValue"] is not item["inherited"]
    assert cal.demotion_answer({**item, "staged": {"zone": "z_bed"}})["answerId"] != one["answerId"]
    assert cal.label({**item, "answer": one}) is None  # never a label (Q11)


def test_the_engine_s_demotion_constants_match_the_module_s():
    assert (v2.DEMOTION_MECHANISM, v2.DEMOTED) == (cal.DEMOTION, cal.DEMOTED)


# --- E-AC8 (E3a's part) and E3a-1/E3a-2: the readers re-walk with the demotion answers --------------------------------


def _stamped(name, enforcement):
    scene2, scene1, *_ = CLASSES[name]
    body = scene2()
    scene, inherited = inputs(body, scene1() if scene1 else None)
    result = cal.enforce(v2.evaluate_scene, scene, inherited, enforcement=enforcement)
    return v2.scene_record(body, result)["graph"], result


@pytest.mark.parametrize("name", list(CLASSES))
def test_the_readers_re_walk_to_the_same_states(name):
    stamped, result = _stamped(name, {CLASSES[name][2]: S1})
    states, exit_state = v2.effective_states(stamped)
    assert canon(states) == canon(result["states"]) and canon(exit_state) == canon(result["effectiveExit"])
    assert any(a.get("mechanism") == cal.DEMOTION for a in v2.reader_context(stamped)["answers"].values())


def test_e3a_1_a_demoted_event_is_listed_as_applied():
    stamped, result = _stamped("event", {"CHANGE_WITHOUT_SOURCE": S1})
    shot_ = stamped["scene"]["shots"][0]
    assert [e["verb"] for _, e in v2._applied_events(stamped, v2.reader_context(stamped), shot_)] == ["pick_up"]
    pending, _ = _stamped("event", {})
    assert v2._applied_events(pending, v2.reader_context(pending), pending["scene"]["shots"][0]) == []


def test_e3a_2_a_demoted_event_proposes_nothing_and_an_owner_s_accept_still_does():
    stamped, _ = _stamped("event", {"CHANGE_WITHOUT_SOURCE": S1})
    assert v2.ledger_events_v2(stamped) == []
    scene2, scene1, _rule, where, _keys = CLASSES["event"]
    body = scene2()
    scene, inherited = inputs(body, scene1())
    record = owner_record(item_of(v2.evaluate_scene(scene, inherited), **where))
    owned = cal.enforce(v2.evaluate_scene, scene, inherited, answers={record["itemId"]: record},
                        enforcement={"CHANGE_WITHOUT_SOURCE": S1})
    assert v2.ledger_events_v2(v2.scene_record(body, owned)["graph"]) == [(0, 0, record["answerId"])]
    sourced = second(props=[prop(PHONE, zone="z_desk")],
                     shots=[shot("S2_SH1", [ev("pick_up", HOST, target=PHONE, refs=["P0074"])])])
    scene, inherited = inputs(sourced, scene1())
    clean = cal.enforce(v2.evaluate_scene, scene, inherited, enforcement=EVERY)
    assert v2.ledger_events_v2(v2.scene_record(sourced, clean)["graph"]) == [(0, 0, None)]


# --- independence from the hash seed -----------------------------------------------------------------------------------


def _digest():
    out = {}
    for name, (scene2, scene1, rule, _where, _keys) in CLASSES.items():
        result, _ = run(scene2(), scene1() if scene1 else None, enforcement={rule: S1})
        out[name] = result
    out["every"], _ = run(second([char(HOST, "z_window", posture="standing", interaction="reads"),
                                  char(VISITOR, "z_door", present=True)], props=[prop(PHONE, zone="z_desk")]),
                          enforcement=EVERY)
    return hashlib.sha256(canon(out).encode()).hexdigest()


def test_enforcement_does_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_continuity_enforcement import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
