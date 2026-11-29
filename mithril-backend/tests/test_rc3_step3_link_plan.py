"""Step 3 M1-6 phase 3 (A-06): an episode's links, their history, the guard and the answer log, planned (pure).

Material: two hand-written runs on QA-S1 episode 1 (``fixtures/rc3_step3_links/qa_s1_runs.py``). The store's own tests
(``test_rc3_step3_store_emulator.py``) carry the same through Firestore, A6 under simultaneous saves among them.
"""
from __future__ import annotations

import copy

import pytest

from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as P
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa

ROOT = "projects/p1"
OWNER = "owner:u1"
AT = "2026-11-30T09:00:00.000000+00:00"
MARKS = {"identity": "unverified", "session": "k1:" + "ab" * 32}


class Ep:
    """An episode in memory: the documents a commit leaves, and each record as it stands now."""

    def __init__(self):
        self.docs, self.current, self.n = {}, {}, 0

    def episode(self):
        links = [(p.rsplit("/", 1)[1], d) for p, d in self.docs.items() if p.startswith(f"{ROOT}/rc3Links/")]
        return L.episode_of(ROOT, links, self.docs.get(L.guard_path(ROOT)))

    def answers(self):
        docs = [(p.rsplit("/", 1)[1], d) for p, d in self.docs.items() if p.startswith(f"{ROOT}/rc3LinkAnswers/")]
        return L.answer_log(docs, self.episode().answers)

    def commit(self, planned):
        for w in planned.links:
            if w["op"] == "create":
                assert w["path"] not in self.docs, w["path"]
            else:
                assert w["path"] in self.docs, w["path"]
            self.docs[w["path"]] = copy.deepcopy(w["data"])
        for item in planned.records:
            request = item["request"]
            if request["kind"] == "create":
                self.current[request["recordKey"]] = copy.deepcopy(request["content"])
            else:
                self.current[request["recordKey"]]["states"] += [
                    {k: v for k, v in op.items() if k != "op"} for op in request["ops"]]
        return planned

    def resolve(self, glossary, by="script:resolver"):
        self.n += 1
        return L.plan_resolve(ROOT, self.episode(), self.current, self.answers(), run=qa.run(glossary),
                              taken=set(self.current), request_id=f"resolve_{self.n:04d}", by=by, at=AT, reason="a run")

    def answer(self, glossary, ids, reply, by=OWNER):
        self.n += 1
        return L.plan_answer(ROOT, self.episode(), self.current, self.answers(), run=qa.run(glossary), question_ids=ids,
                             reply=reply, taken=set(self.current), states_used={k: L.states_ever(
                                 {"versions": [{"content": r}]}) for k, r in self.current.items()},
                             heads={k: 3 for k in self.current}, request_id=f"answer_{self.n:04d}", by=by, at=AT,
                             reason="the owner's answer", marks=MARKS)

    def link(self, key):
        return P.unwrap(self.docs[P.link_path(ROOT, key)])


def first():
    ep = Ep()
    ep.commit(ep.resolve(qa.RUN_1))
    return ep


def key_of(ep, name):
    [key] = [k for k, r in ep.current.items() if r["names"]["display"].get("ko") == name]
    return key


# --- an empty episode -----------------------------------------------------------------------------------------------


def test_the_first_run_makes_one_record_and_one_link_for_each_entry():
    ep = Ep()
    planned = ep.commit(ep.resolve(qa.RUN_1))
    assert planned.answer == {"held": 0, "attached": 0, "new": 4, "questions": 0, "links": 4}
    assert [(r["request"]["kind"], r["by"]) for r in planned.records] == [("create", "script:resolver")] * 4
    assert sorted(r["names"]["display"]["ko"] for r in ep.current.values()) == ["도겸", "목걸이", "미라", "하윤"]
    episode = ep.episode()
    assert episode.ids == {"C_HAYUN": key_of(ep, "하윤"), "C_MIRA": key_of(ep, "미라"), "C_DOGYEOM": key_of(ep, "도겸"),
                           "I_NECKLACE": key_of(ep, "목걸이")}
    assert (episode.history, episode.answers) == (4, 0)
    assert [r["request"]["requestId"] for r in planned.records] == [f"resolve_0001_{n:03d}" for n in range(1, 5)]
    for n in range(1, 5):
        entry = P.read_doc(ep.docs[L.history_path(ROOT, n)])
        assert (entry["n"], entry["before"], entry["by"], entry["source"], entry["reason"]) == (
            n, None, "script:resolver", "resolve", "a run")


def test_every_link_fits_its_record_and_no_id_is_held_twice():
    ep = first()
    for key, record in ep.current.items():
        assert records.link_errors(ep.link(key), record, from_series=False) == []
    assert records.id_conflicts([ep.link(k) for k in ep.current]) == []


