"""Planned links (coordinator decision CD-81): places get a stable key, identity matching and a per-episode link
(M1V-D2, owner decision D-2), and the Store writes link IDs its server-side caller planned (FR-D1, the ``plan`` link
request). The design is ``docs/audit/m1-planned-links-2026-12-05/01-design.md``.

Pure (the resolver, the shape of a place link, the link planner) and through the Store on the Store tests' in-memory
client. Simultaneous saves against a Firestore emulator are in ``test_rc3_step3_planned_links_emulator.py``. Material:
the hand-written QA-S1 runs (P6), with places of QA-S1 episode 1 (``oracle.json`` ``places``).
"""

from __future__ import annotations

import copy
import hashlib

import pytest

from app.core import rc3_bible_room_records as rooms
from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as P
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_link_plan import AT, ROOT, Ep, first, key_of
from tests.test_rc3_step3_store import run
from tests.test_rc3_step3_store_links import a_store, episode
from tests.test_rc3_step3_store_links import resolve as store_resolve

KITCHEN, SCHOOL, MARKET = "하윤의 집 부엌", "학교", "시장"
IMPORTER = "script:import"


def place(name, *ids):
    return {"name": name, "type": "LOCATION", "variants": [{"id": i} for i in ids]}


PLACES_1 = [*copy.deepcopy(qa.RUN_1), place(KITCHEN, "L_KITCHEN"), place(SCHOOL, "L_SCHOOL")]
PLACES_2 = [*copy.deepcopy(qa.RUN_2), place(KITCHEN, "L_HAYUN_KITCHEN"), place(SCHOOL, "L_SCHOOL"), place(MARKET, "L_MARKET")]
K1, K2 = "plc_000000000001", "plc_000000000002"


def place_link(key, *items, by="script:resolver"):
    """A place link holding ``(id, name)`` items, from the glossary."""
    return {"schema": records.PLACE_LINK_SCHEMA, "placeKey": key,
            "ids": [{"id": i, "name": n, "from": "glossary", "by": by} for i, n in items]}


def resolved(glossary, places=(), known=(), script=()):
    return resolver.resolve(resolver.entries(copy.deepcopy(glossary), script), list(known), places=list(places))


def asked(report):
    """Each place question's IDs, with why."""
    return {q["name"]: {i["id"]: i["why"] for i in q["ids"]} for q in report["places"]["questions"]}


def hayun_known():
    record, link = resolver.record_from_entry(resolver.entries(qa.RUN_1)[0], project_id="p1", taken=())
    return {"record": record, "link": link}


# === the place key ===================================================================================================


def test_a_place_key_is_made_as_a_record_key_is_from_the_project_the_kind_and_the_first_id():
    key = resolver.place_key("p1", "L_KITCHEN", ())
    assert key == "plc_" + hashlib.sha1("place\x1fp1\x1fL_KITCHEN\x1f0".encode()).hexdigest()[:12]
    assert key == resolver.place_key("p1", "L_KITCHEN", ["chr_000000000000"])  # stable: made once, the same again
    assert resolver.place_key("p1", "L_KITCHEN", [key]) == "plc_" + hashlib.sha1(
        "place\x1fp1\x1fL_KITCHEN\x1f1".encode()).hexdigest()[:12]  # never one already used
    assert len({key, resolver.place_key("p2", "L_KITCHEN", ()), resolver.place_key("p1", "L_SCHOOL", ())}) == 3
    assert key.startswith(records.PLACE_PREFIX) and records.PLACE_PREFIX == "plc_"
    assert resolver.record_key(records.PROP, "p1", "L_KITCHEN", ()) != key
    # a Store key, and one a room record of the Background Bible can name in ``placeIds`` (the K-4b join, design §1.7)
    assert P._KEY.fullmatch(key) and rooms._PLACE_ID.fullmatch(key)


# === matching (the resolver) =========================================================================================


def test_a_first_run_makes_each_named_place_new_and_still_lists_it_skipped_for_m1_5():
    report = resolved(PLACES_1)
    assert [e["name"] for e in report["places"]["new"]] == [KITCHEN, SCHOOL]
    assert report["places"]["new"][0] == {"name": KITCHEN, "type": "LOCATION", "role": None, "from": "glossary",
                                          "ids": [{"id": "L_KITCHEN", "ageCategory": None}]}
    assert report["places"]["held"] == report["places"]["attached"] == report["places"]["questions"] == []
    # D-2 condition 4: M1-5 reads ``skipped`` and keeps every place out of its records, as before
    assert report["skipped"] == [{"id": "L_KITCHEN", "type": "LOCATION"}, {"id": "L_SCHOOL", "type": "LOCATION"}]
    assert len(report["new"]) == 4 and report["questions"] == []  # people and props as before


def test_a_second_run_holds_a_place_by_its_id_attaches_one_by_its_name_and_asks_about_a_new_one():
    places = [place_link(K1, ("L_KITCHEN", KITCHEN)), place_link(K2, ("L_SCHOOL", SCHOOL))]
    report = resolved(PLACES_2[4:], places)
    assert report["places"]["held"] == [{"id": "L_SCHOOL", "placeKey": K2, "name": SCHOOL, "from": "glossary"}]
    assert report["places"]["attached"] == [{"id": "L_HAYUN_KITCHEN", "placeKey": K1, "name": KITCHEN, "from": "glossary"}]
    assert report["places"]["new"] == []
    assert report["places"]["questions"] == [{"name": MARKET, "type": "LOCATION", "role": None, "from": "glossary", "ids": [
        {"id": "L_MARKET", "ageCategory": None, "why": resolver.NO_MATCH, "candidates": []}]}]


