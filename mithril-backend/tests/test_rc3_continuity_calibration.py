"""RC4 SA-P4 P4-E E1: the pure rules of continuity calibration and demotion (OD-3 rules 1-7, C-1, C-2, C-3; owner
decisions PE-4, PE-5 and PE-10). Acceptance E-AC1 to E-AC4 and E1's part of E-AC14. Offline and $0: synthetic items,
and real items from the engine over a synthetic chain."""

from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_continuity_calibration as cal
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as review
from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import HOST, VISITOR, char, ev, graph, shot

BACKEND = Path(__file__).resolve().parents[1]
ALL = list(v2.ANSWERS)
EVERY_DEMOTABLE = dict.fromkeys(cal.DEMOTABLE, cal.S1)
OWNER = {"uid": "owner-1", "role": "owner"}


def item(rules, *, kind="departure", attribute="zone", answers=None, **extra):
    out = {"id": "i1", "scene": "S03_WARNING", "kind": kind, "entity": HOST, "attribute": attribute,
           "rules": list(rules), "inherited": "z_desk", "staged": "z_window", "evidence": {},
           "answers": ALL if answers is None else answers}
    out.update(extra)
    return out


def answered(it, answer="accept_staged", **extra):
    record = {"answerId": "a1", "itemId": it["id"], "sceneId": it["scene"], "answer": answer, "by": dict(OWNER),
              "provenance": "owner", "mechanism": "owner_provenance", "stale": False}
    record.update(extra)
    return {**it, "answer": record}


# --- the sets, pinned to the engine and the review module (PE-4) ------------------------------------------------------


def test_the_excluded_set_is_od3_rule_4_with_c3():
    assert cal.DEMOTION_EXCLUDED == {
        "SIDE_CHANGE", "REBLOCK_CROSSES_SIDE", "SIDE_CHANGE_WITHOUT_CROSSING", "ZONE_UNMAPPED", "OPENING_UNMAPPED",
        "UNKNOWN_ZONE", "UNKNOWN_OPENING", "ENGINE_ERROR", "ROOM_UNAVAILABLE", "PHYSICAL_WITHOUT_EVIDENCE",
        "PERMANENT_WITHOUT_EVIDENCE"}
    assert cal.DEMOTION_EXCLUDED <= v2.INTEGRITY


def test_never_acceptable_is_the_engine_s_not_acceptable_with_as18():
    assert cal.NEVER_ACCEPTABLE == v2.NOT_ACCEPTABLE | review.NEVER_ACCEPTED_RULES


def test_demotable_is_every_other_integrity_rule():
    assert cal.DEMOTABLE == v2.INTEGRITY - cal.NEVER_DEMOTED
    assert len(cal.DEMOTABLE) == 18 and not cal.DEMOTABLE & cal.NEVER_DEMOTED
    assert "CONDITION_KIND_MISSING" not in cal.DEMOTABLE and "SIDE_CHANGE" not in cal.DEMOTABLE


def test_the_shared_vocabulary_matches_the_engine():
    assert cal.ANSWERS == v2.ANSWERS and cal.ACCEPT == review.ACCEPT
    assert cal.LASTING_KINDS <= set(v2.CONDITION_KINDS)
    assert "injure" in sg.VERBS and "heal" in sg.WORLD_VERBS


# --- E-AC1: exclusions (OD-3 rule 4, C-2, C-3, PE-5) -------------------------------------------------------------------


@pytest.mark.parametrize("rule", sorted(cal.DEMOTION_EXCLUDED))
def test_each_excluded_rule_excludes_its_item_whatever_else_it_carries(rule):
    it = item([rule, "ENTRY_DEPARTURE", "CT23"])
    assert cal.excluded(it) and cal.counted_rules(it) == []
    assert cal.gates(it, EVERY_DEMOTABLE)
    assert cal.label(answered(it, "keep_inherited")) is None  # C-2: in neither the numerator nor the denominator


