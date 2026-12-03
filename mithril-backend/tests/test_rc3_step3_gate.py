"""E-04b (S3-110): the graded readiness gate's rules, case by case (``app.core.rc3_step3_gate``).

Section 12.5 of the Step 3 proposal (Q3, CD-61): main and supporting characters on a scene's cast are required; extras,
groups and narrators only warn; story props and rooms are not checked yet; a role not known is required (CD-66). Real
packages come from the Step 3 store's QA-S1 episode (``tests.test_rc3_step3_package.Episode``); the kinds the episode does
not have (a group, a narrator, a series record) are shaped by hand where the test says so. Offline and $0.
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime

import pytest

from app.core import rc3_step3_gate as G
from app.core import rc3_step3_package as K
from tests.test_rc3_step3_gate_package import set_role
from tests.test_rc3_step3_package import (
    PARAGRAPHS,
    Episode,
    add_rule,
    add_state,
    design,
    moment,
    scene,
    series,
)

SCRIPT = {"scenes": [scene("S1", "C_HAYUN", "C_MIRA"), scene("S2", "C_DOGYEOM", "I_NECKLACE", "C_HAYUN")]}


@pytest.fixture
def ep():
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"))
    e.approve("C_HAYUN")
    return e


def listed(verdict, part):
    return [(i["ids"], i["role"], i["scenes"], i["why"]) for i in verdict[part]]


# --- who counts -----------------------------------------------------------------------------------------------------------


def test_main_and_supporting_characters_not_approved_stop_and_a_story_prop_is_not_checked(ep):
    verdict = G.evaluate(ep.package(SCRIPT))
    assert verdict["status"] == G.STOP
    assert listed(verdict, "required") == [(["C_MIRA"], "supporting", ["S1"], [K.NOT_APPROVED]),
                                           (["C_DOGYEOM"], "supporting", ["S2"], [K.NOT_APPROVED])]
    assert verdict["optional"] == []  # the necklace (a prop, not approved) is not listed: props are M5's
    assert verdict["notChecked"] == ["ROOMS", "PROPS", "IDENTITY_QUESTIONS", "SOURCE_FLAGS"]
    assert verdict["required"][0]["recordKey"] == ep.key("C_MIRA") and verdict["failed"] is None
    assert verdict["packageDigest"] == ep.package(SCRIPT)["digest"]


def test_a_main_character_not_approved_stops():
    e = Episode()  # nothing approved
    verdict = G.evaluate(e.package({"scenes": [scene("S1", "C_HAYUN")]}))
    assert verdict["status"] == G.STOP and listed(verdict, "required") == [(["C_HAYUN"], "main", ["S1"],
                                                                             [K.NOT_APPROVED])]


def test_everyone_approved_is_ready(ep):
    for i in ("C_MIRA", "C_DOGYEOM"):
        ep.change(i, design("shared.build", "보통"))
        ep.approve(i)
    verdict = G.evaluate(ep.package(SCRIPT))
    assert (verdict["status"], verdict["required"], verdict["optional"]) == (G.READY, [], [])


def test_an_extra_not_approved_only_warns_and_a_corrected_role_counts_at_once(ep):
    set_role(ep, "C_MIRA", "extra")
    set_role(ep, "C_DOGYEOM", "extra")
    verdict = G.evaluate(ep.package(SCRIPT))
    assert verdict["status"] == G.WARN and verdict["required"] == []
    assert [i["ids"] for i in verdict["optional"]] == [["C_MIRA"], ["C_DOGYEOM"]]
    set_role(ep, "C_DOGYEOM", "main")  # corrected back, still not approved: it stops again, with no approval
    assert G.evaluate(ep.package(SCRIPT))["status"] == G.STOP


def test_a_character_with_no_role_is_required(ep):
    set_role(ep, "C_MIRA", None)
    set_role(ep, "C_DOGYEOM", "extra")
    verdict = G.evaluate(ep.package(SCRIPT))
    assert verdict["status"] == G.STOP and listed(verdict, "required") == [(["C_MIRA"], None, ["S1"], [K.NOT_APPROVED])]


def test_a_script_id_no_record_holds_stops_unless_it_is_an_item():
    e = Episode()
    e.change("C_HAYUN", design("shared.build", "큰 키"))
    e.approve("C_HAYUN")
    verdict = G.evaluate(e.package({"scenes": [scene("S1", "C_HAYUN", "C_STRANGER", "I_RING")]}))
    assert verdict["status"] == G.STOP
    assert [(i["recordKey"], i["ids"], i["kind"], i["why"]) for i in verdict["required"]] == [
        (None, ["C_STRANGER"], None, [G.NO_RECORD])]


def test_a_record_seen_in_two_scenes_is_listed_once_with_both(ep):
    verdict = G.evaluate(ep.package({"scenes": [scene("S1", "C_MIRA"), scene("S2", "C_HAYUN"), scene("S3", "C_MIRA")]}))
    assert listed(verdict, "required") == [(["C_MIRA"], "supporting", ["S1", "S3"], [K.NOT_APPROVED])]


@pytest.mark.parametrize("damage, reason", [(series, K.SERIES)])
def test_a_main_character_whose_record_does_not_count_stops_with_its_reason(ep, damage, reason):
    damage(ep, ep.key("C_HAYUN"))
    verdict = G.evaluate(ep.package({"scenes": [scene("S1", "C_HAYUN")]}))
    assert listed(verdict, "required") == [(["C_HAYUN"], "main", ["S1"], [reason])]


def test_an_approved_main_character_named_by_an_id_whose_state_is_not_approved_stops():
    from tests.test_rc3_step3_package import S, answer, episode, qa, resolve

    e = Episode()
    e.approve("C_DOGYEOM")
    assert resolve(e.store, 2, qa.RUN_2).outcome == S.WRITTEN
    dogyeom = e.key("C_DOGYEOM")
    assert answer(e.store, 3, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}}
                  ).outcome == S.WRITTEN
    e.ids = episode(e.client).ids
    script = {"scenes": [scene("S1", "C_DOGYEOM"), scene("S2", "C_TAEO")]}
    verdict = G.evaluate(e.package(script))
    assert listed(verdict, "required") == [(["C_TAEO"], "supporting", ["S2"], [G.ID_NOT_APPROVED])]
    assert G.evaluate(e.package({"scenes": [scene("S1", "C_DOGYEOM")]}))["status"] == G.READY


def test_a_required_character_with_a_state_or_rule_of_the_episode_not_approved_stops(ep):
    age = ep.age("C_HAYUN")
    ep.change("C_HAYUN", add_state("st_rain", age), design("states.st_rain.outfit", "비옷"))
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})  # the raincoat is not approved
    verdict = G.evaluate(ep.package({"scenes": [scene("S1", "C_HAYUN")]}))
    assert listed(verdict, "required") == [(["C_HAYUN"], "main", ["S1"], [K.STATE_NOT_APPROVED])]
    ep.approve("C_HAYUN")
    assert G.evaluate(ep.package({"scenes": [scene("S1", "C_HAYUN")]}))["status"] == G.READY
    ep.change("C_HAYUN", add_rule("rl_face"))
    ep.put_link("C_HAYUN", visibilityMoments={"rl_face": [moment(4)]})  # the rule is not decided
    verdict = G.evaluate(ep.package({"scenes": [scene("S1", "C_HAYUN")]}))
    assert listed(verdict, "required") == [(["C_HAYUN"], "main", ["S1"], [K.RULE_NOT_APPROVED])]


def test_an_extra_with_a_state_not_approved_but_its_record_approved_is_ready(ep):
    set_role(ep, "C_HAYUN", "extra")
    age = ep.age("C_HAYUN")
    ep.change("C_HAYUN", add_state("st_rain", age), design("states.st_rain.outfit", "비옷"))
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
    assert G.evaluate(ep.package({"scenes": [scene("S1", "C_HAYUN")]}))["status"] == G.READY


def test_the_verdict_does_not_depend_on_the_paragraphs(ep):
    age = ep.age("C_HAYUN")
    ep.change("C_HAYUN", add_state("st_rain", age), design("states.st_rain.outfit", "비옷"))
    ep.put_link("C_HAYUN", stateMoments={"st_rain": [moment(2)]})
    with_text = G.evaluate(ep.package(SCRIPT, paragraphs=PARAGRAPHS))
    without = G.evaluate(ep.package(SCRIPT, paragraphs=[]))
    assert {k: v for k, v in with_text.items() if k != "packageDigest"} == {
        k: v for k, v in without.items() if k != "packageDigest"}
    assert with_text["status"] == G.STOP


# --- kinds the QA-S1 episode does not have: the package's shape, by hand ------------------------------------------------


def shaped(cast, *, roles, kinds, entries=(), not_approved=(), lookup=None):
    """A package as A-19 shapes one, for kinds the QA-S1 episode has no record of (a group, a narrator)."""
    return {"schema": K.SCHEMA, "digest": "d", "lookup": lookup or {}, "entries": {k: {} for k in entries},
            "scenes": {"S1": {"cited": [], "cast": cast}}, "notApproved": list(not_approved), "roles": roles,
            "kinds": kinds}


def member(key, ids, by="line", approved=False):
    return {"recordKey": key, "ids": ids, "approved": approved, "by": by, "states": [], "visibility": []}


def missing(key, reason, script_id=None, state=None):
    return {"recordKey": key, "id": script_id, "stateKey": state, "paragraph": None, "reason": reason}


@pytest.mark.parametrize("kind, role, part", [
    ("group", None, "optional"), ("narrator", None, "optional"), ("prop", None, None),
    ("person", "extra", "optional"), ("creature", "supporting", "required"), ("placeholder", None, "required"),
    ("placeholder", "main", "required"), (None, None, "required"), (None, "extra", "optional")])
def test_each_kind_and_role_is_classed_as_section_12_5_says(kind, role, part):
    package = shaped([member("k1", ["X_ONE"])], roles={"k1": role}, kinds={"k1": kind},
                     not_approved=[missing("k1", K.NOT_APPROVED)], lookup={"X_ONE": {"recordKey": "k1", "approved": False}})
    verdict = G.evaluate(package)
    for name in ("required", "optional"):
        assert [i["ids"] for i in verdict[name]] == ([["X_ONE"]] if name == part else []), name
    assert verdict["status"] == {"required": G.STOP, "optional": G.WARN, None: G.READY}[part]
    assert G.class_of(kind, role) == {"required": G.REQUIRED, "optional": G.OPTIONAL, None: G.NOT_A_CHARACTER}[part]


def test_a_record_in_a_scene_only_by_a_paragraph_is_ready_unless_a_part_of_it_is_not_approved():
    package = shaped([member("grp", [], by="appearsIn", approved=True)], roles={"grp": None}, kinds={"grp": "group"},
                     entries=["grp"])
    assert G.evaluate(package)["status"] == G.READY
    shadow = shaped([member("chr_shadow", [], by="appearsIn", approved=True)], roles={"chr_shadow": None},
                    kinds={"chr_shadow": "placeholder"}, entries=["chr_shadow"],
                    not_approved=[missing("chr_shadow", K.STATE_NOT_APPROVED, state="st_rain")])
    verdict = G.evaluate(shadow)
    assert verdict["status"] == G.STOP
    assert [(i["recordKey"], i["ids"], i["why"]) for i in verdict["required"]] == [
        ("chr_shadow", [], [K.STATE_NOT_APPROVED])]


def test_a_moment_whose_paragraph_is_not_found_is_not_asked_about():
    package = shaped([member("k1", ["C_A"], approved=True)], roles={"k1": "main"}, kinds={"k1": "person"},
                     entries=["k1"], lookup={"C_A": {"recordKey": "k1", "approved": True}},
                     not_approved=[{**missing("k1", K.MOMENT_NOT_FOUND, state="st"), "paragraph": "P0009"}])
    assert G.evaluate(package)["status"] == G.READY


def test_a_required_and_an_optional_both_missing_stop_and_list_both():
    package = shaped([member("k1", ["C_A"]), member("k2", ["C_B"])], roles={"k1": "extra", "k2": "main"},
                     kinds={"k1": "person", "k2": "person"},
                     not_approved=[missing("k1", K.NOT_APPROVED), missing("k2", K.NO_MARK)])
    verdict = G.evaluate(package)
    assert verdict["status"] == G.STOP
    assert ([i["ids"] for i in verdict["required"]], [i["ids"] for i in verdict["optional"]]) == ([["C_B"]], [["C_A"]])
    assert verdict["required"][0]["why"] == [K.NO_MARK]


def test_a_record_missing_from_entries_without_a_listed_reason_is_still_not_approved():
    package = shaped([member("k1", ["C_A"])], roles={"k1": "main"}, kinds={"k1": "person"})
    assert G.evaluate(package)["required"][0]["why"] == [K.NOT_APPROVED]


def test_failed_is_a_stop_with_nothing_listed():
    verdict = G.failed("UNREADABLE")
    assert (verdict["status"], verdict["required"], verdict["failed"]) == (G.STOP, [], "UNREADABLE")
    assert G.failed("not a code; drop table")["failed"] == G.FAILED_READ
    assert G.failed(None)["failed"] == G.FAILED_READ
    assert G.required_ids(verdict) == []


# --- the override ---------------------------------------------------------------------------------------------------------


STOPPED = {"schema": G.SCHEMA, "status": G.STOP, "required": [
    {"recordKey": "k1", "kind": "person", "role": "main", "ids": ["C_A", "C_A_CHILD"], "scenes": ["S1"], "why": []},
    {"recordKey": None, "kind": None, "role": None, "ids": ["C_B"], "scenes": ["S2"], "why": [G.NO_RECORD]}],
    "optional": [{"recordKey": "k3", "kind": "person", "role": "extra", "ids": ["C_C"], "scenes": ["S1"], "why": []}],
    "notChecked": list(G.NOT_CHECKED), "failed": None, "packageDigest": "d"}
IDS = ["C_A", "C_A_CHILD", "C_B"]


@pytest.mark.parametrize("reason, ids, errors", [
    ("  The owner approved this cast by phone.  ", IDS, []),
    ("first line\nsecond line", IDS, []),
    ("a" * 10, [*IDS, "C_EXTRA"], []),
    ("x" * 1000, IDS, []),
    ("a good long reason", [f"C_{n}" for n in range(197)] + IDS, []),  # 200 IDs: the most
    ("a" * 9, IDS, [G.REASON_TOO_SHORT]),
    ("a good long reason", [f"C_{n}" for n in range(199)] + IDS[:1], [G.IDS_NOT_COVERED]),
    (None, IDS, [G.REASON_MISSING]),
    ("   ", IDS, [G.REASON_MISSING]),
    ("too short", IDS, [G.REASON_TOO_SHORT]),
    ("x" * 1001, IDS, [G.REASON_TOO_LONG]),
    ("tab\there is fine?", IDS, [G.REASON_CONTROL]),
    ("zero​width sneaks", IDS, [G.REASON_CONTROL]),
    ("line separator text", IDS, [G.REASON_CONTROL]),
    ("a good long reason", ["C_A", "C_B"], [G.IDS_NOT_COVERED]),
    ("a good long reason", [], [G.IDS_NOT_COVERED]),
    ("a good long reason", "C_A,C_B", [G.IDS_INVALID]),
    ("a good long reason", [*IDS, "../x"], [G.IDS_INVALID]),
    ("a good long reason", [*IDS, 7], [G.IDS_INVALID]),
    ("a good long reason", [f"C_{n}" for n in range(201)], [G.IDS_INVALID]),
    (12345678901, None, [G.REASON_MISSING, G.IDS_INVALID]),
])
def test_an_override_needs_a_bounded_reason_naming_every_required_id(reason, ids, errors):
    assert G.override_errors(STOPPED, reason, ids) == errors


def test_an_override_of_a_failed_read_needs_only_the_reason():
    assert G.override_errors(G.failed("READ_FAILED"), "records were down, start", []) == []


def test_what_is_stored_beside_the_direction():
    at = datetime(2026, 12, 3, tzinfo=UTC)
    stored = G.record(STOPPED, by="u1", at=at, auto=False, reason="The owner approved it.", ids=["C_B", "C_A", "C_B"])
    assert stored["override"] == {"by": "u1", "at": at, "reason": "The owner approved it.", "ids": ["C_A", "C_B"]}
    assert (stored["status"], stored["auto"], stored["startedBy"], stored["startedAt"]) == (G.STOP, False, "u1", at)
    assert stored["required"] == STOPPED["required"] and stored["schema"] == G.SCHEMA
    warned = {**STOPPED, "status": G.WARN, "required": []}
    assert G.record(warned, by="u1", at=at, auto=True, reason="ignored: nothing was stopped")["override"] is None
    assert G.record(STOPPED, by="u1", at=at, auto=False)["override"] is None


def test_the_page_is_told_script_ids_and_roles_only():
    view = G.page_view(STOPPED)
    assert view == {"status": G.STOP, "required": [{"ids": ["C_A", "C_A_CHILD"], "role": "main"},
                                                   {"ids": ["C_B"], "role": None}],
                    "optional": [{"ids": ["C_C"], "role": "extra"}], "failed": False}
    assert G.page_view(G.failed("X"))["failed"] is True
    kept = copy.deepcopy(STOPPED)
    view["required"][0]["ids"].append("C_Z")
    assert STOPPED == kept  # the view shares nothing with the verdict
