"""First records (finding M1V-D1, coordinator decision CD-79): ``POST /rc3-step3-records/start`` and the questions of
``GET /rc3-step3-records`` (``app/api/routes/rc3_step3_records.py``, ``app/services/rc3_step3_first_records.py``).

Run on the real M1 Store (``Rc3Step3Store``) over the Store tests' in-memory Firestore client, through the route's own
access checks. The project's own data (glossary, cards, identity records) comes from a fake of the Firestore services that
has read methods only, so a write to it cannot happen unnoticed (A7). The cast is QA-S1's hand-written one (P6).
Simultaneous starts against a real Firestore are in ``test_rc3_step3_first_records_emulator.py``.
"""

from __future__ import annotations

import ast
import asyncio
import copy
import hashlib
import inspect
import json
import re

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_step3_records as route
from app.config import get_settings
from app.core import rc3_step3_facts as facts
from app.core import rc3_step3_import as imp
from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_scope as SC
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_first_records as first
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_records_routes import (  # noqa: F401 - ``on`` and ``decides`` are fixtures used by name
    ADMIN,
    OWNER_USER,
    PROJECT_ID,
    STRANGER,
    answer_body,
    decides,
    on,
    proxied,
    status_of,
)
from tests.test_rc3_step3_store import run
from tests.test_rc3_step3_store_plan import OWNER_ID

ROOT = f"projects/{PROJECT_ID}"
CLEAN = {"records": 0, "links": 0, "linksRefused": 0, "questions": 0, "places": 0, "otherKind": 0, "unmatched": 0}
STEP3 = ("rc3Characters", "rc3Items", "rc3Links", "rc3LinkGuard", "rc3LinkHistory", "rc3LinkRequests", "rc3Step3")
HAYUN_CARD = {"id": "card_hayun", "category": "character", "name": "C_HAYUN", "rc3Aliases": ["C_HAYUN_OLD"],
              "designSheetImageRef": "s3://sheets/hayun.png"}
NECKLACE_CARD = {"id": "card_necklace", "category": "object", "name": "I_NECKLACE",
                 "designSheetImageRef": "s3://sheets/necklace.png"}
MIRA_AGE = {"C_MIRA": {"ageNote": "40대 중반"}}


class Sources:
    """The project's own data as the Firestore services read it: the glossary (``IdConverterService.get_data``), the cards
    and the identity records (``Rc3RunService``). Read methods only: any other use fails. ``reads`` says what was read."""

    def __init__(self, glossary=None, previous=None, cards=(), identity=None):
        self.glossary, self.previous = copy.deepcopy(glossary), copy.deepcopy(previous)
        self.cards, self.identity = copy.deepcopy(list(cards)), copy.deepcopy(identity or {})
        self.reads: list[str] = []

    def snapshot(self):
        return copy.deepcopy((self.glossary, self.previous, self.cards, self.identity))

    async def get_data(self, project_id):
        self.reads.append("glossary")
        if self.glossary is None and self.previous is None:
            return None
        return {"glossary": copy.deepcopy(self.glossary), "glossaryPrevious": copy.deepcopy(self.previous)}

    async def list_character_props(self, project_id):
        self.reads.append("cards")
        return [copy.deepcopy(c) for c in self.cards if c.get("category") == "character"]

    async def list_object_props(self, project_id):
        self.reads.append("cards")
        return [copy.deepcopy(c) for c in self.cards if c.get("category") == "object"]

    async def list_identity_records(self, project_id):
        self.reads.append("identity")
        return copy.deepcopy(self.identity)


def given(monkeypatch, sources):
    from app.services import firestore

    monkeypatch.setattr(firestore, "get_id_converter_service", lambda: sources)
    monkeypatch.setattr(firestore, "get_rc3_run_service", lambda: sources)
    return sources


def qa_project(monkeypatch, glossary=qa.RUN_1, **more):
    """QA-S1's first run as the glossary, 하윤's drawn card (which also links an older ID), the necklace's card, and an age
    note for 미라."""
    return given(monkeypatch, Sources(glossary, cards=more.pop("cards", [HAYUN_CARD, NECKLACE_CARD]),
                                      identity=more.pop("identity", MIRA_AGE), **more))


def start(user=OWNER_USER, project=PROJECT_ID):
    return run(route.start_records(route.Step3StartRequest(project_id=project), user))


def record_keys(docs):
    return sorted(p.rsplit("/", 1)[1] for p in docs if p.count("/") == 3 and p.split("/")[2] in ("rc3Characters", "rc3Items"))


def current(docs, key):
    store = route.get_store()
    read = run(store.read_record(ROOT, key, replay=True))
    assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], []), key
    return read, versions.current(read.history)


def by_name(docs):
    return {current(docs, key)[1]["names"]["display"]["ko"]: key for key in record_keys(docs)}


def links_of(docs):
    found = [(p.rsplit("/", 1)[1], d) for p, d in docs.items() if p.startswith(f"{ROOT}/rc3Links/")]
    return L.episode_of(ROOT, found, docs.get(L.guard_path(ROOT)))


def plan_now(sources, docs):
    """M1-5's plan of the project as it stands, read as the start reads it."""
    inputs = run(first.read_inputs(route.get_store(), ROOT, PROJECT_ID))
    return first.plan_of(PROJECT_ID, inputs), inputs


# --- the start ---------------------------------------------------------------------------------------------------------


