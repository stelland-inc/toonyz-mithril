"""RC4 SA-P4 P4-C-7c-1: an episode opening's identity map (owner decisions QFC-7, QFC-12, U-10).

``story_entities.episode_id_map`` maps the previous episode's IDs to this episode's through the series identity index
alone: exactly one current ID maps; none is ``unmapped``; several, or an ID that belongs to more than one entity, is
``ambiguous``. Nothing is guessed, and an ID is never mapped because the same string appears in both episodes. Pure
and offline: no Firestore, no setting, no engine change."""

from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.core import rc3_state_v2 as v2
from app.core import story_entities as se
from tests.rc4_e1_support import HOST, VISITOR
from tests.test_rc3_state_v2_episode_carry import BAG, PHONE, SAME_PLACE_NOW
from tests.test_rc3_state_v2_episode_entry import _previous

BACKEND = Path(__file__).resolve().parent.parent


def ent(name, kind, *ids, role="main"):
    return {"name": name, "type": kind, "role": role, "variants": [{"id": i} for i in ids]}


# The previous episode (p1) and this one (p2) of one series.
GLOSSARIES = {
    "p1": [
        ent("유라", "CHARACTER", "C_YOORA_PRESENT"),  # respelled in p2: one person (#984)
        ent("나린", "CHARACTER", "C_NARIN"),  # the same ID in p2
        ent("수완", "CHARACTER", "C_SUWAN_PRESENT"),  # "이수완" in p2: the same person only if the PD links them
        ent("엄마", "CHARACTER", "C_MOM"),  # a role-only name: one per episode, whatever the ID
        ent("금발머리 남자", "CHARACTER", "C_BLONDE_MAN", role="extra"),  # an unregistered extra
        ent("민지", "CHARACTER", "C_MINJI_YOUNG", "C_MINJI_OLD"),  # two variants, one person
        ent("도현", "CHARACTER", "C_DOHYEON"),  # not in p2
        ent("서준", "CHARACTER", "C_SEOJUN"),  # two variants in p2
        ent("하늘", "CHARACTER", "C_SHARED"),  # one ID, two people in p1
        ent("바다", "CHARACTER", "C_SHARED"),
        ent("별", "CHARACTER", "C_STAR_P1"),  # its one p2 ID is also someone else's there
        ent("나린의 목걸이", "ITEM", "I_NECKLACE"),  # an item joins only once the PD confirms it
        ent("나린의 가방", "ITEM", "I_BAG"),  # the same ID in p2, not confirmed
        ent("공항", "LOCATION", "L_DANANG_AIRPORT", "L_SEOUL_AIRPORT"),  # a place with several variants
    ],
    "p2": [
        ent("유라", "CHARACTER", "C_YURA_PRESENT"),
        ent("나린", "CHARACTER", "C_NARIN"),
        ent("이수완", "CHARACTER", "C_LEE_SUWAN_PRESENT"),
        ent("엄마", "CHARACTER", "C_MOM"),
        ent("금발머리 남자", "CHARACTER", "C_BLONDE_MAN", role="extra"),
        ent("민지", "CHARACTER", "C_MINJI"),
        ent("서준", "CHARACTER", "C_SEOJUN_A", "C_SEOJUN_B"),
        ent("하늘", "CHARACTER", "C_SKY"),
        ent("별", "CHARACTER", "C_STAR"),  # one ID, two people in p2
        ent("달", "CHARACTER", "C_STAR"),
        ent("나린의 목걸이", "ITEM", "I_NARIN_NECKLACE"),
        ent("나린의 가방", "ITEM", "I_BAG"),
        ent("공항", "LOCATION", "L_AIRPORT"),
    ],
}
EVERY_ID = sorted({v["id"] for g in GLOSSARIES.values() for e in g for v in e["variants"]} | {"P_UMBRELLA"})


def build(ids, registries=None, glossaries=GLOSSARIES):
    return se.episode_id_map(se.series_index(glossaries, registries), "p1", "p2", ids)


def reasons(result):
    return {u["id"]: u["reason"] for u in result["unresolved"]}


# --- exactly one current ID: mapped ----------------------------------------------------------------------------------


def test_one_identity_with_exactly_one_current_id_maps():
    result = build(["C_YOORA_PRESENT", "C_NARIN"])
    assert result == {"idMap": {"C_NARIN": "C_NARIN", "C_YOORA_PRESENT": "C_YURA_PRESENT"}, "unresolved": []}


def test_a_confirmed_item_maps_and_an_unconfirmed_one_never_does_even_under_the_same_id():
    unconfirmed = build(["I_NECKLACE", "I_BAG"])
    assert unconfirmed["idMap"] == {} and reasons(unconfirmed) == {"I_BAG": "unmapped", "I_NECKLACE": "unmapped"}
    assert [u["entityKeys"] for u in unconfirmed["unresolved"]] == [["I:나린의가방#p1"], ["I:나린의목걸이#p1"]]
    confirmed = build(["I_NECKLACE", "I_BAG"], {"item": {"names": {"나린의목걸이": "나린의목걸이", "나린의가방": "나린의가방"}}})
    assert confirmed == {"idMap": {"I_BAG": "I_BAG", "I_NECKLACE": "I_NARIN_NECKLACE"}, "unresolved": []}