def test_a_name_is_compared_as_the_resolver_compares_names():
    places = [place_link(K1, ("L_KITCHEN", KITCHEN))]
    report = resolved([place(" 하윤의 집　부엌 ", "L_K2")], places)  # spaces of every kind count for nothing
    assert [a["placeKey"] for a in report["places"]["attached"]] == [K1]


def test_a_place_the_run_names_otherwise_under_the_same_id_is_asked():
    report = resolved([place("거실", "L_KITCHEN")], [place_link(K1, ("L_KITCHEN", KITCHEN))])
    assert report["places"]["held"] == []
    [question] = report["places"]["questions"]
    assert question["ids"] == [{"id": "L_KITCHEN", "ageCategory": None, "why": resolver.OTHER_NAME,
                                "candidates": [{"placeKey": K1, "why": resolver.BY_ID}]}]


def test_a_place_with_no_name_is_held_by_its_id():
    report = resolved([place("", "L_KITCHEN")], [place_link(K1, ("L_KITCHEN", KITCHEN))])
    assert report["places"]["held"] == [{"id": "L_KITCHEN", "placeKey": K1, "name": "", "from": "glossary"}]


def test_an_id_the_run_lists_twice_is_asked_wherever_it_stands():
    report = resolved([place(KITCHEN, "L_KITCHEN"), place(SCHOOL, "L_KITCHEN")], [place_link(K1, ("L_KITCHEN", KITCHEN))])
    assert asked(report) == {KITCHEN: {"L_KITCHEN": resolver.ID_TWICE}, SCHOOL: {"L_KITCHEN": resolver.ID_TWICE}}
    both = [*copy.deepcopy(qa.RUN_1[:1]), place(KITCHEN, "C_HAYUN")]  # one ID as a person and as a place
    report = resolved(both)
    assert asked(report) == {KITCHEN: {"C_HAYUN": resolver.ID_TWICE}}
    assert [i["why"] for q in report["questions"] for i in q["ids"]] == [resolver.ID_TWICE]


def test_a6_one_id_never_stands_for_a_person_and_a_place():
    # a person's ID named as a place: the place is asked, the person keeps it
    report = resolved([place("방", "C_HAYUN")], known=[hayun_known()])
    assert asked(report) == {"방": {"C_HAYUN": resolver.OTHER_TYPE}}
    assert report["places"]["questions"][0]["ids"][0]["candidates"] == []
    assert report["held"] == [] and report["skipped"] == [{"id": "C_HAYUN", "type": "LOCATION"}]
    # a place's ID named as a person: the person is asked, never made
    person = [{"name": "부엌", "type": "CHARACTER", "variants": [{"id": "L_KITCHEN", "ageCategory": "teenager"}]}]
    report = resolved(person, [place_link(K1, ("L_KITCHEN", KITCHEN))])
    assert report["new"] == [] and report["held"] == []
    assert [(i["id"], i["why"], i["candidates"]) for q in report["questions"] for i in q["ids"]] == [
        ("L_KITCHEN", resolver.OTHER_TYPE, [])]


def test_a_name_that_two_entries_or_two_places_share_is_asked():
    report = resolved([place(KITCHEN, "L_A"), place(KITCHEN, "L_B")])  # alone: still not new
    assert report["places"]["new"] == []
    assert [i["why"] for q in report["places"]["questions"] for i in q["ids"]] == [resolver.SEVERAL_ENTRIES] * 2
    twins = [place_link(K1, ("L_A", KITCHEN)), place_link(K2, ("L_B", KITCHEN))]
    report = resolved([place(KITCHEN, "L_C")], twins)
    [question] = report["places"]["questions"]
    assert question["ids"][0]["why"] == resolver.SEVERAL_RECORDS
    assert question["ids"][0]["candidates"] == [{"placeKey": K1, "why": resolver.BY_NAME},
                                                {"placeKey": K2, "why": resolver.BY_NAME}]
    report = resolved([place(KITCHEN, "L_C"), place(KITCHEN, "L_D")], [place_link(K1, ("L_A", KITCHEN))])
    assert [i["why"] for q in report["places"]["questions"] for i in q["ids"]] == [resolver.SEVERAL_ENTRIES] * 2


def test_a_place_another_entry_holds_by_its_id_is_not_attached_by_a_name():
    report = resolved([place("", "L_A"), place(KITCHEN, "L_C")], [place_link(K1, ("L_A", KITCHEN))])
    assert [h["id"] for h in report["places"]["held"]] == ["L_A"]
    assert asked(report) == {KITCHEN: {"L_C": resolver.STATE_TAKEN}}
    # the entry is told by its own place in the run, not by where the ID stands in it
    report = resolved([place("", "L_X", "L_A"), place(KITCHEN, "L_C")], [place_link(K1, ("L_A", KITCHEN))])
    assert asked(report)[KITCHEN] == {"L_C": resolver.STATE_TAKEN}


def test_an_entry_holds_one_id_and_attaches_its_other_to_the_same_place():
    report = resolved([place(KITCHEN, "L_KITCHEN", "L_KITCHEN_2")], [place_link(K1, ("L_KITCHEN", KITCHEN))])
    assert [(h["id"], h["placeKey"]) for h in report["places"]["held"]] == [("L_KITCHEN", K1)]
    assert [(a["id"], a["placeKey"]) for a in report["places"]["attached"]] == [("L_KITCHEN_2", K1)]