# --- A1: the second run on the first ---------------------------------------------------------------------------------


def test_a1_the_second_run_leaves_one_set_of_records_attaches_its_new_ids_and_asks_only_about_taeo():
    ep = first()
    keys = set(ep.current)
    planned = ep.commit(ep.resolve(qa.RUN_2))
    assert set(ep.current) == keys  # one set of records: nothing made
    assert planned.answer == {"held": 1, "attached": 2, "new": 0, "questions": 1, "links": 2}
    assert [q["name"] for q in planned.report["questions"]] == ["태오"]
    assert {e["id"] for e in ep.link(key_of(ep, "하윤"))["ids"]} == {"C_HAYUN", "C_YUN"}
    assert {e["id"] for e in ep.link(key_of(ep, "목걸이"))["ids"]} == {"I_NECKLACE", "I_PENDANT"}
    assert {e["id"] for e in ep.link(key_of(ep, "미라"))["ids"]} == {"C_MIRA"}
    entry = P.read_doc(ep.docs[L.history_path(ROOT, 5)])
    assert entry["source"] == "resolve" and len(entry["after"]) == len(entry["before"]) + 1


def test_a_run_that_says_nothing_new_writes_nothing():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    again = ep.resolve(qa.RUN_2)
    assert again.links == [] and again.records == [] and again.answer["questions"] == 1


# --- the owner's answer ----------------------------------------------------------------------------------------------


def test_an_answer_new_makes_taeos_record_and_logs_the_answer_with_its_marks():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    planned = ep.commit(ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "new"}))
    assert planned.answer == {"answered": 1, "records": 1, "states": 0, "links": 1}
    assert [r["by"] for r in planned.records] == ["script:resolver"]  # M1-3: the code that made it creates it
    taeo = key_of(ep, "태오")
    assert {e["id"] for e in ep.link(taeo)["ids"]} == {"C_TAEO"}
    stored = ep.docs[L.answers_path(ROOT, 1)]
    assert stored["meta"] == {"rules": P.RULES, **MARKS}
    assert [(e["id"], e["answer"], e["recordKey"], e["by"]) for e in ep.answers()] == [("C_TAEO", "new", taeo, OWNER)]
    assert ep.episode().answers == 1
    assert ep.resolve(qa.RUN_2).answer["questions"] == 0  # the next run reads the log: 태오 is held now


def test_an_answer_same_with_a_new_state_changes_the_record_and_its_link_together():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    dogyeom = key_of(ep, "도겸")
    planned = ep.commit(ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "same", "recordKey": dogyeom, "states": {"C_TAEO": None}}))
    [item] = planned.records
    change = item["request"]
    assert (change["kind"], change["recordKey"], change["decisions"], [o["op"] for o in change["ops"]], item["by"]) == (
        "change", dogyeom, 3, ["addState"], OWNER)
    assert {e["id"] for e in ep.link(dogyeom)["ids"]} == {"C_DOGYEOM", "C_TAEO"}
    assert records.link_errors(ep.link(dogyeom), ep.current[dogyeom], from_series=False) == []


def test_an_answer_not_same_logs_it_and_writes_no_link():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    planned = ep.commit(ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "not_same", "recordKey": key_of(ep, "도겸")}))
    assert planned.records == [] and planned.answer["links"] == 0 and len(ep.answers()) == 1
    assert ep.resolve(qa.RUN_2).answer["questions"] == 1  # the question stays open


def test_an_answer_to_a_question_the_run_no_longer_asks_is_refused():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    ep.commit(ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "new"}))
    with pytest.raises(P.PlanError) as caught:
        ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "new"})
    assert caught.value.code == "QUESTION_GONE"
    for ids in ([], None, "C_TAEO", [7]):
        with pytest.raises(P.PlanError) as caught:
            ep.answer(qa.RUN_2, ids, {"answer": "new"})
        assert caught.value.code == "QUESTION"


def test_only_the_owner_answers():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    with pytest.raises(P.PlanError) as caught:
        ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "new"}, by="model:x")
    assert caught.value.code == "ANSWER_BY_PERSON"


# --- A6 and the guard --------------------------------------------------------------------------------------------------


def test_a6_links_that_would_give_one_id_to_two_records_are_refused():
    ep = first()
    episode = ep.episode()
    hayun, mira = key_of(ep, "하윤"), key_of(ep, "미라")
    taken = copy.deepcopy(ep.link(mira))
    taken["ids"].append({"id": "C_HAYUN", "stateKey": taken["ids"][0]["stateKey"], "from": "glossary", "by": OWNER})
    with pytest.raises(P.PlanError) as caught:
        L.plan_links(ROOT, episode, [taken], ep.current, by=OWNER, at=AT, reason="r", source="answer")
    assert (caught.value.code, caught.value.detail) == (L.ID_CONFLICT, {"ids": ["C_HAYUN"]}) and hayun != mira