def test_the_start_makes_the_glossarys_records_with_their_links(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    result = start()
    # FR-D1 (CD-81): the older ID 하윤's card links is written by the ``plan`` request, so nothing is left
    assert result["outcome"] == "written" and result["stored"] == "written"
    assert result["answer"] == {"made": 4, "attached": 0, "linked": 1, "questions": 0, "filled": 3,
                                "notWritten": CLEAN}
    names = by_name(db.docs)
    assert sorted(names) == ["도겸", "목걸이", "미라", "하윤"]
    episode = links_of(db.docs)
    assert episode.ids == {"C_HAYUN": names["하윤"], "C_MIRA": names["미라"], "C_DOGYEOM": names["도겸"],
                           "I_NECKLACE": names["목걸이"], "C_HAYUN_OLD": names["하윤"]}
    assert all(e["by"] == first.IMPORTER for link in episode.links.values() for e in link["ids"])
    assert SC.pin_path(PROJECT_ID) in db.docs


def test_a_started_record_is_what_the_import_plan_says(on, monkeypatch):
    """The end state of every record the plan made is M1-5's: its create content (sheets included), with its age
    suggestion; only the way there differs (the sheet comes by a ``sheet`` operation after the resolve's create)."""
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    start()
    assert sorted(r["recordKey"] for r in plan["requests"] if r["kind"] == "create") == record_keys(db.docs)
    suggested = {r["recordKey"]: r["ops"] for r in plan["requests"] if r["kind"] == "change"}
    for key in record_keys(db.docs):
        _, content = current(db.docs, key)
        expected = copy.deepcopy(next(r["content"] for r in plan["requests"] if r["kind"] == "create" and r["recordKey"] == key))
        for op in suggested.get(key, []):
            state = op["where"].split(".")[1]
            fact = next(s for s in content["states"] if s["stateKey"] == state)["appearance"]["apparentAge"]
            assert (fact["origin"], fact["by"], fact["text"]) == (facts.SUGGESTED, first.IMPORTER, op["text"])
            next(s for s in expected["states"] if s["stateKey"] == state)["appearance"]["apparentAge"] = fact
        assert content == expected, key
    names = by_name(db.docs)
    assert current(db.docs, names["하윤"])[1]["states"][0]["sheet"] == {"cardId": "card_hayun"}
    assert current(db.docs, names["목걸이"])[1]["sheet"] == {"cardId": "card_necklace"}


def test_every_imported_fact_stays_a_suggestion_and_nothing_is_approved(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    start()
    for key in record_keys(db.docs):
        read, content = current(db.docs, key)
        head = read.history["head"]
        assert head["approvedVersion"] is None and head["pendingVersion"] == 1 and versions.waiting(read.history)
        for where, fact in versions.facts_of(content).items():
            assert fact["origin"] in (facts.SUGGESTED, facts.UNKNOWN), where
            if fact["origin"] == facts.SUGGESTED:
                assert fact["by"] == first.IMPORTER
        kinds = {d["kind"] for d in read.history["decisions"]}
        assert kinds <= {versions.CREATE, versions.PROPOSE, versions.EDIT}, kinds  # never approve or discard
        assert all(d["by"] == first.IMPORTER for d in read.history["decisions"])


def test_nothing_outside_step3_is_written_and_the_projects_data_is_only_read(on, monkeypatch):
    """A7: the glossary, the cards and the identity records are read, never written; every document that was there
    before is as it was; what is new is Step 3's own."""
    db = on
    sources = qa_project(monkeypatch)
    db.docs[f"{ROOT}/idConverter/data"] = {"glossary": copy.deepcopy(qa.RUN_1)}
    db.docs[f"{ROOT}/propDesigner/settings/props/card_hayun"] = copy.deepcopy(HAYUN_CARD)
    db.docs[f"{ROOT}/rc3Identity/C_MIRA"] = copy.deepcopy(MIRA_AGE["C_MIRA"])
    before, data_before = copy.deepcopy(db.docs), sources.snapshot()
    start()
    assert sources.snapshot() == data_before
    assert {path: db.docs[path] for path in before} == before
    new = set(db.docs) - set(before)
    assert new and all(p.split("/")[2] in STEP3 for p in new), sorted(p for p in new if p.split("/")[2] not in STEP3)


def test_a_second_start_plans_nothing_new_and_writes_nothing(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    start()
    plan, _ = plan_now(sources, db.docs)
    assert plan["requests"] == []
    before = copy.deepcopy(db.docs)
    again = start()
    assert again["answer"]["made"] == again["answer"]["filled"] == again["answer"]["notWritten"]["records"] == 0
    assert again["outcome"] == "nothing_new" and again["answer"]["notWritten"] == CLEAN  # FR-D1: the older ID is written
    assert db.docs == before


def test_the_same_start_sent_twice_at_once_makes_one_set_of_records(on, monkeypatch):
    db = on
    qa_project(monkeypatch)

    async def both():
        call = route.Step3StartRequest(project_id=PROJECT_ID)
        return await asyncio.gather(route.start_records(call, OWNER_USER), route.start_records(call, OWNER_USER))

    results = run(both())
    assert len(record_keys(db.docs)) == 4
    assert sorted(r["stored"] for r in results) in (["repeat", "written"], ["written", "written"])
    for key in record_keys(db.docs):
        read, _ = current(db.docs, key)
        assert read.history["head"]["decisions"] in (1, 2)  # created, then at most one change of sheets and suggestions
    assert len(links_of(db.docs).ids) == 5  # with the older ID of 하윤's card, written once (FR-D1)


def test_a_glossary_with_nothing_to_make_writes_nothing(on, monkeypatch):
    db = on
    given(monkeypatch, Sources(None))
    before = copy.deepcopy(db.docs)
    result = start()
    assert result["outcome"] == "nothing_new" and db.docs == before


# --- access ----------------------------------------------------------------------------------------------------------


def _untouched(db, sources, monkeypatch):
    """Nothing of the project's data or of Step 3 may be read, and nothing written."""
    before = copy.deepcopy(db.docs)
    monkeypatch.setattr(first, "read_inputs", lambda *a: pytest.fail("the project was read"))
    return lambda: db.docs == before and sources.reads == []


@pytest.mark.parametrize("which", ["rc3_step3_foundation_enabled", "rc3_step3_records_enabled"])
def test_the_start_is_not_found_while_a_switch_is_off(on, monkeypatch, which):
    sources = qa_project(monkeypatch)
    unchanged = _untouched(on, sources, monkeypatch)
    monkeypatch.setattr(get_settings(), which, False)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        404, "step3_records_disabled")
    assert unchanged()


@pytest.mark.parametrize(("who", "project", "expected"), [
    ("owner", "elsewhere", (403, "forbidden")),  # not on the opt-in list
    ("owner", "IvPqLgt2BOLTYtxQHMAu", (403, "forbidden")),  # the frozen evidence project, even when listed
    ("stranger", PROJECT_ID, (403, "forbidden")),
    ("admin", PROJECT_ID, (403, "forbidden")),  # an admin is not the owner
])
def test_the_start_is_refused_before_anything_is_read(on, monkeypatch, who, project, expected):
    sources = qa_project(monkeypatch)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_projects_csv", f"{PROJECT_ID}, IvPqLgt2BOLTYtxQHMAu")
    unchanged = _untouched(on, sources, monkeypatch)
    user = {"owner": OWNER_USER, "stranger": STRANGER, "admin": ADMIN}[who]
    assert status_of(route.start_records(route.Step3StartRequest(project_id=project), user)) == expected
    assert unchanged()


def test_the_owner_not_on_the_writers_list_starts_nothing(on, monkeypatch):
    sources = qa_project(monkeypatch)
    unchanged = _untouched(on, sources, monkeypatch)
    monkeypatch.setattr(get_settings(), "rc3_step3_records_writers_csv", ADMIN.uid)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        403, "not_a_writer")
    assert unchanged()


def test_a_writer_the_stores_approver_list_does_not_name_starts_nothing(on, monkeypatch):
    """The same bar as a change of the person's own: the Store refuses a person not on its approver allowlist."""
    sources = qa_project(monkeypatch)
    monkeypatch.setattr(route, "_store", S.Rc3Step3Store(route._client, approvers=("someone_else",)))
    unchanged = _untouched(on, sources, monkeypatch)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        403, "not_approver")
    assert unchanged()


def test_who_writes_is_the_importer_set_by_the_server_and_the_root_the_checked_project(on, monkeypatch):
    qa_project(monkeypatch)
    store = route.get_store()
    seen = []
    real_links, real_submit = store.submit_links, store.submit

    async def links_spy(body, *, root, by, session_ref=None):
        seen.append(("links", root, by, session_ref))
        return await real_links(body, root=root, by=by, session_ref=session_ref)

    async def submit_spy(raw, *, root, by, session_ref=None):
        seen.append(("submit", root, by, session_ref))
        return await real_submit(raw, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", links_spy)
    monkeypatch.setattr(store, "submit", submit_spy)
    start()
    assert seen and {(root, by, ref) for _, root, by, ref in seen} == {(ROOT, "script:import", None)}
    # the resolve first, then the plan request (FR-D1, CD-81: 하윤's card's older ID), then the changes
    assert [kind for kind, *_ in seen] == ["links", "links", "submit", "submit", "submit"]


def test_the_start_needs_no_session_reference_because_it_decides_nothing(on, monkeypatch):
    """The Store asks a session reference only of approve, discard, confirm and an answer. The start's route takes none,
    and it writes with none."""
    assert "session_ref" not in inspect.signature(route.start_records).parameters
    qa_project(monkeypatch)
    assert start()["stored"] == "written"


def test_a_project_in_a_series_is_refused_plainly_and_nothing_is_written(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    db.docs[SC.project_root(PROJECT_ID)] = {"seriesId": "series1"}
    before = copy.deepcopy(db.docs)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        409, "series_gate_closed")
    assert db.docs == before and sources.reads == []  # the Store's scope is asked before the project's own data
    assert SC.SERIES_GATE_OPEN is False


# --- preflight, staleness, refusals ---------------------------------------------------------------------------------


@pytest.mark.parametrize("make", ["long_name", "long_age_note"])
def test_a_plan_the_store_would_refuse_in_any_part_writes_nothing_at_all(on, monkeypatch, make):
    """C1: a name past the Store's limit refuses the resolve's create; an age note past the fact limit refuses only a
    follow-up change. Either way the whole start is refused before the first write: no record, no link, no pin."""
    db = on
    glossary = copy.deepcopy(qa.RUN_1)
    identity = copy.deepcopy(MIRA_AGE)
    if make == "long_name":
        glossary[2]["name"] = "도" * 201
    else:
        identity["C_MIRA"]["ageNote"] = "중" * 1001
    qa_project(monkeypatch, glossary=glossary, identity=identity)
    before = copy.deepcopy(db.docs)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        409, "not_importable")
    assert db.docs == before


def test_inputs_that_keep_moving_are_answered_busy_and_nothing_is_written(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    names = iter(f"하윤{n}" for n in range(10))
    real = sources.get_data

    async def moving(project_id):
        sources.glossary[0]["name"] = next(names)
        return await real(project_id)

    monkeypatch.setattr(sources, "get_data", moving)
    before = copy.deepcopy(db.docs)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (503, "busy")
    assert db.docs == before and sources.reads.count("glossary") == first.READINGS


def test_inputs_that_moved_once_are_read_again_and_the_start_goes_on(on, monkeypatch):
    sources = qa_project(monkeypatch)
    real, calls = sources.get_data, []

    async def once(project_id):
        calls.append(project_id)
        if len(calls) == 1:
            sources.glossary[0]["name"] = "하윤"  # the first reading is of the glossary before a save landed
            out = await real(project_id)
            out["glossary"][0]["name"] = "하 윤"
            return out
        return await real(project_id)

    monkeypatch.setattr(sources, "get_data", once)
    assert start()["answer"]["made"] == 4 and len(calls) == 3


def test_a_refused_import_plan_is_not_importable_and_nothing_is_written(on, monkeypatch):
    db = on
    qa_project(monkeypatch)

    def refused(*a, **k):
        raise imp.ImportRefused("KNOWN", "a link names a series record")

    monkeypatch.setattr(imp, "plan", refused)
    before = copy.deepcopy(db.docs)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        409, "not_importable")
    assert db.docs == before


@pytest.mark.parametrize(("result", "expected"), [
    (S.StoreResult(S.REFUSED, code="ID_CONFLICT"), (409, "id_conflict")),
    (S.StoreResult(S.REFUSED, code="STORE_WRITES", defect=True), (500, "defect")),
    (S.StoreResult(S.BUSY, code="COLLIDED"), (503, "busy")),
])
def test_a_resolve_the_store_did_not_carry_out_is_worded_and_nothing_follows(on, monkeypatch, result, expected):
    qa_project(monkeypatch)
    store = route.get_store()

    async def refusing(body, *, root, by, session_ref=None):
        return result

    monkeypatch.setattr(store, "submit_links", refusing)
    monkeypatch.setattr(store, "submit", lambda *a, **k: pytest.fail("a change after a resolve that did not land"))
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == expected


def test_an_unknown_error_of_the_store_is_not_hidden(on, monkeypatch):
    qa_project(monkeypatch)

    async def broken(root):
        raise RuntimeError("not a refusal")

    monkeypatch.setattr(route.get_store(), "read_for_import", broken)
    with pytest.raises(RuntimeError):
        start()