@pytest.mark.parametrize("rule", ["SIDE_CHANGE", "REBLOCK_CROSSES_SIDE", "SIDE_CHANGE_WITHOUT_CROSSING"])
def test_c3_a_side_change_finding_is_excluded_on_an_event_too(rule):
    it = item(["CHANGE_WITHOUT_SOURCE", rule], kind="event", attribute="event", verb="enter")
    assert cal.excluded(it) and cal.gates(it, EVERY_DEMOTABLE)


def test_c2_entry_departure_does_not_bypass_an_exclusion():
    it = item(["ZONE_UNMAPPED", "ENTRY_DEPARTURE"])
    assert cal.excluded(it) and cal.counted_rules(it) == []
    assert cal.gates(it, {"ENTRY_DEPARTURE": cal.S1})


@pytest.mark.parametrize("kind", ["physical", "permanent"])
@pytest.mark.parametrize("where", ["inherited", "staged", "both_as_lists", "condition_kind"])
def test_a_physical_or_permanent_condition_is_excluded_whatever_its_rules(kind, where):
    part = {"text": "left arm cut", "kind": kind}
    if where == "inherited":  # a dropped condition carries only ENTRY_DEPARTURE (rc3_state_v2._compose_conditions)
        it = item(["ENTRY_DEPARTURE"], attribute="condition:left arm cut", inherited=part, staged=None)
    elif where == "staged":
        it = item(["ENTRY_DEPARTURE"], attribute="condition:left arm cut", inherited=None, staged=part)
    elif where == "both_as_lists":
        it = item(["ENTRY_DEPARTURE"], attribute="condition", inherited=[], staged=[{"text": "x", "kind": "temporary"}, part])
    else:
        it = item(["CT25"], attribute="prop", conditionKind=kind)
    assert cal.excluded(it) and cal.counted_rules(it) == [] and cal.gates(it, EVERY_DEMOTABLE)
    assert cal.label(answered(it, "accept_staged")) is None


def test_a_temporary_condition_is_not_excluded():
    it = item(["ENTRY_DEPARTURE"], attribute="condition:out of breath", inherited={"text": "out of breath",
                                                                                   "kind": "temporary"}, staged=None)
    assert not cal.excluded(it) and cal.counted_rules(it) == ["ENTRY_DEPARTURE"]


def test_a_condition_kind_outside_a_condition_attribute_is_not_read_from_the_values():
    it = item(["ENTRY_DEPARTURE"], attribute="interaction", inherited={"kind": "permanent"}, staged=None)
    assert not cal.excluded(it)


@pytest.mark.parametrize("verb", ["injure", "heal"])
def test_pe5_an_event_that_changes_a_lasting_condition_is_excluded(verb):
    it = item(["CHANGE_WITHOUT_SOURCE"], kind="event", attribute="event", verb=verb)
    assert cal.excluded(it) and cal.gates(it, EVERY_DEMOTABLE)


@pytest.mark.parametrize("verb", ["set_condition", "pick_up", "change_outfit"])
def test_other_events_are_not_excluded(verb):
    it = item(["CHANGE_WITHOUT_SOURCE"], kind="event", attribute="event", verb=verb)
    assert not cal.excluded(it) and cal.counted_rules(it) == ["CHANGE_WITHOUT_SOURCE"]


# --- E-AC2: rule 6 and C-1 ---------------------------------------------------------------------------------------------


def test_rule_6_entry_departure_counts_only_as_the_sole_rule():
    assert cal.counted_rules(item(["ENTRY_DEPARTURE"])) == ["ENTRY_DEPARTURE"]
    assert cal.counted_rules(item(["ENTRY_DEPARTURE", "ENTRY_DEPARTURE"])) == ["ENTRY_DEPARTURE"]
    assert cal.counted_rules(item(["ENTRY_DEPARTURE", "CT23"])) == ["CT23"]
    assert cal.counted_rules(item(["PROP_ID_REPLACED", "CT25"], kind="prop", attribute="prop")) == ["PROP_ID_REPLACED",
                                                                                                    "CT25"]


