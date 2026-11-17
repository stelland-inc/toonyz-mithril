"""RC4 SA-P4 N2-1a-3b-2: the atomic heal transactions (D-3b2-1 to D-3b2-9) and ``rc3_ledger.heal_target_record``.

``approve_ledger_heal`` binds one staging heal proposal to the one active condition its key names (a staging heal:
never a permanent condition) and ``create_ledger_fact`` adds an owner's fact, an owner's heal included (which may end a
permanent condition). Each reads everything inside one guarded transaction before any write, decides on that fresh
snapshot, and writes the entry and the guard together; any refusal or failure leaves nothing behind. Asked again, an
approved heal with its own target is a 200 with no write at all. Offline: the in-memory Firestore, phantom protection
and missing-read conflicts off, no real client."""

from __future__ import annotations

import copy

import google.cloud.firestore_v1 as firestore_v1
import pytest
from google.api_core.exceptions import AlreadyExists, PermissionDenied, ServiceUnavailable

from app.core import rc3_ledger
from app.core import story_state as ss
from app.core.rc3_ledger import LedgerFactRefused
from app.services import firestore as fs
from tests import rc4_ledger_firestore as fake

OWNER = "u-owner"
ACTOR = {"uid": OWNER, "name": "PD Kim"}
GUARD = "series/s1/rc3LedgerGuards/conditions"
HEAL_DOC = "projects/ep2/rc3Ledger/heal"


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    def refused():
        raise AssertionError("a real Firestore client was asked for")

    monkeypatch.setattr(fs, "get_db", refused)


def docs(db):
    """Every stored document, copied as the fake copies them: the SDK's sentinels are kept as they are (another test
    module replaces SERVER_TIMESTAMP with a plain object for good, which a plain deepcopy would not keep equal)."""
    return fake._copy(db.docs)


def ledger(db, project, entry_id, value, scene, shot=None, *, key=None, status="approved", permanence=None,
           entity="C_A", **extra):
    doc = {"attribute": "condition", "entityId": entity, "value": value, "status": status,
           "validFrom": {"sceneId": scene, "shotId": shot}, **extra}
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
    db.put("projects/ep3", {"ownerId": OWNER, "seriesId": "s1", "predecessorId": "ep2"})
    ledger(db, "ep1", "arm", "injured", "S01", key="cond:left arm cut", detail="left arm cut")
    ledger(db, "ep1", "blind", "blind", "S02", key="vision", permanence="permanent")
    ledger(db, "ep1", "legacy", "injured", "S03")  # keyless: the legacy facet
    ledger(db, "ep2", "heal", "healed", "S07", "SH3", key=ss.UNRESOLVED_HEAL_KEY, status="proposed",
           permanence="lasting", cause={"verb": "heal"})
    return service, db


async def approve(service, key, entry="heal", project="ep2", actor=ACTOR):
    return await service.approve_ledger_heal(project, entry, key, actor)


async def refused(call):
    with pytest.raises(LedgerFactRefused) as info:
        await call
    return info.value


def target_of(db, key, project="ep2", heal=None, staging=True):
    """The decision the transaction should reach, from the pure functions on the stored facts."""
    entries = [{**d, "entryId": p[-1], **({"projectId": p[1]} if p[1] != project else {})}
               for p, d in sorted(db.docs.items()) if len(p) == 4 and p[2] == "rc3Ledger" and p[1] in ("ep1", project)
               and d.get("attribute") == "condition"]
    heal = heal or {**db.get(HEAL_DOC), "entryId": "heal"}
    return rc3_ledger.heal_target_decision(entries, {"ep1": 1}, project, heal, key, staging=staging)["target"]


