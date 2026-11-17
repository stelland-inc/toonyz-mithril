"""RC4 E0b: the Bible store writes only inside the Bible, leaves every legacy record untouched, never
changes an approved or deprecated binding, and writes nothing on a re-run."""

import copy

import pytest

from app.core import rc3_bible_bindings as b
from app.core import rc3_bible_drafts as drafts
from app.services import rc3_background_bible as store
from tests.test_rc3_bible_drafts import RANKED, narin

AT = "2026-11-15T00:00:00Z"
BY = "script:rc3_e0b_drafts"
OWNER = b.owner_actor("u1")  # series/S1.ownerId

LEGACY = {
    "projects/Jxe": {"name": "ep1 copy", "seriesId": "S1"},
    "projects/Jxe/bgSheet/settings/backgrounds/APl": {"name": "나린의 자취방", "matchedLocationId": "L_NARIN_STUDIO_APARTMENT",
                                                       "angles": [{"angle": "medium", "imageRef": "https://cdn.one/a/medium.png"}]},
    "projects/Jxe/rc3Places/APl": {"elements": [{"element": "door", "wall": "far"}]},
    "projects/Jxe/rc3Runs/r1": {"status": "ready", "script": {"scenes": [{"scene_id": "S02", "location_ref": "L_NARIN_STUDIO_APARTMENT"}]}},
    "projects/j9o/bgSheet/settings/backgrounds/APl": {"name": "나린의 자취방"},
    "projects/YDZ/bgSheet/settings/backgrounds/KNA": {"name": "나린의 자취방"},
    "projects/YDZ/storyboard/data/scenes/s1/clips/c1": {"backgroundId": "1-1"},
    "series/S1": {"name": "사방신의 수호자", "ownerId": "u1"},
}


class Snap:
    def __init__(self, path, data):
        self.id = path.rsplit("/", 1)[-1]
        self.exists = data is not None
        self._data = copy.deepcopy(data)

    def to_dict(self):
        return copy.deepcopy(self._data)


class Doc:
    def __init__(self, db, path):
        self.db, self.path, self.id = db, path, path.rsplit("/", 1)[-1]

    async def get(self):
        return Snap(self.path, self.db.docs.get(self.path))

    async def create(self, data):
        self.db.write("create", self.path, data)


class Query:
    def __init__(self, db, parent, field, value):
        self.db, self.parent, self.field, self.value = db, parent, field, value

    async def stream(self):
        for path, data in sorted(self.db.docs.items()):
            if path.rsplit("/", 1)[0] == self.parent and data.get(self.field) == self.value:
                yield Snap(path, data)


class Col:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def where(self, filter):  # noqa: A002 (Firestore's keyword)
        return Query(self.db, self.path, filter.field_path, filter.value)

    async def stream(self):
        for path, data in sorted(self.db.docs.items()):
            if path.rsplit("/", 1)[0] == self.path:
                yield Snap(path, data)


class Batch:
    def __init__(self, db):
        self.db, self.ops = db, []

    def create(self, ref, data):
        self.ops.append(("create", ref.path, data))

    def set(self, ref, data):
        self.ops.append(("set", ref.path, data))

    async def commit(self):
        for op, path, data in self.ops:
            self.db.write(op, path, data)


class FakeDb:
    def __init__(self, docs):
        self.docs = copy.deepcopy(docs)
        self.writes: list[tuple[str, str]] = []

    def document(self, path):
        return Doc(self, path)

    def collection(self, path):
        return Col(self, path)

    def batch(self):
        return Batch(self)

    def write(self, op, path, data):
        if op == "create" and path in self.docs:
            raise RuntimeError(f"already exists: {path}")
        self.writes.append((op, path))
        self.docs[path] = copy.deepcopy({k: v for k, v in data.items() if k != "recordedAt"})


async def run_once(db, place=None):
    d = drafts.draft_place(RANKED, place or narin(), BY, AT)
    s = store.BibleStore(db)
    plan = await s.plan(d, BY, AT)
    written = await s.apply([plan], {"runId": "e0b_test", "phase": "E0b", "by": BY, "at": AT, "dryRun": False})
    return d, plan, written


def legacy_view(db):
    return {p: v for p, v in db.docs.items() if not store.is_bible_path(p, ["series/S1"])}