def test_c1_an_item_stops_gating_only_when_every_counted_rule_is_demoted():
    it = item(["PROP_ID_REPLACED", "CT25"], kind="prop", attribute="prop")
    assert cal.gates(it, {})
    assert cal.gates(it, {"CT25": cal.S1})
    assert cal.gates(it, {"PROP_ID_REPLACED": cal.S1})
    assert not cal.gates(it, {"PROP_ID_REPLACED": cal.S1, "CT25": cal.S1})
    zone = item(["ENTRY_DEPARTURE", "CT23"])
    assert cal.gates(zone, {"ENTRY_DEPARTURE": cal.S1})  # ENTRY_DEPARTURE is not one of its counted rules
    assert not cal.gates(zone, {"CT23": cal.S1})
    assert not cal.gates(item(["ENTRY_DEPARTURE"], attribute="presence"), {"ENTRY_DEPARTURE": cal.S1})


def test_an_item_that_counts_toward_no_rule_always_gates():
    assert cal.counted_rules(item([])) == [] and cal.gates(item([]), EVERY_DEMOTABLE)


@pytest.mark.parametrize("rule", ["NOT_HOLDING", "HOLDER_CONFLICT", "CONDITION_KIND_MISSING", "UNKNOWN_RULE"])
def test_pe4_a_rule_that_can_never_be_demoted_keeps_its_item_gating(rule):
    it = item([rule], kind="finding", attribute=f"{rule}::")
    assert not cal.excluded(it)  # not OD-3 rule 4: it still counts toward its own rule's rate
    assert cal.counted_rules(it) == [rule]
    assert cal.gates(it, {**EVERY_DEMOTABLE, rule: cal.S1})


def test_an_item_that_does_not_offer_accept_staged_always_gates():
    it = item(["CT23"], answers=["keep_inherited", "restage"])
    assert cal.gates(it, EVERY_DEMOTABLE)


def test_a_stage_other_than_s1_never_demotes():
    assert cal.gates(item(["CT23"]), {"CT23": cal.S2})
    assert cal.gates(item(["CT23"]), {"CT23": "S3"})


# --- E-AC1/E-AC2 on the engine's own items ---------------------------------------------------------------------------

PHONE = "I_HOST_PHONE"


def _prop(holder, zone):
    return {"prop_id": PHONE, "description": "the host's phone", "zone": zone, "holder": holder, "condition": ""}


def _engine_items():
    """Real review items: a continuous scene whose staging departs on zone, posture, presence, interaction and the
    held phone, with an unsourced pick-up, an unsourced injury and a reblock without a reason."""
    first = graph("S02_MEETING", [char(HOST, "z_desk", posture="sitting"), char(VISITOR, None, present=False)],
                  [shot("S1_SH1")], props=[_prop(HOST, None)])
    second = graph("S03_WARNING",
                   [char(HOST, "z_window", posture="standing", interaction="looks out"),
                    char(VISITOR, "z_door", present=True)],
                   [shot("S2_SH1", [ev("pick_up", HOST, target=PHONE)]),
                    shot("S2_SH2", [ev("injure", HOST, target=HOST, detail="a cut on the arm")]),
                    shot("S2_SH3", [ev("reblock", None, characters=[{"entity_id": HOST, "zone": "z_bed"}])])],
                   props=[_prop(None, "z_desk")])
    result = v2.evaluate_episode([s.scene_input(first, "S02_MEETING", release="all"),
                                  s.scene_input(second, "S03_WARNING", release="none")])
    return {(i["kind"], i.get("verb") or i["attribute"]): i for i in result["scenes"][1]["reviewItems"]}


def test_the_engine_s_items_are_classified_as_rule_6_and_pe5_say():
    items = _engine_items()
    expected = {
        ("departure", "zone"): ["CT23"], ("departure", "posture"): ["CT07"],
        ("departure", "presence"): ["ENTRY_DEPARTURE"], ("departure", "interaction"): ["ENTRY_DEPARTURE"],
        ("prop", "prop"): ["CT25"], ("event", "pick_up"): ["CHANGE_WITHOUT_SOURCE"],
        ("event", "reblock"): ["REBLOCK_WITHOUT_REASON"], ("event", "injure"): [],
    }
    assert {k: cal.counted_rules(v) for k, v in items.items()} == expected
    assert items[("event", "injure")]["rules"] == ["CHANGE_WITHOUT_SOURCE"]  # excluded by its verb (PE-5), not a rule
    assert cal.gates(items[("event", "injure")], EVERY_DEMOTABLE)
    assert not any(cal.gates(i, EVERY_DEMOTABLE) for k, i in items.items() if k != ("event", "injure"))
    assert all(cal.gates(i, {}) for i in items.values())