def test_an_id_with_no_name_beside_a_held_one_is_asked_with_its_entrys_place():
    report = resolved([place("", "L_KITCHEN", "L_Q")], [place_link(K1, ("L_KITCHEN", KITCHEN))])
    [question] = report["places"]["questions"]
    assert question["ids"] == [{"id": "L_Q", "ageCategory": None, "why": resolver.NO_MATCH,
                                "candidates": [{"placeKey": K1, "why": resolver.BY_ENTRY}]}]
    places = [place_link(K1, ("L_KITCHEN", KITCHEN)), place_link(K2, ("L_SCHOOL", SCHOOL))]
    report = resolved([place(SCHOOL, "L_SCHOOL"), place("", "L_KITCHEN", "L_Q")], places)  # the entry's own place only
    [question] = report["places"]["questions"]
    assert question["ids"][0]["candidates"] == [{"placeKey": K1, "why": resolver.BY_ENTRY}]


def test_a_place_with_no_name_or_only_from_the_script_is_never_simply_new():
    report = resolved([place("", "L_A")])
    assert report["places"]["new"] == [] and asked(report) == {"": {"L_A": resolver.NAME_UNKNOWN}}
    script = [{"id": "L_Z", "type": "LOCATION", "name": KITCHEN}]
    report = resolved([], [place_link(K1, ("L_KITCHEN", KITCHEN))], script=script)
    assert report["places"]["attached"] == []  # a name only the script gives attaches nothing
    [question] = report["places"]["questions"]
    assert question["ids"][0]["why"] == resolver.NO_MATCH
    assert question["ids"][0]["candidates"] == [{"placeKey": K1, "why": resolver.BY_NAME}]
    alone = resolved([place(KITCHEN, "L_K")], script=[{"id": "L_Z", "type": "LOCATION", "name": "역"}])
    assert [e["name"] for e in alone["places"]["new"]] == [KITCHEN]  # the glossary's entry is new
    assert asked(alone) == {"역": {"L_Z": resolver.NO_MATCH}}  # the script's is asked: another entry could be it


def test_a_place_link_is_made_from_a_new_entry_and_grows_by_what_is_attached():
    entry = resolver.entries([place(KITCHEN, "L_A", "L_B")])[0]
    link = resolver.place_from_entry(entry, project_id="p1", taken=(), by=IMPORTER)
    assert link == {"schema": records.PLACE_LINK_SCHEMA, "placeKey": resolver.place_key("p1", "L_A", ()), "ids": [
        {"id": "L_A", "name": KITCHEN, "from": "glossary", "by": IMPORTER},
        {"id": "L_B", "name": KITCHEN, "from": "glossary", "by": IMPORTER}]}
    assert records.place_link_errors(link) == []
    assert resolver.place_from_entry(entry, project_id="p1", taken=[link["placeKey"]], by=IMPORTER)["placeKey"] != link[
        "placeKey"]
    before = copy.deepcopy(link)
    grown = resolver.attach_place(link, [
        {"id": "L_C", "placeKey": link["placeKey"], "name": KITCHEN, "from": "script"},
        {"id": "L_A", "placeKey": link["placeKey"], "name": "다른", "from": "glossary"},  # held already: left as it is
        {"id": "L_D", "placeKey": K2, "name": KITCHEN, "from": "glossary"},  # another place's
    ], by="script:resolver")
    assert link == before
    assert grown["ids"] == [*before["ids"], {"id": "L_C", "name": KITCHEN, "from": "script", "by": "script:resolver"}]
    twice = [{"id": "L_E", "placeKey": link["placeKey"], "name": KITCHEN, "from": "glossary"}] * 2
    assert [e["id"] for e in resolver.attach_place(link, twice)["ids"]] == ["L_A", "L_B", "L_E"]  # an ID once


GOOD = {"schema": "rc3.step3.placeLink.v1", "placeKey": K1,
        "ids": [{"id": "L_A", "name": KITCHEN, "from": "glossary", "by": "script:resolver"}]}


def _with(path, value):
    link = copy.deepcopy(GOOD)
    if len(path) == 2:
        link["ids"][0][path[1]] = value
    else:
        link[path[0]] = value
    return link


@pytest.mark.parametrize(("link", "expected"), [
    (GOOD, []),
    ([], ["NOT_AN_OBJECT:$"]),
    ({**GOOD, "recordKey": K1}, ["FIELDS:$.recordKey"]),
    ({k: v for k, v in GOOD.items() if k != "ids"}, ["MISSING:$.ids"]),
    (_with(["schema"], "rc3.step3.link.v1"), ["SCHEMA:$.schema"]),
    (_with(["placeKey"], "chr_000000000001"), ["KEY:$.placeKey"]),
    (_with(["placeKey"], "plc_0/1"), ["KEY:$.placeKey"]),
    (_with(["placeKey"], 7), ["KEY:$.placeKey"]),
    (_with(["ids"], {}), ["NOT_A_LIST:$.ids"]),
    (_with(["ids", "id"], " "), ["ID:$.ids[0].id"]),
    (_with(["ids", "id"], " L_A"), ["ID:$.ids[0].id"]),
    (_with(["ids", "id"], 7), ["ID:$.ids[0].id"]),
    (_with(["ids", "name"], ""), ["NAME:$.ids[0].name"]),
    (_with(["ids", "name"], "부엌 "), ["NAME:$.ids[0].name"]),
    (_with(["ids", "name"], "북"), ["NAME:$.ids[0].name"]),  # "부엌" decomposed (NFD)
    (_with(["ids", "name"], None), ["NAME:$.ids[0].name"]),
    (_with(["ids", "from"], "step3"), ["ID_FROM:$.ids[0].from"]),
    (_with(["ids", "by"], "model:proposal"), ["WRITER:$.ids[0].by"]),
    (_with(["ids", "by"], "owner:"), ["WRITER:$.ids[0].by"]),
    ({**GOOD, "ids": [{**GOOD["ids"][0], "stateKey": None}]}, ["FIELDS:$.ids[0].stateKey"]),
    ({**GOOD, "ids": [GOOD["ids"][0], {**GOOD["ids"][0], "by": "owner:u1"}]}, ["TWICE:$.ids.L_A"]),
    ({**GOOD, "ids": ["L_A"]}, ["NOT_AN_OBJECT:$.ids[0]"]),
])
def test_a_place_link_is_closed_at_every_level(link, expected):
    assert records.place_link_errors(copy.deepcopy(link)) == expected