def test_a_rename_maps_only_through_the_pd_s_alias():
    assert reasons(build(["C_SUWAN_PRESENT"])) == {"C_SUWAN_PRESENT": "unmapped"}  # 수완 / 이수완: never guessed
    linked = build(["C_SUWAN_PRESENT"], {"character": {"nameAliases": {"이수완": "수완"}}})
    assert linked == {"idMap": {"C_SUWAN_PRESENT": "C_LEE_SUWAN_PRESENT"}, "unresolved": []}


# --- no current ID: unmapped ------------------------------------------------------------------------------------------


def test_an_identity_absent_from_this_episode_and_an_unknown_id_are_unmapped():
    result = build(["C_DOHYEON", "P_UMBRELLA", "C_SKY"])  # C_SKY is a p2 ID: never read as a p1 one
    assert result["idMap"] == {}
    assert result["unresolved"] == [
        {"id": "C_DOHYEON", "reason": "unmapped", "entityKeys": ["C:도현"], "candidates": []},
        {"id": "C_SKY", "reason": "unmapped", "entityKeys": [], "candidates": []},
        {"id": "P_UMBRELLA", "reason": "unmapped", "entityKeys": [], "candidates": []},
    ]


@pytest.mark.parametrize("previous", ["C_MOM", "C_BLONDE_MAN", "L_DANANG_AIRPORT"])
def test_an_episode_only_entity_never_maps_even_under_the_same_id(previous):
    result = build([previous])
    assert result["idMap"] == {} and reasons(result) == {previous: "unmapped"}
    assert result["unresolved"][0]["entityKeys"][0].endswith("#p1")


def test_a_pd_split_never_maps():
    split = build(["C_NARIN"], {"character": {"nameSplits": {"p2": ["나린"]}}})  # a different 나린 in p2
    assert split["idMap"] == {} and split["unresolved"] == [
        {"id": "C_NARIN", "reason": "unmapped", "entityKeys": ["C:나린"], "candidates": []}]


# --- several current IDs, or an ID that belongs to more than one entity: ambiguous ------------------------------------


def test_several_current_ids_are_ambiguous_with_their_candidates():
    assert build(["C_SEOJUN"])["unresolved"] == [
        {"id": "C_SEOJUN", "reason": "ambiguous", "entityKeys": ["C:서준"], "candidates": ["C_SEOJUN_A", "C_SEOJUN_B"]}]


def test_an_alias_that_joins_two_current_ids_is_ambiguous():
    glossaries = {**GLOSSARIES, "p2": [*GLOSSARIES["p2"], ent("수완", "CHARACTER", "C_SUWAN_PRESENT", role="extra")]}
    result = build(["C_SUWAN_PRESENT"], {"character": {"nameAliases": {"이수완": "수완"}}}, glossaries)
    assert result["idMap"] == {} and result["unresolved"] == [
        {"id": "C_SUWAN_PRESENT", "reason": "ambiguous", "entityKeys": ["C:수완"],
         "candidates": ["C_LEE_SUWAN_PRESENT", "C_SUWAN_PRESENT"]}]


def test_an_id_two_entities_share_is_ambiguous_in_either_episode_never_resolved_to_the_first():
    index = se.series_index(GLOSSARIES)
    assert index["keys"]["p1"]["C_SHARED"] == "C:하늘"  # the index's keys keep the first entity only
    result = se.episode_id_map(index, "p1", "p2", ["C_SHARED", "C_STAR_P1"])
    assert result["idMap"] == {}  # 하늘 alone would map to C_SKY, 별 alone to C_STAR
    assert result["unresolved"] == [
        {"id": "C_SHARED", "reason": "ambiguous", "entityKeys": ["C:바다", "C:하늘"], "candidates": ["C_SKY"]},
        {"id": "C_STAR_P1", "reason": "ambiguous", "entityKeys": ["C:별"], "candidates": ["C_STAR"]},
    ]


def test_two_previous_ids_of_one_identity_both_stay_mapped_so_the_engine_drops_both():
    result = build(["C_MINJI_YOUNG", "C_MINJI_OLD"])
    assert result == {"idMap": {"C_MINJI_OLD": "C_MINJI", "C_MINJI_YOUNG": "C_MINJI"}, "unresolved": []}
    _mapping, ambiguous = v2._checked_id_map(result["idMap"])
    assert ambiguous == {"C_MINJI_OLD", "C_MINJI_YOUNG"}  # the collision is the engine's to see, never resolved here


# --- the whole result ----------------------------------------------------------------------------------------------


