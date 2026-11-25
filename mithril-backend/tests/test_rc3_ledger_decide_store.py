"""RC4 SA-P4 N2-1a-3b-3a: ``decide_ledger_entry``, the owner's guarded decision on one stored entry (D-3b3-1 to
D-3b3-4, U-1 to U-3, T-1 to T-4).

One transaction reads the entry, the project and its owner and the guard; runs the pure ``decide(entry)`` on a copy
(which it must not change, returning only the six change fields); checks the D6 and D-I rules; and only then writes the
entry with its audit fields and the guard (``entry_update``) together. Every refusal, and every malformed decision,
writes nothing; contention re-reads and decides again. Offline: the in-memory Firestore, phantom protection and
missing-read conflicts off, no real client."""

from __future__ import annotations

import google.cloud.firestore_v1 as firestore_v1
import pytest
from google.api_core.exceptions import ServiceUnavailable

from app.core import rc3_ledger
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

OWNER = "u-owner"
ACTOR = {"uid": OWNER, "name": "PD Kim"}
GUARD = "series/s1/rc3LedgerGuards/conditions"
UNTIL = {"projectId": "ep1", "sceneId": "S04"}


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def docs(db):
    """Every stored document, copied as the fake copies them (the SDK's sentinels kept as they are)."""
    return fake._copy(db.docs)


def ledger(db, project, entry_id, value, *, attribute="condition", key=None, status="approved", permanence=None,
           **extra):
    doc = {"attribute": attribute, "entityId": "C_A", "value": value, "status": status,
           "validFrom": {"sceneId": "S01", "shotId": None}, **extra}
    if key is not None:
        doc["key"] = key
    if permanence is not None:
        doc["permanence"] = permanence
    db.put(f"projects/{project}/rc3Ledger/{entry_id}", doc)


@pytest.fixture
def env(monkeypatch):
    db = fake.FakeLedgerFirestore()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = db
    monkeypatch.setattr(fs.firestore, "async_transactional", fake.async_transactional(db))
    settings = fs.get_settings()
    monkeypatch.setattr(settings, "rc3_story_timeline_enabled", False)
    monkeypatch.setattr(settings, "rc3_entity_registry_mode", "off")
    db.put("projects/ep1", {"ownerId": OWNER, "seriesId": "s1"})
    db.put("projects/ep2", {"ownerId": OWNER, "seriesId": "s1", "predecessorId": "ep1"})
    ledger(db, "ep1", "arm", "injured", key="cond:left arm cut", detail="left arm cut", origin="staging")
    ledger(db, "ep1", "blind", "blind", key="vision", permanence="permanent", origin="pd")
    ledger(db, "ep1", "legacy", "injured")  # keyless: the legacy facet
    ledger(db, "ep1", "coat", "a coat", attribute="outfit", key="outfit", permanence="scene")
    ledger(db, "ep1", "eye", "bruised eye", key="cond:bruised eye", permanence="lasting")
    ledger(db, "ep2", "heal", "healed", key=ss.UNRESOLVED_HEAL_KEY, status="proposed", permanence="lasting",
           cause={"verb": "heal"}, validFrom={"sceneId": "S07", "shotId": "SH3"})
    ledger(db, "ep2", "reserved", "injured", key="heal:x", status="proposed")
    return service, db


def fixed(fields):
    return lambda entry: dict(fields)


def edit(**fields):
    """As the route edits: the origin follows the stored entry's."""
    return lambda entry: {**fields, "origin": "pd" if entry.get("origin") == "pd" else "staging+pd"}


async def decide(service, entry_id, callback, project="ep1", actor=ACTOR):
    return await service.decide_ledger_entry(project, entry_id, actor, callback)


async def refused(call):
    with pytest.raises(LedgerFactRefused) as info:
        await call
    return info.value