def test_a_new_place_link_says_nothing_yet():
    assert records.new_place_link(K1) == {"schema": records.PLACE_LINK_SCHEMA, "placeKey": K1, "ids": []}
    for bad in ("chr_000000000001", "plc_", 7):
        with pytest.raises(records.RecordError) as refused:
            records.new_place_link(bad)
        assert refused.value.code == "SHAPE"


def test_a_place_id_the_script_gives_or_the_owner_links_is_one():
    link = copy.deepcopy(GOOD)
    link["ids"][0].update({"from": "script", "by": "owner:u1"})
    assert records.place_link_errors(link) == [] and records.PLACE_FROM == ("glossary", "script")


# === the resolve writes place links (the link planner) ===============================================================


def test_a_resolve_writes_a_place_link_for_each_new_place_and_the_guard_holds_its_ids():
    ep = Ep()
    planned = ep.commit(ep.resolve(PLACES_1))
    assert planned.answer == {"held": 0, "attached": 0, "new": 4, "questions": 0, "links": 6,
                              "places": {"held": 0, "attached": 0, "new": 2, "questions": 0}}
    kitchen, school = resolver.place_key("p1", "L_KITCHEN", ()), resolver.place_key("p1", "L_SCHOOL", ())
    episode_ = ep.episode()
    assert set(episode_.places) == {kitchen, school} and set(episode_.links) == set(ep.current)
    assert (episode_.ids["L_KITCHEN"], episode_.ids["L_SCHOOL"]) == (kitchen, school)
    assert P.unwrap(ep.docs[P.link_path(ROOT, kitchen)]) == {
        "schema": records.PLACE_LINK_SCHEMA, "placeKey": kitchen,
        "ids": [{"id": "L_KITCHEN", "name": KITCHEN, "from": "glossary", "by": "script:resolver"}]}
    histories = [P.read_doc(ep.docs[L.history_path(ROOT, n)]) for n in range(1, 7)]
    by_key = {h["recordKey"]: h for h in histories}
    assert (by_key[kitchen]["before"], by_key[kitchen]["source"], by_key[kitchen]["after"][0]["id"]) == (
        None, "resolve", "L_KITCHEN")
    # D-2 condition 1: no place record, and no record names the place
    assert all("L_KITCHEN" not in repr(r) and KITCHEN not in repr(r) for r in ep.current.values())
    assert [k["record"]["recordKey"] for k in L.known_of(episode_, ep.current)] == sorted(ep.current)


def test_the_second_run_attaches_the_place_under_another_id_and_asks_about_a_new_one():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    kitchen = ep.episode().ids["L_KITCHEN"]
    planned = ep.commit(ep.resolve(PLACES_2))
    assert planned.answer["places"] == {"held": 1, "attached": 1, "new": 0, "questions": 1}
    episode_ = ep.episode()
    assert episode_.ids["L_HAYUN_KITCHEN"] == kitchen and "L_MARKET" not in episode_.ids
    assert P.unwrap(ep.docs[P.link_path(ROOT, kitchen)])["ids"][-1] == {
        "id": "L_HAYUN_KITCHEN", "name": KITCHEN, "from": "glossary", "by": "script:resolver"}
    assert ep.resolve(PLACES_2).links == []  # nothing new the third time


def _episode_with(ep, path, data):
    docs = {**ep.docs, path: data}
    links = [(p.rsplit("/", 1)[1], d) for p, d in docs.items() if p.startswith(f"{ROOT}/rc3Links/")]
    return L.episode_of(ROOT, links, docs.get(L.guard_path(ROOT)))


def test_the_episode_refuses_a_place_link_that_is_not_one():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    kitchen, hayun = ep.episode().ids["L_KITCHEN"], key_of(ep, "하윤")
    stored = ep.docs[P.link_path(ROOT, kitchen)]
    record_link = ep.docs[P.link_path(ROOT, hayun)]
    for path, data in (
        (P.link_path(ROOT, kitchen), record_link),  # a record's link under a place key
        (P.link_path(ROOT, hayun), stored),  # a place link under a record's key
        (P.link_path(ROOT, "plc_00000000abcd"), stored),  # a place link under another place key
        (P.link_path(ROOT, kitchen), P.wrap({**P.unwrap(stored), "ids": [{"id": "L_KITCHEN", "name": "", "from": "glossary",
                                                                          "by": "script:resolver"}]})),
        (L.guard_path(ROOT), P.wrap({**P.unwrap(ep.docs[L.guard_path(ROOT)]), "ids": {
            i: k for i, k in ep.episode().ids.items() if not i.startswith("L_")}})),  # a guard without the places
    ):
        with pytest.raises(P.PlanError) as caught:
            _episode_with(ep, path, data)
        assert caught.value.code == L.EPISODE_STORED, path
    # one ID held by a record and a place
    grown = copy.deepcopy(P.unwrap(stored))
    grown["ids"].append({"id": "C_HAYUN", "name": KITCHEN, "from": "glossary", "by": "script:resolver"})
    with pytest.raises(P.PlanError) as caught:
        _episode_with(ep, P.link_path(ROOT, kitchen), P.wrap(grown))
    assert caught.value.code == L.ID_CONFLICT