def test_every_given_id_is_mapped_or_unresolved_exactly_once_in_sorted_order():
    result = build(EVERY_ID)
    unresolved = [u["id"] for u in result["unresolved"]]
    assert set(result["idMap"]).isdisjoint(unresolved)
    assert sorted([*result["idMap"], *unresolved]) == EVERY_ID
    assert list(result["idMap"]) == sorted(result["idMap"]) and unresolved == sorted(unresolved)
    for u in result["unresolved"]:
        assert u["reason"] in (se.UNMAPPED, se.AMBIGUOUS)
        assert u["entityKeys"] == sorted(u["entityKeys"]) and u["candidates"] == sorted(u["candidates"])
    v2._checked_id_map(result["idMap"])  # a map the engine accepts as given (it raises on a malformed one)


def test_the_order_of_the_ids_and_repeats_do_not_change_the_result():
    once = build(EVERY_ID)
    assert build(list(reversed(EVERY_ID)) + EVERY_ID) == once
    assert build(iter(EVERY_ID)) == once  # any iterable
    assert build([]) == {"idMap": {}, "unresolved": []}


def test_the_index_is_never_changed():
    index = se.series_index(GLOSSARIES, {"character": {"nameAliases": {"이수완": "수완"}}})
    before = copy.deepcopy(index)
    se.episode_id_map(index, "p1", "p2", EVERY_ID)
    assert index == before


_SEED_RUN = """
import json
from app.core import story_entities as se
from tests.test_story_entities_episode_id_map import EVERY_ID, GLOSSARIES
index = se.series_index(GLOSSARIES, {"character": {"nameAliases": {"이수완": "수완"}}})
print(json.dumps(se.episode_id_map(index, "p1", "p2", EVERY_ID), ensure_ascii=False))
"""


def test_the_result_does_not_depend_on_the_hash_seed():
    outputs = set()
    for seed in ("0", "1", "4242"):
        done = subprocess.run([sys.executable, "-c", _SEED_RUN], cwd=BACKEND, capture_output=True, text=True,
                              env={**os.environ, "PYTHONHASHSEED": seed}, timeout=120)
        assert done.returncode == 0, done.stderr
        outputs.add(done.stdout)
    assert len(outputs) == 1
    assert json.loads(outputs.pop())["idMap"]["C_SUWAN_PRESENT"] == "C_LEE_SUWAN_PRESENT"


@pytest.mark.parametrize(("index", "previous", "current", "ids"), [
    (None, "p1", "p2", []),
    ({}, "p1", "p2", []),
    ({"keys": {}, "entities": []}, "p1", "p2", []),
    ({"keys": [], "entities": {}}, "p1", "p2", []),
    ("index", "p1", "p2", []),
    ("ok", "", "p2", []),
    ("ok", "p1", None, []),
    ("ok", "p1", "p2", ["C_NARIN", ""]),
    ("ok", "p1", "p2", ["C_NARIN", 3]),
])
def test_anything_but_an_index_projects_and_string_ids_is_refused(index, previous, current, ids):
    index = se.series_index(GLOSSARIES) if index == "ok" else index
    with pytest.raises(ValueError):
        se.episode_id_map(index, previous, current, ids)


# --- with the engine's episode opening (unchanged): the map is what the opening carries ------------------------------


def test_the_engine_s_opening_carries_only_mapped_ids_keyed_by_this_episode_s():
    glossaries = {
        "p1": [ent("호스트", "CHARACTER", HOST), ent("방문자", "CHARACTER", VISITOR),
               ent("휴대폰", "ITEM", PHONE), ent("가방", "ITEM", BAG)],
        "p2": [ent("호스트", "CHARACTER", "C_HOST_NOW"), ent("휴대폰", "ITEM", "I_PHONE_NOW"),
               ent("가방", "ITEM", "P_BAG_NOW")],
    }
    exit_v2 = _previous()
    previous_ids = sorted({*exit_v2["exit"]["characters"], *exit_v2["exit"]["props"]})
    built = se.episode_id_map(se.series_index(glossaries, {"item": {"names": {"휴대폰": "휴대폰", "가방": "가방"}}}),
                              "p1", "p2", previous_ids)
    assert built["idMap"] == {BAG: "P_BAG_NOW", HOST: "C_HOST_NOW", PHONE: "I_PHONE_NOW"}
    assert built["unresolved"] == [{"id": VISITOR, "reason": "unmapped", "entityKeys": ["C:방문자"], "candidates": []}]
    opening = v2.episode_opening_state(exit_v2, v2.episode_release(exit_v2, SAME_PLACE_NOW), built["idMap"])
    assert opening["release"] == "none" and list(opening["state"]["characters"]) == ["C_HOST_NOW"]
    assert set(opening["state"]["props"]) <= {"I_PHONE_NOW", "P_BAG_NOW"}
    assert {d["id"] for d in opening["dropped"]} == {VISITOR}
    assert not {HOST, VISITOR, PHONE, BAG} & {*opening["state"]["characters"], *opening["state"]["props"]}