# --- E-AC4: labels (OD-3 rule 2) ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("answer", ALL)
def test_an_owner_answer_is_a_label_for_each_counted_rule(answer):
    got = cal.label(answered(item(["PROP_ID_REPLACED", "CT25"], kind="prop", attribute="prop"), answer))
    assert got == {"itemId": "i1", "sceneId": "S03_WARNING", "answerId": "a1", "answer": answer,
                   "accepted": answer == "accept_staged", "rules": ["PROP_ID_REPLACED", "CT25"]}


@pytest.mark.parametrize("change", [
    {"stale": True}, {"mechanism": cal.DEMOTION}, {"provenance": cal.DEMOTED}, {"by": {"uid": "x", "role": "system"}},
    {"by": {"uid": "", "role": "owner"}}, {"by": None}, {"answer": "override"}, {"itemId": "another"},
])
def test_answers_that_are_not_the_owner_s_latest_valid_answer_are_never_labels(change):
    assert cal.label(answered(item(["CT23"]), **change)) is None


def test_an_answer_the_item_does_not_offer_and_an_unanswered_item_are_not_labels():
    assert cal.label(answered(item(["CT23"], answers=["keep_inherited", "restage"]))) is None
    assert cal.label(item(["CT23"])) is None
    assert cal.label({**item(["CT23"]), "answer": "accept_staged"}) is None


def _answer_record(it, answer, digest="d0", uid="owner-1"):
    return v2.build_answer_record(it, answer, reason="the staged value is right", at="2026-11-16T00:00:00Z",
                                  by={"uid": uid, "role": "owner"}, direction_digest=digest)


def _chain(s04_zone, answers=None, digest="d0"):
    first = graph("S02_MEETING", [char(HOST, "z_desk", posture="sitting")], [shot("S1_SH1")])
    second = graph("S03_WARNING", [char(HOST, "z_window", posture="sitting")], [shot("S2_SH1")])
    third = graph("S04_PROBE", [char(HOST, s04_zone, posture="sitting")], [shot("S3_SH1")])
    return v2.evaluate_episode([s.scene_input(first, "S02_MEETING", release="all"),
                                s.scene_input(second, "S03_WARNING", release="none"),
                                s.scene_input(third, "S04_PROBE", release="none", with_beats=False)],
                               answers=answers, digest=digest)


def _zone(result, index):
    return next(i for i in result["scenes"][index]["reviewItems"] if i["attribute"] == "zone")


def test_labels_read_the_answer_the_engine_applied_and_never_a_stale_or_unbound_one():
    base = _chain("z_bed")
    s03, s04 = _zone(base, 1), _zone(base, 2)
    later = _answer_record(s04, "keep_inherited")
    applied = _chain("z_bed", [later])
    assert cal.label(_zone(applied, 2))["answer"] == "keep_inherited"
    assert cal.label(_zone(_chain("z_bed", [later], digest="d1"), 2)) is None  # bound to another digest: not applied
    # Accepting S03's zone changes what S04 inherits: S04's answer goes stale (OD-1 condition 7) and is no label.
    after = _chain("z_bed", [_answer_record(s03, "accept_staged"), later])
    assert _zone(after, 2)["answer"]["stale"] and cal.label(_zone(after, 2)) is None
    assert cal.label(_zone(after, 1))["accepted"] is True


# --- E-AC3: rates and the trigger (OD-3 rules 1-3, Q13) ----------------------------------------------------------------


def labels(rule, labelled, accepted, source="sandbox", start=0):
    return [{"key": f"{source}-{rule}-{start + n}", "source": source, "rules": [rule], "accepted": n < accepted}
            for n in range(labelled)]