def test_a6_a_link_write_that_would_give_a_places_id_to_a_record_or_a_records_to_a_place_is_refused():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    episode_ = ep.episode()
    kitchen, hayun = episode_.ids["L_KITCHEN"], key_of(ep, "하윤")
    link = copy.deepcopy(episode_.links[hayun])
    link["ids"].append({"id": "L_KITCHEN", "stateKey": link["ids"][0]["stateKey"], "from": "glossary", "by": "owner:u1"})
    with pytest.raises(P.PlanError) as caught:
        L.plan_links(ROOT, episode_, [link], ep.current, by="owner:u1", at=AT, reason="x", source="answer")
    assert caught.value.code == L.ID_CONFLICT
    grown = copy.deepcopy(episode_.places[kitchen])
    grown["ids"].append({"id": "C_MIRA", "name": KITCHEN, "from": "glossary", "by": "script:resolver"})
    with pytest.raises(P.PlanError) as caught:
        L.plan_links(ROOT, episode_, [], ep.current, by="script:resolver", at=AT, reason="x", source="resolve", places=[grown])
    assert caught.value.code == L.ID_CONFLICT


def test_a_place_link_that_is_not_one_or_beyond_the_limits_is_never_written():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    episode_ = ep.episode()
    kitchen = episode_.ids["L_KITCHEN"]
    broken = {**copy.deepcopy(episode_.places[kitchen]), "schema": "x"}
    long_name = copy.deepcopy(episode_.places[kitchen])
    long_name["ids"].append({"id": "L_LONG", "name": "부" * 201, "from": "glossary", "by": "script:resolver"})
    long_id = copy.deepcopy(episode_.places[kitchen])
    long_id["ids"].append({"id": "L" * 201, "name": KITCHEN, "from": "glossary", "by": "script:resolver"})
    for link in (broken, long_name, long_id, "plc_000000000001"):
        with pytest.raises(P.PlanError) as caught:
            L.plan_links(ROOT, episode_, [], ep.current, by="script:resolver", at=AT, reason="x", source="resolve",
                         places=[link])
        assert caught.value.code == L.LINK
    exactly = copy.deepcopy(episode_.places[kitchen])
    exactly["ids"].append({"id": "L_FULL", "name": "부" * 200, "from": "glossary", "by": "script:resolver"})
    assert L.plan_links(ROOT, episode_, [], ep.current, by="script:resolver", at=AT, reason="x", source="resolve",
                        places=[exactly])


def test_an_answer_reads_the_places_too_and_asks_nothing_about_them():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    ep.commit(ep.resolve(PLACES_2))
    planned = ep.answer(PLACES_2, ["C_TAEO"], {"answer": "new"})
    assert planned.answer["records"] == 1
    with pytest.raises(P.PlanError) as caught:
        ep.answer(PLACES_2, ["L_MARKET"], {"answer": "new"})
    assert caught.value.code == "QUESTION_GONE"  # place questions have no answer path in this slice (design §5)


def test_plr1_code_of_rules_2_refuses_a_place_free_episode_that_rules_3_wrote_and_still_reads_its_records(monkeypatch):
    """Review PLR-1: Store rules 3 shuts code of rules 2 out of every episode rules-3 code touched, whether it holds a
    place or not (every link and guard is stamped 3). Fail closed: nothing is written, and records are still read."""
    client, store = a_store()
    assert store_resolve(store, 1, qa.RUN_1).outcome == S.WRITTEN  # people only: no place link
    assert not episode(client).places and {d["meta"]["rules"] for d in client.docs.values()
                                            if isinstance(d, dict) and "meta" in d} == {P.RULES}  # 3 or later
    before = copy.deepcopy(client.docs)
    monkeypatch.setattr(P, "RULES", 2)  # a rollback, or a second backend at rules 2 on the same Firestore
    with pytest.raises(P.PlanError) as refused:
        run(store.questions("projects/p1", qa.run(qa.RUN_2)))
    assert refused.value.code == L.EPISODE_STORED
    again = store_resolve(store, 2, qa.RUN_2)
    assert (again.outcome, again.code) == (S.REFUSED, L.EPISODE_STORED)
    key = next(iter(episode_links_keys(before)))
    read = run(store.read_record("projects/p1", key))
    assert read.history is not None and read.newer_rules  # read, never written over
    assert client.docs == before


def episode_links_keys(docs):
    return sorted(p.rsplit("/", 1)[1] for p in docs if p.startswith("projects/p1/rc3Links/"))


# === the ``plan`` request, planned (FR-D1) ===========================================================================

OLDER = [{"name": "하윤", "type": "CHARACTER", "role": None, "from": "glossary",
          "ids": [{"id": "C_HAYUN_PAST", "ageCategory": "teenager"}]},
         {"name": "", "type": "ITEM", "role": None, "from": "script", "ids": [{"id": "I_OLD", "ageCategory": None}]}]


def plan(ep, links, run_=OLDER, by=IMPORTER):
    return L.plan_planned(ROOT, ep.episode(), ep.current, run=copy.deepcopy(run_), links=copy.deepcopy(links), by=by, at=AT,
                          reason="older sheets")


def hayun_state(ep):
    return ep.link(key_of(ep, "하윤"))["ids"][0]["stateKey"]


def older_links(ep):
    return [{"recordKey": key_of(ep, "하윤"), "ids": [{"id": "C_HAYUN_PAST", "stateKey": hayun_state(ep), "from": "glossary"}]},
            {"recordKey": key_of(ep, "목걸이"), "ids": [{"id": "I_OLD", "stateKey": None, "from": "script"}]}]


