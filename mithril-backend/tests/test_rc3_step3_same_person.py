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


def entry(key, kind="person"):
    return {"recordKey": key, "kind": kind}


def pv12():
    """PV-12's package as stored (``stage0-recheck/snapshot.view.json``): lookup and the approved records' kinds."""
    return {"lookup": {
        "C_DOKYEOM_PRESENT": row("chr_ea6356e2009b", "st_a86af9de", True),
        "C_HAYUN_PRESENT": row("chr_4b1788fc444b", "st_76192bf6", True),
        "C_MIRA_BLIND": row(MIRA, "st_9adc02d7", False),
        "C_MIRA_SIGHTED": row(MIRA, "st_8c2216a4", True),
        "C_TAEO_PRESENT": row("chr_0e3dd8d56c55", "st_41d7e80a", True),
        "I_SILVER_NECKLACE": row("itm_a3b49cc1a366", None, False),
        "I_SILVER_SWORD": row("itm_72191cb2c629", None, False)},
        "entries": {k: entry(k) for k in ("chr_0e3dd8d56c55", MIRA, "chr_4b1788fc444b", "chr_ea6356e2009b")}}


def test_pv12_mira_s_two_ids_are_one_person_and_no_one_else_is_listed():
    assert K.same_person(pv12()) == {"C_MIRA_BLIND": MIRA, "C_MIRA_SIGHTED": MIRA}


def test_the_ids_own_state_need_not_be_approved_but_the_record_must():
    package = pv12()
    del package["entries"][MIRA]  # 미라's record not approved (UNREADABLE, LINK, NOT_APPROVED, ...): fail closed
    assert K.same_person(package) == {}


@pytest.mark.parametrize("kind", ["group", "narrator", "prop"])
def test_several_ids_of_a_record_without_states_are_never_one_person(kind):
    package = pv12()
    package["entries"][MIRA]["kind"] = kind
    assert K.same_person(package) == {}


@pytest.mark.parametrize("kind", ["person", "creature", "placeholder"])
def test_every_kind_with_states_counts(kind):
    package = pv12()
    package["entries"][MIRA]["kind"] = kind
    assert K.same_person(package) == {"C_MIRA_BLIND": MIRA, "C_MIRA_SIGHTED": MIRA}


def test_two_records_are_two_people_and_one_id_is_no_group():
    package = pv12()
    package["lookup"]["C_MIRA_BLIND"] = row("chr_other", "st_x", False)
    package["entries"]["chr_other"] = entry("chr_other")
    assert K.same_person(package) == {}


def test_names_never_link_ids():
    """Two IDs that read as one name, on two records, stay apart; the map reads no display name."""
    package = pv12()
    package["lookup"]["C_MIRA_BLIND"] = row("chr_other", "st_x", True)
    package["entries"]["chr_other"] = {**entry("chr_other"), "display": {"ko": "미라", "en": "Mira"}}
    package["entries"][MIRA]["display"] = {"ko": "미라", "en": "Mira"}
    assert K.same_person(package) == {}


@pytest.mark.parametrize("package", [None, [], {}, {"lookup": None, "entries": {}}, {"lookup": {}, "entries": None},
                                     {"lookup": {"C_A": "x"}, "entries": {}},
                                     {"lookup": {"C_A": row(["chr"], "s", True), "C_B": row(["chr"], "t", True)},
                                      "entries": {MIRA: entry(MIRA)}},
                                     {"lookup": {"": row(MIRA, "s", True),
                                                                                         "C_B": row(MIRA, "t", True)},
                                                                                  "entries": {MIRA: entry(MIRA)}}])
def test_a_malformed_package_gives_nothing(package):
    assert K.same_person(package) == {}


def test_the_package_is_never_changed():
    package = pv12()
    kept = copy.deepcopy(package)
    K.same_person(package)
    assert package == kept


def test_a_package_built_from_the_store_with_a_same_person_answer():
    """C_TAEO answered "same" as 도겸's record: two IDs of one approved person (the record approved, 태오's state not)."""
    e = Episode()
    e.approve("C_DOGYEOM")
    assert resolve(e.store, 2, qa.RUN_2).outcome == S.WRITTEN
    dogyeom = e.key("C_DOGYEOM")
    assert answer(e.store, 3, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}}).outcome \
        == S.WRITTEN
    e.ids = episode(e.client).ids
    package = e.package({"scenes": [scene("S1", "C_DOGYEOM", "C_TAEO", "C_HAYUN")]})
    assert package["lookup"]["C_TAEO"]["approved"] is False
    assert K.same_person(package) == {"C_DOGYEOM": dogyeom, "C_TAEO": dogyeom}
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