def test_a_planner_refusal_of_the_episode_read_is_not_importable(on, monkeypatch):
    qa_project(monkeypatch)

    async def unreadable(root):
        raise P.PlanError("HISTORY", "a linked record's history cannot be read")

    monkeypatch.setattr(route.get_store(), "read_for_import", unreadable)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        409, "not_importable")


def test_a_record_that_is_not_as_the_plan_expects_gets_no_sheets_or_suggestions(on, monkeypatch):
    """A record the importer created whose content is not the plan's (less its sheets) is not this plan's: no fill. FRR-6:
    each one that had something to add is counted (``unmatched``), never left unsaid."""
    db = on
    qa_project(monkeypatch)
    store = route.get_store()
    real = store.read_for_import
    calls = []

    async def other(root):
        read = await real(root)
        calls.append(root)
        if len(calls) > 2:  # the reading after the resolve
            for known in read["known"]:
                known["record"]["names"]["display"] = {"ko": "다른 이름"}
        return read

    monkeypatch.setattr(store, "read_for_import", other)
    result = start()
    assert result["answer"]["filled"] == 0 and result["answer"]["notWritten"]["records"] == 0
    assert result["answer"]["notWritten"]["unmatched"] == 3 and result["outcome"] == "partial"
    for key in record_keys(db.docs):
        assert current(db.docs, key)[0].history["head"]["decisions"] == 1


def test_a_change_the_store_refuses_is_counted_and_the_rest_goes_on(on, monkeypatch):
    qa_project(monkeypatch)
    store = route.get_store()

    async def refusing(raw, *, root, by, session_ref=None):
        return S.StoreResult(S.REFUSED, code="STALE")

    monkeypatch.setattr(store, "submit", refusing)
    result = start()
    assert result["answer"]["made"] == 4 and result["answer"]["filled"] == 0
    assert result["answer"]["notWritten"]["records"] == 3


# --- why the resolve makes the records ------------------------------------------------------------------------------


def test_creates_then_a_resolve_would_make_every_person_twice(on, monkeypatch):
    """The probe behind the design (01-design §1): the plan's creates sent first leave records with no link, and the
    resolve, which knows records only by their links, makes each one again under the next key. So the start does not."""
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    store = route.get_store()
    for n, request in enumerate(r for r in plan["requests"] if r["kind"] == "create"):
        body = {**request, "requestId": f"probe_{n:04d}"}
        assert run(store.submit(first.raw(body), root=ROOT, by=first.IMPORTER)).outcome == S.WRITTEN
    body = {"requestId": "probe_resolve", "kind": "resolve", "reason": "probe", "run": resolver.entries(qa.RUN_1)}
    assert run(store.submit_links(body, root=ROOT, by=first.IMPORTER)).answer["new"] == 4
    assert len(record_keys(db.docs)) == 8  # every one twice


# --- the pieces --------------------------------------------------------------------------------------------------------


def test_request_ids_are_made_from_what_was_read_and_what_they_are():
    plan = {"read": {"glossary": "a" * 64}}
    one = first.request_id(plan, ["k1"], "resolve")
    assert re.fullmatch(r"imp_[0-9a-f]{32}", one) and one == first.request_id(copy.deepcopy(plan), ["k1"], "resolve")
    assert len({one, first.request_id(plan, ["k2"], "resolve"), first.request_id(plan, ["k1"], "change", "chr_1"),
                first.request_id({"read": {"glossary": "b" * 64}}, ["k1"], "resolve")}) == 4
    assert re.fullmatch(P._REQUEST_ID.pattern if hasattr(P._REQUEST_ID, "pattern") else P._REQUEST_ID, f"{one}_001")


def test_bare_takes_every_sheet_away_and_sheet_ops_give_every_one_back():
    content = {"kind": "prop", "sheet": {"cardId": "c1"}}
    assert first.bare(content) == {"kind": "prop", "sheet": None} and content["sheet"] == {"cardId": "c1"}
    assert first.sheet_ops(content) == [{"op": "sheet", "cardId": "c1"}]
    person = {"kind": "person", "states": [{"stateKey": "s1", "sheet": {"cardId": "c2"}}, {"stateKey": "s2", "sheet": None}]}
    assert first.bare(person)["states"] == [{"stateKey": "s1", "sheet": None}, {"stateKey": "s2", "sheet": None}]
    assert first.sheet_ops(person) == [{"op": "sheet", "cardId": "c2", "stateKey": "s1"}]
    assert first.sheet_ops(first.bare(person)) == [] and "sheet" not in first.bare({"kind": "person", "states": []})


def test_what_the_plan_request_carries_is_the_plans_link_ids_beyond_the_run_and_what_step3_holds():
    """FR-D1: the ``plan`` request's links are the plan's IDs the glossary's run does not carry and Step 3 does not hold
    yet, each with its record and state; its run names each one: the glossary before for an ID it lists, else the ID
    unnamed, typed by its card. An ID the glossary before names as another kind is left out and counted."""
    plan = {"requests": [{"kind": "create", "recordKey": "chr_1", "content": {"kind": "person"}},
                         {"kind": "change", "recordKey": "chr_1"}],
            "links": [{"recordKey": "chr_1", "ids": [
                {"id": "A", "stateKey": "st_1", "from": "glossary", "by": first.IMPORTER},
                {"id": "PAST", "stateKey": "st_1", "from": "glossary", "by": first.IMPORTER},
                {"id": "ALIAS", "stateKey": "st_1", "from": "script", "by": first.IMPORTER},
                {"id": "THING", "stateKey": "st_1", "from": "glossary", "by": first.IMPORTER}]},
                      {"recordKey": "itm_9", "ids": [{"id": "HELD", "stateKey": None, "from": "glossary", "by": "x"},
                                                     {"id": "OLD_ITEM", "stateKey": None, "from": "script", "by": "x"}]}],
            "questions": [{"source": "glossary"}, {"source": "card"}, {"source": "card"}]}
    known = [{"record": {"recordKey": "itm_9", "kind": "prop"}, "link": {"recordKey": "itm_9", "ids": [
        {"id": "HELD", "stateKey": None, "from": "glossary", "by": "script:resolver"}]}}]
    previous = [{"name": "하윤", "type": "CHARACTER", "variants": [{"id": "PAST", "ageCategory": "teenager"}]},
                {"name": "물건", "type": "ITEM", "variants": [{"id": "THING"}]}]
    cards = [{"id": "c1", "category": "character", "name": "A", "rc3Aliases": [" ALIAS "]},
             {"id": "c2", "category": "object", "name": "OLD_ITEM"}]
    inputs = {"previous": previous, "cards": cards, "known": known}
    links, run_, other = first.planned_links(plan, inputs, [{"ids": [{"id": "A"}]}])
    assert links == [{"recordKey": "chr_1", "ids": [{"id": "PAST", "stateKey": "st_1", "from": "glossary"},
                                                    {"id": "ALIAS", "stateKey": "st_1", "from": "script"}]},
                     {"recordKey": "itm_9", "ids": [{"id": "OLD_ITEM", "stateKey": None, "from": "script"}]}]
    assert run_ == [{"name": "하윤", "type": "CHARACTER", "role": None, "from": "glossary",
                     "ids": [{"id": "PAST", "ageCategory": "teenager"}]},
                    {"name": "", "type": "CHARACTER", "role": None, "from": "script", "ids": [{"id": "ALIAS", "ageCategory": None}]},
                    {"name": "", "type": "ITEM", "role": None, "from": "script", "ids": [{"id": "OLD_ITEM", "ageCategory": None}]}]
    assert other == 1  # THING: a person's ID in the plan, a thing in the glossary before
    assert first.phase2_questions(plan) == 2
    # an entry of the glossary before that names two planned IDs is in the run once (else the Store refuses it twice)
    two = {**plan, "links": [{"recordKey": "chr_1", "ids": [
        {"id": "PAST", "stateKey": "st_1", "from": "glossary", "by": first.IMPORTER},
        {"id": "PAST_2", "stateKey": "st_2", "from": "glossary", "by": first.IMPORTER}]}]}
    both = [{**previous[0], "variants": [{"id": "PAST", "ageCategory": "teenager"}, {"id": "PAST_2", "ageCategory": "adult"}]}]
    links, run_, other = first.planned_links(two, {**inputs, "previous": both}, [])
    assert [len(link["ids"]) for link in links] == [2] and len(run_) == 1 and other == 0


def test_a_cards_ids_are_typed_by_its_category_whatever_else_it_holds():
    cards = [None, "card", {"category": "background", "name": "A"},
             {"category": "character", "name": None, "rc3Aliases": "B"},
             {"category": "object", "name": " C ", "rc3Aliases": ["", 7, "D", " "]},
             {"category": "character", "name": "D"}]
    assert first._card_types(cards) == {"C": {"ITEM"}, "D": {"ITEM", "CHARACTER"}}
    assert first._card_types(None) == {} and first._card_types({"name": "A"}) == {}


def test_the_reasons_the_store_records_are_pinned():
    assert first.PLAN_REASON == "Linked to the IDs of older sheets this project already had. Nothing is approved."


def test_two_readings_are_the_same_only_when_every_digest_and_every_key_is():
    a = ({"read": {"glossary": "x"}}, {"taken": ["k1"]})
    assert first.same_reading(a, copy.deepcopy(a))
    assert not first.same_reading(a, ({"read": {"glossary": "y"}}, {"taken": ["k1"]}))
    assert not first.same_reading(a, ({"read": {"glossary": "x"}}, {"taken": ["k1", "k2"]}))


