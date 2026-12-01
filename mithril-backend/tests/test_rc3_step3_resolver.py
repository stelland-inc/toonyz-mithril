"""Step 3 M1 (S3-102, part a): stable keys and the resolver. M1's free acceptance criterion A1:

    Replaying the second recorded glossary on top of the first leaves one set of records, attaches the new IDs in the
    link, orphans no sheet, and asks only where name and age do not match.

``REPLAYS`` was written by hand from the recorded glossaries before the resolver existed. The glossaries are the two
stored runs of one episode (``fixtures/rc3_source_checks``) and the rows of the 2026-11-20 run
(``fixtures/rc3_step3_regression``, which recorded no ages), read only.
"""

from __future__ import annotations

import copy
import itertools
import json
import random
from pathlib import Path

import pytest

from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core.rc3_step3_records import RecordError

FIXTURES = Path(__file__).parent / "fixtures"


def _glossary_of(name):
    return json.loads((FIXTURES / "rc3_source_checks" / name).read_text(encoding="utf-8"))["glossary"]


def _rows(run):
    """The 2026-11-20 rows as a glossary: rows of one name and type are one entity. No age and no role was recorded."""
    recorded = json.loads((FIXTURES / "rc3_step3_regression" / "recorded_2026-11-20.json").read_text(encoding="utf-8"))
    out = []
    for row in recorded[run]["glossaryRowsAsSent"]:
        if not out or (out[-1]["name"], out[-1]["type"]) != (row["name"], row["type"]):
            out.append({"name": row["name"], "type": row["type"], "variants": []})
        out[-1]["variants"].append({"id": row["id"]})
    return out


A = _glossary_of("sabangsin_paid_check.json")
B = _glossary_of("sabangsin_runtime_444b36b9.json")
NOV20 = _rows("run1")
PROJECT = "proj1"
OWNER = "owner:u1"
AT = "2026-11-25T09:00:00Z"


# --- a small episode to replay runs on -----------------------------------------------------------

# State keys are hashes. In these tests the n-th state of a record is written ``st_n``.
ORDINAL: dict[str, str] = {}