# --- approving a staging heal ----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_staging_heal_is_bound_to_its_active_target_with_the_guard_in_one_commit(env):
    service, db = env
    before = db.get(HEAL_DOC)
    commits = db.commits
    out = await approve(service, "cond:left arm cut")
    record = rc3_ledger.heal_target_record(target_of(db, "cond:left arm cut", heal={**before, "entryId": "heal"}))
    assert record == {"key": "cond:left arm cut", "entryId": "arm", "projectId": "ep1", "entityId": "C_A",
                      "value": "injured", "detail": "left arm cut", "permanence": "lasting", "kind": "physical",
                      "legacy": False, "validFrom": {"sceneId": "S01", "shotId": None}}
    assert out == {"entryId": "heal", "status": "approved", "key": "cond:left arm cut", "healTarget": record,
                   "changed": True}
    stored = db.get(HEAL_DOC)
    assert stored == {**before, "key": "cond:left arm cut", "status": "approved", "permanence": "lasting",
                      "healTarget": record, "decidedBy": "PD Kim", "decidedByUid": OWNER,
                      "decidedAt": firestore_v1.SERVER_TIMESTAMP}
    guard = db.get(GUARD)
    assert (guard["revision"], guard["lastWrite"], guard["updatedByUid"]) == (
        1, {"op": "heal_approve", "projectId": "ep2", "entryId": "heal"}, OWNER)
    assert db.commits == commits + 1  # the binding and the guard: one commit
    assert ss.resolve([{**db.get("projects/ep1/rc3Ledger/arm"), "entryId": "arm", "projectId": "ep1"},
                       {**stored, "entryId": "heal", "projectId": "ep2"}], {"ep1": 1, "ep2": 2}, "ep3") == []


@pytest.mark.asyncio
async def test_the_legacy_facet_can_be_chosen_explicitly(env):
    service, db = env
    out = await approve(service, "injury")
    assert (out["healTarget"]["entryId"], out["healTarget"]["legacy"], db.get(HEAL_DOC)["key"]) == (
        "legacy", True, "injury")


@pytest.mark.parametrize("permanence", [None, "lasting"])
@pytest.mark.asyncio
async def test_a_heal_without_a_permanence_or_lasting_is_approved_lasting(env, permanence):
    service, db = env
    doc = db.get(HEAL_DOC)
    doc.pop("permanence")
    if permanence:
        doc["permanence"] = permanence
    db.put(HEAL_DOC, doc)
    await approve(service, "cond:left arm cut")
    assert db.get(HEAL_DOC)["permanence"] == "lasting"


@pytest.mark.parametrize("stored_key", ["injury", None])
@pytest.mark.asyncio
async def test_a_legacy_proposed_heal_still_needs_its_target_chosen(env, stored_key):
    service, db = env
    doc = db.get(HEAL_DOC)
    doc.pop("key")
    if stored_key:
        doc["key"] = stored_key
    db.put(HEAL_DOC, doc)
    error = await refused(approve(service, None))
    assert error.code == "heal_target_required" and db.get(HEAL_DOC)["status"] == "proposed"
    out = await approve(service, "cond:left arm cut")  # the PD may bind it to any active facet
    assert out["key"] == db.get(HEAL_DOC)["key"] == "cond:left arm cut"


REFUSALS = [
    (None, "heal_target_required", 422), ("", "heal_target_required", 422), ("  ", "heal_target_required", 422),
    (ss.UNRESOLVED_HEAL_KEY, "heal_target_required", 422), ("heal:x", "reserved_key", 422),
    ("Vision", "noncanonical_key", 422), ("cond:nothing", "heal_target_unknown", 422),
    ("vision", "heal_target_permanent", 422),  # a staging heal never ends a permanent condition
]


@pytest.mark.parametrize(("key", "code", "status"), REFUSALS)
@pytest.mark.asyncio
async def test_a_refused_target_leaves_everything_as_it_was(env, key, code, status):
    service, db = env
    before, commits = docs(db), db.commits
    error = await refused(approve(service, key))
    assert (error.code, error.status) == (code, status)
    assert db.docs == before and db.commits == commits and db.get(GUARD) is None


@pytest.mark.asyncio
async def test_without_a_key_the_candidates_come_back_and_none_is_chosen(env):
    service, db = env
    error = await refused(approve(service, None))
    assert [(c["key"], c["eligible"], c["reason"]) for c in error.detail["candidates"]] == [
        ("cond:left arm cut", True, None), ("injury", True, None), ("vision", False, "permanent")]
    assert error.detail["suggested"] is None  # two eligible: no suggestion
    assert db.get("projects/ep1/rc3Ledger/blind")["permanence"] == "permanent"  # never touched