def test_the_start_request_takes_a_project_and_nothing_else():
    body = route.Step3StartRequest(project_id=PROJECT_ID, by="owner:someone", glossary=[])
    assert body.model_dump() == {"project_id": PROJECT_ID}


# --- the questions of the list --------------------------------------------------------------------------------------


def test_before_the_start_a_glossary_of_new_people_asks_nothing(on, monkeypatch):
    qa_project(monkeypatch)
    listed = run(route.list_records(PROJECT_ID, OWNER_USER))
    assert listed["records"] == [] and listed["questions"] == [] and listed["available"]["change"] is True


def test_the_list_gives_the_resolvers_open_questions_in_the_shape_answer_takes(decides, monkeypatch):
    db = decides
    sources = qa_project(monkeypatch)
    start()
    sources.glossary = copy.deepcopy(qa.RUN_2)  # Step 1 ran again: 태오 is named for the first time
    listed = run(route.list_records(PROJECT_ID, OWNER_USER))
    stored = run(route.get_store().questions(ROOT, resolver.entries(qa.RUN_2)))["questions"]
    assert listed["questions"] == stored and [q["name"] for q in stored] == ["태오"]
    for question in listed["questions"]:
        assert set(question) == {"name", "type", "role", "from", "ids"}
        for asked in question["ids"]:
            assert set(asked) == {"id", "ageCategory", "why", "candidates"}
            assert all(set(c) == {"recordKey", "stateKey", "why"} for c in asked["candidates"])
    ids = [i["id"] for i in listed["questions"][0]["ids"]]
    answered = run(route.answer_question(answer_body(question_ids=ids, reply={"answer": "new"}), OWNER_USER, proxied()))
    assert answered["outcome"] == "written"
    assert run(route.list_records(PROJECT_ID, OWNER_USER))["questions"] == []
    assert len(record_keys(db.docs)) == 5


def test_a_question_of_several_ids_is_answered_for_one_id_with_all_its_ids_named(decides, monkeypatch):
    """FR-F1: the Store finds a question by exactly its IDs, and the reply says which of them it is about."""
    db = decides
    sources = qa_project(monkeypatch)
    start()
    sources.glossary = copy.deepcopy(qa.RUN_1) + [
        {"name": "태오", "type": "CHARACTER", "role": "supporting",
         "variants": [{"id": "C_TAEO_KID", "ageCategory": "young_child"}, {"id": "C_TAEO", "ageCategory": "young_adult"}]}]
    [question] = run(route.list_records(PROJECT_ID, OWNER_USER))["questions"]
    ids = sorted(i["id"] for i in question["ids"])
    assert ids == ["C_TAEO", "C_TAEO_KID"]
    one = answer_body(question_ids=["C_TAEO"], reply={"answer": "new", "ids": ["C_TAEO"]})
    assert status_of(route.answer_question(one, OWNER_USER, proxied()))[0] == 409  # one ID of two: no such question
    whole = answer_body(question_ids=ids, reply={"answer": "new", "ids": ["C_TAEO"]})
    assert run(route.answer_question(whole, OWNER_USER, proxied()))["outcome"] == "written"
    [left] = run(route.list_records(PROJECT_ID, OWNER_USER))["questions"]
    assert [i["id"] for i in left["ids"]] == ["C_TAEO_KID"]
    assert len(record_keys(db.docs)) == 5