def test_planned_ids_are_added_to_their_links_by_the_servers_writer_and_a_repeat_adds_nothing():
    ep = first()
    hayun, necklace = key_of(ep, "하윤"), key_of(ep, "목걸이")
    before = copy.deepcopy(ep.link(hayun)["ids"])
    planned = ep.commit(plan(ep, older_links(ep)))
    assert planned.records == [] and planned.answer == {"planned": 2, "added": 2, "held": 0, "links": 2}
    assert ep.link(hayun)["ids"] == [*before, {"id": "C_HAYUN_PAST", "stateKey": hayun_state(ep), "from": "glossary",
                                               "by": IMPORTER}]
    assert ep.link(necklace)["ids"][-1] == {"id": "I_OLD", "stateKey": None, "from": "script", "by": IMPORTER}
    history = [P.read_doc(ep.docs[L.history_path(ROOT, n)]) for n in (5, 6)]
    assert [(h["recordKey"], h["source"], h["by"], h["reason"]) for h in history] == [
        (hayun, "plan", IMPORTER, "older sheets"), (necklace, "plan", IMPORTER, "older sheets")]
    assert history[0]["before"] == before and ep.episode().ids["I_OLD"] == necklace
    again = plan(ep, older_links(ep))
    assert again.links == [] and again.answer == {"planned": 2, "added": 0, "held": 2, "links": 0}


def test_a_planned_id_already_held_as_planned_is_counted_and_the_rest_is_added():
    ep = first()
    links = older_links(ep)
    links[0]["ids"].insert(0, {"id": "C_HAYUN", "stateKey": hayun_state(ep), "from": "glossary"})
    run_ = [*OLDER, {"name": "하윤", "type": "CHARACTER", "role": None, "from": "glossary",
                     "ids": [{"id": "C_HAYUN", "ageCategory": "teenager"}]}]
    planned = plan(ep, links, run_)
    assert planned.answer == {"planned": 3, "added": 2, "held": 1, "links": 2}


def _refused(ep, links, run_=OLDER):
    with pytest.raises(P.PlanError) as caught:
        plan(ep, links, run_)
    return caught.value.code


def test_a_planned_id_the_run_does_not_name_or_names_twice_is_refused():
    ep = first()
    links = older_links(ep)
    assert _refused(ep, links, OLDER[:1]) == "PLAN_ID_UNKNOWN"
    twice = copy.deepcopy(links)
    twice[0]["ids"].append(copy.deepcopy(twice[0]["ids"][0]))
    assert _refused(ep, twice) == "PLAN_ID_TWICE"
    two_links = [*copy.deepcopy(links), {"recordKey": key_of(ep, "미라"), "ids": [
        {"id": "C_HAYUN_PAST", "stateKey": ep.link(key_of(ep, "미라"))["ids"][0]["stateKey"], "from": "glossary"}]}]
    assert _refused(ep, two_links) == "PLAN_ID_TWICE"
    listed_twice = [*OLDER, {**OLDER[0], "name": "다른 하윤"}]
    assert _refused(ep, links, listed_twice) == "PLAN_ID_TWICE"


@pytest.mark.parametrize(("kind", "from_"), [("ITEM", "glossary"), ("LOCATION", "glossary"), ("CHARACTER", "script"),
                                              ("", "glossary")])
def test_a_planned_id_the_run_types_otherwise_is_refused(kind, from_):
    ep = first()
    run_ = [{**OLDER[0], "type": kind, "from": from_}, OLDER[1]]
    assert _refused(ep, older_links(ep), run_) == "PLAN_TYPE"


def test_a_planned_link_of_a_record_this_episode_does_not_use_is_refused():
    ep = first()
    links = older_links(ep)
    links[1]["recordKey"] = "itm_000000000000"
    assert _refused(ep, links) == "RECORD_UNKNOWN"


def test_a_planned_link_that_does_not_fit_its_record_is_refused():
    ep = first()
    links = older_links(ep)
    links[0]["ids"][0]["stateKey"] = "st_nothere"
    assert _refused(ep, links) == L.LINK
    links = older_links(ep)
    links[1]["ids"][0]["stateKey"] = hayun_state(ep)  # a prop has no state
    assert _refused(ep, links) == L.LINK


def test_a6_a_planned_id_another_record_a_place_or_another_state_holds_is_refused():
    ep = first()
    mira = [{"recordKey": key_of(ep, "하윤"), "ids": [{"id": "C_MIRA", "stateKey": hayun_state(ep), "from": "glossary"}]}]
    run_ = [{"name": "미라", "type": "CHARACTER", "role": None, "from": "glossary", "ids": [{"id": "C_MIRA",
                                                                                         "ageCategory": None}]}]
    assert _refused(ep, mira, run_) == L.ID_CONFLICT
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    kitchen = [{"recordKey": key_of(ep, "하윤"), "ids": [{"id": "L_KITCHEN", "stateKey": hayun_state(ep), "from": "glossary"}]}]
    as_person = [{"name": "부엌", "type": "CHARACTER", "role": None, "from": "glossary", "ids": [{"id": "L_KITCHEN",
                                                                                            "ageCategory": None}]}]
    assert _refused(ep, kitchen, as_person) == L.ID_CONFLICT
    ep = Ep()  # a person of two life stages: an ID of one stage is never moved to the other by a plan
    ep.commit(ep.resolve([{"name": "하윤", "type": "CHARACTER", "variants": [{"id": "C_A", "ageCategory": "young_child"},
                                                                            {"id": "C_B", "ageCategory": "teenager"}]}]))
    hayun = key_of(ep, "하윤")
    states = {e["id"]: e["stateKey"] for e in ep.link(hayun)["ids"]}
    moved = [{"recordKey": hayun, "ids": [{"id": "C_A", "stateKey": states["C_B"], "from": "glossary"}]}]
    run_ = [{"name": "하윤", "type": "CHARACTER", "role": None, "from": "glossary", "ids": [{"id": "C_A", "ageCategory": None}]}]
    assert _refused(ep, moved, run_) == L.ID_CONFLICT


