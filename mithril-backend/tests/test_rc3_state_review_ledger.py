"""RC4 SA-P4 N2-3 (M94; owner decisions Q6-a to Q6-g, T-1, A6 and the G2 amendment to D6/U-3): an owner accepts a
staged new permanent condition through an owner-origin ledger fact, atomically.

- **Q6-f.** Only a staged new permanent condition on the main timeline qualifies (``ledger_acceptable``); every other
  permanent accept keeps 422 ``permanent_not_supported``. Without the ledger hook nothing changes (AS-18).
- **Q6-c.** The fact is ``build_ledger_fact``'s, with the approved fields and a deterministic ID in the ``answer``
  namespace; the answer carries its ``ledgerEntryId``, which replay trusts (Q6-d) and E3d-3 verifies, with no label.
- **Q6-a, Q6-b.** One guarded transaction writes the answer, the direction, the fact and the series' condition guard,
  every read first; a refusal or a failed commit writes nothing; the owner is checked again inside it.
- **Q6-g, G2.** Superseding an M94 accept retires that fact, and only that fact (``answer_fact_retirement``), in the same
  transaction; accepting again makes a new fact. D6 stays the rule everywhere else: no other writer may retire an
  approved permanent condition.
- **The route** chooses the guarded path before its transaction and refuses a disagreement (409 ``answer_changed``).
- **Across episodes.** The committed fact reaches the next episode through W3 and ``engine_facts``, never its own.

Offline and $0: the engine, the review module, the builder and the guarded transaction are real; Firestore is the
in-memory ledger fake (``tests/rc4_ledger_firestore``) or the answer route's fake."""

from __future__ import annotations

import ast
import asyncio
import copy
import pathlib
from datetime import UTC, datetime
from types import SimpleNamespace

import google.cloud.firestore_v1 as firestore_v1
import pytest
from google.api_core.exceptions import PermissionDenied

from app.api.routes import rc3_approvals as route
from app.core import rc3_ledger
from app.core import rc3_scene_graph as sg
from app.core import rc3_state_review as rs
from app.core import rc3_state_v2 as v2
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from app.services import rc3_derived_inputs as inputs_
from scripts import rc4_continuity_calibrate as cli
from tests import rc4_ledger_firestore as fake
from tests import test_rc3_derived_golden as golden
from tests import test_rc3_state_review_accept as acc
from tests import test_rc3_state_review_route_accept as ra
from tests.rc4_e1_support import HOST, char, graph, shot
from tests.test_rc3_state_review_answers import OWNER as ROUTE_OWNER
from tests.test_rc3_state_review_answers import app_env  # noqa: F401 - app_env is a fixture

APP = pathlib.Path(__file__).resolve().parents[1] / "app"
PWE = "PERMANENT_WITHOUT_EVIDENCE"
TEXT = "missing finger"
ACTOR = {"uid": "owner-1", "name": "Owner One"}
BY = {"uid": "owner-1", "role": "owner"}
IDS = {"projectId": "p", "runId": "r", "directionId": "d"}
REASON = "the owner approves this condition"
AT = ["2026-11-17T10:00:00+00:00", "2026-11-17T10:00:01+00:00", "2026-11-17T10:00:02+00:00",
      "2026-11-17T10:00:03+00:00"]
