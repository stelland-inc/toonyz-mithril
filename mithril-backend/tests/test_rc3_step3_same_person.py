"""PV12-F2: ``rc3_step3_people.same_person``, the script IDs the episode link attaches to one approved person record.

Read from a built package's ``lookup`` and approved ``entries`` only: an approved record of a kind with states, with two
or more IDs. Never by name; a record that is not approved, a group, a narrator or a prop gives nothing. Offline and $0;
the last test builds the package from the Step 3 store with a real "same person" answer."""

from __future__ import annotations

import copy

import pytest

from app.core import rc3_step3_people as K
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_package import Episode, scene
from tests.test_rc3_step3_store_links import answer, episode, resolve

MIRA = "chr_4854a3ca7c65"


def row(key, state, approved):
    return {"recordKey": key, "stateKey": state, "approved": approved}


def age(category, label="age"):
    return {"kind": "age", "label": {"en": label}, "ageCategory": category, "modifies": None, "appliesTo": "ids",
            "sheet": None}


def state(kind, modifies):
    return {"kind": kind, "label": {"en": kind}, "ageCategory": None, "modifies": modifies, "appliesTo": "ids",
            "sheet": None}


def entry(key, kind="person", states=None):
    return {"recordKey": key, "kind": kind, "states": states if states is not None else {}}


MIDDLE_AGED = MIRA_PERSON = f"{MIRA}#age:middle_aged"


def pv12():
    """PV-12's package as stored (``stage0-recheck/snapshot.view.json``): lookup, the approved records' kinds and 미라's
    approved states. Her blind state ``st_9adc02d7`` was not approved then (``STATE_NOT_APPROVED``)."""
    return {"lookup": {
        "C_DOKYEOM_PRESENT": row("chr_ea6356e2009b", "st_a86af9de", True),
        "C_HAYUN_PRESENT": row("chr_4b1788fc444b", "st_76192bf6", True),
        "C_MIRA_BLIND": row(MIRA, "st_9adc02d7", False),
        "C_MIRA_SIGHTED": row(MIRA, "st_8c2216a4", True),
        "C_TAEO_PRESENT": row("chr_0e3dd8d56c55", "st_41d7e80a", True),
        "I_SILVER_NECKLACE": row("itm_a3b49cc1a366", None, False),
        "I_SILVER_SWORD": row("itm_72191cb2c629", None, False)},
        "entries": {**{k: entry(k) for k in ("chr_0e3dd8d56c55", "chr_4b1788fc444b", "chr_ea6356e2009b")},
                    MIRA: entry(MIRA, states={"st_8c2216a4": age("middle_aged", "middle-aged")})}}


def pv12_approved():
    """The same copy after the owner approved 미라's blind state (record version 3): both states approved, both
    ``middle_aged``."""
    package = pv12()
    package["lookup"]["C_MIRA_BLIND"]["approved"] = True
    package["entries"][MIRA]["states"]["st_9adc02d7"] = age("middle_aged", "middle-aged (2)")
    return package


def test_pv12_as_stored_mira_is_not_grouped_her_blind_state_was_not_approved():
    """F2R-2 / CD-93 option (a), fail closed: an ID whose state is not in the approved entry cannot be shown to be the
    same age, so it is never grouped."""
    assert K.same_person(pv12()) == {}


def test_pv12_after_the_blind_state_was_approved_mira_s_two_ids_are_one_person_and_no_one_else_is_listed():
    assert K.same_person(pv12_approved()) == {"C_MIRA_BLIND": MIRA_PERSON, "C_MIRA_SIGHTED": MIRA_PERSON}


def test_an_adult_and_a_child_of_one_record_are_never_one_person():
    """F2R-2: an adult's scar never reaches the child ID in a flashback."""
    package = pv12_approved()
    package["entries"][MIRA]["states"]["st_9adc02d7"] = age("child")
    assert K.same_person(package) == {}


def test_ids_of_one_age_group_apart_from_another_age_of_the_same_record():
    package = pv12_approved()
    states = package["entries"][MIRA]["states"]
    states["st_kid"] = age("child")
    states["st_kid_hurt"] = state("condition", "st_kid")
    package["lookup"]["C_MIRA_KID"] = row(MIRA, "st_kid", True)
    package["lookup"]["C_MIRA_KID_HURT"] = row(MIRA, "st_kid_hurt", True)
    kid = f"{MIRA}#age:child"
    assert K.same_person(package) == {"C_MIRA_BLIND": MIDDLE_AGED, "C_MIRA_SIGHTED": MIDDLE_AGED,
                                      "C_MIRA_KID": kid, "C_MIRA_KID_HURT": kid}