@pytest.mark.asyncio
async def test_drafting_writes_only_inside_the_bible_and_leaves_every_legacy_record_identical():
    db = FakeDb(LEGACY)
    before = copy.deepcopy(legacy_view(db))
    d, plan, written = await run_once(db)
    assert written and all(store.is_bible_path(path, ["series/S1"]) for _, path in db.writes)
    assert legacy_view(db) == before  # byte-identical: no field added, changed or removed
    assert not any("roomBinding" in str(v) for p, v in db.docs.items() if "/bgSheet/" in p)
    bindings = [v for p, v in db.docs.items() if p.startswith("series/S1/backgroundBindings/") and "/versions/" not in p]
    assert len(bindings) == 3 and {x["state"] for x in bindings} == {"draft"} and not any(x["verified"] for x in bindings)
    assert {x["role"] for x in bindings} == {"candidate"}
    history = [v for p, v in db.docs.items() if "/backgroundBindings/" in p and p.endswith("/versions/1")]
    assert len(history) == 3 and {h["change"] for h in history} == {"create"}
    room = db.docs[f"series/S1/environments/{d['environment']['envId']}/rooms/{d['room']['roomId']}"]
    assert room["masterSelection"]["state"] == "pending" and sorted(room["evidenceGroups"]) == ["A", "B"]
    run = db.docs["series/S1/bibleRuns/e0b_test"]
    assert run["places"] == [RANKED["placeKey"]] and len(run["created"]) == len(plan["ops"])


@pytest.mark.asyncio
async def test_a_rerun_writes_nothing_and_resolution_stays_legacy():
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    count = len(db.writes)
    again = await store.BibleStore(db).plan(drafts.draft_place(RANKED, narin(), BY, "later"), BY, "later")
    assert again["ops"] == [] and again["conflicts"] == []
    assert len(db.writes) == count
    stored = [v for p, v in db.docs.items() if p.startswith("series/S1/backgroundBindings/") and "/versions/" not in p]
    rooms = {(d["environment"]["envId"], d["room"]["roomId"]): d["room"]}
    for project, bg in (("Jxe", "APl"), ("j9o", "APl"), ("YDZ", "KNA")):
        assert b.resolve(project, bg, stored, rooms)["binding"] == "legacy"


@pytest.mark.asyncio
async def test_a_changed_draft_gets_a_new_version_but_approved_and_deprecated_bindings_are_left_alone():
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    paths = {x["binding"]["projectId"]: f"series/S1/backgroundBindings/{x['binding']['bindingId']}" for x in d["bindings"]}
    approved, _ = b.transition(db.docs[paths["Jxe"]], "approved", OWNER, AT, "reviewed", "u1")
    db.docs[paths["Jxe"]] = approved
    deprecated, _ = b.transition(db.docs[paths["j9o"]], "deprecated", OWNER, AT, "copy, not needed", "u1")
    db.docs[paths["j9o"]] = deprecated
    db.docs[paths["YDZ"]] = {**db.docs[paths["YDZ"]], "evidenceGroup": "Z"}  # drifted draft
    plan = await store.BibleStore(db).plan(drafts.draft_place(RANKED, narin(), BY, "later"), BY, "later")
    touched = {o["path"] for o in plan["ops"]}
    assert paths["Jxe"] not in touched and paths["j9o"] not in touched
    assert {s["path"] for s in plan["skipped"]} == {paths["Jxe"], paths["j9o"]}
    assert {(o["op"], o["path"]) for o in plan["ops"]} == {("update", paths["YDZ"]), ("create", paths["YDZ"] + "/versions/2")}
    update = next(o for o in plan["ops"] if o["op"] == "update")
    assert update["data"]["evidenceGroup"] == "B" and update["data"]["version"] == 2


@pytest.mark.asyncio
async def test_a_sheet_already_bound_to_another_room_is_a_conflict_not_a_second_binding():
    db = FakeDb(LEGACY)
    other, _ = b.new_binding(project_id="YDZ", background_id="KNA", env_id="env_x", room_id="room_x", evidence_group="A",
                             basis=[{"kind": "same_place_id", "detail": ["L_OTHER"]}], by=OWNER, at=AT)
    db.docs[f"series/S1/backgroundBindings/{other['bindingId']}"] = other
    _, plan, _ = await run_once(db)
    assert [c["code"] for c in plan["conflicts"]] == ["BINDING_MULTI_ROOM"]
    assert plan["conflicts"][0]["backgroundId"] == "KNA"
    created = [o["path"] for o in plan["ops"] if o["what"] == "binding"]
    assert len(created) == 2  # Jxe and j9o; KNA waits for the owner
    assert db.docs["series/S1/bibleRuns/e0b_test"]["conflicts"][0]["code"] == "BINDING_MULTI_ROOM"