# --- a decision -----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_decision_updates_the_entry_and_the_guard_in_one_commit(env):
    service, db = env
    before, commits = db.get("projects/ep1/rc3Ledger/arm"), db.commits
    out = await decide(service, "arm", edit(detail="deep cut", permanence="permanent"))
    assert out == {"entryId": "arm", "detail": "deep cut", "permanence": "permanent", "origin": "staging+pd",
                   "changed": True}
    assert db.get("projects/ep1/rc3Ledger/arm") == {
        **before, "detail": "deep cut", "permanence": "permanent", "origin": "staging+pd", "decidedBy": "PD Kim",
        "decidedByUid": OWNER, "decidedAt": firestore_v1.SERVER_TIMESTAMP}
    guard = db.get(GUARD)
    assert (guard["revision"], guard["lastWrite"], guard["updatedByUid"]) == (
        1, {"op": "entry_update", "projectId": "ep1", "entryId": "arm"}, OWNER)
    assert db.commits == commits + 1


@pytest.mark.parametrize(("entry_id", "callback", "project"), [
    ("arm", fixed({"status": "retired"}), "ep1"),
    ("arm", fixed({"validUntil": UNTIL}), "ep1"),
    ("blind", edit(detail="both eyes"), "ep1"),  # an unrelated edit of a permanent condition
    ("blind", fixed({"status": "approved"}), "ep1"),  # re-approving an approved non-heal
    ("coat", fixed({"status": "retired"}), "ep1"),  # another attribute: as before
    ("coat", fixed({"value": "none"}), "ep1"),
])
@pytest.mark.asyncio
async def test_allowed_decisions_are_written_and_guarded(env, entry_id, callback, project):
    service, db = env
    out = await decide(service, entry_id, callback, project)
    assert out["changed"] is True and db.get(GUARD)["lastWrite"]["entryId"] == entry_id
    stored = db.get(f"projects/{project}/rc3Ledger/{entry_id}")
    assert {k: stored[k] for k in out if k not in ("entryId", "changed")} == {
        k: v for k, v in out.items() if k not in ("entryId", "changed")}


@pytest.mark.asyncio
async def test_retiring_a_heal_is_allowed_as_a_correction(env):
    service, db = env
    await service.approve_ledger_heal("ep2", "heal", "cond:left arm cut", ACTOR)
    out = await decide(service, "heal", fixed({"status": "retired"}), project="ep2")
    assert out["status"] == "retired" == db.get("projects/ep2/rc3Ledger/heal")["status"]
    assert db.get(GUARD)["revision"] == 2  # the approval, then this decision


# --- the D6 and D-I refusals, and nothing written ------------------------------------------------------------------------------


REFUSALS = [
    ("heal", fixed({"status": "approved"}), "ep2", "heal_target_required"),
    ("reserved", fixed({"status": "approved"}), "ep2", "reserved_key"),
    ("arm", edit(value="healed"), "ep1", "heal_requires_add"),
    ("blind", edit(value="healed"), "ep1", "heal_requires_add"),
    ("heal", edit(value="injured"), "ep2", "heal_edit_refused"),
    ("heal", edit(permanence="temporary"), "ep2", "heal_permanence_refused"),
    ("legacy", edit(permanence="permanent"), "ep1", "rekey_required"),
    ("blind", fixed({"validUntil": UNTIL}), "ep1", "permanent_requires_heal"),
    ("blind", fixed({"status": "retired"}), "ep1", "permanent_requires_heal"),
    ("blind", edit(permanence="lasting"), "ep1", "permanent_requires_heal"),
]


@pytest.mark.parametrize(("entry_id", "callback", "project", "code"), REFUSALS)
@pytest.mark.asyncio
async def test_a_refused_decision_writes_nothing(env, entry_id, callback, project, code):
    service, db = env
    before, commits = docs(db), db.commits
    error = await refused(decide(service, entry_id, callback, project))
    assert (error.code, error.status, error.message) == (code, 422, rc3_ledger.LEDGER_CHANGE_MESSAGES[code])
    assert db.docs == before and db.commits == commits and db.get(GUARD) is None