def test_a_project_in_a_series_lists_no_question_and_reads_as_before(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    db.docs[SC.project_root(PROJECT_ID)] = {"seriesId": "series1"}
    listed = run(route.list_records(PROJECT_ID, OWNER_USER))
    assert listed["records"] == [] and listed["questions"] == []


def test_an_error_while_listing_questions_that_names_no_refusal_is_not_hidden(on, monkeypatch):
    qa_project(monkeypatch)

    async def broken(root, run_entries):
        raise RuntimeError("not a refusal")

    monkeypatch.setattr(route.get_store(), "questions", broken)
    with pytest.raises(RuntimeError):
        run(route.list_records(PROJECT_ID, OWNER_USER))


def test_the_questions_are_read_only(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    start()
    sources.glossary = copy.deepcopy(qa.RUN_2)
    before = copy.deepcopy(db.docs)
    run(route.list_records(PROJECT_ID, OWNER_USER))
    assert db.docs == before


def test_the_store_read_for_the_import_is_the_episode_at_one_moment(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    start()
    store = route.get_store()
    read = run(store.read_for_import(ROOT))
    assert set(read) == {"known", "answers", "taken", "logs"}
    assert sorted(read["logs"]) == record_keys(db.docs)
    mira = read["logs"][by_name(db.docs)["미라"]]
    assert mira["decisions"] == 2 and mira["first"]["kind"] == versions.CREATE and mira["first"]["by"] == first.IMPORTER
    assert mira["first"]["reason"].startswith(first.RESOLVE_REASON) and mira["first"]["at"]
    assert read["logs"][by_name(db.docs)["도겸"]]["decisions"] == 1  # nothing to fill
    assert sorted(k["record"]["recordKey"] for k in read["known"]) == record_keys(db.docs) == read["taken"]
    assert read["answers"] == []
    with pytest.raises(P.PlanError) as refused:
        run(store.read_for_import("series/s1"))
    assert refused.value.code == SC.SERIES_GATE_CLOSED


def test_the_store_refuses_a_person_off_its_list_and_never_a_machine():
    store = S.Rc3Step3Store(object(), approvers=(OWNER_ID,))
    assert store.refuses("owner:someone") and not store.refuses(f"owner:{OWNER_ID}")
    assert not store.refuses(first.IMPORTER) and not store.refuses(resolver.RESOLVER)


def test_nothing_here_builds_a_request_for_a_model_or_a_picture():
    source = inspect.getsource(first)
    for word in ("call_stage", "generate", "gemini", "imagen", "openai", "elevenlabs", "fal_", "get_db", "asyncclient"):
        assert word not in source.lower()
    writes = {"set", "update", "delete", "create", "batch", "save_identity_record", "update_glossary", "create_sheet_copy"}
    called = {n.func.attr for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert not called & writes, called & writes  # A7: the project's data is only read; the Store writes Step 3
    assert json.loads(first.raw({"a": "하윤"}).decode("utf-8")) == {"a": "하윤"}


# --- added after the targeted mutation campaign (02-mutants.md): each closes a gap a survivor showed ---------------


def test_a_later_start_attaches_new_ids_of_known_people_and_counts_the_questions(on, monkeypatch):
    """Step 1 ran again: 하윤 and the necklace come under new IDs (attached), 태오 is asked. Nothing is made, the start
    still wrote (links)."""
    db = on
    sources = qa_project(monkeypatch)
    start()
    sources.glossary = copy.deepcopy(qa.RUN_2)
    again = start()
    # 하윤's card now holds an ID of the glossary before (C_HAYUN): an older card, so M1-5's phase 2 reads its other ID
    # too. Before CD-81 that ID was a question /answer cannot answer and a link no Store request wrote (FR-D1); now the
    # first start's ``plan`` request linked it, so phase 2 holds it and nothing is left. (The count before CD-81 also
    # named IDs Step 3 already held: a defect, 03-build-report.)
    assert again["outcome"] == "written"
    assert again["answer"] == {"made": 0, "attached": 2, "linked": 0, "questions": 1, "filled": 0, "notWritten": CLEAN}
    assert links_of(db.docs).ids["C_YUN"] == by_name(db.docs)["하윤"]


def test_one_person_with_an_age_note_is_made_and_filled_and_the_start_says_written(on, monkeypatch):
    given(monkeypatch, Sources([qa.RUN_1[1]], identity=MIRA_AGE))
    result = start()
    assert result["outcome"] == "written" and (result["answer"]["made"], result["answer"]["filled"]) == (1, 1)


def test_the_fill_says_why_in_the_records_log(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    start()
    read, _ = current(db.docs, by_name(db.docs)["미라"])
    reasons = [d["reason"] for d in read.history["decisions"]]
    # FRR-3: who started it is in the reason the Store records (never a session)
    assert reasons == [f"{imp.CREATE_REASON} Started by owner:{OWNER_ID}.",
                       f"Linked to the sheets and age notes this project already had. Nothing is approved. Started by "
                       f"owner:{OWNER_ID}."]


def test_who_started_is_logged_and_a_refusal_too(on, monkeypatch, caplog):
    qa_project(monkeypatch)
    caplog.set_level("INFO")
    start()
    assert f"[STEP3-START] {ROOT} started by owner:{OWNER_ID}" in caplog.text
    caplog.clear()

    async def unreadable(root):
        raise P.PlanError("HISTORY", "a linked record's history cannot be read")

    monkeypatch.setattr(route.get_store(), "read_for_import", unreadable)
    status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER))
    assert "the Store refused reading the episode: HISTORY" in caplog.text


def test_a_refused_plan_is_logged_with_nothing_written(on, monkeypatch, caplog):
    qa_project(monkeypatch)
    monkeypatch.setattr(imp, "plan", lambda *a, **k: (_ for _ in ()).throw(imp.ImportRefused("KNOWN", "series link")))
    status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER))
    assert "nothing written: not_importable: import KNOWN" in caplog.text


@pytest.mark.parametrize("where", ["start", "list"])
def test_a_value_error_that_names_no_refusal_is_not_hidden(on, monkeypatch, where):
    qa_project(monkeypatch)

    async def broken(*args):
        raise ValueError("no code: a bug, not a refusal")

    monkeypatch.setattr(route.get_store(), "read_for_import" if where == "start" else "questions", broken)
    with pytest.raises(ValueError, match="no code"):
        start() if where == "start" else run(route.list_records(PROJECT_ID, OWNER_USER))


def test_a_question_listing_the_store_refuses_is_logged(on, monkeypatch, caplog):
    db = on
    qa_project(monkeypatch)
    caplog.set_level("INFO")
    db.docs[SC.project_root(PROJECT_ID)] = {"seriesId": "series1"}
    run(route.list_records(PROJECT_ID, OWNER_USER))
    assert f"[STEP3-RECORDS] {ROOT}: no questions listed: SERIES_GATE_CLOSED" in caplog.text


def _pin_elsewhere(db):
    db.docs[SC.pin_path(PROJECT_ID)] = SC.pin_doc("series/other", PROJECT_ID, by=first.IMPORTER, at=S.server_time())


@pytest.mark.parametrize(("arrange", "code"), [
    (lambda db: db.docs.pop(SC.project_root(PROJECT_ID)), "no_project"),
    (lambda db: db.docs.__setitem__(SC.project_root(PROJECT_ID), {"seriesId": "not an id!"}), "series_id"),
    (lambda db: db.docs.__setitem__(SC.pin_path(PROJECT_ID), {"doc": {}, "meta": {}}), "pin_stored"),
    (_pin_elsewhere, "scope_moved"),
])
def test_each_scope_refusal_of_the_store_is_worded_by_its_own_code(on, monkeypatch, arrange, code):
    db = on
    qa_project(monkeypatch)
    arrange(db)
    before = copy.deepcopy(db.docs)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (409, code)
    assert db.docs == before


def test_a_resolve_the_store_did_not_carry_out_reads_and_fills_nothing(on, monkeypatch):
    qa_project(monkeypatch)
    store = route.get_store()

    async def refusing(body, *, root, by, session_ref=None):
        return S.StoreResult(S.REFUSED, code="ID_CONFLICT")

    async def no_read(*a, **k):
        pytest.fail("a record was read after a resolve that did not land")

    monkeypatch.setattr(store, "submit_links", refusing)
    monkeypatch.setattr(store, "read_record", no_read)
    result, summary = run(first.start(store, ROOT, PROJECT_ID, f"owner:{OWNER_ID}"))
    assert result.outcome == S.REFUSED
    assert summary == {"made": 0, "attached": 0, "linked": 0, "questions": 0, "filled": 0,
                       "notWritten": {**CLEAN, "links": 1}}


def test_a_refused_change_is_logged(on, monkeypatch, caplog):
    qa_project(monkeypatch)
    store = route.get_store()

    async def refusing(raw, *, root, by, session_ref=None):
        return S.StoreResult(S.REFUSED, code="STALE")

    monkeypatch.setattr(store, "submit", refusing)
    start()
    assert "sheets and suggestions not added: refused STALE" in caplog.text


def _log(decisions=1, kind="create", by="script:import", reason=None, at="2026-12-05T00:00:00.000000+00:00"):
    said = f"{first.RESOLVE_REASON} Started by owner:u1." if reason is None else reason
    return {"decisions": decisions, "first": {"kind": kind, "by": by, "at": at, "reason": said}}


def test_untouched_records_are_the_importers_creates_with_nothing_since():
    logs = {"k_ok": _log(), "k_plain": _log(reason=first.RESOLVE_REASON), "k_two": _log(decisions=2),
            "k_owner": _log(by="owner:u1"), "k_resolver": _log(by="script:resolver"), "k_other": _log(reason="answered"),
            "k_change": _log(kind="propose"), "k_none": {"decisions": 1, "first": {**_log()["first"], "reason": None}}}
    assert first.untouched(logs) == ["k_ok", "k_plain"]


def test_a_fills_id_is_the_records_own_and_pinned():
    log = _log()
    seen = '{"created":"2026-12-05T00:00:00.000000+00:00","fill":"chr_1","version":1}'
    assert first.fill_id("chr_1", log) == "imp_" + hashlib.sha256(seen.encode("utf-8")).hexdigest()[:32]
    assert first.fill_id("chr_2", log) != first.fill_id("chr_1", log)
    assert first.fill_id("chr_1", _log(at="2026-12-06T00:00:00.000000+00:00")) != first.fill_id("chr_1", log)


def test_fills_are_made_only_for_untouched_records_whose_content_is_the_plans(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, inputs = plan_now(sources, db.docs)
    body = {"requestId": "probe_resolve", "kind": "resolve", "reason": first.RESOLVE_REASON, "run": resolver.entries(qa.RUN_1)}
    run(route.get_store().submit_links(body, root=ROOT, by=first.IMPORTER))
    now = run(route.get_store().read_for_import(ROOT))
    fills, unmatched = first.fills_for(PROJECT_ID, inputs, now, "owner:u1")
    assert unmatched == 0
    expected = {c["recordKey"]: c["change"]["ops"] for c in first.carried_out(plan, inputs["taken"]) if c["change"]}
    assert {f["recordKey"]: f["ops"] for f in fills} == expected and len(fills) == 3
    for fill in fills:
        assert fill["requestId"] == first.fill_id(fill["recordKey"], now["logs"][fill["recordKey"]])
        assert (fill["kind"], fill["decisions"], fill["reason"]) == ("change", 1, f"{first.FILL_REASON} Started by owner:u1.")
    assert first.fills_for(PROJECT_ID, inputs, {**now, "logs": {}}, "owner:u1") == ([], 0)  # nothing untouched
    monkeypatch.setattr(imp, "plan", lambda *a, **k: (_ for _ in ()).throw(imp.ImportRefused("PLAN", "x")))
    assert first.fills_for(PROJECT_ID, inputs, now, "owner:u1") == ([], 0)  # a refused plan: no fill, nothing known


def test_fills_keep_the_untouched_keys_free_and_the_others_taken(monkeypatch):
    seen = {}

    def spy(project_id, **given):
        seen.update(given)
        raise imp.ImportRefused("PLAN", "stop here")

    monkeypatch.setattr(imp, "plan", spy)
    now = {"logs": {"k1": _log(), "k2": _log(decisions=2)}, "taken": ["k1", "k2", "k3"], "known": []}
    first.fills_for(PROJECT_ID, {"glossary": [], "previous": None, "cards": [], "identity": {}}, now, "owner:u1")
    assert seen["taken"] == ["k2", "k3"] and seen["known"] == () and seen["answers"] == () and seen["backgrounds"] is None


def test_the_requests_carried_out_are_numbered_as_the_resolve_numbers_its_own(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, inputs = plan_now(sources, db.docs)
    taken = inputs["taken"]
    carried = first.carried_out(plan, taken)
    resolve_id = first.request_id(plan, taken, "resolve")
    assert [c["create"]["requestId"] for c in carried] == [f"{resolve_id}_{n:03d}" for n in range(1, len(carried) + 1)]
    for c in carried:
        if c["change"] is not None:
            assert c["change"]["requestId"] == first.request_id(plan, taken, "change", c["recordKey"])
    store, seen = route.get_store(), []
    real = store.submit_links

    async def spy(body, *, root, by, session_ref=None):
        seen.append(body["requestId"])
        return await real(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", spy)
    start()
    assert seen == [resolve_id, first.request_id(plan, taken, "plan")]  # the resolve, then the plan request (FR-D1)


def test_a_request_id_stays_the_same_from_one_version_to_the_next():
    """A start retried after a deploy must be the same request to the Store: the ID's derivation is pinned."""
    seen = '{"parts":["change","chr_1"],"read":{"cards":null,"glossary":"하"},"taken":["chr_1"]}'
    expected = "imp_" + hashlib.sha256(seen.encode("utf-8")).hexdigest()[:32]
    assert first.request_id({"read": {"glossary": "하", "cards": None}}, ["chr_1"], "change", "chr_1") == expected


def test_a_request_is_sent_as_utf8_so_its_size_is_the_texts_own():
    assert "하윤".encode("utf-8") in first.raw({"a": "하윤"}) and b"\\u" not in first.raw({"a": "하윤"})


def test_the_preflight_checks_the_resolves_own_request_and_every_planned_link():
    plan = {"links": [], "requests": []}
    good = {"requestId": "imp_" + "0" * 32, "kind": "resolve", "reason": "why", "run": []}
    first.preflight(plan, [], ROOT, good)
    with pytest.raises(first.StartRefused, match="preflight REQUEST"):
        first.preflight(plan, [], ROOT, {**good, "reason": " "})
    wide = {"recordKey": "chr_1", "ids": [{"id": f"C_{n}", "stateKey": None, "from": "glossary", "by": first.IMPORTER}
                                          for n in range(201)]}
    with pytest.raises(first.StartRefused, match="preflight LINK_LIMITS") as refused:
        first.preflight({**plan, "links": [wide]}, [], ROOT, good)
    assert refused.value.code == first.NOT_IMPORTABLE


def test_a_refusal_of_the_start_says_its_code_and_why():
    err = first.StartRefused("busy", "kept moving")
    assert (str(err), err.code, err.detail) == ("busy: kept moving", "busy", "kept moving")
    assert first.StartRefused("busy").detail == ""


def test_the_inputs_are_read_at_most_three_times():
    assert first.READINGS == 3


def test_the_sources_read_are_the_glossary_the_one_before_and_the_cards_in_document_order(monkeypatch):
    given(monkeypatch, Sources(qa.RUN_2, previous=qa.RUN_1, cards=[NECKLACE_CARD, HAYUN_CARD], identity=MIRA_AGE))
    read = run(first.read_sources(PROJECT_ID))
    assert read["glossary"] == qa.RUN_2 and read["previous"] == qa.RUN_1 and read["identity"] == MIRA_AGE
    assert [c["id"] for c in read["cards"]] == ["card_hayun", "card_necklace"]


def test_no_background_is_given_to_the_plan(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    assert plan["read"]["backgrounds"] == imp.digest(None)
    assert not [u for u in plan["unread"] if u["source"] == "background"] and plan["skipped"] == []


# --- FRR-1 (review, High): a start that failed part-way is completed by the next start ------------------------------
# Sealed before the fix in f50b21b79 (strict xfail on the slice's 3e8e124b9); the fix commit removed the marks.


class Stopped(BaseException):
    """The process stopping between the resolve and the fills (a restart, a platform kill): nothing after it runs."""


def assert_as_the_plan_says(db, plan):
    """Every record the plan made is M1-5's: its create content (sheets included), with its age suggestions."""
    assert sorted(r["recordKey"] for r in plan["requests"] if r["kind"] == "create") == record_keys(db.docs)
    suggested = {r["recordKey"]: r["ops"] for r in plan["requests"] if r["kind"] == "change"}
    for key in record_keys(db.docs):
        _, content = current(db.docs, key)
        expected = copy.deepcopy(next(r["content"] for r in plan["requests"] if r["kind"] == "create" and r["recordKey"] == key))
        for op in suggested.get(key, []):
            state = op["where"].split(".")[1]
            fact = next(s for s in content["states"] if s["stateKey"] == state)["appearance"]["apparentAge"]
            assert (fact["origin"], fact["by"], fact["text"]) == (facts.SUGGESTED, first.IMPORTER, op["text"])
            next(s for s in expected["states"] if s["stateKey"] == state)["appearance"]["apparentAge"] = fact
        assert content == expected, key


def _retried_completes(db, plan):
    """The retry restores every sheet and age suggestion; a third start changes nothing."""
    again = start()
    assert again["answer"]["filled"] == 3 and again["answer"]["notWritten"]["records"] == 0
    assert_as_the_plan_says(db, plan)
    before = copy.deepcopy(db.docs)
    third = start()
    assert third["answer"]["made"] == third["answer"]["filled"] == 0 and third["answer"]["notWritten"]["records"] == 0
    assert db.docs == before


def test_frr1_a_fill_answered_busy_is_completed_by_the_next_start(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    store = route.get_store()
    real = store.submit

    async def busy(raw, *, root, by, session_ref=None):
        return S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"})

    monkeypatch.setattr(store, "submit", busy)
    first_try = start()
    assert first_try["outcome"] == "partial" and first_try["answer"]["notWritten"]["records"] == 3
    monkeypatch.setattr(store, "submit", real)
    _retried_completes(db, plan)


def test_frr1_a_resolve_that_landed_but_answered_busy_is_completed_by_the_next_start(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    store = route.get_store()
    real = store.submit_links

    async def landed_then_busy(body, *, root, by, session_ref=None):
        await real(body, root=root, by=by, session_ref=session_ref)
        return S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"})

    monkeypatch.setattr(store, "submit_links", landed_then_busy)
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (503, "busy")
    assert len(record_keys(db.docs)) == 4  # the resolve landed: records without their sheets and notes
    monkeypatch.setattr(store, "submit_links", real)
    _retried_completes(db, plan)


def test_frr1_a_stop_between_the_resolve_and_the_fills_is_completed_by_the_next_start(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    store = route.get_store()
    real = store.submit

    async def stop(raw, *, root, by, session_ref=None):
        raise Stopped()

    monkeypatch.setattr(store, "submit", stop)
    with pytest.raises(Stopped):
        start()
    assert len(record_keys(db.docs)) == 4
    monkeypatch.setattr(store, "submit", real)
    _retried_completes(db, plan)


# --- FRR-2, FRR-4, FRR-5 ------------------------------------------------------------------------------------------


def test_a_start_with_everything_written_says_written(on, monkeypatch):
    plain = {**HAYUN_CARD, "rc3Aliases": []}
    qa_project(monkeypatch, cards=[plain, NECKLACE_CARD])
    store = route.get_store()
    real, kinds = store.submit_links, []

    async def spy(body, *, root, by, session_ref=None):
        kinds.append(body["kind"] if isinstance(body, dict) else None)
        return await real(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", spy)
    result = start()
    assert kinds == ["resolve"]  # nothing planned beyond the run: no plan request at all
    assert result["outcome"] == "written" and result["answer"]["notWritten"] == CLEAN


class Clock:
    """A clock the test moves: ``at`` seconds, plus ``step`` each time it is read."""

    def __init__(self, step=0.0):
        self.at, self.step = 0.0, step

    def __call__(self):
        self.at += self.step
        return self.at


def test_reading_that_takes_too_long_is_busy_and_writes_nothing(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    before = copy.deepcopy(db.docs)
    clock = Clock(step=first.READ_BY_S / 2 + 0.1)
    with pytest.raises(first.StartRefused) as refused:
        run(first.start(route.get_store(), ROOT, PROJECT_ID, "owner:u1", clock=clock))
    assert refused.value.code == first.BUSY and db.docs == before


def test_fills_past_the_budget_are_left_for_the_next_start(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, _ = plan_now(sources, db.docs)
    clock = Clock()
    store = route.get_store()
    real = store.submit_links

    async def slow_resolve(body, *, root, by, session_ref=None):
        clock.at += first.START_BUDGET_S  # the resolve took the whole budget
        return await real(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", slow_resolve)
    result, summary = run(first.start(store, ROOT, PROJECT_ID, "owner:u1", clock=clock))
    assert result.outcome == S.WRITTEN and summary["filled"] == 0 and summary["notWritten"]["records"] == 3
    monkeypatch.setattr(store, "submit_links", real)
    _retried_completes(db, plan)


def test_a_fill_that_runs_past_the_budget_is_cut_and_counted(on, monkeypatch, caplog):
    qa_project(monkeypatch)
    monkeypatch.setattr(first, "START_BUDGET_S", 0.5)  # time for the readings and the plan request, not for a fill
    store = route.get_store()

    async def slow(raw, *, root, by, session_ref=None):
        await asyncio.sleep(1)
        return S.StoreResult(S.WRITTEN, answer={})

    monkeypatch.setattr(store, "submit", slow)
    _, summary = run(first.start(store, ROOT, PROJECT_ID, "owner:u1"))
    assert summary["filled"] == 0 and summary["notWritten"]["records"] == 3
    assert "the fill ran out of time; the next start does it" in caplog.text


def test_the_budget_stays_under_the_proxys_sixty_seconds():
    """FRR-7: the readings are cut at ``READ_BY_S``; the resolve begins only before ``RESOLVE_BY_S`` and the Store ends it
    within ``TOTAL_S``; everything after it (the plan request, the reading for the fills, each fill) is cut at
    ``START_BUDGET_S``. So the start answers before the proxy's 60 s, but for the time a cut call takes to stop."""
    from app.services import rc3_step3_store as store_module

    assert first.READ_BY_S <= first.RESOLVE_BY_S and first.RESOLVE_BY_S + store_module.TOTAL_S <= first.START_BUDGET_S < 60
    assert (first.READ_BY_S, first.RESOLVE_BY_S, first.START_BUDGET_S) == (12.0, 15.0, 55.0)


@pytest.mark.parametrize(("who", "arrange", "expected"), [
    ("owner", None, True),
    ("admin", None, False),  # reads the project, may not start
    ("owner", lambda db, mp: mp.setattr(get_settings(), "rc3_step3_records_writers_csv", ADMIN.uid), False),
    ("owner", lambda db, mp: mp.setattr(route, "_store", S.Rc3Step3Store(route._client, approvers=("someone",))), False),
    ("owner", lambda db, mp: db.docs.__setitem__(SC.project_root(PROJECT_ID), {"seriesId": "series1"}), False),
])
def test_the_start_is_offered_only_to_who_may_start_it(on, monkeypatch, who, arrange, expected):
    db = on
    qa_project(monkeypatch)
    if arrange:
        arrange(db, monkeypatch)
    user = {"owner": OWNER_USER, "admin": ADMIN}[who]
    assert run(route.list_records(PROJECT_ID, user))["available"]["start"] is expected


def test_an_owner_check_that_fails_otherwise_is_not_hidden(on, monkeypatch):
    qa_project(monkeypatch)

    async def broken(project_id, user):
        raise HTTPException(status_code=500, detail="down")

    monkeypatch.setattr(route, "require_project_owner", broken)
    with pytest.raises(HTTPException):
        run(route.start_allowed(PROJECT_ID, OWNER_USER, True))
    assert run(route.start_allowed(PROJECT_ID, OWNER_USER, False)) is False
    assert run(route.start_allowed(PROJECT_ID, type("U", (), {"uid": ""})(), True)) is False


# --- added after the FRR mutation campaign ------------------------------------------------------------------------


def test_a_writer_and_approver_who_is_not_the_owner_is_not_offered_the_start(on, monkeypatch):
    """FRR-5: an admin on both lists reads the project but does not own it: the owner check says no, quietly."""
    qa_project(monkeypatch)
    monkeypatch.setattr(route, "_store", S.Rc3Step3Store(route._client, approvers=(OWNER_ID, ADMIN.uid)))
    assert run(route.start_allowed(PROJECT_ID, ADMIN, True)) is False
    assert run(route.list_records(PROJECT_ID, ADMIN))["available"]["start"] is False
    assert run(route.start_allowed(PROJECT_ID, OWNER_USER, True)) is True


def test_a_fill_plan_m1_5_refuses_is_logged(on, monkeypatch, caplog):
    monkeypatch.setattr(imp, "plan", lambda *a, **k: (_ for _ in ()).throw(imp.ImportRefused("PLAN", "x")))
    now = {"logs": {"k1": _log()}, "taken": ["k1"], "known": []}
    assert first.fills_for(PROJECT_ID, {"glossary": [], "previous": None, "cards": [], "identity": {}}, now,
                           "owner:u1") == ([], 0)
    assert f"[STEP3-START] projects/{PROJECT_ID}: no fill planned: PLAN" in caplog.text


def test_reading_on_its_own_counts_from_its_first_reading(on, monkeypatch):
    qa_project(monkeypatch)
    clock = Clock()
    clock.at = 1000.0  # settled_plan given no start: it begins when it is called
    plan, _ = run(first.settled_plan(route.get_store(), ROOT, PROJECT_ID, clock=clock))
    assert plan["requests"]
    with pytest.raises(first.StartRefused):  # given the start's own moment, it counts from there, not from now
        run(first.settled_plan(route.get_store(), ROOT, PROJECT_ID, clock=Clock(), started=-(first.READ_BY_S + 1)))


# --- CD-81, planned links: FR-D1, FRR-6, FRR-7 (sealed before the code) -----------------------------------------------

OLDER_CARD = {"id": "card_hayun_past", "category": "character", "name": "C_HAYUN_PAST",
              "designSheetImageRef": "s3://sheets/hayun_past.png"}
PAST_GLOSSARY = [{"name": "하윤", "type": "CHARACTER", "variants": [{"id": "C_HAYUN_PAST", "ageCategory": "teenager"}]}]


def test_frd1_the_older_id_a_card_links_is_written_by_the_plan_request_in_the_importers_name(on, monkeypatch):
    db = on
    sources = qa_project(monkeypatch)
    plan, inputs = plan_now(sources, db.docs)
    start()
    hayun = by_name(db.docs)["하윤"]
    link = links_of(db.docs).links[hayun]
    state = link["ids"][0]["stateKey"]
    assert link["ids"][-1] == {"id": "C_HAYUN_OLD", "stateKey": state, "from": "script", "by": first.IMPORTER}
    stored = P.read_doc(db.docs[S.link_request_path(ROOT, first.request_id(plan, inputs["taken"], "plan"))])
    assert (stored["kind"], stored["by"], stored["answer"]) == ("plan", first.IMPORTER, {
        "kind": "plan", "planned": 1, "added": 1, "held": 0, "links": 1})
    history = [P.read_doc(d) for p, d in sorted(db.docs.items()) if p.startswith(f"{ROOT}/rc3LinkHistory/")]
    assert history[-1]["source"] == "plan" and history[-1]["reason"] == f"{first.PLAN_REASON} Started by owner:{OWNER_ID}."


def test_frd1_a_phase_2_attachment_is_written(on, monkeypatch):
    """An older drawn card whose ID the glossary before names 하윤 at the same age: M1-5's phase 2 attaches it to 하윤's
    state, and the ``plan`` request writes it (from the glossary)."""
    db = on
    qa_project(monkeypatch, previous=PAST_GLOSSARY, cards=[{**HAYUN_CARD, "rc3Aliases": []}, NECKLACE_CARD, OLDER_CARD])
    result = start()
    assert result["outcome"] == "written" and result["answer"]["notWritten"] == CLEAN
    hayun = by_name(db.docs)["하윤"]
    episode = links_of(db.docs)
    assert episode.ids["C_HAYUN_PAST"] == hayun
    assert episode.links[hayun]["ids"][-1]["from"] == "glossary"


def test_frd1_a_phase_2_question_is_counted_with_its_own_reason_and_nothing_else_is_left(on, monkeypatch):
    db = on
    stranger = {**OLDER_CARD, "id": "card_stranger", "name": "C_STRANGER"}
    qa_project(monkeypatch, cards=[{**HAYUN_CARD, "rc3Aliases": []}, NECKLACE_CARD, stranger])
    result = start()
    assert result["outcome"] == "partial" and result["answer"]["notWritten"] == {**CLEAN, "questions": 1}
    assert "C_STRANGER" not in links_of(db.docs).ids


def test_frd1_an_older_id_the_glossary_before_names_as_another_kind_is_left_out_and_counted(on, monkeypatch):
    db = on
    previous = [{"name": "오래된 물건", "type": "ITEM", "variants": [{"id": "C_HAYUN_OLD"}]}]
    qa_project(monkeypatch, previous=previous)
    result = start()
    assert result["outcome"] == "partial" and result["answer"]["notWritten"] == {**CLEAN, "otherKind": 1}
    assert "C_HAYUN_OLD" not in links_of(db.docs).ids


@pytest.mark.parametrize("answer", [S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"}),
                                    S.StoreResult(S.REFUSED, code="ID_CONFLICT")])
def test_frd1_a_plan_request_the_store_did_not_carry_out_is_counted_and_the_next_start_writes_it(on, monkeypatch, caplog,
                                                                                                 answer):
    db = on
    qa_project(monkeypatch)
    store = route.get_store()
    real = store.submit_links

    plans = []

    async def no_plan(body, *, root, by, session_ref=None):
        if body["kind"] == S.PLAN:
            plans.append(body["requestId"])
            return answer
        return await real(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", no_plan)
    result = start()
    # PLR-2: only a refusal is sent again, once per record (one record here); busy is left to the next start
    assert len(plans) == (1 if answer.outcome == S.BUSY else 2)
    # PLR-2: busy is the next start's ("try again"); a refusal is refused again on every start, so it is said apart
    left = "links" if answer.outcome == S.BUSY else "linksRefused"
    assert result["outcome"] == "partial" and result["answer"]["notWritten"] == {**CLEAN, left: 1}
    assert result["answer"]["filled"] == 3  # the fills go on
    assert f"links to older sheets not written: {answer.outcome} {answer.code}" in caplog.text
    monkeypatch.setattr(store, "submit_links", real)
    again = start()
    assert again["outcome"] == "written" and again["answer"]["notWritten"] == CLEAN and again["answer"]["linked"] == 1
    assert links_of(db.docs).ids["C_HAYUN_OLD"] == by_name(db.docs)["하윤"]


def test_frd1_the_plan_request_is_checked_before_anything_is_written(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    before = copy.deepcopy(db.docs)
    real = first.planned_links
    monkeypatch.setattr(first, "planned_links", lambda *a: (([{"recordKey": "chr_1", "ids": []}],) + real(*a)[1:]))
    assert status_of(route.start_records(route.Step3StartRequest(project_id=PROJECT_ID), OWNER_USER)) == (
        409, "not_importable")
    assert db.docs == before
    good = {"requestId": "imp_" + "0" * 32, "kind": "resolve", "reason": "why", "run": []}
    with pytest.raises(first.StartRefused, match="preflight REQUEST"):
        first.preflight({"links": [], "requests": []}, [], ROOT, good, {**good, "kind": "plan", "links": []})
    first.preflight({"links": [], "requests": []}, [], ROOT, good, None)


def test_frd1_the_plan_requests_id_is_made_from_the_reading_and_a_start_sent_again_repeats_it(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    store = route.get_store()
    real, seen = store.submit_links, []

    async def spy(body, *, root, by, session_ref=None):
        done = await real(body, root=root, by=by, session_ref=session_ref)
        seen.append((body["kind"], done.outcome))
        return done

    monkeypatch.setattr(store, "submit_links", spy)

    async def both():
        call = route.Step3StartRequest(project_id=PROJECT_ID)
        return await asyncio.gather(route.start_records(call, OWNER_USER), route.start_records(call, OWNER_USER))

    run(both())
    plans = [outcome for kind, outcome in seen if kind == S.PLAN]
    assert sorted(plans) in (["repeat", "written"], ["written", "written"]), seen
    assert len([p for p in db.docs if p.startswith(f"{ROOT}/{S.LINK_REQUESTS}/")]) == 2  # one resolve, one plan


def test_frr6_a_record_renamed_before_its_fill_is_counted_unmatched(on, monkeypatch):
    """FRR-6 (the reviewer's probe): a start's fills answer busy; Step 1 renames 하윤 before the retry. The retry does not
    fill 하윤 (the record is not this plan's any more) and says so; the others are filled."""
    db = on
    sources = qa_project(monkeypatch)
    store = route.get_store()
    real = store.submit

    async def busy(raw, *, root, by, session_ref=None):
        return S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"})

    monkeypatch.setattr(store, "submit", busy)
    assert start()["answer"]["notWritten"]["records"] == 3
    monkeypatch.setattr(store, "submit", real)
    sources.glossary[0]["name"] = "하윤이"
    again = start()
    assert again["answer"]["filled"] == 2 and again["answer"]["notWritten"]["unmatched"] == 1
    assert again["answer"]["notWritten"]["records"] == 0 and again["outcome"] == "partial"
    assert current(db.docs, by_name(db.docs)["하윤"])[0].history["head"]["decisions"] == 1


def test_frr7_the_resolve_is_not_begun_without_the_time_it_may_take(on, monkeypatch):
    db = on
    qa_project(monkeypatch)
    before = copy.deepcopy(db.docs)
    clock = Clock()
    real = first.preflight

    def slow_preflight(*a, **k):
        clock.at += first.RESOLVE_BY_S + 0.1  # the readings and the plan took this long
        return real(*a, **k)

    monkeypatch.setattr(first, "preflight", slow_preflight)
    with pytest.raises(first.StartRefused) as refused:
        run(first.start(route.get_store(), ROOT, PROJECT_ID, "owner:u1", clock=clock))
    assert refused.value.code == first.BUSY and db.docs == before


def test_frr7_a_reading_that_hangs_is_cut_and_nothing_is_written(on, monkeypatch):
    """FRR-7: a reading is cut at ``READ_BY_S``, not only checked before it begins: the reading that hangs never ends."""
    db = on
    sources = qa_project(monkeypatch)
    monkeypatch.setattr(first, "READ_BY_S", 0.05)
    real, ended = sources.get_data, []

    async def hangs(project_id):
        await asyncio.sleep(1)
        ended.append(project_id)
        return await real(project_id)

    monkeypatch.setattr(sources, "get_data", hangs)
    before = copy.deepcopy(db.docs)
    with pytest.raises(first.StartRefused) as refused:
        run(first.start(route.get_store(), ROOT, PROJECT_ID, "owner:u1"))
    assert refused.value.code == first.BUSY and db.docs == before and ended == []


def test_frr7_after_a_resolve_that_took_the_budget_nothing_more_is_read_or_sent(on, monkeypatch, caplog):
    db = on
    qa_project(monkeypatch)
    clock = Clock()
    store = route.get_store()
    real = store.submit_links
    kinds = []

    async def slow_resolve(body, *, root, by, session_ref=None):
        kinds.append(body["kind"])
        clock.at += first.START_BUDGET_S
        return await real(body, root=root, by=by, session_ref=session_ref)

    async def no_read(root):
        pytest.fail("Step 3 was read past the budget")

    monkeypatch.setattr(store, "submit_links", slow_resolve)
    real_read = store.read_for_import
    calls = []

    async def counted(root):
        calls.append(root)
        if len(calls) > 2:  # the readings of the plan are the first two
            return await no_read(root)
        return await real_read(root)

    monkeypatch.setattr(store, "read_for_import", counted)
    result, summary = run(first.start(store, ROOT, PROJECT_ID, "owner:u1", clock=clock))
    assert result.outcome == S.WRITTEN and kinds == ["resolve"]
    assert f"{ROOT}: links to older sheets not written: cut None" in caplog.text
    assert summary["notWritten"] == {**CLEAN, "records": 3, "links": 1}
    assert len(record_keys(db.docs)) == 4


# --- review PLR-2, PLR-3 ------------------------------------------------------------------------------------------------

NECKLACE_OLD = {**NECKLACE_CARD, "rc3Aliases": ["I_NECKLACE_OLD"]}


def _plans(monkeypatch, store, most=None):
    """Every plan request and what the Store answered; with ``most``, the Store's limit of writes for plans only (the
    resolve's commit is far larger)."""
    real, seen, limit = store.submit_links, [], S.LINK_MOST_WRITES

    async def spy(body, *, root, by, session_ref=None):
        monkeypatch.setattr(S, "LINK_MOST_WRITES", most if most is not None and body["kind"] == S.PLAN else limit)
        done = await real(body, root=root, by=by, session_ref=session_ref)
        if body["kind"] == S.PLAN:
            seen.append((body["requestId"], [link["recordKey"] for link in body["links"]], done.outcome, done.code))
        return done

    monkeypatch.setattr(store, "submit_links", spy)
    return seen


def test_plr2_a_plan_past_one_commit_is_sent_again_per_record_and_written(on, monkeypatch):
    """The reviewer's TOO_MANY probe: the plan of two records takes more writes than the Store holds in one commit. It is
    refused whole, then each record's links are sent alone (an ID of its own, from the reading) and written."""
    db = on
    qa_project(monkeypatch, cards=[HAYUN_CARD, NECKLACE_OLD])
    store = route.get_store()
    seen = _plans(monkeypatch, store, most=5)  # two links, two history entries, the guard, the request: 6
    result = start()
    whole = seen[0][0]
    assert [(s[2], s[3]) for s in seen] == [(S.REFUSED, "TOO_MANY"), (S.WRITTEN, None), (S.WRITTEN, None)]
    assert [s[0] for s in seen[1:]] == [f"{whole}_001", f"{whole}_002"] and [len(s[1]) for s in seen] == [2, 1, 1]
    assert result["outcome"] == "written" and result["answer"]["notWritten"] == CLEAN and result["answer"]["linked"] == 2
    names, ids = by_name(db.docs), links_of(db.docs).ids
    assert (ids["C_HAYUN_OLD"], ids["I_NECKLACE_OLD"]) == (names["하윤"], names["목걸이"])


def test_plr2_a_plan_refused_on_every_start_is_said_apart_and_never_try_again(on, monkeypatch, caplog):
    db = on
    qa_project(monkeypatch, cards=[HAYUN_CARD, NECKLACE_OLD])
    store = route.get_store()
    seen = _plans(monkeypatch, store, most=3)  # not even one record's links fit
    result = start()
    assert [(s[2], s[3]) for s in seen] == [(S.REFUSED, "TOO_MANY")] * 3
    assert result["outcome"] == "partial" and result["answer"]["notWritten"] == {**CLEAN, "linksRefused": 2}
    assert f"{ROOT}/{by_name(db.docs)['하윤']}: links to older sheets refused: TOO_MANY" in caplog.text
    again = start()  # the same refusal: still said apart, never as something a retry does
    assert again["answer"]["notWritten"] == {**CLEAN, "linksRefused": 2}


def test_plr2_one_record_the_store_refuses_blocks_no_other(on, monkeypatch):
    db = on
    qa_project(monkeypatch, cards=[HAYUN_CARD, NECKLACE_OLD])
    store = route.get_store()
    real = store.submit_links

    async def refuse_hayun(body, *, root, by, session_ref=None):
        if body["kind"] == S.PLAN and any(e["id"] == "C_HAYUN_OLD" for link in body["links"] for e in link["ids"]):
            return S.StoreResult(S.REFUSED, code="ID_CONFLICT")
        return await real(body, root=root, by=by, session_ref=session_ref)

    monkeypatch.setattr(store, "submit_links", refuse_hayun)
    result = start()
    assert result["answer"]["notWritten"] == {**CLEAN, "linksRefused": 1} and result["answer"]["linked"] == 1
    ids = links_of(db.docs).ids
    assert "C_HAYUN_OLD" not in ids and ids["I_NECKLACE_OLD"] == by_name(db.docs)["목걸이"]


@pytest.mark.parametrize("busy", [S.StoreResult(S.BUSY, code="IN_DOUBT", detail={"written": "unknown"}), None])
def test_plr2_a_record_busy_or_cut_when_sent_alone_is_the_next_starts(on, monkeypatch, busy):
    qa_project(monkeypatch, cards=[HAYUN_CARD, NECKLACE_OLD])
    store = route.get_store()
    real = store.submit_links

    async def whole_refused_then(body, *, root, by, session_ref=None):
        if body["kind"] != S.PLAN:
            return await real(body, root=root, by=by, session_ref=session_ref)
        if len(body["links"]) == 2:
            return S.StoreResult(S.REFUSED, code="TOO_MANY")
        if busy is None:
            await asyncio.sleep(1)  # cut by the budget
        return busy

    monkeypatch.setattr(store, "submit_links", whole_refused_then)
    if busy is None:
        monkeypatch.setattr(first, "START_BUDGET_S", 0.5)
    _, summary = run(first.start(store, ROOT, PROJECT_ID, "owner:u1"))
    assert (summary["notWritten"]["links"], summary["notWritten"]["linksRefused"], summary["linked"]) == (2, 0, 0)


def test_plr3_the_resolves_place_questions_are_counted_and_said(on, monkeypatch):
    """A place new to a later glossary has no answer here (M1V-D2a): the start says how many, apart, without "try again"."""
    db = on
    plain = {**HAYUN_CARD, "rc3Aliases": []}
    places = [*copy.deepcopy(qa.RUN_1), {"name": "하윤의 집 부엌", "type": "LOCATION", "variants": [{"id": "L_KITCHEN"}]}]
    sources = qa_project(monkeypatch, glossary=places, cards=[plain, NECKLACE_CARD])
    assert start()["answer"]["notWritten"] == CLEAN  # the first glossary's place is new: it gets its key
    sources.glossary = [*places, {"name": "시장", "type": "LOCATION", "variants": [{"id": "L_MARKET"}]}]
    again = start()
    assert again["outcome"] == "partial" and again["answer"]["notWritten"] == {**CLEAN, "places": 1}
    assert "L_MARKET" not in links_of(db.docs).ids and "L_KITCHEN" in links_of(db.docs).ids