def test_a_plan_says_who_and_why_and_comes_from_a_plan():
    ep = first()
    with pytest.raises(P.PlanError) as caught:
        L.plan_planned(ROOT, ep.episode(), ep.current, run=OLDER, links=older_links(ep), by="", at=AT, reason="x")
    assert caught.value.code == "WRITER"
    ep.commit(plan(ep, older_links(ep)))
    for by, at, reason in (("", AT, "x"), (IMPORTER, "yesterday", "x"), (IMPORTER, AT, " ")):  # even with nothing to add
        with pytest.raises(P.PlanError) as caught:
            L.plan_planned(ROOT, ep.episode(), ep.current, run=OLDER, links=older_links(ep), by=by, at=at, reason=reason)
        assert caught.value.code == "WRITER"
    assert L.SOURCES == ("resolve", "answer", "plan", "use")


def test_a_records_planned_link_given_twice_is_refused():
    ep = first()
    links = older_links(ep)
    split = [links[0], {**links[1], "recordKey": links[0]["recordKey"]}]
    assert _refused(ep, split) == "PLAN_RECORD_TWICE"


def test_a_place_link_as_it_stands_is_not_written_again():
    ep = Ep()
    ep.commit(ep.resolve(PLACES_1))
    episode_ = ep.episode()
    same = list(copy.deepcopy(episode_.places).values())
    assert L.plan_links(ROOT, episode_, [], ep.current, by="script:resolver", at=AT, reason="x", source="resolve",
                        places=same) == []


# === the ``plan`` request through the Store ==========================================================================


def plan_body(n, links, run_=OLDER, **more):
    return {"requestId": f"plan_{n:06d}", "kind": "plan", "reason": "older sheets", "run": copy.deepcopy(run_),
            "links": copy.deepcopy(links), **more}


def store_links(client):
    ep = episode(client)
    by_name = {}
    for key in ep.links:
        path = P.record_path("projects/p1", key)
        versions = sorted(p for p in client.docs if p.startswith(f"{path}/versions/"))
        by_name[P.read_doc(client.docs[versions[-1]])["content"]["names"]["display"]["ko"]] = key
    return ep, by_name


def store_older(client):
    ep, names = store_links(client)
    state = ep.links[names["하윤"]]["ids"][0]["stateKey"]
    return [{"recordKey": names["하윤"], "ids": [{"id": "C_HAYUN_PAST", "stateKey": state, "from": "glossary"}]},
            {"recordKey": names["목걸이"], "ids": [{"id": "I_OLD", "stateKey": None, "from": "script"}]}], names, state


def test_a_plan_request_is_written_once_in_one_commit_and_repeated():
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    links, names, state = store_older(client)
    result = run(store.submit_links(plan_body(1, links), root="projects/p1", by=IMPORTER))
    assert (result.outcome, result.answer) == (S.WRITTEN, {"kind": "plan", "planned": 2, "added": 2, "held": 0, "links": 2})
    ep = episode(client)
    assert (ep.ids["C_HAYUN_PAST"], ep.ids["I_OLD"]) == (names["하윤"], names["목걸이"])
    stored = P.read_doc(client.docs[S.link_request_path("projects/p1", "plan_000001")])
    assert (stored["kind"], stored["by"], stored["hash"]) == ("plan", IMPORTER, S.link_request_hash(plan_body(1, links)))
    before = copy.deepcopy(client.docs)
    again = run(store.submit_links(plan_body(1, links), root="projects/p1", by=IMPORTER))
    assert (again.outcome, again.answer) == (S.REPEAT, result.answer) and client.docs == before
    other = run(store.submit_links(plan_body(1, links[:1]), root="projects/p1", by=IMPORTER))
    assert (other.outcome, other.code) == (S.REFUSED, "REQUEST_MISMATCH")
    nothing = run(store.submit_links(plan_body(2, links), root="projects/p1", by=IMPORTER))
    assert (nothing.outcome, nothing.answer["added"], nothing.answer["held"]) == (S.WRITTEN, 0, 2) and client.docs == before


@pytest.mark.parametrize("by", ["script:resolver", "owner:u1", "model:proposal", "read:sheet.png", ""])
def test_only_the_servers_planning_writer_plans_links_and_nothing_is_read_for_another(by):
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    links, _, _ = store_older(client)
    before = copy.deepcopy(client.docs)
    client.gets.clear()
    result = run(store.submit_links(plan_body(1, links), root="projects/p1", by=by))
    assert (result.outcome, result.code, result.attempts) == (S.REFUSED, "PLAN_WRITER", 0)
    assert client.docs == before and client.gets == []
    assert S.PLAN_WRITERS == frozenset({IMPORTER})


GOOD_LINK = {"recordKey": "chr_1", "ids": [{"id": "C_1", "stateKey": None, "from": "glossary"}]}


@pytest.mark.parametrize("body", [
    plan_body(1, [GOOD_LINK], extra=1),
    {k: v for k, v in plan_body(1, [GOOD_LINK]).items() if k != "links"},
    {k: v for k, v in plan_body(1, [GOOD_LINK]).items() if k != "run"},
    plan_body(1, []),
    plan_body(1, {"recordKey": "chr_1"}),
    plan_body(1, [{**GOOD_LINK, "extra": 1}]),
    plan_body(1, [{"ids": GOOD_LINK["ids"]}]),
    plan_body(1, [{**GOOD_LINK, "recordKey": 7}]),
    plan_body(1, [{**GOOD_LINK, "ids": []}]),
    plan_body(1, [{**GOOD_LINK, "ids": "C_1"}]),
    plan_body(1, [{**GOOD_LINK, "ids": ["C_1"]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": "C_1", "stateKey": None}]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": "C_1", "stateKey": None, "from": "glossary", "by": IMPORTER}]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": " ", "stateKey": None, "from": "glossary"}]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": 7, "stateKey": None, "from": "glossary"}]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": "C_1", "stateKey": 7, "from": "glossary"}]}]),
    plan_body(1, [{**GOOD_LINK, "ids": [{"id": "C_1", "stateKey": None, "from": 7}]}]),
    plan_body(1, [GOOD_LINK], run_="C_1"),
    plan_body(1, [GOOD_LINK], reason=" "),
])
def test_a_plan_request_of_any_other_shape_is_refused_before_anything_is_read(body):
    client, store = a_store()
    client.gets.clear()
    result = run(store.submit_links(body, root="projects/p1", by=IMPORTER))
    assert (result.outcome, result.code, result.attempts) == (S.REFUSED, "REQUEST", 0) and client.gets == []