def test_a6_an_episode_stored_with_one_id_in_two_links_is_refused_on_reading():
    ep = first()
    mira = key_of(ep, "미라")
    stored = ep.docs[P.link_path(ROOT, mira)]
    stored["doc"]["ids"].append({"id": "C_HAYUN", "stateKey": stored["doc"]["ids"][0]["stateKey"], "from": "glossary",
                                 "by": OWNER})
    with pytest.raises(P.PlanError) as caught:
        ep.episode()
    assert caught.value.code == L.ID_CONFLICT


@pytest.mark.parametrize("damage", ["no guard", "guard ids", "guard schema", "guard count", "link key", "link form"])
def test_links_and_a_guard_that_disagree_are_refused(damage):
    ep = first()
    guard = ep.docs[L.guard_path(ROOT)]
    hayun = key_of(ep, "하윤")
    if damage == "no guard":
        del ep.docs[L.guard_path(ROOT)]
    elif damage == "guard ids":
        guard["doc"]["ids"]["C_X"] = hayun
    elif damage == "guard schema":
        guard["doc"]["schema"] = "rc3LinkGuard/2"
    elif damage == "guard count":
        guard["doc"]["history"] = -1
    elif damage == "link key":
        ep.docs[P.link_path(ROOT, "chr_other")] = ep.docs.pop(P.link_path(ROOT, hayun))
    else:
        ep.docs[P.link_path(ROOT, hayun)] = {"doc": "x", "meta": {"rules": 1}}
    with pytest.raises(P.PlanError) as caught:
        ep.episode()
    assert caught.value.code == L.EPISODE_STORED


def test_an_empty_episode_has_no_guard_yet_and_its_first_write_creates_one():
    planned = Ep().resolve(qa.RUN_1)
    [guard] = [w for w in planned.links if w["path"] == L.guard_path(ROOT)]
    assert guard["op"] == "create" and P.read_doc(guard["data"])["schema"] == "rc3LinkGuard/1"
    later = first().resolve(qa.RUN_2)
    [guard] = [w for w in later.links if w["path"] == L.guard_path(ROOT)]
    assert guard["op"] == "set"


def test_a_link_that_does_not_fit_its_record_is_refused():
    ep = first()
    hayun = key_of(ep, "하윤")
    bad = copy.deepcopy(ep.link(hayun))
    bad["ids"][0]["stateKey"] = "st_none"
    for link, current in ((bad, ep.current), (ep.link(hayun), {})):
        with pytest.raises(P.PlanError) as caught:
            L.plan_links(ROOT, ep.episode(), [link], current, by=OWNER, at=AT, reason="r", source="answer")
        assert caught.value.code == L.LINK


@pytest.mark.parametrize(("given", "code"), [
    ({"by": "nobody"}, "WRITER"), ({"at": "today"}, "WRITER"), ({"reason": " "}, "WRITER"), ({"source": "import"}, "SOURCE"),
    ({"answers": []}, "ANSWERS"), ({"answers": [{"id": "C_X"}]}, "ANSWERS"),
])
def test_a_link_write_records_who_when_why_and_from_what(given, code):
    ep = first()
    kwargs = {"by": OWNER, "at": AT, "reason": "r", "source": "answer", **given}
    with pytest.raises(P.PlanError) as caught:
        L.plan_links(ROOT, ep.episode(), [], ep.current, **kwargs)
    assert caught.value.code == code


def test_the_answer_log_is_exactly_the_guards_count_in_order():
    ep = first()
    ep.commit(ep.resolve(qa.RUN_2))
    ep.commit(ep.answer(qa.RUN_2, ["C_TAEO"], {"answer": "not_same", "recordKey": key_of(ep, "도겸")}))
    docs = [(p.rsplit("/", 1)[1], d) for p, d in ep.docs.items() if p.startswith(f"{ROOT}/rc3LinkAnswers/")]
    assert len(L.answer_log(docs, 1)) == 1
    for bad, count in ((docs, 2), ([], 1), ([("000002", docs[0][1])], 1)):
        with pytest.raises(P.PlanError) as caught:
            L.answer_log(bad, count)
        assert caught.value.code == L.EPISODE_STORED


def test_a_series_place_is_no_episode():
    for call in (lambda: L.guard_path("series/s1"), lambda: L.episode_of("series/s1", [], None)):
        with pytest.raises(P.PlanError):
            call()


def test_states_ever_reads_every_version():
    history = {"versions": [{"content": {"states": [{"stateKey": "st_a"}]}}, {"content": {"states": [{"stateKey": "st_b"}, 3]}},
                            {"content": {}}]}
    assert L.states_ever(history) == {"st_a", "st_b"} and L.states_ever(None) == set()
    assert resolver.RESOLVER == "script:resolver"