@pytest.mark.parametrize("ender", [
    {"entry": "armheal", "value": "healed", "scene": "S05", "key": "cond:left arm cut"},  # healed earlier
    {"until": {"projectId": "ep1", "sceneId": "S04"}},  # ended earlier
])
@pytest.mark.asyncio
async def test_a_target_already_healed_or_ended_is_inactive(env, ender):
    service, db = env
    if "until" in ender:
        db.put("projects/ep1/rc3Ledger/arm", {**db.get("projects/ep1/rc3Ledger/arm"), "validUntil": ender["until"]})
    else:
        ledger(db, "ep1", ender["entry"], ender["value"], ender["scene"], key=ender["key"])
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_target_inactive", 409) and db.get(HEAL_DOC)["status"] == "proposed"


@pytest.mark.parametrize(("change", "code", "status"), [
    ({"value": "injured"}, "heal_context_changed", 409),  # no longer a heal
    ({"attribute": "outfit", "value": "none"}, "heal_context_changed", 409),
    ({"status": "retired"}, "heal_already_decided", 409),
    ({"status": "pending"}, "heal_context_invalid", 409),
    ({"status": None}, "heal_context_invalid", 409),
    ({"permanence": "temporary"}, "heal_permanence_refused", 422),
    ({"permanence": "permanent"}, "heal_permanence_refused", 422),
    ({"validFrom": None}, "heal_context_invalid", 409),  # no place in the story
    ({"entityId": None}, "heal_context_invalid", 409),  # no character
])
@pytest.mark.asyncio
async def test_a_proposal_that_cannot_be_approved_is_refused_unchanged(env, change, code, status):
    service, db = env
    db.put(HEAL_DOC, {**db.get(HEAL_DOC), **change})
    before = docs(db)
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == (code, status) and db.docs == before


@pytest.mark.asyncio
async def test_the_owner_is_checked_before_a_missing_entry_is_reported(env):
    service, db = env
    missing = await refused(approve(service, "cond:left arm cut", entry="nope"))
    assert (missing.code, missing.status) == ("not_found", 404)
    stranger = {"uid": "u-stranger", "name": "Someone"}
    for entry in ("nope", "heal"):
        error = await refused(approve(service, "cond:left arm cut", entry=entry, actor=stranger))
        assert (error.code, error.status) == ("forbidden", 403)
    assert db.get(HEAL_DOC)["status"] == "proposed" and db.get(GUARD) is None


@pytest.mark.parametrize(("args", "kwargs"), [
    (("ep2", "heal", "cond:x", {"uid": OWNER}), {}), (("ep2", "heal", "cond:x", {"uid": "", "name": "x"}), {}),
    (("ep2", "heal", "cond:x", None), {}), (("ep2", "heal", 3, ACTOR), {}), (("ep2", "a/b", "cond:x", ACTOR), {}),
    (("", "heal", "cond:x", ACTOR), {}),
])
@pytest.mark.asyncio
async def test_a_caller_mistake_is_a_type_error(env, args, kwargs):
    with pytest.raises(TypeError):
        await env[0].approve_ledger_heal(*args, **kwargs)


# --- asked again (D-3b2-1, D-3b2-3) -----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_asking_again_for_the_same_target_is_a_200_with_no_write(env):
    service, db = env
    first = await approve(service, "cond:left arm cut")
    stored, writes, commits = docs(db), db.writes, db.commits
    again = await approve(service, "cond:left arm cut")
    assert again == {**first, "changed": False}
    assert db.docs == stored and db.writes == writes and db.commits == commits  # no write, not even the guard


@pytest.mark.asyncio
async def test_a_target_ended_since_by_another_operation_is_still_the_same_answer(env):
    service, db = env
    first = await approve(service, "cond:left arm cut")
    arm = db.get("projects/ep1/rc3Ledger/arm")
    db.put("projects/ep1/rc3Ledger/arm", {**arm, "validUntil": {"projectId": "ep1", "sceneId": "S04"}})
    writes = db.writes
    assert await approve(service, "cond:left arm cut") == {**first, "changed": False} and db.writes == writes


@pytest.mark.parametrize("key", ["injury", None, ss.UNRESOLVED_HEAL_KEY, "vision"])
@pytest.mark.asyncio
async def test_another_key_for_an_approved_heal_is_already_decided(env, key):
    service, db = env
    await approve(service, "cond:left arm cut")
    stored = docs(db)
    error = await refused(approve(service, key))
    assert (error.code, error.status) == ("heal_already_decided", 409) and db.docs == stored