@pytest.mark.parametrize(("labelled", "accepted", "demoted"), [
    (20, 5, True), (20, 4, False), (19, 19, False), (25, 5, False), (35, 7, False), (35, 8, True), (0, 0, False),
    (21, 5, True), (100, 20, False), (100, 21, True),
])
def test_the_trigger_is_strictly_above_20_percent_over_at_least_20_labels(labelled, accepted, demoted):
    rule_rates = cal.rates(labels("CT23", labelled, accepted))
    if labelled:
        assert rule_rates["CT23"]["labelled"] == labelled and rule_rates["CT23"]["accepted"] == accepted
        assert cal.eligible(rule_rates["CT23"]) is demoted
    assert (cal.demotions(rule_rates, {}) == {"CT23": cal.S1}) is demoted


def test_synthetic_labels_are_reported_and_never_counted():
    rule_rates = cal.rates(labels("CT23", 20, 20, "synthetic") + labels("CT23", 20, 4, "sandbox")
                           + labels("CT23", 3, 0, "production"))
    assert rule_rates["CT23"] == {"labelled": 23, "accepted": 4, "rate": 4 / 23,
                                  "sources": {"production": 3, "sandbox": 20, "synthetic": 20}}
    assert cal.demotions(rule_rates, {}) == {}
    only_synthetic = cal.rates(labels("CT07", 30, 30, "synthetic"))
    assert only_synthetic["CT07"]["rate"] is None and cal.demotions(only_synthetic, {}) == {}


def test_a_label_counts_toward_each_of_its_rules():
    rule_rates = cal.rates([{"key": f"k{n}", "source": "sandbox", "rules": ["PROP_ID_REPLACED", "CT25"],
                             "accepted": n < 6} for n in range(20)])
    assert cal.demotions(rule_rates, {}) == {"CT25": cal.S1, "PROP_ID_REPLACED": cal.S1}


@pytest.mark.parametrize("bad", [
    [{"key": "k", "source": "sandbox", "rules": ["CT23"]}, {"key": "k", "source": "sandbox", "rules": ["CT23"]}],
    [{"key": "", "source": "sandbox", "rules": ["CT23"]}],
    [{"key": "k", "source": "staging", "rules": ["CT23"]}],
])
def test_a_duplicate_or_unidentified_label_is_refused(bad):
    with pytest.raises(ValueError):
        cal.rates(bad)


@pytest.mark.parametrize("entry", [{"labelled": 20, "accepted": 21}, {"labelled": -1, "accepted": 0},
                                   {"labelled": 20.0, "accepted": 5}, {"labelled": 20}])
def test_a_malformed_rate_is_refused(entry):
    with pytest.raises(ValueError):
        cal.eligible(entry)


def test_a_rule_that_can_never_be_demoted_never_is_whatever_its_rate():
    every = {rule: {"labelled": 40, "accepted": 40} for rule in sorted(cal.NEVER_DEMOTED | {"UNKNOWN_RULE"})}
    assert cal.demotions(every, {}) == {}


def test_a_demoted_rule_stays_demoted_until_the_owner_returns_it():
    low = cal.rates(labels("CT23", 40, 0))
    assert cal.demotions(low, {"CT23": cal.S1}) == {"CT23": cal.S1}
    assert cal.demotions(low, {"CT23": cal.S2}) == {}
    high = cal.rates(labels("CT07", 20, 5))
    once = cal.demotions(high, {"CT23": cal.S1})
    assert once == {"CT07": cal.S1, "CT23": cal.S1} and cal.demotions(high, once) == once


@pytest.mark.parametrize("rule", ["SIDE_CHANGE", "NOT_HOLDING", "CONDITION_KIND_MISSING", "UNKNOWN_RULE"])
def test_a_current_stage_that_demotes_a_never_demoted_rule_is_refused(rule):
    with pytest.raises(cal.EnforcementError):
        cal.demotions({}, {rule: cal.S1})


# --- PE-10: the stored stages are read in full or not at all -----------------------------------------------------------


def record(rules, version=cal.ENFORCEMENT_VERSION):
    return {"version": version, "rules": rules}