def o(value):
    """``value`` with every state key of the episodes written as its ordinal."""
    if isinstance(value, dict):
        return {k: o(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(o(v) for v in value)
    return ORDINAL.get(value, value) if isinstance(value, str) else value


class Episode:
    """What the store will hold for one episode. Every document is checked after every change."""

    def __init__(self, project=PROJECT):
        self.project, self.known, self.answers = project, [], []

    def run(self, glossary, script_ids=(), offered=()):
        """Resolve one run, attach what it attaches, make what is new. The plan is returned."""
        plan = resolver.resolve(resolver.entries(glossary, script_ids), self.known, offered=offered, answers=self.answers)
        self.known = [{"record": k["record"], "link": resolver.attach(k["link"], plan["attached"])} for k in self.known]
        for entry in plan["new"]:
            record, link = resolver.record_from_entry(entry, project_id=self.project, taken=self.keys())
            self.known.append({"record": record, "link": link})
        return self.checked(plan)

    def real(self, reply, offered=()):
        """A reply with each ``st_n`` written as the key of the n-th state of the record it names."""
        if not isinstance(reply.get("states"), dict):
            return reply
        record = next((x["record"] for x in (*self.known, *offered) if x["record"]["recordKey"] == reply["recordKey"]), {})
        states = [s["stateKey"] for s in record.get("states") or []]
        return {**reply, "states": {i: states[int(k[3:]) - 1] if k in [f"st_{n + 1}" for n in range(len(states))] else k
                                    for i, k in reply["states"].items()}}

    def answer(self, question, reply, offered=()):
        done = resolver.answer(question, self.real(reply, offered), self.known, by=OWNER, at=AT, project_id=self.project,
                               offered=offered)
        written = [link["recordKey"] for link in done["links"]]
        assert len(written) == len(set(written))  # one link is written once
        added = {r["recordKey"]: r for r in done["records"]}
        for change in done["states"]:
            record = next(k["record"] for k in self.known if k["record"]["recordKey"] == change["recordKey"])
            record["states"].append(change["state"])
        links = {link["recordKey"]: link for link in done["links"]}
        for k in self.known:
            k["link"] = links.pop(k["record"]["recordKey"], k["link"])
        for key, link in links.items():
            record = added.get(key) or next(o["record"] for o in offered if o["record"]["recordKey"] == key)
            self.known.append({"record": record, "link": link})
        self.answers += done["answers"]
        return self.checked(done)

    def checked(self, result):
        assert all(records.record_errors(k["record"]) == [] for k in self.known)
        assert all(records.link_errors(k["link"], k["record"], from_series=False) == [] for k in self.known)
        assert records.id_conflicts(k["link"] for k in self.known) == []
        assert all(resolver.answer_errors(a) == [] for a in self.answers)
        assert len(self.keys()) == len(set(self.keys()))
        for k in self.known:
            ORDINAL.update({s["stateKey"]: f"st_{n}" for n, s in enumerate(k["record"].get("states") or [], start=1)})
        assert json.loads(json.dumps(result, ensure_ascii=False)) == result
        return result

    def keys(self):
        return [k["record"]["recordKey"] for k in self.known]

    def one(self, name):
        (found,) = [k for k in self.known if k["record"]["names"]["display"].get("ko") == name]
        return found

    def who(self, script_id):
        """(name, age category) an ID stands for."""
        (found,) = [(k["record"], e) for k in self.known for e in k["link"]["ids"] if e["id"] == script_id]
        record, entry = found
        age = next((s["ageCategory"] for s in record.get("states") or [] if s["stateKey"] == entry["stateKey"]), None)
        return record["names"]["display"]["ko"], age


def entity(name, *variants, type_="CHARACTER", role="main"):
    """``variants``: (id, age category), or an id."""
    return {"name": name, "type": type_, "role": role,
            "variants": [{"id": v[0], "ageCategory": v[1]} if isinstance(v, tuple) else {"id": v} for v in variants]}


def item(name, *ids):
    return entity(name, *ids, type_="ITEM", role=None)


MIRA = [entity("미라", ("C_MIRA_PRESENT", "young_adult"), ("C_MIRA_CHILD", "pre_teen"))]


def started(glossary):
    episode = Episode()
    episode.run(glossary)
    return episode


def apart(*entities):
    """An episode in which the owner said that entries of one name are different people (or props)."""
    episode = Episode()
    for entity_ in entities:
        for question in episode.run([entity_])["questions"]:
            episode.answer(question, {"answer": "new"})
    episode.answers = []  # what follows is about the records alone
    return episode


def ids(listed):
    return sorted(x["id"] for x in listed)


def asked(plan):
    """{id: why}, over every question."""
    return {i["id"]: i["why"] for q in plan["questions"] for i in q["ids"]}


def offers(plan, script_id):
    (found,) = [i["candidates"] for q in plan["questions"] for i in q["ids"] if i["id"] == script_id]
    return [(c["recordKey"], o(c["stateKey"]), c["why"]) for c in found]


def code(call, *args, **kwargs) -> str:
    with pytest.raises(RecordError) as caught:
        call(*args, **kwargs)
    return caught.value.code


# --- A1: the recorded runs -----------------------------------------------------------------------

NARIN, EUNHO, BROTHER, PHONE = "나린", "백은호", "남자아이의 형", "나린의 핸드폰"
ADULT, CHILD = "young_adult", "pre_teen"

# (first run, second run) -> what the second run does. Written by hand before the code.
REPLAYS = {
    "A then B": (A, B, {
        "held": ["C_NARIN_PRESENT", "I_NARIN_CELLPHONE"],
        "attached": {"C_NARIN_PRETEEN": (NARIN, CHILD), "C_BAEK_EUNHO_PRESENT": (EUNHO, ADULT),
                     "C_BAEK_EUNHO_PRETEEN": (EUNHO, CHILD)},
        "questions": {}, "absent": [BROTHER], "skipped": ["L_NARIN_STUDIO_APT", "L_NARIN_STUDIO_APT_ENTRANCE"]}),
    "B then A": (B, A, {
        "held": ["C_NARIN_PRESENT", "I_NARIN_CELLPHONE"],
        "attached": {"C_NARIN_CHILD": (NARIN, CHILD), "C_EUNHO_PRESENT": (EUNHO, ADULT),
                     "C_EUNHO_CHILD": (EUNHO, CHILD)},
        "questions": {BROTHER: {"C_BOYS_BROTHER_CHILD": "NO_MATCH"}}, "absent": [],
        "skipped": ["L_DREAM_OUTDOORS", "L_NARIN_STUDIO_APARTMENT"]}),
    "A then 20 Nov": (A, NOV20, {
        "held": ["C_EUNHO_CHILD", "C_EUNHO_PRESENT", "C_NARIN_CHILD", "C_NARIN_PRESENT"],
        "attached": {"I_NARIN_HANDPHONE": (PHONE, None)},
        "questions": {}, "absent": [BROTHER], "skipped": ["L_NARIN_ROOM"]}),
    "20 Nov then A": (NOV20, A, {  # the first run knew no age, so an age contradicts nothing
        "held": ["C_EUNHO_CHILD", "C_EUNHO_PRESENT", "C_NARIN_CHILD", "C_NARIN_PRESENT"],
        "attached": {"I_NARIN_CELLPHONE": (PHONE, None)},
        "questions": {BROTHER: {"C_BOYS_BROTHER_CHILD": "NO_MATCH"}}, "absent": [],
        "skipped": ["L_DREAM_OUTDOORS", "L_NARIN_STUDIO_APARTMENT"]}),
    "B then 20 Nov": (B, NOV20, {
        "held": ["C_NARIN_PRESENT"],
        "attached": {"I_NARIN_HANDPHONE": (PHONE, None)},
        "questions": {NARIN: {"C_NARIN_CHILD": "AGE_UNKNOWN"},
                      EUNHO: {"C_EUNHO_CHILD": "AGE_UNKNOWN", "C_EUNHO_PRESENT": "AGE_UNKNOWN"}},
        "absent": [], "skipped": ["L_NARIN_ROOM"]}),
}


@pytest.mark.parametrize("name", sorted(REPLAYS))
def test_a_replay_of_the_recorded_runs(name):
    first, second, expected = REPLAYS[name]
    episode = started(first)
    plan = episode.run(second)
    assert ids(plan["held"]) == expected["held"]
    assert {a["id"]: episode.who(a["id"]) for a in plan["attached"]} == expected["attached"]
    assert {q["name"]: {i["id"]: i["why"] for i in q["ids"]} for q in plan["questions"]} == expected["questions"]
    names = {k["record"]["recordKey"]: k["record"]["names"]["display"]["ko"] for k in episode.known}
    assert [names[a["recordKey"]] for a in plan["absent"]] == expected["absent"]
    assert ids(plan["skipped"]) == expected["skipped"]
    assert plan["new"] == [] and plan["notes"] == []


@pytest.mark.parametrize("name", sorted(REPLAYS))
def test_a_replay_leaves_one_set_of_records_and_orphans_no_sheet(name):
    first, second, _ = REPLAYS[name]
    episode = started(first)
    for k in episode.known:  # every state, and every prop, has a drawn sheet
        for n, s in enumerate(k["record"].get("states") or []):
            s["sheet"] = {"cardId": f"{k['record']['recordKey']}_{n}"}
        if k["record"]["kind"] == "prop":
            k["record"]["sheet"] = {"cardId": "i1"}
    before = copy.deepcopy(episode.known)
    plan = episode.run(second)
    assert [k["record"] for k in episode.known] == [k["record"] for k in before]
    for was, now in zip(before, episode.known, strict=True):
        assert now["link"]["ids"][: len(was["link"]["ids"])] == was["link"]["ids"]  # nothing lost, only added
        assert {**now["link"], "ids": None} == {**was["link"], "ids": None}
    # Each entry that was not asked about reaches the sheet it had.
    for found in plan["held"] + plan["attached"]:
        record = next(k["record"] for k in episode.known if k["record"]["recordKey"] == found["recordKey"])
        sheet = record["sheet"] if record["kind"] == "prop" else next(
            s["sheet"] for s in record["states"] if s["stateKey"] == found["stateKey"])
        assert sheet["cardId"]


def test_the_first_run_makes_one_record_for_each_entity_and_asks_nothing():
    for glossary in (A, B, NOV20):
        episode = Episode()
        plan = episode.run(glossary)
        here = [e for e in glossary if e["type"] != "LOCATION"]
        assert [e["name"] for e in plan["new"]] == [e["name"] for e in here]
        assert plan["questions"] == plan["held"] == plan["attached"] == plan["absent"] == []
        for e, k in zip(here, episode.known, strict=True):
            assert k["record"]["kind"] == {"CHARACTER": "person", "ITEM": "prop"}[e["type"]]
            assert [entry["id"] for entry in k["link"]["ids"]] == [v["id"] for v in e["variants"]]
            assert [s["ageCategory"] for s in k["record"].get("states") or []] == (
                [v.get("ageCategory") for v in e["variants"]] if e["type"] == "CHARACTER" else [])
            assert (k["record"].get("role") or {}).get("value") == (e.get("role") if e["type"] == "CHARACTER" else None)


def test_runs_replayed_in_any_order_never_make_a_second_record_of_one_person():
    for order in itertools.permutations([A, B, NOV20, A, B], 5):
        episode = started(order[0])
        for glossary in order[1:]:
            for question in episode.run(glossary)["questions"]:
                wanted = {"C_NARIN_CHILD": CHILD, "C_EUNHO_CHILD": CHILD, "C_EUNHO_PRESENT": ADULT}
                record = next((k["record"] for k in episode.known if
                               k["record"]["names"]["display"]["ko"] == question["name"]), None)
                if record is None:
                    episode.answer(question, {"answer": "new"})
                    continue
                states = {s["ageCategory"]: s["stateKey"] for s in record["states"]}
                episode.answer(question, {"answer": "same", "recordKey": record["recordKey"], "states": {
                    i["id"]: states.get(i["ageCategory"] or wanted[i["id"]]) for i in question["ids"]}})
        names = sorted(k["record"]["names"]["display"]["ko"] for k in episode.known)
        assert names == sorted({NARIN, EUNHO, PHONE, BROTHER})
        for glossary in (A, B, NOV20):  # every answer was kept
            assert episode.run(glossary)["questions"] == []


def test_the_order_of_a_glossary_changes_nothing():
    rng = random.Random(7)
    for first, second, _ in REPLAYS.values():
        plain = started(first).run(second)
        for _ in range(10):
            mixed = copy.deepcopy(second)
            rng.shuffle(mixed)
            for e in mixed:
                rng.shuffle(e["variants"])
            plan = started(first).run(mixed)
            for part in ("held", "attached"):
                assert sorted(plan[part], key=str) == sorted(plain[part], key=str)
            assert asked(plan) == asked(plain)


@pytest.mark.parametrize("seed", range(60))
def test_random_runs_and_answers_keep_the_promises(seed):
    """Whatever a run brings and whatever the owner answers: every ID of a run is accounted for once; a run changes no
    record and takes no ID from one; an ID the owner answered about is not asked again; and asking comes to an end. (An
    answer that changes an earlier one can raise a question about another ID that was matched on the earlier one.)"""
    rng = random.Random(seed)
    names = ["미라", "미 라", "세라", "엄마", "그 소녀", "", "·"]
    ages = ["teenager", "pre_teen", "young_adult", None]
    episode = Episode()
    for _ in range(12):
        pool = rng.sample([f"C_{n}" for n in range(14)], 8)
        glossary = [entity(rng.choice(names), *[(pool.pop(), rng.choice(ages)) for _ in range(rng.randint(1, 2))],
                           type_=rng.choice(["CHARACTER"] * 4 + ["ITEM", "LOCATION"]), role=rng.choice(records.ROLES))
                    for _ in range(rng.randint(1, 4))]
        script = [{"id": pool.pop(0) if pool else "E_1", "type": "CHARACTER", "name": rng.choice(names)}]
        before = copy.deepcopy(episode.known)
        plan = episode.run(glossary, script)
        told = [x["id"] for part in ("held", "attached", "skipped") for x in plan[part]]
        told += [i["id"] for part in ("new", "questions") for e in plan[part] for i in e["ids"]]
        assert sorted(told) == sorted(v["id"] for e in resolver.entries(glossary, script) for v in e["ids"])
        for was, now in zip(before, episode.known, strict=False):
            assert now["record"] == was["record"] and now["link"]["ids"][: len(was["link"]["ids"])] == was["link"]["ids"]
        answered: set[str] = set()
        while plan["questions"]:
            for question in plan["questions"]:
                assert not answered & {i["id"] for i in question["ids"]}
                answered |= {i["id"] for i in question["ids"]}
                kinds = resolver.KINDS_OF[question["type"]]
                able = [k["record"] for k in episode.known if k["record"]["kind"] in kinds]
                if not able or rng.random() < 0.3:
                    named = {} if question["name"] else {"name": {"ko": "이름 없는 사람"}}
                    episode.answer(question, {"answer": "new", **named})
                    continue
                record = rng.choice(able)
                states = [s_["stateKey"] for s_ in record.get("states") or []] + [None]
                episode.answer(question, {"answer": "same", "recordKey": record["recordKey"],
                                          "states": {i["id"]: rng.choice(states) for i in question["ids"]}})
            plan = episode.run(glossary, script)
            assert plan["new"] == plan["attached"] == []


# --- rule 1: the same ID -------------------------------------------------------------------------


def test_the_same_glossary_again_holds_everything_and_changes_nothing():
    episode = started(A + [entity("엄마", ("C_MOM", "middle_aged"))])
    before = copy.deepcopy(episode.known)
    plan = episode.run(A + [entity("엄마", ("C_MOM", "middle_aged"))])
    assert plan["attached"] == plan["new"] == plan["questions"] == plan["absent"] == []
    assert len(plan["held"]) == 7 and episode.known == before


def test_the_same_id_holds_when_the_run_leaves_out_the_name_or_the_age():
    for again in ([entity("", ("C_MIRA_PRESENT", "young_adult"))], [entity("미라", "C_MIRA_PRESENT")],
                  [entity("미 라", ("C_MIRA_PRESENT", "young_adult"))]):
        assert ids(started(MIRA).run(again)["held"]) == ["C_MIRA_PRESENT"]


@pytest.mark.parametrize(
    ("again", "why"),
    [
        (entity("세라", ("C_MIRA_PRESENT", "young_adult")), "SAME_ID_OTHER_NAME"),
        (entity("미라", ("C_MIRA_PRESENT", "middle_aged")), "SAME_ID_OTHER_AGE"),
        (item("미라", "C_MIRA_PRESENT"), "SAME_ID_OTHER_TYPE"),
    ],
)
def test_the_same_id_for_something_else_is_asked(again, why):
    """Plan decision D-3."""
    episode = started(MIRA)
    before = copy.deepcopy(episode.known)
    plan = episode.run([again])
    assert asked(plan) == {"C_MIRA_PRESENT": why} and plan["held"] == plan["attached"] == []
    assert episode.known == before
    assert offers(plan, "C_MIRA_PRESENT") == [(episode.keys()[0], "st_1", "same_id")] and plan["absent"] == []


def test_an_id_given_to_someone_new_gets_a_key_of_its_own():
    """The new record is first known by the same ID as the old one was."""
    episode = started(MIRA)
    done = episode.answer(episode.run([entity("세라", ("C_MIRA_PRESENT", "young_adult"))])["questions"][0],
                          {"answer": "new"})
    assert len(episode.keys()) == 2 and episode.who("C_MIRA_PRESENT") == ("세라", "young_adult")
    (made,) = done["records"]
    free = resolver.answer(
        {"name": "세라", "type": "CHARACTER", "role": None, "from": "glossary",
         "ids": [{"id": "C_MIRA_PRESENT", "ageCategory": None}]},
        {"answer": "new"}, [], by=OWNER, at=AT, project_id=PROJECT, taken=[made["recordKey"], episode.keys()[0]])
    assert free["records"][0]["recordKey"] not in episode.keys()


ALIAS = {"text": "그 여자", "by": "model:proposal", "at": AT, "evidence": {
    "episode": "ep1", "paragraph": "P0001", "fingerprint": "0" * 64, "quote": "그 여자가 왔다"}}


def test_an_alias_is_offered_and_confirms_nobody():
    """A model finds aliases, so one neither matches a new ID nor keeps the owner from being asked about a known one."""
    episode = started(MIRA)
    episode.known[0]["record"]["names"]["aliases"] = [ALIAS]
    plan = episode.run([entity("그 여자", ("C_MIRA_PRESENT", "young_adult"))])
    assert asked(plan) == {"C_MIRA_PRESENT": "SAME_ID_OTHER_NAME"}
    plan = episode.run([entity("그여자", ("C_WOMAN", "young_adult"))])
    assert asked(plan) == {"C_WOMAN": "NO_MATCH"}
    assert offers(plan, "C_WOMAN") == [(episode.keys()[0], "st_1", "alias")]


def test_an_id_the_script_uses_is_held_whatever_type_it_was_taken_for():
    episode = started([item("핸드폰", "I_PHONE")])
    plan = episode.run([], script_ids=[{"id": "I_PHONE", "type": "CHARACTER", "name": ""}])
    assert ids(plan["held"]) == ["I_PHONE"] and plan["questions"] == []


def test_two_entries_with_one_id_are_both_asked():
    episode = started(MIRA)
    plan = episode.run([entity("미라", ("C_MIRA_PRESENT", "young_adult")), entity("세라", ("C_MIRA_PRESENT", "teenager"))])
    assert [i["why"] for q in plan["questions"] for i in q["ids"]] == ["ID_TWICE", "ID_TWICE"]
    first = Episode().run([entity("미라", ("C_X", "teenager")), entity("세라", ("C_X", "teenager"), "C_Y")])
    assert first["new"] == [] and asked(first) == {"C_X": "ID_TWICE", "C_Y": "NO_MATCH"}


def test_an_id_two_records_hold_is_asked_and_both_are_offered():
    episode = started(MIRA + [entity("세라", ("C_SERA", "young_adult"))])
    sera = episode.known[1]["record"]["states"][0]["stateKey"]
    episode.known[1]["link"]["ids"].append({"id": "C_MIRA_PRESENT", "stateKey": sera, "from": "glossary", "by": OWNER})
    plan = resolver.resolve(resolver.entries(MIRA), episode.known)
    assert asked(plan) == {"C_MIRA_PRESENT": "ID_CONFLICT"}
    assert offers(plan, "C_MIRA_PRESENT") == [(k, "st_1", "same_id") for k in episode.keys()]


# --- rule 2: the same name and age ---------------------------------------------------------------


def test_a_new_id_with_the_same_name_and_age_is_attached_by_the_resolver():
    episode = started(MIRA)
    plan = episode.run([entity("미 라", ("C_MIRA_NOW", "young_adult"))])
    key = episode.keys()[0]
    assert o(plan["attached"]) == [{"id": "C_MIRA_NOW", "recordKey": key, "stateKey": "st_1", "from": "glossary"}]
    assert o(episode.one("미라")["link"]["ids"][-1]) == {
        "id": "C_MIRA_NOW", "stateKey": "st_1", "from": "glossary", "by": "script:resolver"}


@pytest.mark.parametrize("name", ["미라아", "김미라", "라", "MIRA", "미라씨", "", "미라 (어린 시절)"])
def test_a_name_that_is_not_the_same_is_never_matched(name):
    plan = started(MIRA).run([entity(name, ("C_NEW", "young_adult"))])
    assert asked(plan) == {"C_NEW": "NO_MATCH"} and plan["attached"] == []
    assert offers(plan, "C_NEW") == []


def test_every_doubt_is_a_question():
    key = started(MIRA).keys()[0]
    for glossary, expected in (
        ([entity("미라", "C_NEW")], {"C_NEW": "AGE_UNKNOWN"}),
        ([entity("미라", ("C_NEW", "elderly"))], {"C_NEW": "AGE_NO_STATE"}),
        ([entity("미라", ("C_NEW", "young_adult"), ("C_NEW2", "young_adult"))],
         {"C_NEW": "SEVERAL_IDS", "C_NEW2": "SEVERAL_IDS"}),
        ([entity("미라", ("C_MIRA_CHILD", "pre_teen"), ("C_NEW", "pre_teen"))], {"C_NEW": "SEVERAL_IDS"}),
        ([entity("미라", "C_MIRA_CHILD", ("C_NEW", "pre_teen"))], {"C_NEW": "STATE_TAKEN"}),
        ([entity("미 라", ("C_NEW", "young_adult")), entity("미라", ("C_NEW2", "pre_teen"))],
         {"C_NEW": "SEVERAL_ENTRIES", "C_NEW2": "SEVERAL_ENTRIES"}),
    ):
        episode = started(MIRA)
        before = copy.deepcopy(episode.known)
        plan = episode.run(glossary)
        assert asked(plan) == expected and plan["attached"] == [], glossary
        assert episode.known == before
        assert offers(plan, "C_NEW")[0][0] == key


def test_two_records_or_two_states_of_one_name_and_age_are_asked():
    episode = apart(entity("미라", ("C_A", "teenager")), entity("미라", ("C_X", "elderly")))
    episode.known[1]["record"]["states"][0]["ageCategory"] = "teenager"
    plan = episode.run([entity("미라", ("C_C", "teenager"))])
    assert asked(plan) == {"C_C": "SEVERAL_RECORDS"}
    assert offers(plan, "C_C") == [(k, "st_1", "same_name") for k in episode.keys()]
    episode = started([entity("미라", ("C_SIGHTED", "young_adult"), ("C_BLIND", "young_adult"))])
    plan = episode.run([entity("미라", ("C_C", "young_adult"))])
    assert asked(plan) == {"C_C": "SEVERAL_STATES"}
    assert offers(plan, "C_C") == [(episode.keys()[0], None, "same_name")]


def test_only_an_age_state_is_matched_by_age():
    episode = started([entity("미라", ("C_A", "teenager"))])
    age = episode.known[0]["record"]["states"][0]["stateKey"]
    episode.known[0]["record"]["states"].append({**resolver.age_state("st_x", None, "미라"), "kind": "outfit",
                                                 "modifies": age, "appliesTo": "moments"})
    assert ids(episode.run([entity("미라", ("C_B", "teenager"))])["attached"]) == ["C_B"]


def test_an_entry_split_over_two_records_is_asked():
    episode = started([entity("미라", ("C_A", "teenager")), entity("세라", ("C_S", "pre_teen"))])
    plan = episode.run([entity("세라", "C_A", ("C_NEW", "pre_teen"))])
    assert asked(plan) == {"C_A": "SAME_ID_OTHER_NAME"}  # the name is what contradicts
    assert ids(plan["attached"]) == ["C_NEW"]
    episode.known[0]["record"]["names"]["display"]["en"] = "Sera"
    plan = resolver.resolve(resolver.entries([entity("Sera", ("C_A", "teenager"), ("C_N2", "pre_teen"))]), episode.known)
    assert ids(plan["held"]) == ["C_A"] and asked(plan) == {"C_N2": "AGE_NO_STATE"}


def test_a_name_that_only_says_what_someone_is_is_asked():
    episode = started([entity("엄마", ("C_MOM", "middle_aged"))])
    assert ids(episode.run([entity("엄마", ("C_MOM", "middle_aged"))])["held"]) == ["C_MOM"]  # by its ID, yes
    plan = episode.run([entity("엄마", ("C_MOTHER", "middle_aged"))])
    assert asked(plan) == {"C_MOTHER": "GENERIC_NAME"}
    assert offers(plan, "C_MOTHER") == [(episode.keys()[0], "st_1", "same_name")]
    assert ids(started([item("아이", "I_A")]).run([item("아이", "I_B")])["attached"]) == ["I_B"]  # a word for people only


def test_a_prop_is_matched_by_its_name_alone_and_all_its_ids_are_one_prop():
    episode = started([item("검", "I_SWORD")])
    plan = episode.run([item("검", "I_BLADE", "I_BLADE_BROKEN")])
    assert ids(plan["attached"]) == ["I_BLADE", "I_BLADE_BROKEN"]
    plan = episode.run([item("검", "I_BLADE", "I_BLADE_2"), item(" 검", "I_OTHER")])
    assert asked(plan) == {"I_BLADE_2": "SEVERAL_ENTRIES", "I_OTHER": "SEVERAL_ENTRIES"}
    assert ids(episode.run([item("검", "I_BLADE", "I_BLADE_2")])["attached"]) == ["I_BLADE_2"]
    assert ids(episode.run([item("검", "I_BLADE_3", "I_BLADE")])["attached"]) == ["I_BLADE_3"]


def test_a_person_and_a_prop_of_one_name_are_never_one():
    episode = started(MIRA)
    plan = episode.run([item("미라", "I_MIRA")])
    assert plan["attached"] == [] and [e["name"] for e in plan["new"]] == ["미라"]  # the first prop: nothing to ask
    plan = episode.run([item("거울", "I_MIRROR")])
    assert asked(plan) == {"I_MIRROR": "NO_MATCH"}


def test_a_life_stage_and_a_role_are_a_persons():
    episode = started([entity("거울", ("I_MIRROR", "teenager"), type_="ITEM", role="main")])
    assert "role" not in episode.known[0]["record"]
    assert ids(episode.run([entity("거울", ("I_GLASS", "elderly"), type_="ITEM")])["attached"]) == ["I_GLASS"]
    plan = episode.run([entity("손거울", ("I_HAND", "elderly"), type_="ITEM")], offered=[])
    assert asked(plan) == {"I_HAND": "NO_MATCH"} and plan["questions"][0]["ids"][0]["ageCategory"] is None


def test_a_prop_another_entry_of_the_run_already_is_is_asked():
    episode = started([item("거울", "I_MIRROR")])
    question = episode.run([item("손거울", "I_HAND")])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"I_HAND": None}})
    plan = episode.run([item("거울", "I_MIRROR", "I_MIRROR_2"), item("손거울", "I_HAND_2", "I_HAND_3")])
    assert ids(plan["held"]) == ["I_MIRROR"] and ids(plan["attached"]) == ["I_MIRROR_2"]
    assert asked(plan) == {"I_HAND_2": "STATE_TAKEN", "I_HAND_3": "STATE_TAKEN"}