@pytest.mark.parametrize(("entry_id", "callback", "project", "code"), REFUSALS)
@pytest.mark.asyncio
async def test_a_refusal_comes_before_any_write_is_even_queued(env, monkeypatch, entry_id, callback, project, code):
    service, db = env
    made = []
    real = db.transaction

    def transaction():
        made.append(real())
        return made[-1]

    monkeypatch.setattr(db, "transaction", transaction)  # this test's own view of the transactions: the fake is as is
    await refused(decide(service, entry_id, callback, project))
    assert made and all(t.ops == [] for t in made)


@pytest.mark.asyncio
async def test_an_already_ended_permanent_condition_still_refuses_retire(env):
    service, db = env
    ledger(db, "ep1", "blind", "blind", key="vision", permanence="permanent", validUntil=UNTIL)
    error = await refused(decide(service, "blind", fixed({"status": "retired"})))
    assert error.code == "permanent_requires_heal"
    assert (await decide(service, "blind", fixed({"validUntil": UNTIL})))["changed"] is True  # the same end: no change


# --- the callback contract ------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_callback_gets_a_copy_of_the_stored_entry(env):
    service, db = env
    seen = []

    def look(entry):
        seen.append(entry)
        return {"detail": "deep"}

    await decide(service, "arm", look)
    stored = db.get("projects/ep1/rc3Ledger/arm")
    assert seen[0]["entryId"] == "arm" and seen[0]["value"] == "injured" and seen[0]["key"] == "cond:left arm cut"
    assert stored["detail"] == "deep" and seen[0]["detail"] == "left arm cut"  # its copy, as read


@pytest.mark.parametrize("mutate", [
    lambda e: e.update(value="healed"), lambda e: e["validFrom"].update(sceneId="S99"), lambda e: e.pop("key"),
    lambda e: e.update(extra=1),
])
@pytest.mark.asyncio
async def test_a_callback_that_changes_its_entry_is_a_type_error(env, mutate):
    service, db = env
    before = docs(db)

    def changing(entry):
        mutate(entry)
        return {"detail": "x"}

    with pytest.raises(TypeError):
        await decide(service, "arm", changing)
    assert db.docs == before


@pytest.mark.parametrize("result", [
    {}, None, "retired", [("status", "retired")], {"key": "cond:other"}, {"key": "cond:left arm cut"},
    {"decidedBy": "x"}, {"entityId": "C_B"}, {"status": "proposed"}, {"permanence": "forever"}, {"value": None},
    {"validUntil": "S04"},
])
@pytest.mark.asyncio
async def test_a_malformed_decision_is_a_type_error_and_writes_nothing(env, result):
    service, db = env
    before = docs(db)
    with pytest.raises(TypeError):
        await decide(service, "arm", fixed(result) if isinstance(result, dict) else (lambda e: result))
    assert db.docs == before


@pytest.mark.parametrize(("args"), [
    ("ep1", "arm", {"uid": OWNER}, fixed({"status": "retired"})),
    ("ep1", "arm", {"uid": "", "name": "x"}, fixed({"status": "retired"})),
    ("ep1", "arm", None, fixed({"status": "retired"})),
    ("ep1", "a/b", ACTOR, fixed({"status": "retired"})),
    ("", "arm", ACTOR, fixed({"status": "retired"})),
    ("ep1", "arm", ACTOR, {"status": "retired"}),  # not callable
])
@pytest.mark.asyncio
async def test_a_caller_mistake_is_a_type_error(env, args):
    with pytest.raises(TypeError):
        await env[0].decide_ledger_entry(*args)


# --- owner, missing project and missing entry ------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_owner_is_checked_before_a_missing_entry_is_reported(env):
    service, db = env
    missing = await refused(decide(service, "nope", fixed({"status": "retired"})))
    assert (missing.code, missing.status, missing.message) == ("not_found", 404, "No such ledger entry")
    stranger = {"uid": "u-stranger", "name": "Someone"}
    for entry_id in ("nope", "arm"):
        error = await refused(decide(service, entry_id, fixed({"status": "retired"}), actor=stranger))
        assert (error.code, error.status) == ("forbidden", 403)
    no_project = await refused(decide(service, "arm", fixed({"status": "retired"}), project="ghost"))
    assert (no_project.code, no_project.status) == ("not_found", 404)
    assert db.get("projects/ep1/rc3Ledger/arm")["status"] == "approved" and db.get(GUARD) is None