def test_stages_reads_only_the_demoted_rules():
    assert cal.stages(None) == {}
    assert cal.stages(record(None)) == {}
    assert cal.stages(record({"CT23": {"stage": "S1", "at": "t"}, "CT07": {"stage": "S2"}})) == {"CT23": cal.S1}


@pytest.mark.parametrize("bad", [
    record({"CT23": {"stage": "S1"}}, version=2), {"rules": {"CT23": {"stage": "S1"}}}, [], "S1",
    record([]), record({"CT23": "S1"}), record({"CT23": {"stage": "S3"}}), record({"CT23": {}}),
    record({"": {"stage": "S1"}}),
    record({"CT23": {"stage": "S1"}, "SIDE_CHANGE": {"stage": "S1"}}),
    record({"CT23": {"stage": "S1"}, "NOT_HOLDING": {"stage": "S1"}}),
    record({"CT23": {"stage": "S1"}, "CONDITION_KIND_MISSING": {"stage": "S1"}}),
    record({"CT23": {"stage": "S1"}, "UNKNOWN_RULE": {"stage": "S1"}}),
    record({"CT23": {"stage": "S1"}, "CT07": {"stage": None}}),
])
def test_a_record_that_cannot_be_read_in_full_is_refused_never_read_in_part(bad):
    with pytest.raises(cal.EnforcementError):
        cal.stages(bad)


def test_every_never_demoted_rule_marked_s1_is_refused():
    for rule in sorted(cal.NEVER_DEMOTED):
        with pytest.raises(cal.EnforcementError):
            cal.stages(record({rule: {"stage": "S1"}}))


def test_a_label_key_is_one_per_item_of_one_direction():
    key = cal.label_key("p", "r", "d", "i")
    assert len(key) == 64 and key == cal.label_key("p", "r", "d", "i")
    assert len({key, cal.label_key("p", "r", "d2", "i"), cal.label_key("p", "r", "d", "i2"),
                cal.label_key("p", "r2", "d", "i"), cal.label_key("p2", "r", "d", "i")}) == 5


# --- E-AC14 (E1's part): pure, and independent of the hash seed ----------------------------------------------------------


def test_the_module_imports_only_the_standard_library():
    tree = ast.parse((BACKEND / "app/core/rc3_continuity_calibration.py").read_text())
    imported = {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    # json: E3a (E3a-5); datetime: E3d-1 (the counting window's times)
    assert imported == {"__future__", "collections", "datetime", "fractions", "hashlib", "json", "typing"}


def test_importing_it_loads_no_settings_service_engine_or_review_module():
    code = ("import sys; import app.core.rc3_continuity_calibration; "
            "print(' '.join(sorted(m for m in sys.modules if m.startswith('app'))))")
    done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-2000:]
    loaded = set(done.stdout.split())
    assert "app.core.rc3_continuity_calibration" in loaded
    assert not loaded & {"app.config", "app.core.rc3_state_v2", "app.core.rc3_scene_graph", "app.core.rc3_state_review",
                         "app.core.rc3_workflow", "app.core.rc3_derived"}
    assert not any(m.startswith(("app.services", "app.api", "app.workers")) for m in loaded)


def _digest():
    import hashlib
    import json

    items = list(_engine_items().values())
    out = {"counted": [cal.counted_rules(i) for i in items], "gates": [cal.gates(i, {"CT23": cal.S1}) for i in items],
           "rates": cal.rates(labels("CT23", 20, 5) + labels("CT07", 21, 4)),
           "demotions": cal.demotions(cal.rates(labels("CT25", 20, 6)), {"CT23": cal.S1}),
           "stages": cal.stages(record({"CT07": {"stage": "S1"}, "CT23": {"stage": "S1"}, "CT25": {"stage": "S2"}}))}
    return hashlib.sha256(json.dumps(out, sort_keys=False, default=str).encode()).hexdigest()


def test_the_rules_do_not_depend_on_the_hash_seed():
    here = _digest()
    code = "from tests.test_rc3_continuity_calibration import _digest; print(_digest())"
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr[-2000:]
        assert done.stdout.strip().splitlines()[-1] == here, seed