def test_the_plan_requests_shape_is_checked_by_the_stores_intake():
    good = plan_body(1, [GOOD_LINK])
    assert S.link_request_of(good) == good and S.link_request_of(good) is not good
    assert S.LINK_KINDS == ("resolve", "answer", "plan", "use") and S.PLAN == "plan"


def test_a_plan_for_a_series_or_a_project_that_is_not_there_is_refused_and_nothing_is_written():
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    links, _, _ = store_older(client)
    before = copy.deepcopy(client.docs)
    result = run(store.submit_links(plan_body(1, links), root="series/s1", by=IMPORTER))
    assert (result.outcome, result.code) == (S.REFUSED, "SERIES_GATE_CLOSED")
    del client.docs["projects/p1"]
    result = run(store.submit_links(plan_body(2, links), root="projects/p1", by=IMPORTER))
    assert (result.outcome, result.code) == (S.REFUSED, "NO_PROJECT")
    client.docs["projects/p1"] = {}
    assert client.docs == before


def test_a6_two_plans_that_would_give_one_id_to_two_records_leave_one():
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    ep, names = store_links(client)
    run_ = [{"name": "", "type": "CHARACTER", "role": None, "from": "script", "ids": [{"id": "C_OLD", "ageCategory": None}]}]
    bodies = [plan_body(n, [{"recordKey": names[who], "ids": [{"id": "C_OLD", "stateKey": ep.links[names[who]]["ids"][0][
        "stateKey"], "from": "script"}]}], run_) for n, who in enumerate(("하윤", "미라"), start=1)]
    first_, second = (run(store.submit_links(b, root="projects/p1", by=IMPORTER)) for b in bodies)
    assert (first_.outcome, second.outcome, second.code) == (S.WRITTEN, S.REFUSED, L.ID_CONFLICT)
    assert episode(client).ids["C_OLD"] == names["하윤"]


def test_a_plan_beyond_one_commit_is_refused_plainly_and_nothing_is_written(monkeypatch):
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    links, _, _ = store_older(client)
    before = copy.deepcopy(client.docs)
    monkeypatch.setattr(S, "LINK_MOST_WRITES", 5)  # two links, two history entries, the guard, the request record: 6
    result = run(store.submit_links(plan_body(1, links), root="projects/p1", by=IMPORTER))
    assert (result.outcome, result.code, result.defect) == (S.REFUSED, "TOO_MANY", False) and client.docs == before
    monkeypatch.setattr(S, "LINK_MOST_WRITES", 6)
    assert run(store.submit_links(plan_body(2, links), root="projects/p1", by=IMPORTER)).outcome == S.WRITTEN


def test_a_refused_plan_in_the_planner_is_answered_with_its_code_and_nothing_is_written():
    client, store = a_store()
    store_resolve(store, 1, qa.RUN_1)
    links, _, _ = store_older(client)
    before = copy.deepcopy(client.docs)
    for body, code in ((plan_body(1, links, OLDER[:1]), "PLAN_ID_UNKNOWN"),
                       (plan_body(2, [{**links[0], "recordKey": "chr_000000000000"}]), "RECORD_UNKNOWN")):
        result = run(store.submit_links(body, root="projects/p1", by=IMPORTER))
        assert (result.outcome, result.code, result.defect) == (S.REFUSED, code, False)
    assert client.docs == before


# === places through the Store ========================================================================================


def test_a_resolve_through_the_store_writes_place_links_that_only_the_link_readers_see():
    client, store = a_store()
    result = store_resolve(store, 1, PLACES_1)
    assert result.answer == {"kind": "resolve", "held": 0, "attached": 0, "new": 4, "questions": 0, "links": 6,
                             "places": {"held": 0, "attached": 0, "new": 2, "questions": 0}}
    ep = episode(client)
    assert len(ep.places) == 2 and len(ep.links) == 4 and ep.ids["L_KITCHEN"] in ep.places
    package = run(store.read_for_package("projects/p1"))
    assert sorted(package.links) == sorted(ep.links) and not set(package.histories) & set(ep.places)
    imported = run(store.read_for_import("projects/p1"))
    assert len(imported["known"]) == 4 and not set(imported["logs"]) & set(ep.places)
    report = run(store.questions("projects/p1", qa.run(PLACES_2)))
    assert [q["name"] for q in report["questions"]] == ["태오"]
    assert [q["name"] for q in report["places"]["questions"]] == [MARKET]
    record_docs = {p: d for p, d in client.docs.items() if "/rc3Characters/" in p or "/rc3Items/" in p}
    assert record_docs and "L_KITCHEN" not in repr(record_docs) and KITCHEN not in repr(record_docs)
    second = store_resolve(store, 2, PLACES_2)
    assert second.answer["places"] == {"held": 1, "attached": 1, "new": 0, "questions": 1}
    assert episode(client).ids["L_HAYUN_KITCHEN"] == ep.ids["L_KITCHEN"]