@pytest.mark.asyncio
async def test_an_environment_that_left_draft_is_never_rewritten():
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    env_path = f"series/S1/environments/{d['environment']['envId']}"
    db.docs[env_path] = {**db.docs[env_path], "approval": {"state": "approved"}}
    plan = await store.BibleStore(db).plan(drafts.draft_place(RANKED, narin(), BY, "later"), BY, "later")
    assert plan["ops"] == [] and plan["skipped"][0]["path"] == env_path


REASONS = ["the only place record: 7 objects on 3 walls", "2 camera plates consistent with the picture"]
CHECKLIST = dict.fromkeys(("structure", "connectivity", "objects", "spatialConsistency", "views"), "ok")


async def decide(db, d, action, by=OWNER, **args):
    s = store.BibleStore(db)
    plan = await s.decide("series/S1", d["environment"]["envId"], d["room"]["roomId"], action, by, AT, **args)
    if plan["ops"]:
        await s.apply([plan], {"runId": f"{action}_{len(db.writes)}", "phase": "owner-decision", "by": by, "at": AT})
    return plan


@pytest.mark.asyncio
async def test_the_owner_decides_through_the_bible_only_and_every_step_is_logged_and_reversible():
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    legacy = copy.deepcopy(legacy_view(db))
    room_path = f"series/S1/environments/{d['environment']['envId']}/rooms/{d['room']['roomId']}"

    rec = await decide(db, d, "recommend", by="script:rc3_bible_decide", group="A", reasons=REASONS, source="owner's instruction")
    assert [o["what"] for o in rec["ops"]] == ["room", "decision"]  # a recommendation touches the room only
    assert rec["evidence"]["A"]["placeRecord"] is True and rec["evidence"]["B"]["placeRecord"] is False
    assert (await decide(db, d, "recommend", by="script:rc3_bible_decide", group="A", reasons=REASONS,
                         source="owner's instruction"))["ops"] == []

    with pytest.raises(b.BindingError, match="OWNER"):
        await decide(db, d, "select_master", by="script:rc3_bible_decide", group="A", reason="auto")
    with pytest.raises(b.BindingError, match="OWNER"):
        await decide(db, d, "select_master", by=b.owner_actor("u2"), group="A", reason="not mine")

    sel = await decide(db, d, "select_master", group="A", reason="the strongest spatial evidence")
    assert {o["what"] for o in sel["ops"]} == {"room", "layout version", "binding", "binding version", "decision"}
    room = db.docs[room_path]
    assert (room["masterSelection"]["state"], room["approval"]["state"], room["currentVersion"]) == ("selected", "draft", 2)
    assert db.docs[f"{room_path}/versions/2"]["layoutBasis"] == "group A (selected master)"

    with pytest.raises(b.BindingError, match="CHECKLIST_INCOMPLETE"):
        await decide(db, d, "approve", reason="no checklist")  # E2-1 Q2: no approval without the checklist
    assert db.docs[room_path]["approval"]["state"] == "draft"
    app = await decide(db, d, "approve", reason="layout and objects checked", checklist=CHECKLIST)
    assert app["decision"]["kind"] == "approve" and db.docs[room_path]["approval"]["state"] == "approved"
    assert db.docs[room_path]["reviewChecklist"]["version"] == 2
    stored = db.docs[f"{room_path}/decisions/{app['decision']['n']:04d}"]
    assert {c["code"]: c["status"] for c in stored["checks"]} == dict.fromkeys(
        ("CONN_MISALIGNED", "ROOM_OVERLAP", "ENV_VIEW_CONFLICT", "ENV_OBJECT_UNSEEN"), "not_computable")
    assert (await store.BibleStore(db).plan(drafts.draft_place(RANKED, narin(), BY, "later"), BY, "later"))["ops"] == []

    await decide(db, d, "revert", to=1, reason="back to the recommendation")
    room = db.docs[room_path]
    assert (room["masterSelection"]["state"], room["approval"]["state"], room["currentVersion"]) == ("pending", "draft", 1)
    assert room["masterSelection"]["recommendation"]["status"] == "provisional"
    log = sorted((v for p, v in db.docs.items() if p.startswith(f"{room_path}/decisions/")), key=lambda x: x["n"])
    assert [x["kind"] for x in log] == ["recommend", "select_master", "approve", "revert"]
    assert all(x["before"] and x["after"] for x in log)
    assert f"{room_path}/versions/2" in db.docs  # history kept
    assert legacy_view(db) == legacy  # no legacy record touched by any decision
    assert all(store.is_bible_path(path, ["series/S1"]) for _, path in db.writes)


@pytest.mark.asyncio
async def test_migration_leaves_a_room_the_owner_decided_on():
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    await decide(db, d, "select_master", group="B", reason="B matches the script")
    plan = await store.BibleStore(db).plan(drafts.draft_place(RANKED, narin(), BY, "later"), BY, "later")
    assert plan["ops"] == [] and "owner has decided" in plan["skipped"][0]["reason"]