def test_a_record_with_a_name_of_no_letters_is_matched_by_nothing():
    episode = Episode()
    first = episode.run([entity("·", ("C_A", "teenager")), item("·", "I_A")])
    assert asked(first) == {"C_A": "NAME_UNKNOWN", "I_A": "NAME_UNKNOWN"}
    for question in first["questions"]:
        episode.answer(question, {"answer": "new", "name": {"ko": "·"}})
    episode.answers = []
    plan = episode.run([entity("", ("C_B", "teenager")), item("", "I_B"), entity("·", ("C_C", "teenager"))])
    assert asked(plan) == {"C_B": "NO_MATCH", "I_B": "NO_MATCH", "C_C": "NO_MATCH"}
    assert all(i["candidates"] == [] for q in plan["questions"] for i in q["ids"])
    for k in episode.known:
        k["record"]["names"] = {"display": {"ko": "미라"}, "aliases": [{**ALIAS, "text": "·", "evidence": {
            **ALIAS["evidence"], "quote": "·"}}]}
    plan = episode.run([entity("", ("C_B", "teenager"))])
    assert offers(plan, "C_B") == []


def test_an_id_of_unknown_age_is_never_offered_a_state_of_unknown_age():
    episode = started([entity("미라", "C_A")])
    plan = episode.run([entity("미 라", "C_B")])
    assert asked(plan) == {"C_B": "AGE_UNKNOWN"} and offers(plan, "C_B") == [(episode.keys()[0], None, "same_name")]


def test_a_place_that_carries_a_persons_id_is_still_a_place():
    episode = started(MIRA)
    plan = episode.run([entity("방", "C_MIRA_PRESENT", type_="LOCATION")])
    assert plan["skipped"] == [{"id": "C_MIRA_PRESENT", "type": "LOCATION"}] and plan["held"] == []
    assert plan["absent"] == []


@pytest.mark.parametrize("kind", ["creature", "placeholder"])
def test_a_creature_and_a_placeholder_are_matched_like_a_person(kind):
    episode = started(MIRA)
    episode.known[0]["record"]["kind"] = kind
    assert ids(episode.run([entity("미라", ("C_NOW", "young_adult"))])["attached"]) == ["C_NOW"]


@pytest.mark.parametrize("kind", ["group", "narrator"])
def test_a_group_and_a_narrator_are_never_matched_to_a_glossary_entry(kind):
    record = records.new_record(kind, "key_1", {"ko": "역 승객들"})
    link = {**records.new_link("key_1"), "ids": [{"id": "G_1", "stateKey": None, "from": "step3", "by": OWNER}]}
    known = [{"record": record, "link": link}]
    plan = resolver.resolve(resolver.entries([entity("역 승객들", ("C_X", "young_adult"))]), known)
    assert [e["name"] for e in plan["new"]] == ["역 승객들"] and plan["questions"] == plan["attached"] == []
    assert plan["absent"] == []  # a glossary does not list what Step 3 made
    plan = resolver.resolve(resolver.entries([], [{"id": "G_1", "type": "CHARACTER", "name": ""}]), known)
    assert ids(plan["held"]) == ["G_1"]


def test_an_id_only_the_script_uses_is_never_matched_by_name():
    """C-03: ``E_NEW_SANGJE``, named by call 01 and in no glossary."""
    script = [{"id": "E_NEW_SANGJE", "type": "CHARACTER", "name": "미라"}]
    plan = started(MIRA).run(MIRA, script_ids=script)
    assert asked(plan) == {"E_NEW_SANGJE": "NO_MATCH"} and len(plan["held"]) == 2
    assert offers(plan, "E_NEW_SANGJE") == [(started(MIRA).keys()[0], None, "same_name")]
    assert [e["from"] for e in Episode().run([], script_ids=script)["new"]] == ["script"]


def test_places_and_unknown_types_are_listed_and_not_resolved():
    """Plan decision D-2. Two places of one name, and a type the glossary does not have."""
    plan = started(MIRA).run([entity("방", "L_ROOM", type_="LOCATION"), entity("?", "X_1", type_="MOOD"),
                              entity("?", "X_2", type_="")])
    assert plan["skipped"] == [{"id": "L_ROOM", "type": "LOCATION"}, {"id": "X_1", "type": "MOOD"},
                               {"id": "X_2", "type": ""}]
    assert plan["questions"] == plan["new"] == []


# --- the series ----------------------------------------------------------------------------------


def series_record(name="미라", key="chr_series", ids_=("C_MIRA_PRESENT",), aliases=()):
    record = records.new_record("person", key, {"ko": name})
    record["names"]["aliases"] = list(aliases)
    record["states"] = [resolver.age_state("st_1", "young_adult", name)]
    return {"record": record, "ids": list(ids_)}


def test_a_record_of_the_series_is_only_ever_offered():
    """Section 5.12: across episodes nothing is assumed, not even for the same ID, name and age."""
    for offered in (series_record(), series_record(ids_=()), series_record(name="다른 이름"),
                    series_record(name="미 라", ids_=()),
                    series_record(name="다른 이름", ids_=(), aliases=[{**ALIAS, "text": "미라", "evidence": {
                        **ALIAS["evidence"], "quote": "미라가"}}])):
        plan = Episode().run([entity("미라", ("C_MIRA_PRESENT", "young_adult"))], offered=[offered])
        assert asked(plan) == {"C_MIRA_PRESENT": "FROM_SERIES"} and plan["new"] == plan["attached"] == []
        assert offers(plan, "C_MIRA_PRESENT") == [("chr_series", "st_1", "from_series")]
    plan = Episode().run([entity("미라", ("C_X", "young_adult"))], offered=[series_record(name="세라")])
    assert [e["name"] for e in plan["new"]] == ["미라"] and plan["questions"] == []
    plan = Episode().run([item("미라", "C_MIRA_PRESENT")], offered=[series_record()])
    assert len(plan["new"]) == 1
    plan = Episode().run([entity("", "C_X")], offered=[series_record(name="세라", ids_=())])
    assert asked(plan) == {"C_X": "NAME_UNKNOWN"} and offers(plan, "C_X") == []


def test_this_episodes_own_record_comes_before_the_series():
    plan = started(MIRA).run([entity("미라", ("C_NOW", "young_adult"))], offered=[series_record()])
    assert ids(plan["attached"]) == ["C_NOW"] and plan["questions"] == []


def test_taking_the_series_record_links_this_episode_to_it_and_confirms_nothing():
    episode, offered = Episode(), [series_record()]
    plan = episode.run([entity("미라", ("C_MIRA_PRESENT", "young_adult"))], offered=offered)
    done = episode.answer(plan["questions"][0], {
        "answer": "same", "recordKey": "chr_series", "states": {"C_MIRA_PRESENT": "st_1"}}, offered=offered)
    assert done["records"] == [] and done["links"][0]["seriesRecord"] is None
    assert ids(episode.run([entity("미라", ("C_MIRA_PRESENT", "young_adult"))], offered=[])["held"]) == ["C_MIRA_PRESENT"]


def test_a_confirmation_the_link_has_is_left_alone_by_an_answer():
    episode = Episode()
    confirmed = {"confirmedVersion": 2, "by": OWNER, "at": AT}
    known = [{"record": series_record()["record"], "link": {
        **records.new_link("chr_series"), "seriesRecord": confirmed,
        "ids": [{"id": "C_MIRA_PRESENT", "stateKey": "st_1", "from": "glossary", "by": OWNER}]}}]
    plan = resolver.resolve(resolver.entries([entity("미라", ("C_OLD", "elderly"))]), known)
    done = resolver.answer(plan["questions"][0], {"answer": "same", "recordKey": "chr_series", "states": {"C_OLD": "st_1"}},
                           known, by=OWNER, at=AT, project_id=episode.project)
    assert done["links"][0]["seriesRecord"] == confirmed
    for given in ({"series_keys": ["chr_series"], "known": known}, {"offered": [series_record()], "known": []}):
        assert code(resolver.answer, plan["questions"][0], {"answer": "same", "recordKey": "chr_series",
                    "states": {"C_OLD": None}}, given.pop("known"), by=OWNER, at=AT, project_id=PROJECT, **given) == (
                    "SERIES_STATE")  # what an episode may change in a series record is M14


def test_a_record_the_owner_refused_stays_refused_when_the_series_offers_another():
    episode = started(MIRA)
    old = [entity("미라", ("C_OLD", "elderly"))]
    episode.answer(episode.run(old)["questions"][0], {"answer": "not_same", "recordKey": episode.keys()[0]})
    plan = episode.run(old, offered=[series_record()])
    assert asked(plan) == {"C_OLD": "DECLINED"} and offers(plan, "C_OLD") == [("chr_series", None, "from_series")]


# --- the owner's answers -------------------------------------------------------------------------


