"""PV12-F2 (PV-12, 2026-12-06): one person under two script IDs, and the evidence for a staged physical or permanent
condition (S5 C4/C5).

The episode link can attach two script IDs to one Step 3 person record (QA-S1: 미라 is ``C_MIRA_SIGHTED`` and, after S02,
``C_MIRA_BLIND``). ``evaluate_scene(people=...)`` takes ``{script_id: recordKey}`` (``rc3_step3_package.same_person``):
a physical or permanent part the **inherited** state holds under another ID of the same record counts as evidence for
the same text staged under this ID. Nothing about how a condition is recorded changes, and without the map (or with
unlinked IDs) every result is exactly today's.

Fixture: the person's ID A is hurt by ``injure`` in scene 2; in scene 3 staging writes the same injury on ID B. Offline
and $0; the engine is real."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_state_v2 as v2
from tests import rc4_e1_support as s
from tests.rc4_e1_support import VISITOR, char, ev, graph, shot

A, B = "C_HOST_SIGHTED", "C_HOST_BLIND"
RECORD, OTHER = "chr_host", "chr_other"
PEOPLE = {A: RECORD, B: RECORD}
BANDAGES = "white bandages over both eyes"
HURT = {"text": BANDAGES, "kind": "physical"}

NEW = pytest.mark.xfail(strict=True, reason="PV12-F2 not built yet: evaluate_scene takes no people map")


def scene2(detail=BANDAGES):
    """Scene 2: A is hurt (``injure``, cited from the scene's beats)."""
    return graph("S02_MEETING", [char(A, "z_door"), char(VISITOR, "z_door")],
                 [shot("SH1", kind="scene_change"), shot("SH2", [ev("injure", A, target=A, detail=detail, refs=["P0038"])])])


def scene3(b_conditions=(HURT,), a_conditions=(HURT,), a_present=False):
    """Scene 3: the same person staged as B, with the injury; A listed off-screen, as PV-12's S03 staging did."""
    return graph("S03_WARNING", [char(B, "z_door", conditions=list(b_conditions)),
                                 char(A, "z_door" if a_present else None, present=a_present,
                                      conditions=list(a_conditions)),
                                 char(VISITOR, "z_door")],
                 [shot("SH9", kind="scene_change")])


def exit2(detail=BANDAGES, **kw):
    result = v2.evaluate_scene(s.scene_input(scene2(detail), "S02_MEETING"), None, **kw)
    assert result["status"] == "accepted", result["findings"]
    return result["effectiveExit"]


def run3(g=None, inherited=None, release="positions", **kw):
    return v2.evaluate_scene(s.scene_input(g or scene3(), "S03_WARNING", release=release),
                             exit2() if inherited is None else inherited, **kw)


def rules(result):
    return [f["rule"] for f in result["findings"]]


def parts(result, cid):
    return result["effectiveExit"]["characters"][cid]["conditions"]


# --- today's behaviour, without the map (passes before and after) -----------------------------------------------------


def test_without_the_map_the_condition_under_the_other_id_is_no_evidence():
    result = run3()
    assert rules(result) == ["PHYSICAL_WITHOUT_EVIDENCE"] and result["status"] == "review"
    assert result["violations"] == [{"level": "error", "code": "PHYSICAL_WITHOUT_EVIDENCE", "shot_id": None,
                                     "message": f"{B} is staged {BANDAGES!r} (physical) with no evidence"}]
    assert parts(result, B) == []  # not applied: it goes to review


def test_the_injury_is_recorded_under_the_id_it_happened_to():
    assert [p["text"] for p in exit2()["characters"][A]["conditions"]] == [BANDAGES]
    assert B not in exit2()["characters"]


# --- with the map: one person ------------------------------------------------------------------------------------------


@NEW
@pytest.mark.parametrize("release", ["positions", "none"])
def test_a_condition_gained_under_one_state_id_is_evidence_for_the_same_person_under_another(release):
    result = run3(release=release, people=PEOPLE)
    assert "PHYSICAL_WITHOUT_EVIDENCE" not in rules(result)
    assert not [f for f in result["findings"] if f.get("entity") == B]
    assert [p["text"] for p in parts(result, B)] == [BANDAGES]


@NEW
def test_with_the_map_the_pv12_shaped_scene_needs_no_repair():
    result = run3(people=PEOPLE)
    assert result["status"] == "accepted" and result["violations"] == [] and result["reviewItems"] == []


@NEW
def test_the_map_changes_no_recording():
    """Only the evidence check reads the map: A's recorded part and its provenance, and B's staged part, are as staged."""
    without, with_map = run3(), run3(people=PEOPLE)
    assert parts(with_map, A) == parts(without, A)
    assert parts(with_map, B) == [HURT]  # exactly the staged part: no source, no new mark
    assert with_map["effectiveExit"]["prov"] == without["effectiveExit"]["prov"]
    assert with_map["reader"]["entry"]["characters"][A] == without["reader"]["entry"]["characters"][A]


@NEW
def test_either_way_round():
    """B hurt in scene 2, the injury staged on A in scene 3."""
    hurt_b = graph("S02_MEETING", [char(B, "z_door"), char(VISITOR, "z_door")],
                   [shot("SH1", kind="scene_change"), shot("SH2", [ev("injure", B, target=B, detail=BANDAGES, refs=["P0038"])])])
    inherited = v2.evaluate_scene(s.scene_input(hurt_b, "S02_MEETING"), None)["effectiveExit"]
    staged = graph("S03_WARNING", [char(A, "z_door", conditions=[HURT]), char(VISITOR, "z_door")],
                   [shot("SH9", kind="scene_change")])
    assert "PHYSICAL_WITHOUT_EVIDENCE" in rules(run3(staged, inherited))
    assert "PHYSICAL_WITHOUT_EVIDENCE" not in rules(run3(staged, inherited, people=PEOPLE))


@NEW
def test_a_permanent_part_inherited_under_the_other_id_is_evidence_too():
    scar = {"text": "a scar on the cheek", "kind": "permanent"}
    inherited = exit2(facts={A: [{"id": "f1", "text": scar["text"], "kind": "permanent"}]})
    staged = scene3(b_conditions=(HURT, scar), a_conditions=(HURT, scar))
    assert set(rules(run3(staged, inherited))) == {"PHYSICAL_WITHOUT_EVIDENCE", "PERMANENT_WITHOUT_EVIDENCE"}
    assert rules(run3(staged, inherited, people=PEOPLE)) == []


# --- with the map: what still needs evidence ---------------------------------------------------------------------------


@NEW
def test_a_temporary_part_under_the_other_id_is_no_evidence():
    inherited = exit2()
    inherited["characters"][A]["conditions"] = [{"text": BANDAGES, "kind": "temporary", "until": "time_skip"}]
    result = run3(inherited=inherited, people=PEOPLE)
    assert [(f["rule"], f.get("entity")) for f in result["findings"]] == [("PHYSICAL_WITHOUT_EVIDENCE", B)]


@NEW
def test_another_ids_staged_part_in_the_same_scene_is_no_evidence():
    """Only the verified inherited state vouches: staging never vouches for itself (A staged with it, not inherited)."""
    inherited = exit2()
    inherited["characters"][A]["conditions"] = []
    staged = scene3(a_present=True)
    result = run3(staged, inherited, release="none", people=PEOPLE)
    assert ("PHYSICAL_WITHOUT_EVIDENCE", B) in {(f["rule"], f.get("entity")) for f in result["findings"]}


@NEW
def test_the_text_rule_holds_a_different_description_still_needs_evidence():
    """PV-12's S02 recorded the detail-less "injured" and S03 staged the bandages: not the same part, one ID or two."""
    inherited = exit2(detail=None)
    assert [p["text"] for p in inherited["characters"][A]["conditions"]] == ["injured"]
    staged = scene3(a_conditions=({"text": "injured", "kind": "physical"},))  # as PV-12's S03 staged A
    result = run3(staged, inherited, people=PEOPLE)
    assert [(f["rule"], f.get("entity")) for f in result["findings"]] == [("PHYSICAL_WITHOUT_EVIDENCE", B)]


# --- with the map, but not one person: nothing changes -----------------------------------------------------------------


def _same(a, b):
    a, b = copy.deepcopy(a), copy.deepcopy(b)
    return a == b


@NEW
@pytest.mark.parametrize("people", [None, {}, {A: RECORD, B: OTHER}, {A: RECORD}, {B: RECORD}, {A: RECORD, VISITOR: RECORD}],
                         ids=["none", "empty", "different_records", "only_a", "only_b", "a_with_someone_else"])
def test_unlinked_ids_fire_exactly_as_today(people):
    today = run3()
    assert _same(run3(people=people), today)
    assert rules(today) == ["PHYSICAL_WITHOUT_EVIDENCE"]


@NEW
def test_with_the_map_a_scene_with_no_second_id_is_exactly_today():
    """The REF pair: no ID shares a record with another, so the map changes nothing anywhere in the result."""
    first = v2.evaluate_scene(s.scene_input(s.ref_s02(), "S02_MEETING"), None)
    linked = v2.evaluate_scene(s.scene_input(s.ref_s02(), "S02_MEETING"), None, people=PEOPLE)
    assert _same(first, linked)
    second = v2.evaluate_scene(s.scene_input(s.ref_s03(), "S03_WARNING"), first["effectiveExit"])
    again = v2.evaluate_scene(s.scene_input(s.ref_s03(), "S03_WARNING"), first["effectiveExit"], people=PEOPLE)
    assert _same(second, again)


@NEW
def test_the_map_is_never_changed():
    people = dict(PEOPLE)
    run3(people=people)
    assert people == PEOPLE