@pytest.mark.asyncio
async def test_a_change_to_an_approved_room_through_the_store_is_pending_and_needs_a_checklist():
    """RC4 E2-1: a change waits as a pending version with the review module's impact, the current version stays
    what E1 reads (``rooms_by_place``), and approving it needs a checklist and a correction or renovation."""
    db = FakeDb(LEGACY)
    d, _, _ = await run_once(db)
    room_path = f"series/S1/environments/{d['environment']['envId']}/rooms/{d['room']['roomId']}"
    await decide(db, d, "select_master", group="A", reason="the strongest spatial evidence")
    await decide(db, d, "approve", reason="checked", checklist=CHECKLIST)
    before = await store.BibleStore(db).rooms_by_place("series/S1")
    v2 = db.docs[f"{room_path}/versions/2"]
    with pytest.raises(b.BindingError, match="STORY_CHANGE_NEEDS_LEDGER"):
        await decide(db, d, "propose_change", version={**v2, "kind": "destruction"}, reason="the window broke")
    plan = await decide(db, d, "propose_change", version={**v2, "kind": "correction"}, reason="desk on the west wall")
    pending = db.docs[f"{room_path}/versions/3"]
    assert pending["impact"]["resolvesThroughRoom"] is False and pending["impact"]["staleFrames"] is None
    assert not {"reviewChecklist", "reviewChecks", "reviewOverride"} & set(pending)  # not reviewed yet
    assert db.docs[room_path]["pendingVersion"] == 3 and db.docs[room_path]["currentVersion"] == 2
    assert await store.BibleStore(db).rooms_by_place("series/S1") == before  # a pending version changes nothing E1 reads
    with pytest.raises(b.BindingError, match="CHECKLIST_INCOMPLETE"):
        await decide(db, d, "approve_change", version=3, reason="ok")
    await decide(db, d, "approve_change", version=3, reason="ok", checklist={"version": 3, "items": CHECKLIST})
    assert (db.docs[room_path]["currentVersion"], db.docs[room_path]["reviewChecklist"]["version"]) == (3, 3)
    assert plan["decision"]["kind"] == "propose_change"


@pytest.mark.asyncio
async def test_no_owner_on_the_scope_means_no_decision():
    db = FakeDb({**LEGACY, "series/S1": {"name": "no owner"}})
    d, _, _ = await run_once(db)
    with pytest.raises(b.BindingError, match="OWNER_UNKNOWN"):
        await decide(db, d, "select_master", group="A", reason="mine")


def test_the_bible_path_rule():
    roots = ["series/S1", "projects/p9"]
    assert store.is_bible_path("series/S1/environments/e/rooms/r", roots)
    assert store.is_bible_path("projects/p9/backgroundBindings/x/versions/1", roots)
    assert not store.is_bible_path("projects/p9/bgSheet/settings/backgrounds/b", roots)
    assert not store.is_bible_path("series/S1", roots)
    assert not store.is_bible_path("series/S2/environments/e", roots)
    assert not store.is_bible_path("series/S1/environmentsX/e", roots)


def test_the_guard_refuses_every_write_outside_the_bible_and_every_delete():
    from google.auth.credentials import AnonymousCredentials
    from google.cloud.firestore_v1 import async_client, async_document

    original = async_document.AsyncDocumentReference.set
    client = async_client.AsyncClient(project="e0b-test", credentials=AnonymousCredentials())
    remove = store.install_bible_guard(["series/S1"])
    try:
        sheet = client.document("projects/Jxe/bgSheet/settings/backgrounds/APl")
        bible = client.document("series/S1/backgroundBindings/bind_1")
        for call in (lambda: sheet.set({"roomBinding": {}}), lambda: sheet.update({"x": 1}), lambda: sheet.create({}),
                     lambda: bible.delete(), lambda: client.collection("projects").add({}), lambda: client.transaction(),
                     lambda: client.bulk_writer()):
            with pytest.raises(store.BibleWriteRefusedError):
                call()
        batch = client.batch()
        with pytest.raises(store.BibleWriteRefusedError):
            batch.set(sheet, {"x": 1})
        with pytest.raises(store.BibleWriteRefusedError):
            batch.delete(bible)
        batch.create(bible, {"state": "draft"})  # allowed: inside the Bible
        pending = bible.set({"state": "draft"})  # allowed: reaches the real method (not awaited here)
        pending.close()
    finally:
        remove()
    assert async_document.AsyncDocumentReference.set is original