@pytest.mark.asyncio
async def test_a_newer_fact_on_the_same_key_never_rebinds_the_heal(env):
    service, db = env
    await approve(service, "cond:left arm cut")
    ledger(db, "ep2", "arm2", "injured", "S05", key="cond:left arm cut")  # a different entry now holds the key
    stored = docs(db)
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_already_decided", 409) and db.docs == stored


@pytest.mark.parametrize("bound", [
    {"key": "cond:left arm cut", "entryId": "arm", "projectId": "ep0"},  # same key and entry, another project
    {"key": "cond:left arm cut", "entryId": "arm9", "projectId": "ep1"},  # same key, another entry
])
@pytest.mark.asyncio
async def test_the_same_key_alone_is_never_the_same_target(env, bound):
    service, db = env
    await approve(service, "cond:left arm cut")
    db.put(HEAL_DOC, {**db.get(HEAL_DOC), "healTarget": bound})
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_already_decided", 409)


@pytest.mark.parametrize("change", [
    {"healTarget": None}, {"healTarget": "cond:left arm cut"}, {"healTarget": {"key": "cond:left arm cut"}},
    {"healTarget": {"key": "cond:left arm cut", "entryId": "", "projectId": "ep1"}}, {"key": "injury"},
])
@pytest.mark.asyncio
async def test_a_malformed_approved_heal_fails_closed(env, change):
    service, db = env
    await approve(service, "cond:left arm cut")
    db.put(HEAL_DOC, {**db.get(HEAL_DOC), **change})
    stored = docs(db)
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_context_invalid", 409) and db.docs == stored


# --- an owner's fact and an owner's heal (create_ledger_fact) -----------------------------------------------------------------


def heal_fact(key, **extra):
    return {"entity_id": "C_A", "attribute": "condition", "value": "healed", "scene_id": "S05", "key": key, **extra}


@pytest.mark.parametrize(("key", "entry", "permanence"), [
    ("cond:left arm cut", "arm", "lasting"), ("vision", "blind", "permanent"), ("injury", "legacy", "lasting")])
@pytest.mark.asyncio
async def test_an_owners_heal_ends_one_active_condition_even_a_permanent_one(env, key, entry, permanence):
    service, db = env
    out = await service.create_ledger_fact("ep2", heal_fact(key), ACTOR)
    entry_id = rc3_ledger._entry_id("pd", "ep2", "S05", "C_A", "condition", key, "healed")
    stored = db.get(f"projects/ep2/rc3Ledger/{entry_id}")
    assert out["entryId"] == entry_id and out["changed"] is True
    assert (stored["origin"], stored["status"], stored["key"], stored["permanence"]) == ("pd", "approved", key, "lasting")
    assert (stored["healTarget"]["entryId"], stored["healTarget"]["permanence"]) == (entry, permanence)
    assert stored["healTarget"] == rc3_ledger.heal_target_record(
        target_of(db, key, heal={"entityId": "C_A", "attribute": "condition", "value": "healed",
                                 "validFrom": {"sceneId": "S05", "shotId": None}}, staging=False))
    assert stored["createdAt"] is stored["decidedAt"] is firestore_v1.SERVER_TIMESTAMP
    assert (stored["decidedBy"], stored["decidedByUid"], stored["cause"]) == ("PD Kim", OWNER, {"verb": "pd",
                                                                                                "sourceRefs": []})
    guard = db.get(GUARD)
    assert guard["lastWrite"] == {"op": "heal_create", "projectId": "ep2", "entryId": entry_id}
    facets = {f["key"] for f in ss.active_facts(ss.resolve(
        [{**d, "entryId": p[-1], "projectId": p[1]} for p, d in db.docs.items() if len(p) == 4 and p[2] == "rc3Ledger"
         and d.get("status") == "approved"], {"ep1": 1, "ep2": 2}, "ep3"))}
    assert facets == {"cond:left arm cut", "vision", "injury"} - {key}  # exactly that one, no other