def test_a_state_that_modifies_an_age_state_is_that_age():
    package = pv12()
    package["entries"][MIRA]["states"]["st_9adc02d7"] = state("condition", "st_8c2216a4")
    assert K.same_person(package) == {"C_MIRA_BLIND": MIDDLE_AGED, "C_MIRA_SIGHTED": MIDDLE_AGED}


@pytest.mark.parametrize("modifies", [None, "st_missing", "st_other_condition", ["st_8c2216a4"]])
def test_a_state_that_modifies_no_approved_age_state_is_never_grouped(modifies):
    package = pv12()
    states = package["entries"][MIRA]["states"]
    states["st_other_condition"] = state("condition", "st_8c2216a4")
    states["st_9adc02d7"] = state("condition", modifies)
    assert K.same_person(package) == {}


def test_an_unset_age_category_is_one_age_only_within_one_age_state():
    package = pv12()
    states = package["entries"][MIRA]["states"]
    states["st_8c2216a4"] = age(None)
    states["st_9adc02d7"] = state("condition", "st_8c2216a4")
    assert K.same_person(package) == {"C_MIRA_BLIND": f"{MIRA}#state:st_8c2216a4",
                                      "C_MIRA_SIGHTED": f"{MIRA}#state:st_8c2216a4"}
    states["st_9adc02d7"] = age(None, "another age")  # two age states, neither says its age: never shown to be one
    assert K.same_person(package) == {}


@pytest.mark.parametrize("state_key", [None, ["st_9adc02d7"], 7])
def test_a_state_key_that_is_not_text_is_never_grouped(state_key):
    package = pv12_approved()
    package["lookup"]["C_MIRA_BLIND"]["stateKey"] = state_key
    assert K.same_person(package) == {}


@pytest.mark.parametrize("states", [None, [], "x"])
def test_an_entry_whose_states_are_not_a_map_groups_nobody(states):
    package = pv12_approved()
    package["entries"][MIRA]["states"] = states
    assert K.same_person(package) == {}


def test_the_finding_fires_for_an_adult_and_a_child_of_one_record():
    """End to end: the reader leaves the pair apart, so the engine raises the finding exactly as without a map."""
    from tests.test_rc3_state_v2_same_person import A, B, exit2, rules, run3

    package = {"lookup": {A: row("chr_x", "st_adult", True), B: row("chr_x", "st_child", True)},
               "entries": {"chr_x": entry("chr_x", states={"st_adult": age("adult"), "st_child": age("child")})}}
    people = K.same_person(package)
    assert people == {}
    assert rules(run3(inherited=exit2(), people=people)) == ["PHYSICAL_WITHOUT_EVIDENCE"]
    package["entries"]["chr_x"]["states"]["st_child"] = age("adult", "adult (2)")
    assert rules(run3(inherited=exit2(), people=K.same_person(package))) == []


def test_the_record_must_be_approved():
    package = pv12_approved()
    del package["entries"][MIRA]  # 미라's record not approved (UNREADABLE, LINK, NOT_APPROVED, ...): fail closed
    assert K.same_person(package) == {}


@pytest.mark.parametrize("kind", ["group", "narrator", "prop"])
def test_several_ids_of_a_record_without_states_are_never_one_person(kind):
    package = pv12_approved()
    package["entries"][MIRA]["kind"] = kind
    assert K.same_person(package) == {}


@pytest.mark.parametrize("kind", ["person", "creature", "placeholder"])
def test_every_kind_with_states_counts(kind):
    package = pv12_approved()
    package["entries"][MIRA]["kind"] = kind
    assert K.same_person(package) == {"C_MIRA_BLIND": MIDDLE_AGED, "C_MIRA_SIGHTED": MIDDLE_AGED}


def test_two_records_are_two_people_and_one_id_is_no_group():
    package = pv12_approved()
    package["lookup"]["C_MIRA_BLIND"] = row("chr_other", "st_x", True)
    package["entries"]["chr_other"] = entry("chr_other", states={"st_x": age("middle_aged")})
    assert K.same_person(package) == {}


def test_names_never_link_ids():
    """Two IDs that read as one name, on two records, stay apart; the map reads no display name."""
    package = pv12_approved()
    package["lookup"]["C_MIRA_BLIND"] = row("chr_other", "st_x", True)
    package["entries"]["chr_other"] = {**entry("chr_other", states={"st_x": age("middle_aged")}),
                                       "display": {"ko": "미라", "en": "Mira"}}
    package["entries"][MIRA]["display"] = {"ko": "미라", "en": "Mira"}
    assert K.same_person(package) == {}