def test_same_attaches_the_id_by_the_owner_and_is_not_asked_again_under_another_id():
    episode = started(MIRA)
    girl = [entity("소녀 미라", ("C_GIRL", "pre_teen"))]
    question = episode.run(girl)["questions"][0]
    key = episode.keys()[0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"C_GIRL": "st_2"}})
    assert o(episode.known[0]["link"]["ids"][-1]) == {"id": "C_GIRL", "stateKey": "st_2", "from": "glossary", "by": OWNER}
    assert o(episode.answers) == [{"id": "C_GIRL", "name": "소녀 미라", "type": "CHARACTER", "ageCategory": "pre_teen",
                                "answer": "same", "recordKey": key, "stateKey": "st_2", "by": OWNER, "at": AT}]
    assert ids(episode.run(girl)["held"]) == ["C_GIRL"]
    plan = episode.run([entity("소녀  미라", ("C_GIRL_2", "pre_teen"))])
    assert ids(plan["attached"]) == ["C_GIRL_2"] and episode.who("C_GIRL_2") == ("미라", "pre_teen")
    plan = episode.run([entity("소녀 미라", ("C_GIRL_2", "pre_teen"))])  # attached on that answer, so held on it too
    assert ids(plan["held"]) == ["C_GIRL_2"] and plan["questions"] == []
    assert asked(episode.run([entity("소녀 미라", ("C_GIRL_2", "elderly"))])) == {"C_GIRL_2": "SAME_ID_OTHER_NAME"}
    assert asked(episode.run([entity("소녀 미라", ("C_MIRA_PRESENT", "pre_teen"))])) == {
        "C_MIRA_PRESENT": "SAME_ID_OTHER_NAME"}  # the answer was about another state
    assert asked(episode.run([entity("소녀 미라", ("C_GIRL_3", "teenager"))])) == {"C_GIRL_3": "NO_MATCH"}


def test_an_answer_about_a_generic_name_settles_the_id_and_not_the_name():
    episode = started(MIRA)
    question = episode.run([entity("여자", ("C_WOMAN", "young_adult"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_WOMAN": "st_1"}})
    assert ids(episode.run([entity("여자", ("C_WOMAN", "young_adult"))])["held"]) == ["C_WOMAN"]
    plan = episode.run([entity("여자", ("C_WOMAN_2", "young_adult"))])
    assert asked(plan) == {"C_WOMAN_2": "GENERIC_NAME"}
    assert offers(plan, "C_WOMAN_2") == [(episode.keys()[0], "st_1", "answered")]


def test_new_makes_a_record_once_and_the_next_run_knows_it():
    episode = started(MIRA)
    sera = [entity("세라", ("C_SERA", "teenager"), ("C_SERA_CHILD", "pre_teen"), role="supporting")]
    done = episode.answer(episode.run(sera)["questions"][0], {"answer": "new"})
    assert len(done["records"]) == 1 and done["states"] == []
    assert [a["answer"] for a in done["answers"]] == ["new", "new"]
    assert all(e["by"] == OWNER for e in done["links"][0]["ids"])
    assert episode.who("C_SERA_CHILD") == ("세라", "pre_teen")
    assert episode.one("세라")["record"]["role"] == {"value": "supporting", "origin": "glossary"}
    assert ids(episode.run(sera)["held"]) == ["C_SERA", "C_SERA_CHILD"]
    assert ids(episode.run([entity("세라", ("C_S2", "teenager"))])["attached"]) == ["C_S2"]


def test_a_second_person_of_one_name_is_kept_apart_from_then_on():
    episode = started(MIRA)
    question = episode.run([entity("미라", ("C_OTHER", "elderly"))])["questions"][0]
    episode.answer(question, {"answer": "new"})
    assert len(episode.known) == 2
    assert ids(episode.run([entity("미라", ("C_OTHER", "elderly"))])["held"]) == ["C_OTHER"]
    assert asked(episode.run([entity("미라", ("C_NEW", "pre_teen"))])) == {"C_NEW": "SEVERAL_RECORDS"}


def test_a_new_state_is_made_only_when_the_owner_says_so():
    episode = started(MIRA)
    question = episode.run([entity("미라", ("C_OLD", "elderly"))])["questions"][0]
    key = episode.keys()[0]
    done = episode.answer(question, {"answer": "same", "recordKey": key, "states": {"C_OLD": None}})
    assert o(done["states"]) == [{"recordKey": key, "state": {
        "stateKey": "st_3", "kind": "age", "label": {"en": "elderly"}, "ageCategory": "elderly", "modifies": None,
        "appearance": {}, "appliesTo": "ids", "sheet": None}}]
    assert o(done["answers"][0]["stateKey"]) == "st_3" and episode.who("C_OLD") == ("미라", "elderly")
    assert ids(episode.run([entity("미라", ("C_OLD_2", "elderly"))])["attached"]) == ["C_OLD_2"]


def test_two_new_states_in_one_answer_get_two_keys():
    episode = started(MIRA)
    question = episode.run([entity("미라", ("C_OLD", "elderly"), "C_SOMETIME")])["questions"][0]
    done = episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0],
                                     "states": {"C_OLD": None, "C_SOMETIME": None}})
    assert [o(s["state"]["stateKey"]) for s in done["states"]] == ["st_3", "st_4"]
    assert done["states"][1]["state"]["label"] == {"ko": "미라"}


def test_a_new_state_of_an_entry_with_no_name_is_called_by_its_id():
    episode = started(MIRA)
    question = episode.run([], script_ids=[{"id": "E_1", "type": "CHARACTER", "name": ""}])["questions"][0]
    done = episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"E_1": None}})
    assert done["states"][0]["state"]["label"] == {"ko": "E_1"}