DIRECTION = "projects/p/rc3Runs/r/directions/d"
ANSWERS = f"{DIRECTION}/stateAnswers"
GUARD = "series/s1/rc3LedgerGuards/conditions"
T0 = datetime(2026, 11, 17, 9, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()


def story(conditions=None) -> acc.Story:
    """S02 (REF), then S03C staging the host with a new permanent condition (by default) and no evidence."""
    return acc._condition_story(conditions or [{"text": TEXT, "kind": "permanent"}])


def pwe(doc) -> dict:
    return acc._item(doc, "S03C", rule=PWE)


def built(item, answer_id, project_id="p"):
    return rc3_ledger.answer_ledger_fact(item, answer_id, project_id=project_id, run_id="r", direction_id="d",
                                         actor=ACTOR)


def hook() -> rs.LedgerAnswer:
    return rs.LedgerAnswer(fact=built)


def answer(st, doc, stored, item, kind="accept_staged", *, ledger=None, supersedes=None, at=AT[0]):
    return rs.answer_item(doc, scene_id=item["scene"], item_id=item["id"], answer=kind, reason=REASON,
                          supersedes=supersedes, direction_digest="dd", beats=st.beats, script_current=True,
                          replaced=False, stored_answers=stored, by=BY, at=at, ids=IDS, derived=st.derivation(),
                          ledger=ledger)


def refused(call) -> tuple[str, int]:
    with pytest.raises(rs.StateReviewRefusedError) as raised:
        call()
    return raised.value.code, raised.value.status


def conditions(doc, scene="S03C"):
    return doc["sceneGraphs"][scene]["stateValidation"]["effectiveExit"]["characters"][HOST]["conditions"]


# --- Q6-f: which accept may go through a ledger fact ---------------------------------------------------------------------


def _variant(item, change):
    out = copy.deepcopy(item)
    change(out)
    return out


VARIANTS = {
    "a physical condition": lambda i: i.update(conditionKind="physical"),
    "no condition kind": lambda i: i.pop("conditionKind"),
    "mixed rules": lambda i: i.update(rules=[PWE, "CT07"]),
    "kind missing": lambda i: i.update(rules=["CONDITION_KIND_MISSING"]),
    "no rules": lambda i: i.update(rules=[]),
    "something inherited": lambda i: i.update(inherited={"text": TEXT, "kind": "permanent"}),
    "a staged physical part": lambda i: i["staged"].update(kind="physical"),
    "staged text empty": lambda i: i["staged"].update(text="  "),
    "staged text missing": lambda i: i["staged"].pop("text"),
    "staged as a list": lambda i: i.update(staged=[{"text": TEXT, "kind": "permanent"}]),
}


def test_exactly_a_staged_new_permanent_condition_on_the_main_timeline_qualifies():
    item = pwe(story().doc)
    assert item["rules"] == [PWE] and item["conditionKind"] == "permanent" and item["inherited"] is None
    assert rs.ledger_acceptable(item, "main") is True
    for timeline in ("dream", "flashback", "alternate", None):
        assert rs.ledger_acceptable(item, timeline) is False, timeline
    for label, change in VARIANTS.items():
        assert rs.ledger_acceptable(_variant(item, change), "main") is False, label


def test_the_dropped_permanent_condition_never_qualifies():
    dropped = acc._dropped_permanent_item()
    assert rs.permanent(dropped) and not rs.ledger_acceptable(dropped, "main")


# --- Q6-c: the fact ------------------------------------------------------------------------------------------------


def test_the_fact_is_the_builder_s_with_every_approved_field_and_a_deterministic_id():
    item = pwe(story().doc)
    before = copy.deepcopy(item)
    fact = built(item, "ans-1")
    assert item == before and built(item, "ans-1") == fact  # pure and deterministic
    assert fact == {
        "entryId": rc3_ledger._entry_id("answer", "p", "S03C", HOST, "condition", f"cond:{TEXT}", TEXT, "ans-1"),
        "entityId": HOST, "name": HOST, "attribute": "condition", "key": f"cond:{TEXT}", "value": TEXT,
        "detail": "",  # given as None (Q6-c); the builder's own normalization stores it as the PD's add does
        "permanence": "permanent", "scope": "arc", "validFrom": {"sceneId": "S03C", "shotId": None},
        "cause": {"verb": "state_review", "answerId": "ans-1", "runId": "r", "directionId": "d", "sceneId": "S03C",
                  "itemId": item["id"], "sourceRefs": []},
        "episode": {"projectId": "p"}, "origin": "pd", "confidence": "pd", "status": "approved",
        "decidedBy": "Owner One", "decidedByUid": "owner-1", "validUntil": None, "timeline": "main",
    }
    assert built(item, "ans-2")["entryId"] != fact["entryId"]  # one fact per answer


@pytest.mark.parametrize("label", sorted(VARIANTS))
def test_the_fact_is_built_only_for_a_qualifying_item(label):
    item = _variant(pwe(story().doc), VARIANTS[label])
    with pytest.raises(TypeError):
        built(item, "ans-1")


# --- G2: the one exception to D6, and D6 everywhere else --------------------------------------------------------------


def _accepted(item, answer_id="ans-1") -> tuple[dict, dict]:
    """A stored M94 accept of ``item`` and the fact it names, as the guarded transaction stores them."""
    fact = built(item, answer_id)
    record = v2.build_answer_record(item, "accept_staged", reason=REASON, by=BY, at=AT[0], direction_digest="dd",
                                    project_id="p", run_id="r", direction_id="d", ledger_entry_id=fact["entryId"])
    return {**record, "answerId": answer_id}, fact


INVALID = {
    "another answer's fact (wrong answer ID)": lambda f, a: f["cause"].update(answerId="another"),
    "a wrong ledger entry ID": lambda f, a: a.update(ledgerEntryId="another-entry"),
    "another origin": lambda f, a: f.update(origin="source"),
    "another cause verb": lambda f, a: f["cause"].update(verb="pd"),
    "another project's fact": lambda f, a: f.update(episode={"projectId": "q"}),
    "another project's answer": lambda f, a: a.update(projectId="q"),
    "another direction": lambda f, a: f["cause"].update(directionId="d2"),
    "another run": lambda f, a: f["cause"].update(runId="r2"),
    "another item": lambda f, a: f["cause"].update(itemId="i2"),
    "another scene": lambda f, a: f.update(validFrom={"sceneId": "S09", "shotId": None}),
    "a proposed fact": lambda f, a: f.update(status="proposed"),
    "a lasting fact": lambda f, a: f.update(permanence="lasting"),
    "another character": lambda f, a: f.update(entityId="C_OTHER"),
    "another condition text": lambda f, a: f.update(value="a scar"),
    "another condition key": lambda f, a: f.update(key="cond:a scar"),
    "a heal": lambda f, a: f.update(value="healed"),
    "an accept made otherwise": lambda f, a: a.update(mechanism="owner_provenance"),
    "no accept at all": lambda f, a: a.update(answer="keep_inherited"),
}


def test_the_g2_predicate_retires_exactly_the_withdrawn_answer_s_own_approved_fact():
    answer_, fact = _accepted(pwe(story().doc))
    assert rc3_ledger.answer_fact_retirement(fact, answer=answer_, project_id="p") is True
    assert rc3_ledger.answer_fact_retirement({**fact, "status": "retired"}, answer=answer_, project_id="p") is False


@pytest.mark.parametrize("label", sorted(INVALID))
def test_the_g2_predicate_refuses_anything_else(label):
    answer_, fact = _accepted(pwe(story().doc))
    INVALID[label](fact, answer_)
    with pytest.raises(LedgerFactRefused) as raised:
        rc3_ledger.answer_fact_retirement(fact, answer=answer_, project_id="p")
    assert (raised.value.code, raised.value.status) == ("answer_fact_mismatch", 409)


def test_the_g2_predicate_binds_the_transaction_s_project():
    answer_, fact = _accepted(pwe(story().doc))
    with pytest.raises(LedgerFactRefused):
        rc3_ledger.answer_fact_retirement(fact, answer=answer_, project_id="q")


def test_d6_still_refuses_retiring_or_ending_an_m94_fact_anywhere_else():
    _answer, fact = _accepted(pwe(story().doc))
    for fields in ({"status": "retired"}, {"validUntil": {"sceneId": "S04", "shotId": None}},
                   {"permanence": "lasting"}):
        assert rc3_ledger.ledger_change_problem(fact, fields) == "permanent_requires_heal"


def _units_naming(name: str) -> set[tuple[str, str]]:
    """Every (file, top-level function or method) in app/ that names ``name`` (a call, an attribute or a reference)."""
    out = set()
    for path in sorted(APP.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:
            defs = [node] if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) else \
                [n for n in node.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] \
                if isinstance(node, ast.ClassDef) else []
            for fn in defs:
                if fn.name == name:
                    continue
                if any(isinstance(n, ast.Attribute) and n.attr == name or isinstance(n, ast.Name) and n.id == name
                       for n in ast.walk(fn)):
                    out.add((path.relative_to(APP).as_posix(), fn.name))
    return out


def test_only_the_guarded_answer_transaction_may_use_the_g2_exception():
    assert _units_naming("answer_fact_retirement") == {("services/firestore.py", "answer_state_review_with_ledger")}
    assert _units_naming("answer_ledger_fact") == {("api/routes/rc3_approvals.py", "answer_rc3_state_review")}
    assert _units_naming("answer_state_review_with_ledger") == {
        ("api/routes/rc3_approvals.py", "answer_rc3_state_review")}


# --- the answer, without and with the hook (Q6-a, Q6-d, Q6-f) -------------------------------------------------------------


def test_without_the_hook_a_permanent_accept_stays_refused_and_the_other_answers_stay_as_they_were():
    st = story()
    item = pwe(st.doc)
    assert refused(lambda: answer(st, st.doc, [], item)) == ("permanent_not_supported", 422)
    for kind in ("keep_inherited", "restage"):
        plain, hooked = answer(st, st.doc, [], item, kind), answer(st, st.doc, [], item, kind, ledger=rs.LedgerAnswer())
        assert v2._canon(plain) == v2._canon(hooked)


def test_on_the_plain_path_an_accept_that_needs_the_ledger_is_answer_changed():
    st = story()
    assert refused(lambda: answer(st, st.doc, [], pwe(st.doc), ledger=rs.LedgerAnswer())) == ("answer_changed", 409)


def test_an_accept_through_the_ledger_applies_the_part_with_its_fact_and_reproduces():
    st = story()
    item = pwe(st.doc)
    ledger = hook()
    record, fields = answer(st, st.doc, [], item, ledger=ledger)
    fact = ledger.created
    assert ledger.retired is None and fact["cause"]["answerId"] == record["answerId"]
    assert (record["mechanism"], record["ledgerEntryId"], record["provenance"]) == ("ledger_fact", fact["entryId"],
                                                                                    "owner")
    assert fact == built(item, record["answerId"])
    part = next(c for c in conditions(fields) if c["text"] == TEXT)
    assert part["kind"] == "permanent" and part["source"] == {"owner": record["answerId"],
                                                              "ledgerEntryId": fact["entryId"]}
    assert not next(i for i in fields["sceneGraphs"]["S03C"]["stateValidation"]["reviewItems"]
                    if i["id"] == item["id"])["open"]
    expected, _ = st.recompute(fields["sceneGraphs"])
    assert {k: fields[k] for k in expected} == expected  # AS-13
    # Q6-d: replay trusts the stored answer's ledgerEntryId; it reads no ledger.
    replayed = rs.replay(st.records, st.chain, st.beats, answers=[record], digest="dd")
    assert v2._canon(replayed["records"]) == v2._canon(fields["sceneGraphs"])
    assert rs.self_check(st.records, st.chain, st.beats) == []


@pytest.mark.parametrize("case", ["kind missing", "dropped", "mixed rules", "a dream", "a flashback"])
def test_every_other_permanent_accept_keeps_422_with_the_hook(case):
    if case == "kind missing":
        st = story([{"text": "a limp"}])
        doc, item = st.doc, acc._item(st.doc, "S03C", rule="CONDITION_KIND_MISSING")
    else:
        st = story()
        doc = copy.deepcopy(st.doc)
        item = pwe(doc)
        if case == "dropped":
            dropped = acc._dropped_permanent_item()
            item.update({k: copy.deepcopy(dropped[k]) for k in ("rules", "inherited", "staged", "answers")})
            item.pop("conditionKind", None)
        elif case == "mixed rules":
            item["rules"] = [PWE, "CT07"]
        else:
            next(link for link in doc["stateChain"] if link["sceneId"] == "S03C")["timeline"] = case.split()[1]
    ledger = hook()
    assert refused(lambda: answer(st, doc, [], item, ledger=ledger)) == ("permanent_not_supported", 422)
    assert ledger.created is None and ledger.retired is None


def test_answer_not_offered_comes_first_with_or_without_the_hook():
    st = story()
    doc = copy.deepcopy(st.doc)
    item = pwe(doc)
    item["answers"] = ["keep_inherited", "restage"]
    for ledger in (None, rs.LedgerAnswer(), hook()):
        assert refused(lambda ledger=ledger: answer(st, doc, [], item, ledger=ledger)) == ("answer_not_offered", 422)


def test_a_guarded_answer_that_touches_no_ledger_fact_is_answer_changed():
    st = story()
    assert refused(lambda: answer(st, st.doc, [], pwe(st.doc), "keep_inherited", ledger=hook())) == (
        "answer_changed", 409)
    physical = story([{"text": "cut lip", "kind": "physical"}])
    item = acc._item(physical.doc, "S03C", rule="PHYSICAL_WITHOUT_EVIDENCE")
    assert refused(lambda: answer(physical, physical.doc, [], item, ledger=hook())) == ("answer_changed", 409)


def test_a_hook_that_returns_another_answer_s_fact_is_a_contract_error():
    st = story()
    for wrong in (lambda item, answer_id: built(item, "another-answer"), lambda item, answer_id: {"entryId": ""}):
        with pytest.raises(TypeError):
            answer(st, st.doc, [], pwe(st.doc), ledger=rs.LedgerAnswer(fact=wrong))


def test_e3d3_verifies_an_m94_accept_and_takes_no_label_from_it():
    st = story()
    record, fields = answer(st, st.doc, [], pwe(st.doc), ledger=hook())
    doc = {**st.doc, **fields}
    assert cli.verify(doc, st.run, [record]) is None
    assert [label for label in cli.candidate_labels(doc, "p", "r", "d", "sandbox")
            if label["itemId"] == pwe(st.doc)["id"]] == []


# --- Q6-g with G2: a change of mind (pure) --------------------------------------------------------------------------------


def test_a_change_of_mind_withdraws_the_m94_accept_and_needs_the_ledger_path():
    st = story()
    item = pwe(st.doc)
    accepted, fields = answer(st, st.doc, [], item, ledger=hook())
    doc = {**st.doc, **fields}
    for kind in ("keep_inherited", "restage"):
        for ledger in (None, rs.LedgerAnswer()):
            assert refused(lambda kind=kind, ledger=ledger: answer(
                st, doc, [accepted], item, kind, ledger=ledger, supersedes=accepted["answerId"], at=AT[1])) == (
                "answer_changed", 409)
        ledger = hook()
        record, back = answer(st, doc, [accepted], item, kind, ledger=ledger, supersedes=accepted["answerId"],
                              at=AT[1])
        assert ledger.retired == accepted and ledger.created is None and record["ledgerEntryId"] is None
        assert all(c["text"] != TEXT for c in conditions(back))  # the withdrawn condition is no longer applied


def test_accepting_again_after_a_withdrawal_makes_a_new_fact_and_withdraws_nothing_more():
    st = story()
    item = pwe(st.doc)
    first = hook()
    a, fields = answer(st, st.doc, [], item, ledger=first)
    doc = {**st.doc, **fields}
    kept, fields = answer(st, doc, [a], item, "keep_inherited", ledger=hook(), supersedes=a["answerId"], at=AT[1])
    doc = {**doc, **fields}
    again = hook()
    b, fields = answer(st, doc, [a, kept], item, ledger=again, supersedes=kept["answerId"], at=AT[2])
    assert again.retired is None and again.created["entryId"] == b["ledgerEntryId"] != a["ledgerEntryId"]
    direct = hook()
    c, _fields = answer(st, {**st.doc, **answer(st, st.doc, [], item, ledger=hook())[1]}, [a], item, ledger=direct,
                        supersedes=a["answerId"], at=AT[3])
    assert direct.retired == a and direct.created["entryId"] == c["ledgerEntryId"] != a["ledgerEntryId"]


# --- the guarded transaction (in-memory Firestore, T-1) -------------------------------------------------------------------


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    st = story()
    db.put("projects/p", {"ownerId": "owner-1", "seriesId": "s1"})
    db.put("projects/p2", {"ownerId": "owner-1", "seriesId": "s1", "predecessorId": "p"})
    db.put("projects/p/rc3Runs/r", copy.deepcopy(st.run))
    db.put(DIRECTION, {**copy.deepcopy(st.doc), "createdAt": T0})
    db.put("projects/p0", {"ownerId": "owner-1", "seriesId": "s1"})
    db.put("projects/p0/rc3Ledger/scar", {"attribute": "condition", "entityId": "C_A", "value": "a scar",
                                          "key": "cond:a scar", "status": "approved", "permanence": "permanent",
                                          "validFrom": {"sceneId": "S01", "shotId": None}})
    return SimpleNamespace(db=db, service=service, st=st, item=pwe(st.doc))


def decider(env, kind="accept_staged", *, supersedes=None, at=AT[0], guarded=True, seen=None):
    def decide(doc, run, stored, replaced):
        ledger = rs.LedgerAnswer(fact=built if guarded else None)
        record, fields = rs.answer_item(
            doc, scene_id="S03C", item_id=env.item["id"], answer=kind, reason=REASON, supersedes=supersedes,
            direction_digest="dd", beats=env.st.beats, script_current=True, replaced=replaced, stored_answers=stored,
            by=BY, at=at, ids=IDS, derived=env.st.derivation(), ledger=ledger)
        if seen is not None:
            seen.append(ledger)
        return record, fields, ledger
    return decide


def run(env, kind="accept_staged", actor=ACTOR, **kw):
    return asyncio.run(env.service.answer_state_review_with_ledger("p", "r", "d", decider(env, kind, **kw), actor))


def refuse(env, error, kind="accept_staged", actor=ACTOR, **kw):
    before = fake._copy(env.db.docs)
    with pytest.raises(error) as raised:
        run(env, kind, actor, **kw)
    assert fake._copy(env.db.docs) == before  # all or nothing: nothing written
    return raised.value


def fact_doc(env, entry_id):
    return env.db.get(f"projects/p/rc3Ledger/{entry_id}")


def test_the_accept_writes_all_four_together_with_the_owner_as_actor(env):
    commits = env.db.commits
    seen = []
    record, fields = asyncio.run(env.service.answer_state_review_with_ledger(
        "p", "r", "d", decider(env, seen=seen), ACTOR))
    fact = seen[-1].created
    assert env.db.commits == commits + 1  # one commit
    assert env.db.get(f"{ANSWERS}/{record['answerId']}") == record
    stored = env.db.get(DIRECTION)
    assert {k: stored[k] for k in fields} == fields
    written = fact_doc(env, fact["entryId"])
    assert written == {**fact, "createdAt": firestore_v1.SERVER_TIMESTAMP, "decidedAt": firestore_v1.SERVER_TIMESTAMP}
    assert (written["decidedBy"], written["decidedByUid"], record["by"]) == ("Owner One", "owner-1", BY)
    guard = env.db.get(GUARD)
    assert (guard["revision"], guard["updatedByUid"], guard["lastWrite"]) == (
        1, "owner-1", {"op": "fact_create", "projectId": "p", "entryId": fact["entryId"]})


def test_every_read_comes_before_the_first_write_in_its_order(env, monkeypatch):
    log = []
    real_read, real_create, real_update = env.db._read_doc, fake.Txn.create, fake.Txn.update

    def read(parts, transaction):
        if transaction is not None:
            log.append(("read", "/".join(parts)))
        return real_read(parts, transaction)

    monkeypatch.setattr(env.db, "_read_doc", read)
    monkeypatch.setattr(fake.Txn, "create", lambda self, ref, data: log.append(("create", ref.path))
                        or real_create(self, ref, data))
    monkeypatch.setattr(fake.Txn, "update", lambda self, ref, data: log.append(("update", ref.path))
                        or real_update(self, ref, data))
    accepted, _ = run(env)
    log.clear()
    kept, _ = run(env, "keep_inherited", supersedes=accepted["answerId"], at=AT[1])
    reads = [path for kind, path in log if kind == "read"]
    writes = [entry for entry in log if entry[0] != "read"]
    assert log.index(writes[0]) == len(reads)  # every read first, then every write
    old = f"projects/p/rc3Ledger/{accepted['ledgerEntryId']}"
    assert reads == [DIRECTION, "projects/p/rc3Runs/r", "projects/p", GUARD, old]
    assert writes == [("create", f"{ANSWERS}/{kept['answerId']}"), ("update", DIRECTION), ("update", old),
                      ("update", GUARD)]


def test_a_refusal_writes_nothing(env):
    assert refuse(env, rs.StateReviewRefusedError, kind="keep_inherited").code == "answer_changed"  # no ledger fact


def test_a_failed_commit_writes_nothing(env):
    env.db.commit_errors[env.db.attempts] = PermissionDenied("denied")
    refuse(env, PermissionDenied)


def _first_ids(env) -> tuple[str, str]:
    """The answer and fact IDs the first accept (at ``AT[0]``) gets: both deterministic."""
    record = v2.build_answer_record(env.item, "accept_staged", reason=REASON, by=BY, at=AT[0], direction_digest="dd",
                                    project_id="p", run_id="r", direction_id="d", ledger_entry_id="x")
    return record["answerId"], built(env.item, record["answerId"])["entryId"]


def test_a_fact_already_there_is_409_exists_with_nothing_written(env):
    _answer_id, entry = _first_ids(env)
    env.db.put(f"projects/p/rc3Ledger/{entry}", {"attribute": "condition", "status": "approved"})
    assert refuse(env, LedgerFactRefused).code == "exists"


def test_a_fact_or_an_answer_created_meanwhile_is_a_duplicate_with_nothing_written(env):
    answer_id, entry = _first_ids(env)
    for path, error, code in ((f"projects/p/rc3Ledger/{entry}", LedgerFactRefused, "exists"),
                              (f"{ANSWERS}/{answer_id}", rs.StateReviewRefusedError, "answer_changed")):
        before = fake._copy(env.db.docs)
        env.db.once(lambda attempt, path=path: env.db.put(path, {"made": "meanwhile"}))
        with pytest.raises(error) as raised:
            run(env)
        assert raised.value.code == code
        after = fake._copy(env.db.docs)
        assert after.pop(fake._key(path)) == {"made": "meanwhile"} and after == before  # only the other writer's
        env.db.docs.pop(fake._key(path))


def test_exhausted_retries_are_503_ledger_busy_with_nothing_written(env):
    def churn(attempt):
        env.db.put("projects/p", {**env.db.get("projects/p"), "touched": attempt})

    before = {p: d for p, d in fake._copy(env.db.docs).items() if p != ("projects", "p")}
    env.db.between = churn
    with pytest.raises(LedgerFactRefused) as raised:
        run(env)
    env.db.between = None
    assert (raised.value.code, raised.value.status) == ("ledger_busy", 503)
    assert {p: d for p, d in fake._copy(env.db.docs).items() if p != ("projects", "p")} == before


def test_a_malformed_guard_is_503_with_nothing_written(env):
    env.db.put(GUARD, {"schema": 99})
    error = refuse(env, LedgerFactRefused)
    assert (error.code, error.status) == ("ledger_guard_invalid", 503)


def test_the_owner_is_checked_again_inside_the_transaction(env):
    env.db.put("projects/p", {"ownerId": "someone-else", "seriesId": "s1"})
    error = refuse(env, LedgerFactRefused)
    assert (error.code, error.status) == ("forbidden", 403)
    env.db.put("projects/p", {"ownerId": "owner-1", "seriesId": "s1"})
    error = refuse(env, LedgerFactRefused, actor={"uid": "intruder", "name": "Intruder"})
    assert (error.code, error.status) == ("forbidden", 403)


# --- concurrency: one series guard serializes the owner's heal and the M94 accept ---------------------------------------


def _owner_heal(env, project="p0"):
    return env.service.create_ledger_fact(project, {"entity_id": "C_A", "attribute": "condition", "value": "healed",
                                                    "scene_id": "S02", "key": "cond:a scar"}, ACTOR)


def _healed(env) -> bool:
    return any(d.get("value") == "healed" for p, d in env.db.docs.items() if p[:3] == ("projects", "p0", "rc3Ledger"))


def test_an_owner_heal_committed_between_the_reads_and_the_commit_makes_the_m94_accept_retry(env):
    env.db.put(GUARD, {"schema": fs.LEDGER_GUARD_SCHEMA, "scope": "series", "scopeId": "s1", "revision": 1,
                       "updatedAt": T0, "updatedByUid": "owner-1",
                       "lastWrite": {"op": "fact_create", "projectId": "p0", "entryId": "scar"}})
    attempts = env.db.attempts
    env.db.once(lambda attempt: _owner_heal(env))
    record, _ = run(env)
    assert env.db.attempts - attempts == 3  # the accept, the heal inside it, the accept again (Aborted on the guard)
    guard = env.db.get(GUARD)
    assert guard["revision"] == 3 and guard["lastWrite"]["op"] == "fact_create"  # heal, then the accept, in order
    assert fact_doc(env, record["ledgerEntryId"])["status"] == "approved" and _healed(env)


def test_when_the_guard_is_first_created_by_the_concurrent_heal_the_accept_is_busy_and_writes_nothing(env):
    before = fake._copy(env.db.docs)
    env.db.once(lambda attempt: _owner_heal(env))
    with pytest.raises(LedgerFactRefused) as raised:
        run(env)
    assert (raised.value.code, raised.value.status) == ("ledger_busy", 503)
    assert _healed(env) and env.db.get(GUARD)["revision"] == 1  # the heal alone
    assert not any(p[:3] == ("projects", "p", "rc3Ledger") for p in env.db.docs)
    assert {p: d for p, d in fake._copy(env.db.docs).items() if p[:2] != ("projects", "p0") and p[0] != "series"} == {
        p: d for p, d in before.items() if p[:2] != ("projects", "p0")}


def test_an_owner_heal_after_the_m94_accept_sees_its_fact_and_one_before_it_cannot(env):
    heal = {"entity_id": HOST, "attribute": "condition", "value": "healed", "scene_id": "S09",
            "key": f"cond:{TEXT}"}
    with pytest.raises(LedgerFactRefused) as raised:
        asyncio.run(env.service.create_ledger_fact("p", heal, ACTOR))
    assert raised.value.code == "heal_target_unknown"
    record, _ = run(env)
    healed = asyncio.run(env.service.create_ledger_fact("p", heal, ACTOR))
    assert healed["healTarget"]["entryId"] == record["ledgerEntryId"]
    assert env.db.get(GUARD)["revision"] == 2


# --- Q6-g with G2: a change of mind in the transaction ------------------------------------------------------------------


def test_a_change_of_mind_retires_exactly_the_withdrawn_fact_with_the_answer_and_the_guard(env):
    accepted, _ = run(env)
    entry = accepted["ledgerEntryId"]
    kept, fields = run(env, "keep_inherited", supersedes=accepted["answerId"], at=AT[1])
    old = fact_doc(env, entry)
    assert (old["status"], old["decidedBy"], old["decidedByUid"]) == ("retired", "Owner One", "owner-1")
    assert old["decidedAt"] is firestore_v1.SERVER_TIMESTAMP or old["decidedAt"] == firestore_v1.SERVER_TIMESTAMP
    assert env.db.get(f"{ANSWERS}/{kept['answerId']}") == kept
    assert {k: env.db.get(DIRECTION)[k] for k in fields} == fields
    guard = env.db.get(GUARD)
    assert (guard["revision"], guard["lastWrite"]) == (2, {"op": "entry_update", "projectId": "p", "entryId": entry})
    assert all(c["text"] != TEXT for c in conditions(env.db.get(DIRECTION)))


def test_accepting_again_makes_a_new_fact_and_the_old_one_stays_retired(env):
    a, _ = run(env)
    kept, _ = run(env, "keep_inherited", supersedes=a["answerId"], at=AT[1])
    b, _ = run(env, supersedes=kept["answerId"], at=AT[2])
    assert b["ledgerEntryId"] != a["ledgerEntryId"]
    assert fact_doc(env, a["ledgerEntryId"])["status"] == "retired"
    assert fact_doc(env, b["ledgerEntryId"])["status"] == "approved"
    assert env.db.get(GUARD)["lastWrite"] == {"op": "fact_create", "projectId": "p", "entryId": b["ledgerEntryId"]}
    # The historical answer keeps its own ledgerEntryId, and the stored state replays from all three answers.
    assert env.db.get(f"{ANSWERS}/{a['answerId']}")["ledgerEntryId"] == a["ledgerEntryId"]
    doc = env.db.get(DIRECTION)
    stored = [env.db.get(f"{ANSWERS}/{x['answerId']}") for x in (a, kept, b)]
    replayed = rs.replay(doc["sceneGraphs"], doc["stateChain"], env.st.beats, answers=stored, digest="dd")
    assert v2._canon(replayed["records"]) == v2._canon(doc["sceneGraphs"])
    part = next(c for c in conditions(doc) if c["text"] == TEXT)
    assert part["source"]["ledgerEntryId"] == b["ledgerEntryId"]


def test_accepting_again_directly_retires_the_old_fact_and_makes_the_new_one_in_one_transaction(env):
    a, _ = run(env)
    commits = env.db.commits
    b, _ = run(env, supersedes=a["answerId"], at=AT[1])
    assert env.db.commits == commits + 1
    assert fact_doc(env, a["ledgerEntryId"])["status"] == "retired"
    assert fact_doc(env, b["ledgerEntryId"])["status"] == "approved"
    assert env.db.get(GUARD)["lastWrite"]["op"] == "fact_create" and env.db.get(GUARD)["revision"] == 2


def test_an_already_retired_fact_is_not_retired_again(env):
    a, _ = run(env)
    path = f"projects/p/rc3Ledger/{a['ledgerEntryId']}"
    env.db.put(path, {**env.db.get(path), "status": "retired", "decidedBy": "earlier"})
    before = env.db.get(path)
    kept, _ = run(env, "keep_inherited", supersedes=a["answerId"], at=AT[1])
    assert env.db.get(path) == before
    assert env.db.get(f"{ANSWERS}/{kept['answerId']}") == kept
    assert env.db.get(GUARD)["lastWrite"] == {"op": "entry_update", "projectId": "p", "entryId": a["ledgerEntryId"]}


STORE_INVALID = {
    "another answer's fact": lambda f: f["cause"].update(answerId="another"),
    "another origin": lambda f: f.update(origin="source"),
    "another cause verb": lambda f: f["cause"].update(verb="pd"),
    "another project's fact": lambda f: f.update(episode={"projectId": "q"}),
    "another direction": lambda f: f["cause"].update(directionId="d2"),
    "a proposed fact": lambda f: f.update(status="proposed"),
    "a lasting fact": lambda f: f.update(permanence="lasting"),
    "another character": lambda f: f.update(entityId="C_OTHER"),
    "another condition": lambda f: f.update(value="a scar", key="cond:a scar"),
}


@pytest.mark.parametrize("label", sorted(STORE_INVALID))
def test_a_fact_that_is_not_the_withdrawn_answer_s_own_is_never_retired(env, label):
    a, _ = run(env)
    path = f"projects/p/rc3Ledger/{a['ledgerEntryId']}"
    tampered = env.db.get(path)
    STORE_INVALID[label](tampered)
    env.db.put(path, tampered)
    error = refuse(env, LedgerFactRefused, kind="keep_inherited", supersedes=a["answerId"], at=AT[1])
    assert (error.code, error.status) == ("answer_fact_mismatch", 409)


def test_a_missing_withdrawn_fact_is_404_and_a_failed_retirement_writes_nothing(env):
    a, _ = run(env)
    path = f"projects/p/rc3Ledger/{a['ledgerEntryId']}"
    saved = env.db.get(path)
    env.db.docs.pop(fake._key(path))
    error = refuse(env, LedgerFactRefused, kind="keep_inherited", supersedes=a["answerId"], at=AT[1])
    assert (error.code, error.status) == ("not_found", 404)
    env.db.put(path, saved)
    env.db.commit_errors[env.db.attempts] = PermissionDenied("denied")
    refuse(env, PermissionDenied, kind="keep_inherited", supersedes=a["answerId"], at=AT[1])
    assert env.db.get(path)["status"] == "approved"


def test_d6_still_refuses_the_owner_s_ledger_decision_retiring_an_m94_fact(env):
    a, _ = run(env)
    path = f"projects/p/rc3Ledger/{a['ledgerEntryId']}"
    before = fake._copy(env.db.docs)
    with pytest.raises(LedgerFactRefused) as raised:
        asyncio.run(env.service.decide_ledger_entry("p", a["ledgerEntryId"], ACTOR, lambda entry: {"status": "retired"}))
    assert raised.value.code == "permanent_requires_heal" and fake._copy(env.db.docs) == before
    assert env.db.get(path)["status"] == "approved"


# --- across episodes ------------------------------------------------------------------------------------------------------


def test_the_committed_fact_reaches_the_next_episode_through_w3_and_engine_facts_never_its_own(env):
    a, _ = run(env)
    flags = {"rc3_world_state_enabled": True, "rc3_entity_registry_mode": "off"}
    own = asyncio.run(inputs_.world_state(lambda: env.service, "p", flags)).value
    assert all(r.get("entityId") != HOST for r in own) and ss.engine_facts(own).get(HOST) is None
    rows = asyncio.run(inputs_.world_state(lambda: env.service, "p2", flags)).value
    facts = ss.engine_facts(rows)
    assert facts[HOST] == [{"id": a["ledgerEntryId"], "text": TEXT, "kind": "permanent"}]
    # The next episode's engine establishes it on the host at entry, with its fact as the source.
    za, _zb, _zc = acc._zones()
    scene = {"sceneId": "S01N", "room": acc.s.room(), "beats": None, "release": "all", "decisionContinuous": False,
             "graph": graph("S01N", [char(HOST, za)], [shot("SHN1")])}
    entry = v2.evaluate_scene(scene, None, facts=facts)["effectiveExit"]["characters"][HOST]["conditions"]
    assert [(c["text"], c["kind"], (c.get("source") or {}).get("fact")) for c in entry] == [
        (TEXT, "permanent", a["ledgerEntryId"])]
    # Withdrawn, it no longer reaches the next episode.
    run(env, "keep_inherited", supersedes=a["answerId"], at=AT[1])
    rows = asyncio.run(inputs_.world_state(lambda: env.service, "p2", flags)).value
    assert ss.engine_facts(rows).get(HOST) is None


# --- the route -------------------------------------------------------------------------------------------------------------


@pytest.fixture
def m94(app_env, monkeypatch):  # noqa: F811
    """The answer route's whole v4 job (``test_rc3_state_review_route_accept``) with S03 also staging the host with a new
    permanent condition: a staged new permanent condition to accept through the ledger, and the project's owner."""
    monkeypatch.setattr(sg, "_V2_READERS", {})
    v2.register_readers()
    ref03 = acc.s.ref_s03

    def s03():
        g = ref03()
        for c in g["scene"]["entry"]["characters"]:
            if c["entity_id"] == HOST:
                c["conditions"] = [*(c.get("conditions") or []), {"text": TEXT, "kind": "permanent"}]
        return g

    monkeypatch.setattr(acc.s, "ref_s03", s03)
    st = ra._staged(app_env, monkeypatch)
    app_env.db.docs[("projects", golden.PROJECT)] = {"ownerId": ROUTE_OWNER.uid}
    st.pwe = acc._item(st.doc, "S03_WARNING", rule=PWE)
    return st


def _ledger_docs(st):
    return {p: d for p, d in st.db.docs.items() if len(p) > 2 and p[2] in ("rc3Ledger", "rc3LedgerGuards")}


def test_the_route_accepts_through_the_guarded_path_and_writes_all_four_in_one_transaction(m94):
    out = ra._answer(m94, item=m94.pwe)
    answer_ = out["answer"]
    assert answer_["mechanism"] == "ledger_fact" and out["item"]["answer"]["answerId"] == answer_["answerId"]
    fact = m94.db.docs[("projects", golden.PROJECT, "rc3Ledger", answer_["ledgerEntryId"])]
    assert (fact["origin"], fact["cause"]["verb"], fact["decidedByUid"], fact["decidedBy"]) == (
        "pd", "state_review", ROUTE_OWNER.uid, ROUTE_OWNER.uid)
    writes = [(kind, path[-2] if len(path) > 1 else path) for kind, path, _ in m94.db.transactions[-1].writes]
    assert writes == [("create", "stateAnswers"), ("update", "directions"), ("create", "rc3Ledger"),
                      ("create", "rc3LedgerGuards")]


def test_a_plain_answer_takes_the_plain_transaction_and_touches_no_ledger(m94, monkeypatch):
    async def never(*args, **kwargs):
        raise AssertionError("the guarded ledger path was taken")

    monkeypatch.setattr(m94.service, "answer_state_review_with_ledger", never)
    ra._answer(m94, "keep_inherited")
    assert _ledger_docs(m94) == {}


@pytest.mark.parametrize("case", ["an accept chosen as plain", "a plain answer chosen as guarded"])
def test_a_stale_pre_read_is_409_answer_changed_with_nothing_written(m94, monkeypatch, case):
    guarded = case.endswith("guarded")

    async def chosen(request, service):
        return guarded

    monkeypatch.setattr(route, "_ledger_path", chosen)
    args = ("keep_inherited",) if guarded else ()
    kwargs = {} if guarded else {"item": m94.pwe}
    assert ra._refused(m94, *args, **kwargs)[:2] == (409, "answer_changed")


def test_the_route_maps_a_ledger_refusal_to_its_own_status_and_code(m94):
    m94.db.docs[("projects", golden.PROJECT)] = {"ownerId": "someone-else"}
    assert ra._refused(m94, item=m94.pwe)[:2] == (403, "forbidden")


def test_the_route_withdraws_an_m94_accept_on_a_change_of_mind(m94):
    accepted = ra._answer(m94, item=m94.pwe)["answer"]
    ra._answer(m94, "keep_inherited", supersedes=accepted["answerId"], item=m94.pwe)
    fact = m94.db.docs[("projects", golden.PROJECT, "rc3Ledger", accepted["ledgerEntryId"])]
    assert fact["status"] == "retired"
    guard = m94.db.docs[("projects", golden.PROJECT, "rc3LedgerGuards", "conditions")]
    assert guard["lastWrite"]["op"] == "entry_update"


def test_the_route_keeps_answer_not_offered_first_and_takes_no_ledger_field(m94):
    doc = m94.db.docs[ra.DIRECTION]
    item = acc._item(doc, "S03_WARNING", rule=PWE)
    item["answers"] = ["keep_inherited", "restage"]
    assert ra._refused(m94, item=m94.pwe)[:2] == (422, "answer_not_offered")
    assert set(route.Rc3StateReviewAnswerRequest.model_fields) == {
        "project_id", "run_id", "direction_id", "direction_digest", "scene_id", "item_id", "answer", "reason",
        "supersedes"}