@pytest.mark.parametrize(("fact", "code", "status"), [
    (heal_fact(None), "heal_target_required", 422), (heal_fact(ss.UNRESOLVED_HEAL_KEY), "heal_target_required", 422),
    (heal_fact("heal:x"), "reserved_key", 422), (heal_fact("Vision"), "noncanonical_key", 422),
    (heal_fact("vision", permanence="temporary"), "heal_permanence_refused", 422),
    (heal_fact("vision", entity_id=""), "missing_fields", 422),  # the builder's order: missing fields first
    (heal_fact(None, scene_id=""), "missing_fields", 422),
    ({**heal_fact("vision"), "attribute": "mood"}, "unknown_attribute", 422),
])
@pytest.mark.asyncio
async def test_the_builders_refusals_come_first_and_need_no_transaction(env, fact, code, status):
    service, db = env
    attempts, before = db.attempts, docs(db)
    error = await refused(service.create_ledger_fact("ep2", fact, ACTOR))
    assert (error.code, error.status) == (code, status) and db.attempts == attempts and db.docs == before


@pytest.mark.parametrize(("key", "code", "status", "setup"), [
    ("cond:nothing", "heal_target_unknown", 422, None),
    ("cond:left arm cut", "heal_target_inactive", 409, ("armheal", "healed", "S04")),
])
@pytest.mark.asyncio
async def test_an_owners_heal_without_an_active_target_creates_nothing(env, key, code, status, setup):
    service, db = env
    if setup:
        ledger(db, "ep1", setup[0], setup[1], setup[2], key=key)
    before = docs(db)
    error = await refused(service.create_ledger_fact("ep2", heal_fact(key), ACTOR))
    assert (error.code, error.status) == (code, status) and db.docs == before


@pytest.mark.asyncio
async def test_a_heal_with_no_permanence_is_stored_lasting(env):
    service, db = env
    out = await service.create_ledger_fact("ep2", heal_fact("vision", permanence=None), ACTOR)
    assert out["permanence"] == "lasting" == db.get(f"projects/ep2/rc3Ledger/{out['entryId']}")["permanence"]