@pytest.mark.asyncio
async def test_the_callback_never_runs_for_a_stranger_or_a_missing_entry(env):
    service, db = env
    calls = []

    def counted(entry):
        calls.append(entry)
        return {"status": "retired"}

    for kwargs in ({"actor": {"uid": "u-x", "name": "X"}}, {}):
        with pytest.raises(LedgerFactRefused):
            await decide(service, "arm" if kwargs else "nope", counted, **kwargs)
    assert calls == []


# --- atomicity, contention and retries -------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_failed_commit_writes_neither_the_entry_nor_the_guard(env):
    service, db = env
    db.commit_errors[db.attempts] = ServiceUnavailable("the commit failed")
    before = docs(db)
    with pytest.raises(ServiceUnavailable):
        await decide(service, "arm", fixed({"status": "retired"}))
    assert db.docs == before


@pytest.mark.asyncio
async def test_a_decision_racing_a_heal_approval_is_serialized_by_the_guard(env):
    service, db = env
    calls = []

    def detail(entry):
        calls.append(entry["detail"])
        return {"detail": "a deep cut"}

    db.once(lambda attempt: service.approve_ledger_heal("ep2", "heal", "cond:left arm cut", ACTOR))
    out = await decide(service, "arm", detail)
    assert out["changed"] is True and len(calls) == 2  # lost to the approval once, then decided again
    assert db.get("projects/ep2/rc3Ledger/heal")["healTarget"]["entryId"] == "arm"
    assert db.get(GUARD)["revision"] == 2 and db.get(GUARD)["lastWrite"]["op"] == "entry_update"


@pytest.mark.asyncio
async def test_a_retry_decides_again_on_what_changed_meanwhile(env):
    service, db = env
    # Another decision makes the eye permanent between this one's reads and its commit: the retry refuses the retire.
    db.once(lambda attempt: decide(service, "eye", edit(permanence="permanent")))
    error = await refused(decide(service, "eye", fixed({"status": "retired"})))
    assert error.code == "permanent_requires_heal"
    stored = db.get("projects/ep1/rc3Ledger/eye")
    assert (stored["status"], stored["permanence"]) == ("approved", "permanent")


@pytest.mark.asyncio
async def test_the_guards_first_creation_race_is_run_once_more(env):
    service, db = env
    db.once(lambda attempt: decide(service, "legacy", fixed({"detail": "rival"})))
    out = await decide(service, "arm", fixed({"detail": "mine"}))
    assert out["changed"] is True and db.get(GUARD)["revision"] == 2  # nothing else was created: one more run


@pytest.mark.asyncio
async def test_exhausted_retries_are_ledger_busy_and_change_nothing(env):
    service, db = env
    await decide(service, "legacy", fixed({"detail": "first"}))  # the guard exists

    async def rival(attempt):
        guard = db.get(GUARD)
        await db.document(GUARD).update({"revision": guard["revision"] + 1})

    db.between = rival
    before = db.get("projects/ep1/rc3Ledger/arm")
    error = await refused(decide(service, "arm", fixed({"status": "retired"})))
    assert (error.code, error.status) == ("ledger_busy", 503) and db.get("projects/ep1/rc3Ledger/arm") == before


@pytest.mark.asyncio
async def test_a_stored_server_timestamp_is_never_taken_for_a_mutation(env, monkeypatch):
    """Another test module replaces SERVER_TIMESTAMP with a plain object for good; an entry decided before carries it."""
    service, db = env
    monkeypatch.setattr(firestore_v1, "SERVER_TIMESTAMP", object())
    await decide(service, "arm", fixed({"detail": "first"}))
    assert db.get("projects/ep1/rc3Ledger/arm")["decidedAt"] is firestore_v1.SERVER_TIMESTAMP
    out = await decide(service, "arm", fixed({"detail": "second"}))  # its stored decidedAt is that object
    assert out["changed"] is True and db.get(GUARD)["revision"] == 2