@pytest.mark.parametrize("package", [None, [], {}, {"lookup": None, "entries": {}}, {"lookup": {}, "entries": None},
                                     {"lookup": {"C_A": "x"}, "entries": {}},
                                     {"lookup": {"C_A": row(["chr"], "s", True), "C_B": row(["chr"], "t", True)},
                                      "entries": {MIRA: entry(MIRA, states={"s": age("adult"), "t": age("adult")})}},
                                     {"lookup": {"": row(MIRA, "s", True), "C_B": row(MIRA, "t", True)},
                                      "entries": {MIRA: entry(MIRA, states={"s": age("adult"), "t": age("adult")})}}])
def test_a_malformed_package_gives_nothing(package):
    assert K.same_person(package) == {}


def test_the_package_is_never_changed():
    package = pv12_approved()
    kept = copy.deepcopy(package)
    K.same_person(package)
    assert package == kept


def test_a_package_built_from_the_store_with_a_same_person_answer():
    """C_TAEO answered "same" as 도겸's record: one approved person, 태오's state (young adult) not approved, so not
    grouped (fail closed); once the record is approved again 태오's state is, but a young adult and 도겸's teenager
    are two ages: still not one person here (F2R-2)."""
    e = Episode()
    e.approve("C_DOGYEOM")
    assert resolve(e.store, 2, qa.RUN_2).outcome == S.WRITTEN
    dogyeom = e.key("C_DOGYEOM")
    assert answer(e.store, 3, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}}).outcome \
        == S.WRITTEN
    e.ids = episode(e.client).ids
    package = e.package({"scenes": [scene("S1", "C_DOGYEOM", "C_TAEO", "C_HAYUN")]})
    assert package["lookup"]["C_TAEO"]["approved"] is False
    assert K.same_person(package) == {}
    e.approve("C_DOGYEOM")
    package = e.package({"scenes": [scene("S1", "C_DOGYEOM", "C_TAEO", "C_HAYUN")]})
    states = package["entries"][dogyeom]["states"]
    taeo, dogyeom_state = package["lookup"]["C_TAEO"]["stateKey"], package["lookup"]["C_DOGYEOM"]["stateKey"]
    assert package["lookup"]["C_TAEO"]["approved"] is True
    assert (states[dogyeom_state]["ageCategory"], states[taeo]["ageCategory"]) == ("teenager", "young_adult")
    assert K.same_person(package) == {}
    # Were the two states one age, they would be one person.
    states[taeo]["ageCategory"] = "teenager"
    assert K.same_person(package) == {"C_DOGYEOM": f"{dogyeom}#age:teenager", "C_TAEO": f"{dogyeom}#age:teenager"}
    # Before the answer, every record holds one ID: nobody is listed.
    assert K.same_person(Episode().package()) == {}


def test_the_reader_is_pure_and_never_reaches_the_store_or_the_packages_builder():
    """It reads a package the direction job already built (E-03); the package's own pins (who builds one, who makes a
    store) are unchanged because this module names neither."""
    import ast
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "app" / "core" / "rc3_step3_people.py").read_text(encoding="utf-8")
    imported = {a.name for n in ast.walk(ast.parse(source)) if isinstance(n, (ast.Import, ast.ImportFrom))
                for a in n.names} | {n.module for n in ast.walk(ast.parse(source)) if isinstance(n, ast.ImportFrom)}
    assert imported == {"annotations", "__future__", "Any", "typing", "rc3_step3_records", "app.core"}
    for word in ("rc3_step3_package", "rc3_step3_store", "read_for_package", "build_for_episode", "get_settings", "config",
                 "display"):
        assert word not in source, word


def test_two_ids_whose_ages_cannot_be_shown_are_never_grouped_together():
    """Both IDs' states modify no approved age state: neither has an age, so they are not one person (not a shared
    'unknown' age)."""
    package = pv12()
    states = package["entries"][MIRA]["states"]
    states["st_a"], states["st_b"] = state("condition", "st_missing"), state("outfit", "st_missing")
    package["lookup"]["C_MIRA_A"] = row(MIRA, "st_a", True)
    package["lookup"]["C_MIRA_B"] = row(MIRA, "st_b", True)
    assert K.same_person(package) == {}