@pytest.mark.asyncio
async def test_the_same_fact_twice_is_exists_and_writes_nothing(env):
    service, db = env
    await service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR)
    before, commits = docs(db), db.commits
    error = await refused(service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    assert (error.code, error.status) == ("exists", 409) and db.docs == before and db.commits == commits
    assert error.__cause__ is None  # decided inside the transaction on its read, never by a failed commit


@pytest.mark.asyncio
async def test_an_owners_new_condition_gets_its_key_and_reads_no_facts(env):
    service, db = env
    db.fail_reads["projects/ep1/rc3Ledger"] = PermissionDenied("no facts are needed")
    fact = {"entity_id": "C_A", "attribute": "condition", "value": "injured", "detail": "Burned hand.", "scene_id": "S05",
            "source_refs": ["P0012"]}
    out = await service.create_ledger_fact("ep2", fact, ACTOR)
    stored = db.get(f"projects/ep2/rc3Ledger/{out['entryId']}")
    assert (stored["key"], stored["confidence"], stored["status"], stored["origin"]) == (
        "cond:burned hand", "source", "approved", "pd")
    assert "healTarget" not in stored and db.get(GUARD)["lastWrite"]["op"] == "fact_create"
    assert stored["createdAt"] is firestore_v1.SERVER_TIMESTAMP and stored["decidedAt"] is firestore_v1.SERVER_TIMESTAMP


@pytest.mark.asyncio
async def test_a_fact_of_another_attribute_goes_the_same_guarded_way(env):
    service, db = env
    fact = {"entity_id": "C_A", "name": "Narin", "attribute": "outfit", "value": "a raincoat.", "scene_id": "S04"}
    out = await service.create_ledger_fact("ep2", fact, ACTOR)
    assert out["entryId"] == "9b93c8254cdb212f7199"  # the PD's ID formula, as before
    assert db.get(f"projects/ep2/rc3Ledger/{out['entryId']}")["key"] == "outfit"
    assert db.get(GUARD)["lastWrite"] == {"op": "fact_create", "projectId": "ep2", "entryId": out["entryId"]}


@pytest.mark.asyncio
async def test_a_clearing_value_on_another_attribute_is_not_a_heal(env):
    service, db = env
    fact = {"entity_id": "prop:short sword", "attribute": "item_condition", "value": "repaired", "scene_id": "S05"}
    out = await service.create_ledger_fact("ep2", fact, ACTOR)
    stored = db.get(f"projects/ep2/rc3Ledger/{out['entryId']}")
    assert (stored["key"], "healTarget" in stored) == ("whole", False)
    assert db.get(GUARD)["lastWrite"]["op"] == "fact_create"


@pytest.mark.parametrize("fact", [
    {**heal_fact("vision"), "origin": "staging"}, {**heal_fact("vision"), "status": "proposed"},
    {**heal_fact("vision"), "shot_id": "S05_SH1"}, {**heal_fact("vision"), "staging": False},
    {**heal_fact("vision"), "decidedByUid": "u-x"}, "vision", None,
])
@pytest.mark.asyncio
async def test_only_the_client_fields_are_taken(env, fact):
    with pytest.raises(TypeError):
        await env[0].create_ledger_fact("ep2", fact, ACTOR)


@pytest.mark.asyncio
async def test_only_the_owner_adds_facts(env):
    service, db = env
    before = docs(db)
    error = await refused(service.create_ledger_fact("ep2", heal_fact("vision"), {"uid": "u-x", "name": "X"}))
    assert (error.code, error.status) == ("forbidden", 403) and db.docs == before
    with pytest.raises(TypeError):
        await service.create_ledger_fact("ep2", heal_fact("vision"), {"name": "PD Kim"})


# --- concurrency, retries and failures ---------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_target_healed_between_the_reads_and_the_commit_is_decided_again(env):
    service, db = env
    db.once(lambda attempt: service.create_ledger_fact("ep2", {**heal_fact("cond:left arm cut"), "scene_id": "S06"},
                                                       ACTOR))
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_target_inactive", 409) and db.get(HEAL_DOC)["status"] == "proposed"


@pytest.mark.asyncio
async def test_a_permanent_condition_added_meanwhile_is_never_ended_by_a_staging_heal(env):
    """The insert race the guard closes: an owner adds a permanent condition on the same key while a staging heal is
    being approved; the approval decides again on the new fact and refuses it."""
    service, db = env
    permanent = {"entity_id": "C_A", "attribute": "condition", "value": "injured", "detail": "left arm cut",
                 "key": "cond:left arm cut", "permanence": "permanent", "scene_id": "S05"}
    db.once(lambda attempt: service.create_ledger_fact("ep2", permanent, ACTOR))
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_target_permanent", 422)
    assert error.detail["target"]["permanence"] == "permanent" and db.get(HEAL_DOC)["status"] == "proposed"


@pytest.mark.asyncio
async def test_a_concurrent_approval_of_the_same_heal_is_answered_as_a_repeat(env):
    service, db = env
    db.once(lambda attempt: approve(service, "cond:left arm cut"))
    out = await approve(service, "cond:left arm cut")
    assert out["changed"] is False and db.get(GUARD)["revision"] == 1  # bound once, by the other approval


@pytest.mark.asyncio
async def test_a_concurrent_approval_with_another_target_is_already_decided(env):
    service, db = env
    db.once(lambda attempt: approve(service, "injury"))
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("heal_already_decided", 409) and db.get(HEAL_DOC)["key"] == "injury"


@pytest.mark.asyncio
async def test_the_same_owners_heal_created_concurrently_is_exists(env):
    service, db = env
    db.once(lambda attempt: service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    error = await refused(service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    assert (error.code, error.status) == ("exists", 409) and db.get(GUARD)["revision"] == 1


@pytest.mark.asyncio
async def test_a_duplicate_created_outside_the_guard_is_classified_as_exists(env):
    service, db = env
    entry_id = rc3_ledger._entry_id("pd", "ep2", "S05", "C_A", "condition", "vision", "healed")
    db.once(lambda attempt: db.document(f"projects/ep2/rc3Ledger/{entry_id}").create({"attribute": "condition"}))
    error = await refused(service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    assert (error.code, error.status) == ("exists", 409) and isinstance(error.__cause__, AlreadyExists)
    assert db.get(GUARD) is None  # not retried as a guard race: nothing of ours was written


@pytest.mark.asyncio
async def test_losing_only_the_guards_first_creation_on_a_create_is_ledger_busy(env):
    service, db = env
    # Another guarded write creates the guard first, touching nothing else this transaction read.
    db.once(lambda attempt: service.create_ledger_fact("ep1", {"entity_id": "X", "attribute": "outfit",
                                                               "value": "coat", "scene_id": "S09"}, ACTOR))
    error = await refused(service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    assert (error.code, error.status) == ("ledger_busy", 503)
    entry_id = rc3_ledger._entry_id("pd", "ep2", "S05", "C_A", "condition", "vision", "healed")
    assert db.get(f"projects/ep2/rc3Ledger/{entry_id}") is None and db.get(GUARD)["revision"] == 1


@pytest.mark.asyncio
async def test_losing_the_guards_first_creation_on_an_approval_is_run_once_more(env):
    service, db = env
    db.once(lambda attempt: service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))
    out = await approve(service, "cond:left arm cut")
    assert out["changed"] is True and db.get(GUARD)["revision"] == 2


@pytest.mark.parametrize("operation", ["approve", "create"])
@pytest.mark.asyncio
async def test_a_failed_commit_leaves_nothing_behind(env, operation):
    service, db = env
    db.commit_errors[db.attempts] = ServiceUnavailable("the commit failed")
    before = docs(db)
    with pytest.raises(ServiceUnavailable):
        if operation == "approve":
            await approve(service, "cond:left arm cut")
        else:
            await service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR)
    assert db.docs == before  # neither the entry nor the guard


@pytest.mark.asyncio
async def test_exhausted_retries_are_ledger_busy_and_change_nothing(env):
    service, db = env
    await service.create_ledger_fact("ep1", {"entity_id": "X", "attribute": "outfit", "value": "coat",
                                             "scene_id": "S09"}, ACTOR)  # the guard exists

    async def rival(attempt):
        guard = db.get(GUARD)
        await db.document(GUARD).update({"revision": guard["revision"] + 1})

    db.between = rival
    before = db.get(HEAL_DOC)
    error = await refused(approve(service, "cond:left arm cut"))
    assert (error.code, error.status) == ("ledger_busy", 503) and db.get(HEAL_DOC) == before


@pytest.mark.asyncio
async def test_a_failed_read_is_never_an_empty_ledger(env):
    service, db = env
    db.fail_reads["projects/ep1/rc3Ledger"] = PermissionDenied("denied")
    before = docs(db)
    with pytest.raises(PermissionDenied):
        await approve(service, "cond:left arm cut")
    assert db.docs == before


@pytest.mark.asyncio
async def test_every_read_comes_before_every_write(env):
    """The fake refuses a read after a write; both transactions also run their writes last on every retry."""
    service, db = env
    db.once(lambda attempt: service.create_ledger_fact("ep1", {"entity_id": "X", "attribute": "outfit",
                                                               "value": "hat", "scene_id": "S09"}, ACTOR))
    assert (await approve(service, "cond:left arm cut"))["changed"] is True  # retried after the rival's guard write
    assert (await service.create_ledger_fact("ep2", heal_fact("vision"), ACTOR))["changed"] is True


# --- heal_target_record ---------------------------------------------------------------------------------------------------------


def test_the_record_keeps_the_target_fields_it_has_and_nothing_else():
    target = {"key": "vision", "entryId": "blind", "projectId": "ep1", "entityId": "C_A", "entityKey": "C:a",
              "value": "blind", "detail": None, "permanence": "permanent", "kind": "permanent", "legacy": False,
              "validFrom": {"sceneId": "S02", "shotId": None}, "conditionText": "blind", "eligible": True,
              "reason": None}
    before = copy.deepcopy(target)
    record = rc3_ledger.heal_target_record(target)
    assert record == {k: v for k, v in before.items() if k in rc3_ledger.HEAL_TARGET_FIELDS}
    assert record["detail"] is None and "entityKey" in record  # a present None is kept
    assert "entityKey" not in rc3_ledger.heal_target_record({k: v for k, v in target.items() if k != "entityKey"})
    record["validFrom"]["sceneId"] = "CHANGED"
    assert target == before


@pytest.mark.parametrize("target", [None, {}, {"key": "k", "entryId": "e"}, {"key": "k", "entryId": "", "projectId": "p"},
                                    "vision"])
def test_a_record_needs_a_complete_identity(target):
    with pytest.raises(TypeError):
        rc3_ledger.heal_target_record(target)