def test_an_id_matched_on_an_answer_is_asked_once_when_that_answer_is_changed():
    episode = started(MIRA)
    mira = episode.keys()[0]
    question = episode.run([entity("소녀 미라", ("C_GIRL", "pre_teen"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": mira, "states": {"C_GIRL": "st_2"}})
    later = [entity("소녀 미라", ("C_GIRL_2", "pre_teen"))]
    assert ids(episode.run(later)["attached"]) == ["C_GIRL_2"] and ids(episode.run(later)["held"]) == ["C_GIRL_2"]
    episode.answer(question, {"answer": "new"})
    plan = episode.run(later)
    assert asked(plan) == {"C_GIRL_2": "SAME_ID_OTHER_NAME"}
    assert [c[0] for c in offers(plan, "C_GIRL_2")] == [mira, episode.keys()[1]]
    episode.answer(plan["questions"][0], {"answer": "same", "recordKey": mira, "states": {"C_GIRL_2": "st_2"}})
    assert ids(episode.run(later)["held"]) == ["C_GIRL_2"]


def test_not_same_is_kept_and_keeps_the_name_from_being_matched():
    """Not offered again for that ID. Another ID of the name and age may be that record, so it is asked, and offered."""
    episode = started([entity("미라", ("C_A", "teenager"))])
    woman = [entity("여인", ("C_W", "young_adult"))]
    key = episode.keys()[0]
    question = episode.run([entity("미라", ("C_B", "elderly"))])["questions"][0]
    before = copy.deepcopy(episode.known)
    done = episode.answer(question, {"answer": "not_same", "recordKey": key})
    assert done["links"] == done["records"] == done["states"] == [] and episode.known == before
    assert done["answers"][0]["stateKey"] is None
    for name, script_id, left in (("미라", "C_B", []), ("미라", "C_B2", [(key, None, "same_name")]),
                                  ("미 라", "C_B2", [(key, None, "same_name")])):
        plan = episode.run([entity(name, (script_id, "elderly"))])
        assert asked(plan) == {script_id: "DECLINED"} and offers(plan, script_id) == left
    assert ids(episode.run([entity("미라", ("C_C", "teenager"))])["attached"]) == ["C_C"]  # about that age only
    assert asked(episode.run(woman)) == {"C_W": "NO_MATCH"}


def test_not_same_about_an_id_with_no_name_is_about_that_id_only():
    episode = started(MIRA)
    key = episode.keys()[0]
    plan = resolver.resolve(resolver.entries([], [{"id": "E_1", "type": "CHARACTER", "name": ""}]), episode.known,
                            offered=[series_record(ids_=("E_1", "E_2"))])
    episode.answers += resolver.answer(plan["questions"][0], {"answer": "not_same", "recordKey": "chr_series"},
                                       episode.known, by=OWNER, at=AT, project_id=PROJECT,
                                       offered=[series_record()])["answers"]
    for script_id, left in (("E_1", []), ("E_2", [("chr_series", None, "from_series")])):
        plan = resolver.resolve(resolver.entries([], [{"id": script_id, "type": "CHARACTER", "name": ""}]),
                                episode.known, offered=[series_record(ids_=("E_1", "E_2"))], answers=episode.answers)
        assert offers(plan, script_id) == left, key


def test_the_owner_can_change_their_mind():
    episode = started([entity("미라", ("C_A", "teenager"))])
    key = episode.keys()[0]
    old = [entity("미라", ("C_B", "elderly"))]
    question = episode.run(old)["questions"][0]
    episode.answer(question, {"answer": "not_same", "recordKey": key})
    episode.answer(episode.run(old)["questions"][0], {"answer": "same", "recordKey": key, "states": {"C_B": None}})
    assert ids(episode.run(old)["held"]) == ["C_B"]
    assert ids(episode.run([entity("미라", ("C_B2", "elderly"))])["attached"]) == ["C_B2"]
    # and back: the ID goes to a new person, and the old answer about it no longer counts for the name
    again = {"name": "미라", "type": "CHARACTER", "role": None, "from": "glossary",
             "ids": [{"id": i, "ageCategory": "elderly", "why": "", "candidates": []} for i in ("C_B", "C_B2")]}
    episode.answer(again, {"answer": "new"})
    other = episode.keys()[1]
    assert episode.who("C_B") == ("미라", "elderly") and len(episode.known) == 2
    plan = episode.run([entity("미라", ("C_B3", "elderly"))])  # two records have an elderly 미라 now
    assert asked(plan) == {"C_B3": "SEVERAL_RECORDS"}
    assert [c[0] for c in offers(plan, "C_B3")] == [other, key]


def test_an_id_the_owner_moves_is_taken_from_the_record_that_held_it():
    """Section 5.10: an earlier run that merged two people is corrected by moving the ID."""
    episode = started(MIRA)
    question = episode.run([entity("꿈속의 아이", ("C_MIRA_CHILD", "pre_teen"))])["questions"][0]
    done = episode.answer(question, {"answer": "new"})
    assert len(done["links"]) == 2 and len(episode.known) == 2
    assert [e["id"] for e in episode.one("미라")["link"]["ids"]] == ["C_MIRA_PRESENT"]
    assert len(episode.one("미라")["record"]["states"]) == 2  # the state, and its sheet, stay
    assert episode.who("C_MIRA_CHILD") == ("꿈속의 아이", "pre_teen")
    assert ids(episode.run([entity("꿈속의 아이", ("C_MIRA_CHILD", "pre_teen"))])["held"]) == ["C_MIRA_CHILD"]


def test_an_id_the_owner_moves_to_a_record_that_exists_is_taken_from_the_other():
    episode = started(MIRA + [entity("세라", ("C_SERA", "pre_teen"))])
    mira, sera = episode.keys()
    question = episode.run([entity("세라", ("C_MIRA_CHILD", "pre_teen"))])["questions"][0]
    assert asked({"questions": [question]}) == {"C_MIRA_CHILD": "SAME_ID_OTHER_NAME"}
    done = episode.answer(question, {"answer": "same", "recordKey": sera, "states": {"C_MIRA_CHILD": "st_1"}})
    assert sorted(link["recordKey"] for link in done["links"]) == sorted([mira, sera])
    assert episode.who("C_MIRA_CHILD") == ("세라", "pre_teen")


def test_refusing_one_record_does_not_undo_an_answer_about_another():
    episode = started(MIRA + [entity("세라", ("C_SERA", "pre_teen"))])
    mira, sera = episode.keys()
    girl = [entity("그 소녀", ("C_G", "pre_teen"))]
    question = episode.run(girl)["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": mira, "states": {"C_G": "st_2"}})
    episode.answer(question, {"answer": "not_same", "recordKey": sera})
    assert ids(episode.run(girl)["held"]) == ["C_G"]
    assert [a["recordKey"] for a in episode.run([entity("그 소녀", ("C_G2", "pre_teen"))])["attached"]] == [mira]


def test_the_same_id_under_another_name_is_asked_once():
    episode = started(MIRA)
    again = [entity("미라 공주", ("C_MIRA_PRESENT", "young_adult"))]
    episode.answer(episode.run(again)["questions"][0], {
        "answer": "same", "recordKey": episode.keys()[0], "states": {"C_MIRA_PRESENT": "st_1"}})
    assert ids(episode.run(again)["held"]) == ["C_MIRA_PRESENT"]
    assert len(episode.known[0]["link"]["ids"]) == 2  # still once in the link
    assert asked(episode.run([entity("세라", ("C_MIRA_PRESENT", "young_adult"))])) == {
        "C_MIRA_PRESENT": "SAME_ID_OTHER_NAME"}
    other_age = [entity("미라", ("C_MIRA_PRESENT", "elderly"))]
    episode.answer(episode.run(other_age)["questions"][0], {
        "answer": "same", "recordKey": episode.keys()[0], "states": {"C_MIRA_PRESENT": "st_1"}})
    assert ids(episode.run(other_age)["held"]) == ["C_MIRA_PRESENT"]
    assert ids(episode.run(again)["held"]) == ["C_MIRA_PRESENT"]  # and the first answer still counts
    plan = episode.run([entity("세라", ("C_MIRA_PRESENT", "young_adult"))])
    assert offers(plan, "C_MIRA_PRESENT") == [(episode.keys()[0], "st_1", "same_id")]


def test_every_answer_about_an_id_with_no_name_counts():
    episode = started(MIRA)
    runs = [[entity("", ("C_MIRA_PRESENT", age))] for age in ("elderly", "teenager")]
    for again in runs:
        episode.answer(episode.run(again)["questions"][0], {
            "answer": "same", "recordKey": episode.keys()[0], "states": {"C_MIRA_PRESENT": "st_1"}})
    for again in runs:
        assert ids(episode.run(again)["held"]) == ["C_MIRA_PRESENT"]


def test_an_id_two_entries_carry_is_held_for_the_one_the_owner_settled():
    episode = started(MIRA)
    both = [entity("미라", ("C_MIRA_PRESENT", "young_adult")), entity("세라", ("C_MIRA_PRESENT", "teenager"))]
    question = episode.run(both)["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_MIRA_PRESENT": "st_1"}})
    both[0]["name"] = "미 라"
    plan = episode.run(both)
    assert ids(plan["held"]) == ["C_MIRA_PRESENT"]
    assert [(q["name"], i["why"]) for q in plan["questions"] for i in q["ids"]] == [("세라", "ID_TWICE")]


def test_an_answer_counts_only_while_its_record_and_state_are_this_episodes():
    episode = started(MIRA)
    question = episode.run([entity("소녀 미라", ("C_GIRL", "pre_teen"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_GIRL": "st_2"}})
    later = resolver.entries([entity("소녀 미라", ("C_GIRL_2", "pre_teen"))])
    assert len(resolver.resolve(later, episode.known, answers=episode.answers)["attached"]) == 1
    without = copy.deepcopy(episode.known)
    without[0]["record"]["states"] = without[0]["record"]["states"][:1]
    for known in (without, [{**episode.known[0], "record": {**episode.known[0]["record"], "recordKey": "chr_z"}}]):
        plan = resolver.resolve(later, known, answers=episode.answers)
        assert asked(plan) == {"C_GIRL_2": "NO_MATCH"} and offers(plan, "C_GIRL_2") == []
    prop = {"record": {**records.new_record("prop", episode.keys()[0], {"ko": "x"})}, "link": episode.known[0]["link"]}
    assert len(resolver.resolve(later, [prop], answers=episode.answers)["new"]) == 1


def test_two_answers_that_disagree_about_a_name_are_asked():
    episode = started(MIRA + [entity("세라", ("C_SERA", "pre_teen"))])
    mira, sera = episode.keys()
    for script_id, key, state_ in (("C_G1", mira, "st_2"), ("C_G2", sera, "st_1")):
        question = next(q for q in resolver.resolve(resolver.entries([entity("그 소녀", (script_id, "pre_teen"))]),
                                                    episode.known)["questions"])
        episode.answer(question, {"answer": "same", "recordKey": key, "states": {script_id: state_}})
    plan = episode.run([entity("그 소녀", ("C_G3", "pre_teen"))])
    assert asked(plan) == {"C_G3": "SEVERAL_RECORDS"}
    assert offers(plan, "C_G3") == [(mira, "st_2", "answered"), (sera, "st_1", "answered")]


def test_two_entries_the_answers_lead_to_one_state_are_both_asked():
    episode = started(MIRA)
    for name in ("소녀 하나", "소녀 둘"):
        question = episode.run([entity(name, ("C_" + name[-1], "pre_teen"))])["questions"][0]
        episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0],
                                  "states": {question["ids"][0]["id"]: "st_2"}})
    plan = episode.run([entity("소녀 하나", ("C_N1", "pre_teen")), entity("소녀 둘", ("C_N2", "pre_teen"))])
    assert asked(plan) == {"C_N1": "SEVERAL_ENTRIES", "C_N2": "SEVERAL_ENTRIES"}


def test_one_entry_the_answers_pull_to_two_records_is_asked():
    episode = started(MIRA + [entity("세라", ("C_SERA", "teenager"))])
    mira, sera = episode.keys()
    for script_id, age, key, state_ in (("C_G1", "pre_teen", mira, "st_2"), ("C_G2", "teenager", sera, "st_1")):
        question = resolver.resolve(resolver.entries([entity("그 소녀", (script_id, age))]), episode.known)["questions"][0]
        episode.answer(question, {"answer": "same", "recordKey": key, "states": {script_id: state_}})
    plan = episode.run([entity("그 소녀", ("C_N1", "pre_teen"), ("C_N2", "teenager"))])
    assert asked(plan) == {"C_N1": "SIBLING_ELSEWHERE", "C_N2": "SIBLING_ELSEWHERE"}
    plan = episode.run([entity("그 소녀", ("C_G1", "pre_teen"), ("C_N2", "teenager"))])
    assert asked(plan) == {"C_N2": "SIBLING_ELSEWHERE"} and ids(plan["held"]) == ["C_G1"]
    assert offers(plan, "C_N2") == [(sera, "st_1", "answered"), (mira, None, "same_entry")]


def test_a_question_offers_the_record_the_rest_of_its_entry_is():
    episode = started(MIRA)
    plan = episode.run([entity("", "C_MIRA_PRESENT", ("C_NEW", "pre_teen"))])
    assert offers(plan, "C_NEW") == [(episode.keys()[0], "st_2", "same_entry")]
    question = episode.run([entity("그 소녀", ("C_G1", "pre_teen"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_G1": "st_2"}})
    plan = episode.run([entity("그 소녀", ("C_G2", "pre_teen"), ("C_G3", "young_adult"))])
    assert ids(plan["attached"]) == ["C_G2"] and asked(plan) == {"C_G3": "NO_MATCH"}
    assert offers(plan, "C_G3") == [(episode.keys()[0], "st_1", "same_entry")]


@pytest.mark.parametrize("by", ["model:x", "script:resolver", "read:x", "u1", None])
def test_only_the_owner_answers(by):
    episode = started(MIRA)
    question = episode.run([entity("세라", ("C_S", "teenager"))])["questions"][0]
    assert code(resolver.answer, question, {"answer": "new"}, episode.known, by=by, at=AT, project_id=PROJECT) == (
        "ANSWER_BY_PERSON")


def test_an_answer_that_does_not_fit_its_question_is_refused():
    episode = started(MIRA + [item("거울", "I_MIRROR")])
    mira, mirror = episode.keys()
    question = episode.run(MIRA + [entity("미라", ("C_OLD", "elderly"))])["questions"][0]

    def refuse(reply, at=AT):
        before = copy.deepcopy((question, episode.known))
        found = code(resolver.answer, question, reply, episode.known, by=OWNER, at=at, project_id=PROJECT)
        assert (question, episode.known) == before
        return found

    assert refuse({"answer": "new"}, at=" ") == "AT"
    for reply in (None, "new", {}, {"answer": "maybe"}, {"answer": "new", "recordKey": mira}, {"answer": "same"},
                  {"answer": "not_same"}, {"answer": ["new"]}, {"answer": "same", "recordKey": mira},
                  {"answer": "same", "recordKey": mira, "states": {"C_OLD": "st_1"}, "ids": ["C_OLD"]},
                  {"answer": "not_same", "recordKey": mira, "name": {"ko": "a"}}):
        assert refuse(reply) == "ANSWER"
    for key in ("chr_nobody", mirror, None, 3, [mira]):
        assert refuse({"answer": "not_same", "recordKey": key}) == "RECORD_UNKNOWN"
        assert refuse({"answer": "same", "recordKey": key, "states": {"C_OLD": "st_1"}}) == "RECORD_UNKNOWN"
    for states in (None, {}, {"C_X": "st_1"}, {"C_OLD": "st_1", "C_X": "st_1"}, ["C_OLD"], {3: "st_1"}):
        assert refuse({"answer": "same", "recordKey": mira, "states": states}) == "IDS"
    for named in (None, [], ["C_X"], ["C_OLD", "C_X"], ["C_OLD", "C_OLD"], "C_OLD", [3], {"C_OLD": 1}):
        assert refuse({"answer": "new", "ids": named}) == "IDS"
        assert refuse({"answer": "not_same", "recordKey": mira, "ids": named}) == "IDS"
    for states in ({"C_OLD": "st_9"}, {"C_OLD": ""}, {"C_OLD": ["st_1"]}):
        assert refuse({"answer": "same", "recordKey": mira, "states": states}) == "STATES"
    for name in (None, {}, "미라", {"ko": " "}):
        assert refuse({"answer": "new", "name": name}) == "NAME"


def test_a_prop_has_no_state_in_an_answer():
    episode = started([item("거울", "I_MIRROR")])
    question = episode.run([item("손거울", "I_HAND")])["questions"][0]
    key = episode.keys()[0]
    assert code(resolver.answer, question, {"answer": "same", "recordKey": key, "states": {"I_HAND": "st_1"}},
                episode.known, by=OWNER, at=AT, project_id=PROJECT) == "STATES"
    done = episode.answer(question, {"answer": "same", "recordKey": key, "states": {"I_HAND": None}})
    assert done["states"] == [] and done["answers"][0]["stateKey"] is None
    assert ids(episode.run([item("손거울", "I_HAND_2")])["attached"]) == ["I_HAND_2"]


def test_answering_touches_nothing_it_was_given():
    episode = started(MIRA)
    question = episode.run([entity("꿈속의 아이", ("C_MIRA_CHILD", "pre_teen"))])["questions"][0]
    offered = [series_record()]
    before = copy.deepcopy((question, episode.known, offered))
    for reply in ({"answer": "new"}, {"answer": "not_same", "recordKey": "chr_series"},
                  {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_MIRA_CHILD": None}},
                  {"answer": "same", "recordKey": "chr_series", "states": {"C_MIRA_CHILD": "st_1"}}):
        done = resolver.answer(question, reply, episode.known, by=OWNER, at=AT, project_id=PROJECT, offered=offered)
        for link in done["links"]:
            link["stateMoments"]["x"] = []
            link["ids"].append("x")
            for entry in link["ids"][:-1]:
                entry["id"] = "x"
        for record in done["records"]:
            record["names"]["display"]["ko"] = "x"
    plan = resolver.resolve(resolver.entries(MIRA + [entity("세라", "C_S")]), episode.known, offered=offered)
    for q in plan["questions"]:
        q["ids"][0]["candidates"].append("x")
    run = resolver.entries([entity("세라", ("C_S", "teenager"))])
    kept = copy.deepcopy(run)
    resolver.resolve(run, [])["new"][0]["ids"].append("x")
    assert (question, episode.known, offered) == before and run == kept


# --- findings of the independent review of 2026-11-25 ---------------------------------------------


@pytest.mark.parametrize("first", ["new", "not_same"])
def test_f1_an_answer_about_one_person_never_merges_another_of_the_same_name(first):
    episode = started([entity("나린", ("X1", "young_adult"))])
    n1 = episode.keys()[0]
    both = [entity("나린", ("X1", "young_adult")), entity("나린", ("X2", "young_adult"))]
    question = episode.run(both)["questions"][0]
    if first == "not_same":
        episode.answer(question, {"answer": "not_same", "recordKey": n1})
    episode.answer(question, {"answer": "new"})
    plan = episode.run([entity("나린", ("X3", "young_adult"))])
    assert asked(plan) == {"X3": "SEVERAL_RECORDS"} and plan["attached"] == []
    assert sorted(c[0] for c in offers(plan, "X3")) == sorted(episode.keys())


def test_f1_the_same_for_props_and_for_a_record_of_another_name():
    episode = started([item("편지", "I1")])
    question = episode.run([item("편지", "I1"), item("편지", "I2")])["questions"][0]
    episode.answer(question, {"answer": "new"})
    assert asked(episode.run([item("편지", "I3")])) == {"I3": "SEVERAL_RECORDS"}
    episode = started([entity("나린", ("X1", "young_adult")), entity("세라", ("S1", "young_adult"))])
    question = episode.run([entity("나린", ("X1", "young_adult")), entity("나린", ("X2", "young_adult"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[1], "states": {"X2": "st_1"}})
    assert asked(episode.run([entity("나린", ("X3", "young_adult"))])) == {"X3": "SEVERAL_RECORDS"}
    assert ids(episode.run([entity("나린", ("X2", "young_adult"))])["held"]) == ["X2"]


@pytest.mark.parametrize("order", [1, -1])
def test_f2_two_looks_of_one_age_are_never_settled_by_their_order(order):
    episode = started([entity("엘리사", ("CASUAL", "young_adult"), ("POLICE", "young_adult"))])
    key = episode.keys()[0]
    question = episode.run([entity("엘리사", *[("CASUAL2", "young_adult"), ("POLICE2", "young_adult")][::order])])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"CASUAL2": "st_1", "POLICE2": "st_2"}})
    plan = episode.run([entity("엘리사", ("PRESENT", "young_adult"))])
    assert asked(plan) == {"PRESENT": "SEVERAL_STATES"} and plan["attached"] == []
    assert ids(episode.run([entity("엘리사", ("CASUAL2", "young_adult"))])["held"]) == ["CASUAL2"]


def test_f3_an_id_on_a_state_that_is_gone_is_asked_and_can_be_answered():
    episode = started([entity("나린", ("X1", "young_adult"))])
    key = episode.keys()[0]
    child = [entity("나린", ("X2", "pre_teen"))]
    episode.answer(episode.run(child)["questions"][0], {"answer": "same", "recordKey": key, "states": {"X2": None}})
    gone = episode.known[0]["record"]["states"].pop()["stateKey"]  # its version was discarded
    plan = resolver.resolve(resolver.entries(child), episode.known, answers=episode.answers)
    assert asked(plan) == {"X2": "STATE_GONE"} and plan["held"] == []
    assert offers(plan, "X2")[0] == (key, None, "same_id")
    # The rest of the episode can still be answered, and the key that is gone is never another state's.
    old = resolver.resolve(resolver.entries([entity("나린", ("X3", "elderly"))]), episode.known)["questions"][0]
    done = resolver.answer(old, {"answer": "same", "recordKey": key, "states": {"X3": None}}, episode.known, by=OWNER, at=AT,
                           project_id=PROJECT)
    assert done["states"][0]["state"]["stateKey"] != gone
    again = resolver.answer(plan["questions"][0], {"answer": "same", "recordKey": key, "states": {"X2": None}},
                            episode.known, by=OWNER, at=AT, project_id=PROJECT)
    assert again["states"][0]["state"]["stateKey"] != gone
    by_hand = resolver.answer(old, {"answer": "same", "recordKey": key, "states": {"X3": None}}, [
        {**episode.known[0], "link": {**episode.known[0]["link"], "ids": []}}], by=OWNER, at=AT, project_id=PROJECT,
        used_states=[done["states"][0]["state"]["stateKey"]])
    assert by_hand["states"][0]["state"]["stateKey"] != done["states"][0]["state"]["stateKey"]


def test_f4_the_same_and_the_glossary_typed_it_wrong():
    record = records.new_record("narrator", "chr_n", {"ko": "내레이션"})
    link = {**records.new_link("chr_n"), "ids": [{"id": "C_NARRATOR", "stateKey": None, "from": "glossary", "by": OWNER}]}
    for known, glossary in (([{"record": record, "link": link}], [entity("내레이션", ("C_NARRATOR", "young_adult"))]),
                            (started([item("핸드폰", "I_PHONE")]).known, [entity("핸드폰", ("I_PHONE", "young_adult"))])):
        episode = Episode()
        episode.known = known
        key = episode.keys()[0]
        plan = episode.run(glossary)
        script_id = glossary[0]["variants"][0]["id"]
        assert asked(plan) == {script_id: "SAME_ID_OTHER_TYPE"} and offers(plan, script_id) == [(key, None, "same_id")]
        episode.answer(plan["questions"][0], {"answer": "same", "recordKey": key, "states": {script_id: None}})
        assert ids(episode.run(glossary)["held"]) == [script_id] and len(episode.known) == 1
        assert episode.run([])["absent"] == [{"recordKey": key, "ids": [script_id]}]


def test_f4_the_rest_of_an_entry_typed_wrong_takes_no_id_from_the_prop():
    """Found by the random replays: the whole entry was called new, so its first ID would stand for two records."""
    episode = started([item("핸드폰", "I_PHONE")])
    typed_wrong = [entity("핸드폰", "I_PHONE")]
    question = episode.run(typed_wrong)["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"I_PHONE": None}})
    plan = episode.run([entity("핸드폰", "I_PHONE", "C_NEW")])
    assert ids(plan["held"]) == ["I_PHONE"] and plan["new"] == [] and asked(plan) == {"C_NEW": "NO_MATCH"}


def test_f4_one_id_in_a_person_and_a_prop_can_be_closed():
    episode = Episode()
    both = [entity("인형", ("X_DOLL", "pre_teen")), item("인형", "X_DOLL")]
    for _ in range(4):
        questions = episode.run(both)["questions"]
        if not questions:
            break
        if not episode.known:
            episode.answer(questions[0], {"answer": "new"})
        else:
            key = episode.keys()[0]
            states = {"X_DOLL": episode.known[0]["record"]["states"][0]["stateKey"]}
            episode.answer(questions[0], {"answer": "same", "recordKey": key, "states": states})
    assert len(episode.known) == 1 and episode.run(both)["questions"] == []


def test_f5_a_first_run_makes_no_second_person_silently():
    plan = Episode().run([entity("나린", ("A", "young_adult")), entity("나 린", ("B", "teenager")), item("검", "I"), item("검", "J")])
    assert plan["new"] == [] and set(asked(plan).values()) == {"SEVERAL_ENTRIES"}
    plan = Episode().run([entity("나린", ("A", "young_adult"))], [{"id": "C_NARIN_TEEN", "type": "CHARACTER", "name": "백은호"}])
    assert [e["name"] for e in plan["new"]] == ["나린"] and asked(plan) == {"C_NARIN_TEEN": "NO_MATCH"}
    plan = Episode().run([item("검", "I")], [{"id": "C_X", "type": "CHARACTER", "name": "백은호"}])
    assert [e["name"] for e in plan["new"]] == ["검", "백은호"]


def test_f5_an_entry_with_no_name_is_asked_and_named_by_the_owner():
    plan = Episode().run([entity("", "C_A")])
    assert plan["new"] == [] and asked(plan) == {"C_A": "NAME_UNKNOWN"}
    episode = Episode()
    question = episode.run([entity("", "C_A")])["questions"][0]
    assert code(resolver.answer, question, {"answer": "new"}, [], by=OWNER, at=AT, project_id=PROJECT) == "NAME"
    episode.answer(question, {"answer": "new", "name": {"ko": "문지기"}})
    assert episode.one("문지기")["link"]["ids"][0]["id"] == "C_A"
    assert ids(episode.run([entity("", "C_A")])["held"]) == ["C_A"]


def test_f6_an_answer_about_an_entry_with_no_age_is_not_asked_for_again():
    episode = started([entity("이그니스", "S1")])
    question = episode.run([entity("이그니스", "S2")])["questions"][0]
    assert asked({"questions": [question]}) == {"S2": "AGE_UNKNOWN"}
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"S2": "st_1"}})
    assert ids(episode.run([entity("이그니스", "S3")])["attached"]) == ["S3"]
    assert asked(episode.run([entity("이그니스", "S4", "S5")])) == {"S4": "SEVERAL_IDS", "S5": "SEVERAL_IDS"}
    assert asked(episode.run([entity("이그니스", ("S6", "elderly"))])) == {"S6": "AGE_NO_STATE"}
    twin = apart(entity("이그니스", "S1"), entity("이그니스", ("T1", "elderly")))
    twin.answer(twin.run([entity("이그니스", "S2")])["questions"][0],
                {"answer": "same", "recordKey": twin.keys()[0], "states": {"S2": "st_1"}})
    assert asked(twin.run([entity("이그니스", "S3")])) == {"S3": "SEVERAL_RECORDS"}


def test_f7_an_answer_can_be_about_some_of_the_ids():
    """C-18: the adult is 백은호, and the child is someone not known yet."""
    episode = started([entity("백은호", ("OLD", "elderly"))])
    key = episode.keys()[0]
    run = [entity("백은호", ("C_EUNHO_CHILD", "pre_teen"), ("C_EUNHO_PRESENT", "young_adult"))]
    question = episode.run(run)["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"C_EUNHO_PRESENT": None}})
    done = episode.answer(question, {"answer": "new", "ids": ["C_EUNHO_CHILD"], "name": {"ko": "꿈속의 남자아이"}})
    assert [a["id"] for a in done["answers"]] == ["C_EUNHO_CHILD"]
    assert episode.who("C_EUNHO_CHILD") == ("꿈속의 남자아이", "pre_teen")
    assert episode.who("C_EUNHO_PRESENT") == ("백은호", "young_adult")
    assert episode.run(run)["questions"] == []
    some = episode.answer(question, {"answer": "not_same", "recordKey": key, "ids": ["C_EUNHO_CHILD"]})
    assert [a["id"] for a in some["answers"]] == ["C_EUNHO_CHILD"]


@pytest.mark.parametrize("change", [{"by": "model:x"}, {"answer": "maybe"}, {"answer": None}, {"at": ""}, {"note": 1}])
def test_f8_an_answer_log_that_is_not_the_owners_is_refused_and_not_read(change):
    entry = {**GOOD, "stateKey": None, **change}
    assert code(resolver.resolve, resolver.entries(MIRA), started(MIRA).known, answers=[GOOD, entry]) == "LOG"
    for junk in (None, {}, "x"):
        assert code(resolver.resolve, [], [], answers=[junk]) == "LOG"


def test_f9_the_age_of_a_condition_is_the_age_it_changes():
    episode = started([entity("미라", ("C_SIGHTED", "young_adult"))])
    record = episode.known[0]["record"]
    age = record["states"][0]["stateKey"]
    record["states"].append({**resolver.age_state("st_blind", None, "미라"), "kind": "condition", "modifies": age})
    episode.known[0]["link"]["ids"].append({"id": "C_BLIND", "stateKey": "st_blind", "from": "glossary", "by": OWNER})
    assert ids(episode.run([entity("미라", ("C_BLIND", "young_adult"))])["held"]) == ["C_BLIND"]
    assert asked(episode.run([entity("미라", ("C_BLIND", "elderly"))])) == {"C_BLIND": "SAME_ID_OTHER_AGE"}


def test_f10_an_id_the_owner_said_is_not_this_record_is_not_held_by_it():
    episode = started([entity("미라", ("X1", "young_adult"))])
    question = episode.run([entity("미라", ("X1", "elderly"))])["questions"][0]
    episode.answer(question, {"answer": "not_same", "recordKey": episode.keys()[0]})
    for glossary in ([entity("미라", "X1")], [entity("", "X1")], [entity("미라", ("X1", "elderly"))]):
        plan = episode.run(glossary)
        assert asked(plan) == {"X1": "DECLINED"} and plan["held"] == [] and offers(plan, "X1") == []
    assert ids(episode.run([entity("미라", ("X1", "young_adult"))])["held"]) == ["X1"]  # what it was before
    assert asked(episode.run([entity("세라", ("X1", "elderly"))])) == {"X1": "SAME_ID_OTHER_NAME"}


def test_f11_a_run_that_states_less_says_nothing_new():
    episode = started([entity("미라", ("X1", "young_adult"))])
    question = episode.run([entity("김미라", ("X1", "young_adult"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"X1": "st_1"}})
    for glossary in ([entity("김미라", "X1")], [entity("", ("X1", "young_adult"))], [entity("", "X1")]):
        assert ids(episode.run(glossary)["held"]) == ["X1"]
    assert asked(episode.run([entity("김미라", ("X1", "elderly"))])) == {"X1": "SAME_ID_OTHER_NAME"}


def test_f12_two_ids_of_one_entry_are_one_state_when_the_owner_said_so():
    episode = started([entity("나린", ("X1", "young_adult"))])
    question = episode.run([entity("나린이", ("Y1", "teenager"), ("Y2", "elderly"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"Y1": "st_1", "Y2": "st_1"}})
    plan = episode.run([entity("나린이", ("Y1", "teenager"), ("Z2", "elderly"))])
    assert ids(plan["held"]) == ["Y1"] and ids(plan["attached"]) == ["Z2"]
    assert ids(episode.run([entity("나린이", ("W1", "teenager"), ("W2", "elderly"))])["attached"]) == ["W1", "W2"]


def test_f14_a_record_that_no_id_stands_for_any_more_is_listed():
    episode = started([entity("미라", ("X1", "young_adult"))])
    key = episode.keys()[0]
    episode.answer(episode.run([entity("세라", ("X1", "young_adult"))])["questions"][0], {"answer": "new"})
    assert {"recordKey": key, "ids": []} in episode.run([entity("세라", ("X1", "young_adult"))])["absent"]


@pytest.mark.parametrize("junk", [5, "x", {"a": 1}, [5, "x", [], {"variants": 5}, {"variants": [5, {"id": {"a": 1}}, {"id": 7}]}],
                                  [{"name": {"a": 1}, "type": 7, "variants": [{"id": "C_A"}]}]])
def test_f16_a_glossary_that_is_malformed_is_read_as_far_as_it_is_one(junk):
    found = resolver.entries(junk, [None, 5, "x", {"id": 3}, {"id": "E_1", "type": None, "name": 4}])
    assert [i["id"] for e in found for i in e["ids"]] == (["C_A"] if isinstance(junk, list) and len(junk) == 1 else []) + ["E_1"]
    assert all(e["name"] == "" for e in found) and resolver.resolve(found, [])["new"] == []


def test_f16_an_id_and_a_name_are_read_in_one_unicode_form():
    (entry,) = resolver.entries([entity("\u110b\u1161", "C_\u110b\u1161", "\u200b")])
    assert entry["name"] == "\uc544" and entry["ids"] == [{"id": "C_\uc544", "ageCategory": None}]


def test_n1_no_answer_makes_the_log_unreadable():
    """Second review: a person's ID the glossary types as a prop, answered "same", stopped every later run."""
    episode = started([entity("소라", ("X", "young_adult"))])
    key = episode.keys()[0]
    typed_wrong = [item("소라", "X")]
    question = episode.run(typed_wrong)["questions"][0]
    assert code(resolver.answer, question, {"answer": "same", "recordKey": key, "states": {"X": None}}, episode.known,
                by=OWNER, at=AT, project_id=PROJECT) == "STATES"
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"X": "st_1"}})
    assert episode.answers[0]["type"] == "ITEM" and len(episode.known[0]["record"]["states"]) == 1
    assert ids(episode.run(typed_wrong)["held"]) == ["X"] and ids(episode.run(A)["held"]) == []
    broken = {**question, "type": "ITEM", "ids": [{**question["ids"][0], "ageCategory": "old"}]}
    assert code(resolver.answer, broken, {"answer": "not_same", "recordKey": key}, episode.known, by=OWNER, at=AT,
                project_id=PROJECT) == "LOG"


def test_n2_an_unknown_age_is_never_taken_for_the_age_of_another_answer():
    episode = started(B)
    plan = episode.run(NOV20)
    for question in plan["questions"]:
        record = episode.one(question["name"])["record"]
        states = {s["ageCategory"]: s["stateKey"] for s in record["states"]}
        episode.answer(question, {"answer": "same", "recordKey": record["recordKey"], "states": {
            i["id"]: states[CHILD if "CHILD" in i["id"] else ADULT] for i in question["ids"]}})
    assert episode.run(NOV20)["questions"] == []
    plan = episode.run([entity(NARIN, "C_NARIN_ADULT")])
    assert asked(plan) == {"C_NARIN_ADULT": "AGE_UNKNOWN"} and plan["attached"] == []


def test_n2_another_look_of_the_same_age_could_be_meant():
    episode = started([entity("엘리사", ("CASUAL", "young_adult"), ("POLICE", "young_adult"))])
    question = episode.run([entity("엘리사", ("E_CASUAL", "young_adult"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"E_CASUAL": "st_1"}})
    plan = episode.run([entity("엘리사", ("E_POLICE", "young_adult"))])
    assert asked(plan) == {"E_POLICE": "SEVERAL_STATES"}
    assert offers(plan, "E_POLICE") == [(episode.keys()[0], "st_1", "answered")]
    question = plan["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"E_POLICE": "st_2"}})
    plan = episode.run([entity("엘리사", ("E_3", "young_adult"))])
    assert offers(plan, "E_3") == [(episode.keys()[0], None, "answered")]  # the answers differ: none is suggested


def test_n3_an_id_confirmed_as_one_type_is_asked_when_the_run_types_it_otherwise():
    episode = Episode()
    episode.run([item("거울", "I_1")])
    question = episode.run([item("핸드폰", "I_P")])["questions"][0]
    episode.answer(question, {"answer": "new"})
    assert asked(episode.run([entity("핸드폰", ("I_P", "teenager"))])) == {"I_P": "SAME_ID_OTHER_TYPE"}
    assert ids(episode.run([], [{"id": "I_P", "type": "CHARACTER", "name": "핸드폰"}])["held"]) == ["I_P"]


def test_n4_an_id_confirmed_as_one_state_is_asked_when_it_now_is_another():
    episode = started([entity("미라", ("X", "young_adult"))])
    key = episode.keys()[0]
    for age in ("pre_teen", "elderly"):
        question = episode.run([entity("미라", ("X", age))])["questions"][0]
        episode.answer(question, {"answer": "same", "recordKey": key, "states": {"X": None}})
        assert episode.who("X") == ("미라", age) and ids(episode.run([entity("미라", ("X", age))])["held"]) == ["X"]
    assert asked(episode.run([entity("미라", ("X", "pre_teen"))])) == {"X": "SAME_ID_OTHER_AGE"}


def test_n5_where_an_entry_appears_is_not_left_without_its_id():
    record = records.new_record("person", "chr_m", {"ko": "승객"})
    record["states"] = [resolver.age_state("st_m", "young_adult", "승객")]
    link = {**records.new_link("chr_m"), "ids": [{"id": "G1", "stateKey": "st_m", "from": "step3", "by": OWNER}],
            "appearsIn": [{"paragraph": "P0044", "fingerprint": "0" * 64}]}
    known = [{"record": record, "link": link}]
    question = resolver.resolve(resolver.entries([entity("여자 승객", ("G1", "young_adult"))]), known)["questions"][0]
    same = resolver.answer(question, {"answer": "same", "recordKey": "chr_m", "states": {"G1": "st_m"}}, known, by=OWNER,
                           at=AT, project_id=PROJECT)
    assert same["links"][0]["ids"][0]["from"] == "step3"
    assert records.link_errors(same["links"][0], record, from_series=False) == []
    assert code(resolver.answer, question, {"answer": "new"}, known, by=OWNER, at=AT, project_id=PROJECT) == "APPEARS_IN"
    known[0]["link"]["appearsIn"] = []
    assert len(resolver.answer(question, {"answer": "new"}, known, by=OWNER, at=AT, project_id=PROJECT)["links"]) == 2


def test_r1_an_id_the_owner_refused_is_not_attached_by_a_name_it_gets_later():
    """Third look of the review: all the owner ever said of Y is that it is not this person."""
    for name, age in (("나린", "elderly"), ("어떤 이", "young_adult")):
        episode = started([entity("나린", ("N1", "young_adult"))])
        key = episode.keys()[0]
        question = episode.run([entity(name, ("Y", age))])["questions"][0]
        episode.answer(question, {"answer": "not_same", "recordKey": key})
        plan = episode.run([entity("나린", ("Y", "young_adult"))])
        assert asked(plan) == {"Y": "DECLINED"} and plan["attached"] == []
        assert offers(plan, "Y") == [(key, "st_1", "same_name")]
        episode.answer(plan["questions"][0], {"answer": "same", "recordKey": key, "states": {"Y": "st_1"}})
        assert ids(episode.run([entity("나린", ("Y", "young_adult"))])["held"]) == ["Y"]
        assert ids(episode.run([entity("나린", ("Z", "young_adult"))])["attached"]) == ["Z"]  # about Y only


def test_an_unknown_age_could_be_a_condition_with_an_id_of_its_own():
    episode = started([entity("미라", "C_SIGHTED")])
    record = episode.known[0]["record"]
    question = episode.run([entity("미라", "C_2")])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"C_2": "st_1"}})
    assert ids(episode.run([entity("미라", "C_3")])["attached"]) == ["C_3"]
    robe = {**resolver.age_state("st_robe", None, "x"), "modifies": record["states"][0]["stateKey"]}
    record["states"].append({**robe, "kind": "outfit", "appliesTo": "moments"})
    assert ids(episode.run([entity("미라", "C_4")])["attached"]) == ["C_4"]
    record["states"].append({**robe, "stateKey": "st_blind", "kind": "condition"})
    assert asked(episode.run([entity("미라", "C_5")])) == {"C_5": "AGE_UNKNOWN"}


def test_a_refusal_takes_back_what_was_confirmed_of_the_same_id():
    episode = started(MIRA)
    key = episode.keys()[0]
    question = episode.run([entity("그 소녀", ("Y", "pre_teen"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"Y": "st_2"}})
    later = {**question, "name": "어떤 이"}
    episode.answer(later, {"answer": "not_same", "recordKey": key})
    assert asked(episode.run([entity("그 소녀", ("Z", "pre_teen"))])) == {"Z": "NO_MATCH"}


def test_an_id_confirmed_as_one_type_is_not_settled_as_another():
    episode = started([entity("소라", ("X", "young_adult"))])
    key = episode.keys()[0]
    question = episode.run([item("소라 인형", "X")])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"X": "st_1"}})
    assert ids(episode.run([item("소라 인형", "X")])["held"]) == ["X"]
    assert asked(episode.run([entity("소라 인형", "X")])) == {"X": "SAME_ID_OTHER_NAME"}
    for type_ in ("CHARACTER", "ITEM"):  # the script's type is a guess
        assert ids(episode.run([], [{"id": "X", "type": type_, "name": "소라 인형"}])["held"]) == ["X"]


def test_what_was_confirmed_of_an_id_holds_when_the_run_leaves_out_its_name():
    episode = started([entity("미라", ("X", "young_adult"))])
    question = episode.run([entity("미라", ("X", "elderly"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"X": "st_1"}})
    assert ids(episode.run([entity("", ("X", "elderly"))])["held"]) == ["X"]
    assert asked(episode.run([entity("", ("X", "pre_teen"))])) == {"X": "SAME_ID_OTHER_AGE"}


def test_answers_about_entries_with_no_name_are_about_their_ids_only():
    episode = started(MIRA)
    key = episode.keys()[0]
    question = episode.run([entity("", ("X1", "pre_teen"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": key, "states": {"X1": "st_2"}})
    assert asked(episode.run([entity("", ("X2", "pre_teen"))])) == {"X2": "NO_MATCH"}
    question = episode.run([entity("", ("X3", "elderly"))])["questions"][0]
    episode.answer(question, {"answer": "not_same", "recordKey": key})
    assert asked(episode.run([entity("", ("X4", "elderly"))])) == {"X4": "NO_MATCH"}


def test_an_id_refused_under_two_ages_is_refused_under_each():
    episode = started([entity("미라", ("X", "young_adult"))])
    key = episode.keys()[0]
    for age in ("elderly", "pre_teen"):
        episode.answer(episode.run([entity("미라", ("X", age))])["questions"][0], {"answer": "not_same", "recordKey": key})
    for age in ("elderly", "pre_teen"):
        assert asked(episode.run([entity("미라", ("X", age))])) == {"X": "DECLINED"}


def test_answers_about_a_name_that_differ_settle_nothing():
    episode = started(MIRA)
    key = episode.keys()[0]
    for script_id, reply in (("X1", {"answer": "not_same", "recordKey": key}),
                             ("X2", {"answer": "same", "recordKey": key, "states": {"X2": "st_2"}})):
        episode.answer(episode.run([entity("그 소녀", (script_id, "pre_teen"))])["questions"][0], reply)
    plan = episode.run([entity("그 소녀", ("X3", "pre_teen"))])
    assert asked(plan) == {"X3": "DECLINED"} and offers(plan, "X3") == [(key, "st_2", "answered")]
    assert ids(episode.run([entity("그 소녀", ("X2", "pre_teen"))])["held"]) == ["X2"]


def test_a_refused_record_that_is_not_this_episodes_declines_nothing():
    episode = started(MIRA)
    question = episode.run([entity("세라", ("X1", "pre_teen"))], offered=[series_record(name="세라")])["questions"][0]
    episode.answer(question, {"answer": "not_same", "recordKey": "chr_series"}, offered=[series_record(name="세라")])
    assert asked(episode.run([entity("세라", ("X2", "pre_teen"))])) == {"X2": "NO_MATCH"}


def test_another_record_of_the_name_matters_only_if_it_has_the_age():
    episode = apart(entity("나린", ("A", "young_adult")), entity("나린", ("B", "elderly")))
    first = episode.keys()[0]
    question = episode.run([entity("나린", ("C", "teenager"))])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": first, "states": {"C": None}})
    plan = episode.run([entity("나린", ("D", "teenager"))])
    assert [(a["id"], a["recordKey"]) for a in plan["attached"]] == [("D", first)]


def test_a_question_offers_nothing_of_another_entry():
    plan = started(MIRA).run(MIRA + [entity("세라", ("C_S", "pre_teen"))])
    assert len(plan["held"]) == 2 and offers(plan, "C_S") == []


def test_a_series_record_this_episode_uses_is_answered_with_the_link_it_has():
    episode = started(MIRA)
    question = episode.run([entity("세라", ("C_S", "pre_teen"))])["questions"][0]
    record = episode.known[0]["record"]
    states = {"C_S": record["states"][1]["stateKey"]}
    done = resolver.answer(question, {"answer": "same", "recordKey": record["recordKey"], "states": states}, episode.known,
                           by=OWNER, at=AT, project_id=PROJECT, offered=[{"record": record, "ids": []}])
    assert [e["id"] for e in done["links"][0]["ids"]] == ["C_MIRA_PRESENT", "C_MIRA_CHILD", "C_S"]


def test_n5_only_the_id_made_here_keeps_where_an_entry_appears():
    record = records.new_record("placeholder", "chr_m", {"ko": "그림자"})
    record["states"] = [resolver.age_state("st_m", "young_adult", "그림자")]
    link = {**records.new_link("chr_m"), "appearsIn": [{"paragraph": "P0044", "fingerprint": "0" * 64}], "ids": [
        {"id": "C_1", "stateKey": "st_m", "from": "glossary", "by": OWNER},
        {"id": "G1", "stateKey": "st_m", "from": "step3", "by": OWNER}]}
    known = [{"record": record, "link": link}]
    question = {"name": "여자", "type": "CHARACTER", "role": None, "from": "glossary",
                "ids": [{"id": i, "ageCategory": "young_adult"} for i in ("C_1", "G1")]}
    given = {"by": OWNER, "at": AT, "project_id": PROJECT}
    assert code(resolver.answer, question, {"answer": "new"}, known, **given) == "APPEARS_IN"
    done = resolver.answer(question, {"answer": "new", "ids": ["C_1"]}, known, **given)
    assert [e["id"] for e in done["links"][0]["ids"]] == ["G1"] and done["links"][0]["appearsIn"]


def test_n7_only_what_an_answer_can_be_is_offered():
    episode = started([item("핸드폰", "I_PHONE")])
    question = episode.run([entity("핸드폰", "I_PHONE")])["questions"][0]
    episode.answer(question, {"answer": "same", "recordKey": episode.keys()[0], "states": {"I_PHONE": None}})
    assert offers(episode.run([entity("핸드폰", "I_PHONE", "C_NEW")]), "C_NEW") == []


def test_n8_a_state_that_is_gone_is_offered_by_nobody():
    episode = started(MIRA)
    episode.known[0]["record"]["states"].pop()
    both = [entity("미라", ("C_MIRA_CHILD", "pre_teen")), entity("세라", ("C_MIRA_CHILD", "pre_teen"))]
    plan = resolver.resolve(resolver.entries(both), episode.known)
    assert asked(plan) == {"C_MIRA_CHILD": "ID_TWICE"}
    assert [c["stateKey"] for q in plan["questions"] for c in q["ids"][0]["candidates"]] == [None, None]


# --- notes and attaching -------------------------------------------------------------------------


def test_where_the_run_groups_differently_is_noted_and_nothing_is_done():
    episode = started([entity("미라", ("C_A", "teenager")), entity("세라", ("C_B", "teenager"))])
    mira, sera = episode.keys()
    before = copy.deepcopy(episode.known)
    plan = episode.run([entity("", "C_A", "C_B")])
    assert plan["notes"] == [{"code": "GROUPED_APART", "name": "", "recordKeys": sorted([mira, sera])}]
    episode = started(MIRA)
    plan = episode.run([entity("미라", "C_MIRA_PRESENT"), entity("", "C_MIRA_CHILD")])
    assert plan["notes"] == [{"code": "GROUPED_TOGETHER", "recordKey": episode.keys()[0], "names": ["미라", ""]}]
    plan = episode.run([entity("", "C_MIRA_CHILD"), entity("미라", ("C_MIRA_NOW", "young_adult"))])
    assert ids(plan["attached"]) == ["C_MIRA_NOW"]
    assert plan["notes"] == [{"code": "GROUPED_TOGETHER", "recordKey": episode.keys()[0], "names": ["", "미라"]}]
    plan = episode.run([entity("미라", ("C_MIRA_3", "young_adult")), entity("", "C_MIRA_CHILD")])
    assert ids(plan["attached"]) == ["C_MIRA_3"] and plan["notes"][0]["names"] == ["미라", ""]
    many = started([entity(f"사람{n}", f"C_{n}") for n in range(6)])
    keys = many.keys()
    plan = many.run([entity("", "C_5", "C_0"), entity("", *[f"C_{n}" for n in (4, 3, 2, 1)])])
    assert [n["recordKeys"] for n in plan["notes"]] == [[keys[5], keys[0]], [keys[4], keys[3], keys[2], keys[1]]]
    assert episode.run(MIRA)["notes"] == [] and plan["questions"] == []
    assert [k["record"] for k in before] == [k["record"] for k in started(
        [entity("미라", ("C_A", "teenager")), entity("세라", ("C_B", "teenager"))]).known]


def test_attach_adds_only_what_is_the_links_and_only_once():
    episode = started(MIRA)
    link, key = episode.known[0]["link"], episode.keys()[0]
    before = copy.deepcopy(link)
    items = [{"id": "C_N", "recordKey": key, "stateKey": "st_1", "from": "glossary"},
             {"id": "C_N", "recordKey": key, "stateKey": "st_2", "from": "glossary"},
             {"id": "C_MIRA_CHILD", "recordKey": key, "stateKey": "st_1", "from": "glossary"},
             {"id": "C_Z", "recordKey": "chr_other", "stateKey": "st_1", "from": "glossary"}]
    out = resolver.attach(link, items)
    assert link == before and out["ids"][:2] == before["ids"]
    assert out["ids"][2:] == [{"id": "C_N", "stateKey": "st_1", "from": "glossary", "by": "script:resolver"}]


# --- keys ----------------------------------------------------------------------------------------


def test_a_record_key_is_made_once_and_the_same_for_two_saves_at_the_same_moment():
    a = resolver.record_key("person", "p1", "C_X", [])
    assert a == resolver.record_key("person", "p1", "C_X", []) == "chr_b8f51dc6fa79"
    assert records.record_errors(records.new_record("person", a, {"ko": "미라"})) == []
    others = {resolver.record_key("person", "p2", "C_X", []), resolver.record_key("person", "p1", "C_Y", []),
              resolver.record_key("prop", "p1", "C_X", []), resolver.record_key("creature", "p1", "C_X", [])}
    assert len(others | {a}) == 5
    b = resolver.record_key("person", "p1", "C_X", [a])
    c = resolver.record_key("person", "p1", "C_X", [b, a])
    assert (b, c) == ("chr_fec619824809", "chr_40caf95f5dd1")
    assert len({a, b, c}) == 3
    assert [resolver.record_key(k, "p", "x", [])[:4] for k in records.KINDS] == [
        "chr_", "chr_", "chr_", "chr_", "grp_", "itm_"]


def test_a_key_does_not_run_its_parts_together():
    assert resolver.record_key("person", "p1", "C_X", []) != resolver.record_key("person", "p1C_", "X", [])


def test_a_state_key_is_made_once_is_never_used_again_and_says_nothing():
    """F3 of the review: a number counted from the states there are is used again after a version is discarded."""
    a = resolver.state_key("chr_1", "C_X", [])
    assert a == resolver.state_key("chr_1", "C_X", []) == "st_71b7572e"
    others = {resolver.state_key("chr_2", "C_X", []), resolver.state_key("chr_1", "C_Y", []),
              resolver.state_key("chr_1", "C_X", [a])}
    assert len(others | {a}) == 4 and resolver.state_key("chr_1", "C_X", others | {a}) not in others | {a}
    assert all(records.record_errors(records.new_record("prop", k, {"ko": "a"})) == [] for k in others)


def test_a_key_of_something_unknown_or_unstorable_is_refused():
    assert code(resolver.record_key, "place", "p1", "L_X", []) == "KIND"
    assert code(resolver.record_key, "person", "p1", "C_\ud83d", []) == "KEY"
    assert code(resolver.state_key, "chr_1", "C_\ud83d", []) == "KEY"
    assert code(resolver.record_key, "person", 3, "C_X", []) == "KEY"


# --- reading a run -------------------------------------------------------------------------------


def test_a_runs_entries_are_read_as_they_are_stored():
    assert resolver.entries(A)[0] == {
        "name": "나린", "type": "CHARACTER", "role": "main", "from": "glossary",
        "ids": [{"id": "C_NARIN_PRESENT", "ageCategory": "young_adult"}, {"id": "C_NARIN_CHILD", "ageCategory": "pre_teen"}]}
    assert len(resolver.entries(A)) == len(A)
    odd = [None, "x", {"name": "미라"}, {"variants": [None, {}, {"id": " "}]},
           {"name": " 세라 ", "variants": [{"id": "C_S", "ageCategory": "teenager"}]},
           {"name": "소라", "type": "CHARACTER", "variants": [{"id": "C_O", "ageCategory": "old"}]},
           {"name": None, "type": "character", "role": "villain",
            "variants": [{"id": " C_A ", "ageCategory": "old"}, {"id": "C_A", "ageCategory": None},
                         {"id": "C_B", "ageCategory": "teenager"}, {"id": "C_B", "ageCategory": "elderly"},
                         {"id": "C_C", "ageCategory": "teenager"}, {"id": "C_C", "ageCategory": "teenager"}]}]
    assert resolver.entries(odd)[:2] == [
        {"name": "세라", "type": "", "role": None, "from": "glossary", "ids": [{"id": "C_S", "ageCategory": None}]},
        {"name": "소라", "type": "CHARACTER", "role": None, "from": "glossary", "ids": [{"id": "C_O", "ageCategory": None}]}]
    assert resolver.entries(odd)[2:] == [{"name": "", "type": "CHARACTER", "role": None, "from": "glossary", "ids": [
        {"id": "C_A", "ageCategory": None}, {"id": "C_B", "ageCategory": None}, {"id": "C_C", "ageCategory": "teenager"}]}]
    assert resolver.entries(None) == resolver.entries([]) == []


def test_an_id_the_glossary_lists_is_not_read_again_from_the_script():
    script = [{"id": "C_MIRA_CHILD", "type": "CHARACTER", "name": "x"}, {"id": " E_1 ", "type": "character", "name": " 상제 "},
              {"id": "E_1", "type": "CHARACTER", "name": "y"}, {"id": "", "type": "CHARACTER"}, {"type": "CHARACTER"},
              {"id": "E_2"}]
    assert resolver.entries(MIRA, script)[1:] == [
        {"name": "상제", "type": "CHARACTER", "role": None, "from": "script", "ids": [{"id": "E_1", "ageCategory": None}]},
        {"name": "", "type": "", "role": None, "from": "script", "ids": [{"id": "E_2", "ageCategory": None}]}]


def test_a_record_made_from_an_entry_says_only_what_the_glossary_says():
    (entry,) = resolver.entries([entity("미라", ("C_A", "teenager"), "C_B", role="extra")])
    record, link = resolver.record_from_entry(entry, project_id=PROJECT, taken=[])
    assert record["names"] == {"display": {"ko": "미라"}, "aliases": []}
    assert [(s["label"], s["ageCategory"], s["appearance"], s["sheet"]) for s in record["states"]] == [
        ({"en": "teenage"}, "teenager", {}, None), ({"ko": "미라"}, None, {}, None)]
    assert (record["shared"], record["visualReference"], record["visibility"]) == ({}, None, [])
    assert [(e["id"], e["stateKey"], e["by"]) for e in link["ids"]] == [
        ("C_A", record["states"][0]["stateKey"], "script:resolver"),
        ("C_B", record["states"][1]["stateKey"], "script:resolver")]
    (nameless,) = resolver.entries([entity("", "C_A", role=None)])
    assert code(resolver.record_from_entry, nameless, project_id=PROJECT, taken=[]) == "NAME"
    other, _ = resolver.record_from_entry(nameless, project_id=PROJECT, taken=[record["recordKey"]], display={"en": "Mira"})
    assert other["names"]["display"] == {"en": "Mira"} and other["role"] is None
    assert other["recordKey"] != record["recordKey"]
    (looks,) = resolver.entries([entity("미라", ("C_A", "teenager"), ("C_B", "teenager"), "C_C", "C_D", ("C_E", "teenager"))])
    made, _ = resolver.record_from_entry(looks, project_id=PROJECT, taken=[])
    assert [s_["label"] for s_ in made["states"]] == [  # so the owner can tell them apart
        {"en": "teenage"}, {"en": "teenage (2)"}, {"ko": "미라"}, {"ko": "미라 (2)"}, {"en": "teenage (3)"}]


# --- the answer log's shape ----------------------------------------------------------------------


GOOD = {"id": "C_A", "name": "미라", "type": "CHARACTER", "ageCategory": "teenager", "answer": "same",
        "recordKey": "chr_1", "stateKey": "st_1", "by": OWNER, "at": AT}


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({}, []), ({"name": ""}, []), ({"ageCategory": None}, []), ({"stateKey": None}, []),
        ({"type": "ITEM", "ageCategory": None, "stateKey": None}, []),
        ({"type": "ITEM", "ageCategory": None}, []), ({"type": "ITEM", "stateKey": None}, ["AGE_CATEGORY"]),
        ({"answer": "new"}, []), ({"answer": "not_same", "stateKey": None}, []),
        ({"id": ""}, ["TEXT:id"]), ({"recordKey": None}, ["TEXT:recordKey"]), ({"at": " "}, ["AT"]), ({"at": "yesterday"}, ["AT"]),
        ({"name": None}, ["TEXT:name"]), ({"type": "LOCATION"}, ["TYPE", "AGE_CATEGORY"]),
        ({"type": ["ITEM"], "ageCategory": None}, ["TYPE"]),
        ({"ageCategory": "old"}, ["AGE_CATEGORY"]), ({"answer": "yes"}, ["ANSWER"]), ({"answer": ["same"]}, ["ANSWER"]),
        ({"answer": "not_same"}, ["STATE"]), ({"stateKey": ""}, ["STATE"]),
        ({"by": "script:resolver"}, ["BY_PERSON"]), ({"by": None}, ["BY_PERSON"]), ({"note": 1}, ["FIELDS"]),
    ],
)
def test_the_answer_log_is_the_owners_and_closed(change, expected):
    assert resolver.answer_errors({**GOOD, **change}) == expected
    for junk in (None, "x", [], {}, {k: v for k, v in GOOD.items() if k != "at"}):
        assert resolver.answer_errors(junk) == ["FIELDS"]
