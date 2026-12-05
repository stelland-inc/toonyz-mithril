"""M1-10: the free validation of M1 (the identity foundation). Acceptance criteria A1 to A8 together, end to end, offline.

The plan is ``docs/audit/m1-identity-foundation/M1_SCOPE_AND_SLICE_PLAN_2026-11-25.md`` (section 2, the A1-A8 table;
section 6, the M1-10 row); the register is ``intent/rc3-step3-foundation/m1-register.md``. This file adds tests only:
no production code is changed by M1-10, and a criterion the code does not meet is recorded as a known defect with a
strict ``xfail`` that names it.

**One world per test.** A backend seeded with the documents an existing app project already has (cards, glossary,
Background Bible, sheets, identity records, room records, characterMasters, another project, a series), the real
``Rc3Step3Store`` the server builds (``rc3_step3_records.get_store``: the server's approver allowlist, its own clock,
waits and planning threads), and the real K-2 routes mounted through ``rc3_gate.include_rc3_routers`` on a FastAPI app,
called over HTTP in the same event loop (``httpx.AsyncClient`` with ``ASGITransport``, the async form of FastAPI's test
client), signed in as the Next.js proxy signs in (``X-Internal-Secret``, ``X-User-Id``, ``X-Mithril-Session-Id``). The
backend is the Store tests' in-memory client (always) or the local Firestore emulator (when ``FIRESTORE_EMULATOR_HOST``
names this machine; each test has a ``demo-`` project of its own). Stubbed, and reading the same backend: the project,
run and glossary readers and the admin lookup. Nothing reaches a provider: ``get_db`` raises, and conftest's X-B1 guard
refuses every lookup and connection outside this machine.

**Material.** QA-S1 only (P6). The recorded glossaries of M1-4's A1 are blocked material (coordinator C37/C38/C41), so
the orders of the plan (section 6, "What M1-4 does with the recorded runs") are replayed here on hand-written QA-S1 runs
that exercise the same mechanisms, not the same shape (the register lists where each order differs): X
(``qa_s1_runs.RUN_1``), Y (``RUN_2``, other IDs for the same people), Z (X with no age, as the 2026-11-20 rows recorded
none), and W1 / W2 (people at two life stages, every stage renamed in W2). The recorded runs stay proven at the resolver
(``test_rc3_step3_resolver.py``). S3-008 (A8) calls the existing ``built_requests`` of ``test_rc3_step3_regression.py``.

    FIRESTORE_EMULATOR_HOST=127.0.0.1:<port> python -m pytest -q -rs tests/test_rc3_step3_m1_validation.py

(under the heavy-test lock; without the emulator the emulator half skips, and a run that skips proves nothing for it).
"""

from __future__ import annotations

import asyncio
import copy
import json
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.api import rc3_access
from app.api.rc3_gate import include_rc3_routers
from app.api.routes import rc3_step3_records as route
from app.config import get_settings
from app.core import rc3_script
from app.core import rc3_step3_import as imp
from app.core import rc3_step3_link_plan as L
from app.core import rc3_step3_package as package
from app.core import rc3_step3_records as records
from app.core import rc3_step3_resolver as resolver
from app.core import rc3_step3_store_plan as P
from app.core import rc3_step3_versions as versions
from app.services import rc3_step3_store as S
from tests.fixtures.rc3_step3_links import qa_s1_runs as qa
from tests.test_rc3_step3_store import Memory, _Collection, _Ref

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
EMULATOR = pytest.param("emulator", marks=pytest.mark.skipif(
    not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)"))
BACKENDS = ["memory", EMULATOR]

PROJECT_ID, OTHER_PROJECT, SERIES_PROJECT, SERIES_ID = "p1", "p2", "p3", "s1"
ROOT, SERIES_ROOT = f"projects/{PROJECT_ID}", f"series/{SERIES_ID}"
OWNER_UID, STRANGER_UID = "u1", "u9"
OWNER = f"owner:{OWNER_UID}"
MODEL, READ, SHEETS = "model:proposal", "read:sheet.png", "script:sheets"
SECRET = "internal-secret-" + "x" * 32
SESSION_ID = "ab" * 32  # the form of the app's session IDs (64 lowercase hex)
SIGNED_IN = {"X-Internal-Secret": SECRET, "X-User-Id": OWNER_UID, "X-Mithril-Session-Id": SESSION_ID}
API = "/api/v1/rc3-step3-records"
NOW = datetime(2026, 12, 5, 9, 0, 0, 123456, tzinfo=timezone.utc)

# --- the runs (QA-S1, hand-written; see the module's text) ----------------------------------------------------------

KITCHEN = "하윤의 집 부엌"  # a place of QA-S1 episode 1 (oracle.json ``places``)
X = [*copy.deepcopy(qa.RUN_1), {"name": KITCHEN, "type": "LOCATION", "variants": [{"id": "L_KITCHEN"}]}]
Y = [*copy.deepcopy(qa.RUN_2), {"name": KITCHEN, "type": "LOCATION", "variants": [{"id": "L_HAYUN_KITCHEN"}]}]
Z = [{"name": e["name"], "type": e["type"], **({"role": e["role"]} if "role" in e else {}),
      "variants": [{"id": v["id"]} for v in e["variants"]]} for e in qa.RUN_1 if e["type"] == "CHARACTER"] + [
    {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_LOCKET"}]},
    {"name": KITCHEN, "type": "LOCATION", "variants": [{"id": "L_KITCHEN"}]}]
# M1VR-2: two runs with people of several life stages (as the recorded A and B have 나린 and 은호 at two ages), each stage
# renamed in the second run, and a person each run names that the other does not (a question one way, absent the other).
W1 = [{"name": "하윤", "type": "CHARACTER", "role": "main",
       "variants": [{"id": "C_HAYUN_CHILD", "ageCategory": "young_child"}, {"id": "C_HAYUN", "ageCategory": "teenager"}]},
      {"name": "미라", "type": "CHARACTER", "role": "supporting",
       "variants": [{"id": "C_MIRA_YOUNG", "ageCategory": "young_adult"}, {"id": "C_MIRA", "ageCategory": "middle_aged"}]},
      {"name": "도겸", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_DOGYEOM", "ageCategory": "teenager"}]},
      {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_NECKLACE"}]},
      {"name": KITCHEN, "type": "LOCATION", "variants": [{"id": "L_KITCHEN"}]}]
W2 = [{"name": "하윤", "type": "CHARACTER", "role": "main",
       "variants": [{"id": "C_YUN_CHILD", "ageCategory": "young_child"}, {"id": "C_YUN", "ageCategory": "teenager"}]},
      {"name": "미라", "type": "CHARACTER", "role": "supporting",
       "variants": [{"id": "C_MIRA_20S", "ageCategory": "young_adult"}, {"id": "C_MIRA", "ageCategory": "middle_aged"}]},
      {"name": "목걸이", "type": "ITEM", "variants": [{"id": "I_NECKLACE"}]},
      {"name": "태오", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_TAEO", "ageCategory": "young_adult"}]},
      {"name": KITCHEN, "type": "LOCATION", "variants": [{"id": "L_HAYUN_KITCHEN"}]}]
RUNS = {"X": X, "Y": Y, "Z": Z, "W1": W1, "W2": W2}
PLACE_IDS = {"X": ["L_KITCHEN"], "Y": ["L_HAYUN_KITCHEN"], "Z": ["L_KITCHEN"], "W1": ["L_KITCHEN"],
             "W2": ["L_HAYUN_KITCHEN"]}

TEEN, MIDDLE, CHILD, YOUNG_ADULT = "teenager", "middle_aged", "young_child", "young_adult"
# (first run, second run) -> what the second run does, written by hand (the plan's mechanisms, on QA-S1). ``attached``:
# ID -> (the record's name, the age of the state it reaches; None for a prop). ``absent``: the names of the records the
# second run does not name. The five X/Y/Z orders' held, attached and questions came with the harness (cd9d9cf57); the W
# orders and every ``absent`` were sealed in c10cdd3da before they were first run.
ORDERS = {
    "X then Y": ("X", "Y", {"held": ["C_MIRA"], "attached": {"C_YUN": ("하윤", TEEN), "I_PENDANT": ("목걸이", None)},
                            "questions": {"태오": {"C_TAEO": resolver.NO_MATCH}}, "absent": ["도겸"]}),
    "Y then X": ("Y", "X", {"held": ["C_MIRA"], "attached": {"C_HAYUN": ("하윤", TEEN), "I_NECKLACE": ("목걸이", None)},
                            "questions": {"도겸": {"C_DOGYEOM": resolver.NO_MATCH}}, "absent": ["태오"]}),
    "X then Z": ("X", "Z", {"held": ["C_DOGYEOM", "C_HAYUN", "C_MIRA"], "attached": {"I_LOCKET": ("목걸이", None)},
                            "questions": {}, "absent": []}),
    "Z then X": ("Z", "X", {"held": ["C_DOGYEOM", "C_HAYUN", "C_MIRA"], "attached": {"I_NECKLACE": ("목걸이", None)},
                            "questions": {}, "absent": []}),  # the first run knew no age, so an age contradicts nothing
    "Y then Z": ("Y", "Z", {"held": ["C_MIRA"], "attached": {"I_LOCKET": ("목걸이", None)},
                            "questions": {"하윤": {"C_HAYUN": "AGE_UNKNOWN"}, "도겸": {"C_DOGYEOM": resolver.NO_MATCH}},
                            "absent": ["태오"]}),
    # M1VR-2 (written before these two were run; sealed in their own commit): every stage renamed, each new ID attached
    # to the state of its own age, a name new to the second run asked, and a record it does not name absent.
    "W1 then W2": ("W1", "W2", {"held": ["C_MIRA", "I_NECKLACE"],
                                "attached": {"C_YUN_CHILD": ("하윤", CHILD), "C_YUN": ("하윤", TEEN),
                                             "C_MIRA_20S": ("미라", YOUNG_ADULT)},
                                "questions": {"태오": {"C_TAEO": resolver.NO_MATCH}}, "absent": ["도겸"]}),
    "W2 then W1": ("W2", "W1", {"held": ["C_MIRA", "I_NECKLACE"],
                                "attached": {"C_HAYUN_CHILD": ("하윤", CHILD), "C_HAYUN": ("하윤", TEEN),
                                             "C_MIRA_YOUNG": ("미라", YOUNG_ADULT)},
                                "questions": {"도겸": {"C_DOGYEOM": resolver.NO_MATCH}}, "absent": ["태오"]}),
}

# --- what an existing app project already holds (A7) ----------------------------------------------------------------

STAMP = datetime(2026, 11, 20, 1, 2, 3, 456000, tzinfo=timezone.utc)
QA_TEXT = rc3_script.split_paragraphs(
    (__import__("pathlib").Path(__file__).parent / "fixtures" / "qa_s1" / "e1.txt").read_text(encoding="utf-8"))
SCRIPT = {"scenes": [{"scene_id": "S01", "source_refs": ["P0001"],
                      "beats": [{"actor_refs": ["C_YUN", "C_MIRA"], "source_refs": ["P0002"]}]},
                     {"scene_id": "S02", "beats": [{"actor_refs": ["C_TAEO"], "source_refs": ["P0008"]}]}]}


def existing_app() -> dict[str, dict[str, Any]]:
    """Every kind of document the app had before M1, by path, with every kind of value Firestore holds (whole numbers
    and floats apart, a time, nested maps, arrays, Korean text, null)."""
    p = ROOT
    docs = {
        p: {"ownerId": OWNER_UID, "title": "QA-S1", "seriesId": None, "createdAt": STAMP, "episodes": 1, "ratio": 1.0},
        f"{p}/idConverter/data": {"glossary": copy.deepcopy(Y), "glossaryPrevious": copy.deepcopy(X), "updatedAt": STAMP},
        f"{p}/rc3Runs/run_1": {"script": copy.deepcopy(SCRIPT), "status": "done", "cost": 0.25, "views": {"story": {}}},
        f"{p}/propDesigner/settings": {"layout": "grid", "zoom": 1.5},
        f"{p}/bgSheet/settings": {"columns": 3},
        f"{p}/rc3Identity/C_HAYUN": {"ageNote": "열일곱 살", "constraints": [], "updatedAt": STAMP},
        f"{p}/rc3Identity/C_MIRA": {"inheritsFrom": None, "constraints": [{"kind": "face_hidden", "note": None}]},
        f"{p}/rc3IdentityLinks/l1": {"from": "C_YUN", "to": "C_HAYUN"},
        f"{p}/rc3IdentityCrops/c1": {"box": [0.1, 0.2, 0.5, 0.9], "card": "card_C_HAYUN"},
        f"{p}/rc3SheetCards/sc1": {"cardId": "card_C_HAYUN", "kind": "character"},
        f"{p}/rc3StateSheets/ss1": {"stateId": "C_HAYUN", "cards": ["card_C_HAYUN"]},
        f"{p}/rc3Places/L_KITCHEN": {"name": KITCHEN, "approved": True},
        f"{p}/environments/env1": {"name": KITCHEN, "walls": {"N": "창문", "W": "싱크대"}, "version": 3},
        f"{p}/backgroundBindings/b1": {"placeId": "L_KITCHEN", "envId": "env1"},
        f"{p}/bibleRuns/r1": {"status": "done"},
        f"{p}/roomRecords/room_kitchen": {"doc": {"roomKey": "room_kitchen"}, "meta": {"rules": 1}},
        f"{p}/roomRecords/room_kitchen/versions/000001": {"doc": {"version": 1}, "meta": {"rules": 1}},
        f"{p}/locationRegistry/L_KITCHEN": {"name": KITCHEN},
        f"{p}/rc3Ledger/e1": {"amount": 0.0125, "units": 3},
        f"projects/{OTHER_PROJECT}": {"ownerId": "u2", "title": "other", "seriesId": None},
        f"projects/{OTHER_PROJECT}/idConverter/data": {"glossary": copy.deepcopy(X)},
        f"projects/{SERIES_PROJECT}": {"ownerId": OWNER_UID, "title": "in a series", "seriesId": SERIES_ID},
        f"series/{SERIES_ID}": {"ownerId": OWNER_UID, "title": "series"},
        f"series/{SERIES_ID}/environments/env9": {"name": "장터"},
        f"characterMasters/{SERIES_ID}/characters/c1": {"name": "하윤", "approved": True, "images": ["a.png"]},
        f"mithrilUsers/{OWNER_UID}": {"role": "user"},
    }
    for entity in Y + X:  # the cards the page made: props for people and items, backgrounds for places
        for variant in entity["variants"]:
            card = f"card_{variant['id']}"
            if entity["type"] == "LOCATION":
                docs[f"{p}/bgSheet/settings/backgrounds/{card}"] = {
                    "name": entity["name"], "description": "", "matchedLocationId": variant["id"], "angles": []}
            else:
                docs[f"{p}/propDesigner/settings/props/{card}"] = {
                    "name": variant["id"], "category": "character" if entity["type"] == "CHARACTER" else "object",
                    "description": "", "descriptionKo": "", "appearingClips": [],
                    "designSheetImageRef": f"https://example.invalid/{card}.png", "sheetDrawnAt": 1000}
    return docs


# M1's own documents: the only ones an M1 run may add (records, their logs and requests, the episode's links, guard,
# link history, answer log and link requests, and the scope pin). Nothing of M1 is ever changed or deleted outside these.
M1_PATHS = re.compile(
    rf"{ROOT}/(?:(?:rc3Characters|rc3Items)/[A-Za-z0-9_]+(?:/(?:versions|decisions)/[0-9]{{6}}|/requests/[A-Za-z0-9_-]+)?"
    rf"|rc3Links/[A-Za-z0-9_]+|rc3LinkGuard/ids|rc3LinkHistory/[0-9]{{6}}|rc3LinkAnswers/[0-9]{{6}}"
    rf"|rc3LinkRequests/[A-Za-z0-9_-]+|rc3Step3/scope)")


def typed(value: Any) -> Any:
    """A value with its kind: 1 and 1.0, True and 1, a time and its text are not the same here."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return ["int", value]
    if isinstance(value, float):
        return ["float", repr(value)]
    if isinstance(value, str):
        return ["str", value]
    if isinstance(value, datetime):
        return ["time", value.astimezone(timezone.utc).isoformat(timespec="microseconds")]
    if isinstance(value, (bytes, bytearray)):
        return ["bytes", bytes(value).hex()]
    if isinstance(value, dict):
        return {k: typed(v) for k, v in value.items()}
    if isinstance(value, list):
        return [typed(v) for v in value]
    return ["?", type(value).__name__, repr(value)]


def canonical(docs: dict[str, Any]) -> dict[str, str]:
    return {path: json.dumps(typed(data), sort_keys=True, ensure_ascii=False) for path, data in docs.items()}


# --- the backends -------------------------------------------------------------------------------------------------


class _Listed(_Collection):
    """The in-memory collection, with the listing the record routes make."""

    async def list_documents(self):
        prefix = f"{self.path}/"
        for doc_id in sorted({p[len(prefix):].split("/")[0] for p in self._client.docs if p.startswith(prefix)}):
            ref = _Ref(self._client, f"{prefix}{doc_id}")
            ref.id = doc_id
            yield ref


class _WorldMemory(Memory):
    def collection(self, path):
        return _Listed(self, path)


class MemoryWorld:
    kind = "memory"

    def __init__(self, docs):
        self.docs = copy.deepcopy(docs)
        self.client = _WorldMemory(self.docs)

    async def dump(self) -> dict[str, Any]:
        return copy.deepcopy(self.docs)

    async def get(self, path: str) -> Any:
        return copy.deepcopy(self.docs.get(path))

    async def put(self, path: str, data: Any) -> None:
        """A write around the store (another writer, or a test's own)."""
        self.docs[path] = copy.deepcopy(data)


class EmulatorWorld:
    kind = "emulator"

    def __init__(self, docs):
        from google.auth.credentials import AnonymousCredentials
        from google.cloud import firestore

        assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST and LOCAL, "the emulator host changed"
        project = f"demo-m110-{uuid.uuid4().hex[:8]}"
        self.sync = firestore.Client(project=project, credentials=AnonymousCredentials())
        items = list(docs.items())
        for i in range(0, len(items), 400):
            batch = self.sync.batch()
            for path, data in items[i:i + 400]:
                batch.set(self.sync.document(path), data)
            batch.commit()
        self.client = firestore.AsyncClient(project=project, credentials=AnonymousCredentials())

    def _dump(self) -> dict[str, Any]:
        out: dict[str, Any] = {}

        def walk(collection):
            for ref in collection.list_documents():  # documents that hold only collections are listed too
                snap = ref.get()
                if snap.exists:
                    out[ref.path] = snap.to_dict()
                for sub in ref.collections():
                    walk(sub)

        for collection in self.sync.collections():
            walk(collection)
        return out

    async def dump(self) -> dict[str, Any]:
        return await asyncio.to_thread(self._dump)

    async def get(self, path: str) -> Any:
        snap = await self.client.document(path).get()
        return snap.to_dict() if snap.exists else None

    async def put(self, path: str, data: Any) -> None:
        await self.client.document(path).set(data)


class Counted:
    """The world's Firestore client as the server holds it (``route._client``, and so the Store's): every call that could
    read or write (a document or collection reference, a transaction, a listing) is counted, on both backends, before it
    is passed on (M1VR-5)."""

    def __init__(self, client):
        self._client, self.calls = client, []

    def document(self, path):
        self.calls.append(("document", path))
        return self._client.document(path)

    def collection(self, path):
        self.calls.append(("collection", path))
        return self._client.collection(path)

    def transaction(self, **options):
        self.calls.append(("transaction", options))
        return self._client.transaction(**options)

    def __getattr__(self, name):
        self.calls.append(("other", name))
        return getattr(self._client, name)


class Services:
    """The readers the routes use beside the Store (project, run, glossary) and the admin lookup, reading the same world.
    ``asked`` records every call, so a refusal can be shown to read nothing."""

    def __init__(self, world):
        self.world, self.asked = world, []

    async def get_project(self, project_id):
        self.asked.append(("project", project_id))
        return await self.world.get(f"projects/{project_id}")

    async def get_run(self, project_id, run_id):
        self.asked.append(("run", project_id, run_id))
        return await self.world.get(f"projects/{project_id}/rc3Runs/{run_id}")

    async def get_data(self, project_id):
        self.asked.append(("glossary", project_id))
        return await self.world.get(f"projects/{project_id}/idConverter/data")

    async def is_admin(self, uid):
        self.asked.append(("admin", uid))
        return False


@pytest.fixture
def server(monkeypatch):
    """The server's settings with M1 on for the one test project (each test turns a switch off itself), and no path to a
    real Firestore client."""
    settings = get_settings()
    for name, value in {"rc3_enabled": True, "rc3_step3_foundation_enabled": True, "rc3_step3_records_enabled": True,
                        "rc3_step3_records_projects_csv": f"{PROJECT_ID},{SERIES_PROJECT}",
                        "rc3_step3_records_writers_csv": OWNER_UID, "rc3_step3_approver_uids": OWNER_UID,
                        "internal_service_secret": SECRET, "rc3_step3_session_ref_key": "k" * 32,
                        "rc3_step3_session_ref_key_id": "k1"}.items():
        monkeypatch.setattr(settings, name, value)
    from app.services import firestore as firestore_service

    def no_real_firestore():
        raise AssertionError("M1-10 never builds the server's own Firestore client")

    monkeypatch.setattr(firestore_service, "get_db", no_real_firestore)
    return monkeypatch


class World:
    """A seeded backend, the server's Store on it and the routes over HTTP."""

    def __init__(self, backend, monkeypatch, docs=None):
        self.backend = MemoryWorld(docs or existing_app()) if backend == "memory" else EmulatorWorld(docs or existing_app())
        self.services = Services(self.backend)
        from app.services import credits
        from app.services import firestore as firestore_service

        monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: self.services)
        monkeypatch.setattr(firestore_service, "get_rc3_run_service", lambda: self.services)
        monkeypatch.setattr(firestore_service, "get_id_converter_service", lambda: self.services)
        monkeypatch.setattr(credits, "get_credits_service", lambda: self.services)
        self.counted = Counted(self.backend.client)
        monkeypatch.setattr(route, "_client", self.counted)
        monkeypatch.setattr(route, "_store", None)  # built by the server's own get_store, on this world's client
        app = FastAPI()
        include_rc3_routers(app)
        self.http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://m1-10.invalid")

    @property
    def store(self) -> S.Rc3Step3Store:
        return route.get_store()

    async def dump(self):
        return await self.backend.dump()

    # -- the server's own calls (no route makes a resolve: the run is the server's, from a glossary) --

    async def resolve(self, n, run, root=ROOT, by=resolver.RESOLVER):
        body = {"requestId": f"resolve_{n:06d}", "kind": "resolve", "reason": "M1-10", "run": resolver.entries(RUNS[run])}
        return await self.store.submit_links(body, root=root, by=by)

    async def submit(self, request, root=ROOT, by=OWNER, session_ref=None):
        raw = json.dumps(request, ensure_ascii=False).encode("utf-8")
        return await self.store.submit(raw, root=root, by=by, session_ref=session_ref)

    async def history(self, key, root=ROOT):
        read = await self.store.read_record(root, key)
        return read.history

    async def episode(self) -> L.Episode:
        docs = await self.dump()
        links = [(p.rsplit("/", 1)[1], d) for p, d in docs.items() if p.startswith(f"{ROOT}/rc3Links/")]
        return L.episode_of(ROOT, links, docs.get(L.guard_path(ROOT)))

    async def record_keys(self) -> list[str]:
        docs = await self.dump()
        return sorted(p.split("/")[3] for p in docs if p.count("/") == 3 and p.split("/")[2] in ("rc3Characters", "rc3Items")
                      and p.startswith(ROOT + "/"))

    # -- over HTTP, as the page's proxy calls --

    async def get(self, path="", headers=None, **params):
        return await self.http.get(API + path, params={"project_id": PROJECT_ID, **params},
                                   headers=SIGNED_IN if headers is None else headers)

    async def post(self, path, body, headers=None):
        return await self.http.post(API + path, json={"project_id": PROJECT_ID, **body},
                                    headers=SIGNED_IN if headers is None else headers)


def play(backend, monkeypatch, scenario, docs=None):
    """``scenario(world)`` in one event loop: the world's Firestore client, the Store and the HTTP client share it."""

    async def main():
        world = World(backend, monkeypatch, docs)
        try:
            return await scenario(world)
        finally:
            await world.http.aclose()

    return asyncio.run(main())


async def first_run_with_sheets(world, run):
    """The first run, resolved by the server; then a drawn sheet for every state and prop, through the Store (a script's
    ``sheet`` operation, as the Sheets step would link one). Returns each record's sheets, by record key."""
    first = await world.resolve(1, run)
    assert first.outcome == S.WRITTEN, first
    sheets = {}
    for key in await world.record_keys():
        history = await world.history(key)
        content = versions.current(history)
        if content["kind"] == records.PROP:
            ops = [{"op": "sheet", "cardId": f"card_{key}"}]
        else:
            ops = [{"op": "sheet", "cardId": f"card_{key}_{s['stateKey']}", "stateKey": s["stateKey"]}
                   for s in content["states"]]
        done = await world.submit({"requestId": f"sheets_{key}"[:60], "kind": "change", "recordKey": key,
                                   "reason": "sheets drawn", "decisions": history["head"]["decisions"], "ops": ops},
                                  by=SHEETS)
        assert done.outcome == S.WRITTEN, (key, done)
        sheets[key] = {o.get("stateKey"): o["cardId"] for o in ops}
    return first, sheets


def sheet_of(content, state_key):
    """The card a record's state (or a prop) is drawn on, or None."""
    if content["kind"] == records.PROP:
        return (content.get("sheet") or {}).get("cardId")
    state = next(s for s in content["states"] if s["stateKey"] == state_key)
    return (state.get("sheet") or {}).get("cardId")


# === A1 ==============================================================================================================


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("order", list(ORDERS))
def test_a1_a_second_run_on_the_first_leaves_one_set_of_records_and_orphans_no_sheet(server, backend, order):
    """A1, in seven orders (the plan's mechanisms on QA-S1, two of them with people at several life stages), through the
    store: the second run's report is the one written by hand (held, attached by name and age, questions only where name
    or age does not match, absent); its resolve attaches the new IDs in the links and makes no record; no record document
    changes; every ID keeps its record and state, and every ID the run holds or attaches reaches the card drawn for the
    very state its link names."""
    first_name, second_name, expected = ORDERS[order]

    async def scenario(world):
        _, sheets = await first_run_with_sheets(world, first_name)
        keys = await world.record_keys()
        before_docs = {p: d for p, d in (await world.dump()).items() if "/rc3Characters/" in p or "/rc3Items/" in p}
        before_links = (await world.episode()).links
        report = await world.store.questions(ROOT, resolver.entries(RUNS[second_name]))
        second = await world.resolve(2, second_name)
        return keys, sheets, before_docs, before_links, report, second, await world.dump(), await world.episode()

    keys, sheets, before_docs, before_links, report, second, after, episode = play(backend, server, scenario)
    current = {k: versions.current(P.history_of({
        "head": after[P.record_path(ROOT, k)],
        "versions": [d for p, d in sorted(after.items()) if p.startswith(P.record_path(ROOT, k) + "/versions/")],
        "decisions": [d for p, d in sorted(after.items()) if p.startswith(P.record_path(ROOT, k) + "/decisions/")]}))
        for k in keys}

    def who(script_id):
        key = episode.ids[script_id]
        entry = next(e for e in episode.links[key]["ids"] if e["id"] == script_id)
        content = current[key]
        age = None if content["kind"] == records.PROP else next(
            s["ageCategory"] for s in content["states"] if s["stateKey"] == entry["stateKey"])
        return content["names"]["display"]["ko"], age

    # the report, as written by hand
    assert sorted(h["id"] for h in report["held"]) == expected["held"]
    assert {a["id"]: who(a["id"]) for a in report["attached"]} == expected["attached"]
    assert {q["name"]: {i["id"]: i["why"] for i in q["ids"]} for q in report["questions"]} == expected["questions"]
    assert report["new"] == [] and sorted(s["id"] for s in report["skipped"]) == PLACE_IDS[second_name]
    # the resolve writes exactly that: the attached IDs into their links, no record, the questions only counted
    assert (second.outcome, second.answer["held"], second.answer["attached"], second.answer["new"],
            second.answer["questions"]) == (S.WRITTEN, len(expected["held"]), len(expected["attached"]), 0,
                                            len(expected["questions"]))
    # one set of records: the same keys, and not one record document changed
    assert sorted(current) == keys
    assert canonical({p: d for p, d in after.items() if "/rc3Characters/" in p or "/rc3Items/" in p}) == canonical(before_docs)
    # nothing lost from a link, only IDs added; every ID still stands for one record
    for key, link in before_links.items():
        assert episode.links[key]["ids"][:len(link["ids"])] == link["ids"], key
        assert {**episode.links[key], "ids": None} == {**link, "ids": None}, key
    assert records.id_conflicts(list(episode.links.values())) == []
    # no sheet orphaned: every state and prop keeps its card, and each ID held or attached reaches one
    for key, cards in sheets.items():
        for state_key, card in cards.items():
            assert sheet_of(current[key], state_key) == card, (key, state_key)
    for found in [*report["held"], *report["attached"]]:
        assert sheet_of(current[found["recordKey"]], found["stateKey"]), found
        # M1VR-2: the ID reaches the card drawn for the very state (or prop) its link names, in the first run
        entry = next(e for e in episode.links[found["recordKey"]]["ids"] if e["id"] == found["id"])
        assert entry["stateKey"] == found["stateKey"], found
        assert sheet_of(current[found["recordKey"]], found["stateKey"]) == sheets[found["recordKey"]][found["stateKey"]]
    # M1VR-2: one record per person whatever its stages, and the records the second run does not name are absent
    names = {k: current[k]["names"]["display"]["ko"] for k in current}
    assert sorted(names[a["recordKey"]] for a in report["absent"]) == expected["absent"]
    by_id = {i: episode.ids[i] for i in (*expected["held"], *expected["attached"])}
    assert len({by_id[i] for i, (name, _) in expected["attached"].items() if name == "하윤"}) <= 1
    # a question is not answered by the resolve: its IDs are in no link
    for question in report["questions"]:
        for item in question["ids"]:
            assert item["id"] not in episode.ids, item


@pytest.mark.xfail(strict=True, reason="CD-81 planned links: expected values sealed before the code")
@pytest.mark.parametrize("backend", BACKENDS)
def test_a1_places_get_no_record_from_m1_d2(server, backend):
    """D-2 (approved with conditions): place records stay in the Background Bible / M4 store; M1 writes none. Every run
    names a place, and after all three runs no record of M1 (its head, versions, decisions or requests), no answer and
    no request record holds a place ID or name: they are only in the place's per-episode link, the episode's guard and
    the link history (D-2 conditions 1 and 2, CD-81), and every Background Bible document is as it was."""

    async def scenario(world):
        before = await world.dump()
        for n, run in enumerate(("X", "Y", "Z"), start=1):
            assert (await world.resolve(n, run)).outcome == S.WRITTEN
        return before, await world.dump()

    before, after = play(backend, server, scenario)
    new = {p: d for p, d in after.items() if p not in before}
    assert new and all(M1_PATHS.fullmatch(p) for p in new), sorted(p for p in new if not M1_PATHS.fullmatch(p))
    place_docs = re.compile(rf"{ROOT}/(?:rc3Links/{records.PLACE_PREFIX}[0-9a-f]{{12}}|rc3LinkGuard/ids|rc3LinkHistory/[0-9]{{6}})")
    elsewhere = json.dumps(typed({p: d for p, d in new.items() if not place_docs.fullmatch(p)}), ensure_ascii=False)
    for place_id in ("L_KITCHEN", "L_HAYUN_KITCHEN"):
        assert place_id not in elsewhere
    assert KITCHEN not in elsewhere
    links = [d["doc"] for p, d in new.items() if re.fullmatch(rf"{ROOT}/rc3Links/{records.PLACE_PREFIX}[0-9a-f]{{12}}", p)]
    assert len(links) == 1 and records.place_link_errors(links[0]) == []  # one place, its link only: no record
    assert {e["id"] for e in links[0]["ids"]} == {"L_KITCHEN", "L_HAYUN_KITCHEN"}
    made = [d["doc"]["content"] for p, d in new.items() if re.fullmatch(rf"{ROOT}/(rc3Characters|rc3Items)/[^/]+/versions/[0-9]+", p)]
    assert made and {c["kind"] for c in made} == {records.PERSON, records.PROP}
    bible = ("/rc3Places/", "/environments/", "/backgroundBindings/", "/bibleRuns/", "/roomRecords/", "/locationRegistry/",
             "/bgSheet/")
    assert canonical({p: d for p, d in after.items() if any(b in p for b in bible)}) == canonical(
        {p: d for p, d in before.items() if any(b in p for b in bible)})


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="M1V-D2: D-2 conditions 2 and 3 (place key and per-episode link, due in Store "
                                       "Phase 3, A-06) are not built: the resolver still lists places as skipped "
                                       "(rc3_step3_resolver.py:28, 471-472), so no place ID is in any link")
@pytest.mark.parametrize("backend", BACKENDS)
def test_a1_places_have_a_stable_key_and_a_per_episode_link_d2(server, backend):
    """D-2: M1 gives places stable keys, identity matching and per-episode links (the record itself stays in M4). After a
    run naming a place, the episode's links hold its ID; a second run that names the same place by another ID attaches
    that ID to the same key."""

    async def scenario(world):
        await world.resolve(1, "X")
        first = await world.episode()
        await world.resolve(2, "Y")
        return first, await world.episode()

    first, second = play(backend, server, scenario)
    assert "L_KITCHEN" in first.ids
    assert second.ids["L_HAYUN_KITCHEN"] == second.ids["L_KITCHEN"]


# === A2 ==============================================================================================================


@pytest.mark.parametrize("backend", BACKENDS)
def test_a2_a_design_fact_written_by_a_model_is_refused_at_the_store_and_nothing_is_written(server, backend):
    """A2 through ``Rc3Step3Store.submit``: a model, a read of a picture and a script may suggest, never design; the
    request is refused before any write, and every document stays as it was. A person's design of the same field is
    taken (the refusal is the writer's, not the field's)."""

    async def scenario(world):
        await world.resolve(1, "X")
        key = (await world.episode()).ids["C_HAYUN"]
        decisions = (await world.history(key))["head"]["decisions"]
        before = await world.dump()
        refused = {}
        for by in (MODEL, READ, SHEETS):
            result = await world.submit({"requestId": f"design_by_{by.split(':')[0]}", "kind": "change", "recordKey": key,
                                         "reason": "a machine's design", "decisions": decisions,
                                         "ops": [{"op": "design", "where": "shared.build", "text": {"ko": "큰 키"}}]}, by=by)
            refused[by] = (result.outcome, result.code, result.attempts)
        unchanged = await world.dump()
        person = await world.submit({"requestId": "design_by_owner", "kind": "change", "recordKey": key,
                                     "reason": "the owner's design", "decisions": decisions,
                                     "ops": [{"op": "design", "where": "shared.build", "text": {"ko": "큰 키"}}]})
        suggestion = await world.submit({"requestId": "suggest_by_model", "kind": "change", "recordKey": key,
                                         "reason": "a model's suggestion", "decisions": decisions + 1,
                                         "ops": [{"op": "suggest", "where": "shared.skin", "text": {"ko": "흰"}}]}, by=MODEL)
        content = versions.current(await world.history(key))
        return refused, before, unchanged, person, suggestion, content

    refused, before, unchanged, person, suggestion, content = play(backend, server, scenario)
    assert refused == {by: (S.REFUSED, "NOT_THEIRS", 0) for by in (MODEL, READ, SHEETS)}
    assert canonical(unchanged) == canonical(before)
    assert (person.outcome, suggestion.outcome) == (S.WRITTEN, S.WRITTEN)
    build, skin = content["shared"]["build"], content["shared"]["skin"]
    assert (build["origin"], build["by"]) == ("design", OWNER)
    assert (skin["origin"], skin["by"]) == ("suggested", MODEL)


@pytest.mark.parametrize("backend", BACKENDS)
def test_a2_over_http_no_writer_is_taken_from_the_request(server, backend):
    """A2 at the route: who writes is the signed-in person (``owner:<uid>``), never the request. A body that names a model
    as its writer still writes the owner's design; an operation that carries a writer of its own is refused; a model's
    operation the page never sends is refused. Nothing a request says makes a model's design."""

    async def scenario(world):
        await world.resolve(1, "X")
        listed = (await world.get()).json()
        record = next(r for r in listed["records"] if r["content"]["names"]["display"]["ko"] == "하윤")
        key, decisions = record["recordKey"], record["decisions"]
        before = await world.dump()
        own_writer = await world.post("/change", {"record_key": key, "request_id": "page_writer_1", "decisions": decisions,
                                                  "reason": "typed", "ops": [{"op": "design", "where": "shared.build",
                                                                              "text": {"ko": "큰 키"}, "by": MODEL}]})
        machine_op = await world.post("/change", {"record_key": key, "request_id": "page_writer_2", "decisions": decisions,
                                                  "reason": "typed", "ops": [{"op": "suggest", "where": "shared.build",
                                                                              "text": {"ko": "큰 키"}}]})
        unchanged = await world.dump()
        claimed = await world.post("/change", {"record_key": key, "request_id": "page_writer_3", "decisions": decisions,
                                               "reason": "typed", "by": MODEL, "writer": MODEL,
                                               "ops": [{"op": "design", "where": "shared.build", "text": {"ko": "큰 키"}}]})
        history = await world.history(key)
        return before, unchanged, own_writer, machine_op, claimed, history

    before, unchanged, own_writer, machine_op, claimed, history = play(backend, server, scenario)
    assert (own_writer.status_code, own_writer.json()["detail"]["code"]) == (409, "operation")
    assert (machine_op.status_code, machine_op.json()["detail"]["code"]) == (422, "operation")
    assert canonical(unchanged) == canonical(before)
    assert claimed.status_code == 200 and claimed.json()["outcome"] == "written"
    build = versions.current(history)["shared"]["build"]
    assert (build["origin"], build["by"]) == ("design", OWNER)
    assert history["decisions"][-1]["by"] == OWNER


# === A3 ==============================================================================================================


def _story_op(quote, paragraph="P0002", where="shared.eyes", text="짙은 갈색"):
    return {"op": "state", "where": where, "text": {"ko": text}, "quote": quote, "paragraph": paragraph, "episode": "e1"}


@pytest.mark.parametrize("backend", BACKENDS)
def test_a3_the_store_carries_no_text_so_no_story_fact_is_stored_d1(server, backend):
    """A3 through the store as it is: the store gives M1-3 no episode text (D-1: no story fact is stored until the
    original-text binding is built), so every quoted fact is refused (``TEXT_UNKNOWN``), findable or not, and nothing is
    written. Stricter than A3: no unverified claim becomes a story fact because none is stored at all."""

    async def scenario(world):
        await world.resolve(1, "X")
        key = (await world.episode()).ids["C_HAYUN"]
        decisions = (await world.history(key))["head"]["decisions"]
        before = await world.dump()
        results = [await world.submit({"requestId": f"story_fact_{n}", "kind": "change", "recordKey": key, "reason": "read",
                                       "decisions": decisions, "ops": [op]}, by=MODEL)
                   for n, op in enumerate((_story_op("짙은 갈색 눈"), _story_op("푸른 눈")))]
        return before, results, await world.dump()

    before, results, after = play(backend, server, scenario)
    assert [(r.outcome, r.code) for r in results] == [(S.REFUSED, "TEXT_UNKNOWN")] * 2
    assert canonical(after) == canonical(before)


@pytest.mark.parametrize("backend", BACKENDS)
def test_a3_with_the_text_a_fact_without_a_findable_quote_is_stored_as_a_suggestion(server, backend):
    """A3 through the store, with the episode's text given to M1-3 at the one seam where the original-text binding will
    give it (``rc3_step3_store.planner_inputs``; QA-S1 episode 1). A quote the text does not hold is stored as a
    suggestion that keeps its unverified claim; a quote found in its paragraph, and saying what the fact says, is a story
    fact with its evidence. Both read back as such through ``read_record``. (A found quote proves the words are in the
    text, not that they support the fact: plan section 7. The control here uses one that does: P0002 says 하윤's eyes are
    짙은 갈색.)"""
    real = S.planner_inputs

    def with_text(**given):
        return {**real(**given), "texts": {"e1": copy.deepcopy(QA_TEXT)}}

    server.setattr(S, "planner_inputs", with_text)

    async def scenario(world):
        await world.resolve(1, "X")
        key = (await world.episode()).ids["C_HAYUN"]
        decisions = (await world.history(key))["head"]["decisions"]
        missing = await world.submit({"requestId": "story_missing", "kind": "change", "recordKey": key, "reason": "read",
                                      "decisions": decisions,
                                      "ops": [_story_op("푸른 머리", where="shared.hairColour", text="푸른")]}, by=MODEL)
        found = await world.submit({"requestId": "story_found", "kind": "change", "recordKey": key, "reason": "read",
                                    "decisions": decisions + 1,
                                    "ops": [_story_op("짙은 갈색 눈")]}, by=MODEL)
        read = await world.store.read_record(ROOT, key, replay=True)
        return missing, found, read

    missing, found, read = play(backend, server, scenario)
    assert (missing.outcome, found.outcome) == (S.WRITTEN, S.WRITTEN)
    assert (read.stored_errors, read.seal_errors, read.history_errors) == ([], [], [])
    content = versions.current(read.history)
    eyes, hair = content["shared"]["eyes"], content["shared"]["hairColour"]
    assert (hair["origin"], hair["evidence"], hair["by"]) == ("suggested", None, MODEL)
    assert hair["unverified"] == {"code": "QUOTE_NOT_FOUND", "episode": "e1", "paragraph": "P0002", "quote": "푸른 머리"}
    assert (eyes["origin"], eyes["unverified"], eyes["evidence"]["paragraph"], eyes["evidence"]["quote"]) == (
        "source", None, "P0002", "짙은 갈색 눈")


# === A4 ==============================================================================================================


SHAPE_ERRORS = {"record": ["EPISODE_ONLY:$.stateMoments"], "state": ["FIELDS:$.states[0].paragraphs"],
                "look": ["FIELDS:$.shared.appliesIn"]}


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("where", ["record", "state", "look"])
def test_a4_a_shared_record_with_a_where_it_applies_list_is_refused_at_the_store(server, backend, where):
    """A4 through ``Rc3Step3Store.submit``: a ``create`` of a record carrying a list of paragraphs where it applies (on the
    record, on a state, inside its look) is refused by the shape check before anything is written."""
    [entry] = [e for e in resolver.entries(X) if e["name"] == "하윤"]
    record, _ = resolver.record_from_entry(entry, project_id=PROJECT_ID, taken=())
    control = copy.deepcopy(record)  # the same create without the list: written
    if where == "record":
        record["stateMoments"] = [{"paragraph": "P0002", "fingerprint": "0" * 64}]
    elif where == "state":
        record["states"][0]["paragraphs"] = ["P0001", "P0002"]
    else:
        record["shared"]["appliesIn"] = ["P0002"]

    async def scenario(world):
        before = await world.dump()
        result = await world.submit({"requestId": f"create_{where}", "kind": "create", "recordKey": record["recordKey"],
                                     "reason": "imported", "content": record}, by="script:import")
        after = await world.dump()
        written = await world.submit({"requestId": f"create_{where}_control", "kind": "create",
                                      "recordKey": control["recordKey"], "reason": "imported", "content": control},
                                     by="script:import")
        return before, result, after, written

    before, result, after, written = play(backend, server, scenario)
    assert (result.outcome, result.code, result.attempts) == (S.REFUSED, "CONTENT", 0)  # M1-3: the record's shape
    assert records.record_errors(record) == SHAPE_ERRORS[where]  # what the shape check names
    assert canonical(after) == canonical(before)
    assert (records.record_errors(control), written.outcome) == ([], S.WRITTEN)  # the control: the list is the difference


@pytest.mark.parametrize("backend", BACKENDS)
def test_a4_over_http_an_operation_with_a_where_it_applies_list_is_refused(server, backend):
    """A4 at the route: the page's change cannot put a paragraph list on a shared record. A field the operation does not
    have is refused by M1-3's operation shape (``operation``), a place outside the grammar by its path check (``where``),
    and a place the grammar allows but the record's shape does not have (``shared.appliesIn``,
    ``states.<key>.paragraphs``) by the shape check itself (``content``). Nothing is written."""

    async def scenario(world):
        await world.resolve(1, "X")
        listed = (await world.get()).json()
        record = next(r for r in listed["records"] if r["content"]["names"]["display"]["ko"] == "하윤")
        before = await world.dump()
        answers = []
        state_key = record["content"]["states"][0]["stateKey"]
        for n, op in enumerate(({"op": "design", "where": "shared.build", "text": {"ko": "큰 키"}, "appliesIn": ["P0001"]},
                                {"op": "design", "where": "shared.appliesIn", "text": {"ko": "P0001, P0002"}},
                                {"op": "design", "where": f"states.{state_key}.paragraphs", "text": {"ko": "P0001"}},
                                {"op": "design", "where": "stateMoments", "text": {"ko": "P0001"}})):
            answers.append(await world.post("/change", {"record_key": record["recordKey"], "request_id": f"page_a4_{n}",
                                                        "decisions": record["decisions"], "reason": "typed", "ops": [op]}))
        return before, answers, await world.dump()

    before, answers, after = play(backend, server, scenario)
    assert [(a.status_code, a.json()["detail"]["code"]) for a in answers] == [
        (409, "operation"), (409, "content"), (409, "content"), (409, "where")], [a.json() for a in answers]
    assert canonical(after) == canonical(before)


# === A5 ==============================================================================================================


def series_record_docs():
    """An approved person record under the series, as a later writer would store it, never confirmed by any episode."""
    from tests.test_rc3_step3_store_plan import approved

    return approved(root=SERIES_ROOT).docs


@pytest.mark.parametrize("backend", BACKENDS)
def test_a5_a_series_record_not_confirmed_for_an_episode_is_never_read_as_approved_through_the_store(server, backend):
    """A5 through the store's read paths (Q13 conditions 2 and 4): an approved series record that no episode confirmed is
    out of reach on every path while the series gate is closed (``SERIES_GATE_CLOSED``): a page read, the package read,
    the questions read, a change, a confirmation, a resolve; a project whose document names the series is refused on
    the routes too. Nothing is written."""
    from tests.test_rc3_step3_store_plan import KEY

    from tests.test_rc3_step3_store_plan import approved

    before_joining = approved(root=f"projects/{SERIES_PROJECT}").docs  # made while p3 had no series, then it joined one
    docs = {**existing_app(), **series_record_docs(), **before_joining}

    async def scenario(world):
        before = await world.dump()
        codes = {}
        for name, call in (("read_record", lambda: world.store.read_record(SERIES_ROOT, KEY)),
                           ("read_for_package", lambda: world.store.read_for_package(SERIES_ROOT)),
                           ("questions", lambda: world.store.questions(SERIES_ROOT, resolver.entries(X))),
                           ("read_record of a project in the series", lambda: world.store.read_record(
                               f"projects/{SERIES_PROJECT}", KEY))):
            try:
                await call()
                codes[name] = None
            except P.PlanError as err:
                codes[name] = err.code
        writes = {
            "change": await world.submit({"requestId": "series_change", "kind": "change", "recordKey": KEY, "reason": "r",
                                          "decisions": 2, "ops": [{"op": "design", "where": "shared.build",
                                                                   "text": {"ko": "큰 키"}}]}, root=SERIES_ROOT),
            "confirm": await world.submit({"requestId": "series_confirm", "kind": "confirm", "recordKey": KEY,
                                           "reason": "r", "version": 1, "confirmations": 0}, root=SERIES_ROOT,
                                          session_ref="k1:" + "ab" * 32),
            "resolve": await world.resolve(1, "X", root=SERIES_ROOT),
        }
        http = (await world.get(project_id=SERIES_PROJECT)).json()
        return before, codes, {k: (v.outcome, v.code) for k, v in writes.items()}, http, await world.dump()

    before, codes, writes, http, after = play(backend, server, scenario, docs)
    assert codes == {"read_record": "SERIES_GATE_CLOSED", "read_for_package": "SERIES_GATE_CLOSED",
                     "questions": "SERIES_GATE_CLOSED", "read_record of a project in the series": "SERIES_GATE_CLOSED"}
    assert writes == {"change": (S.REFUSED, "SERIES_GATE_CLOSED"), "confirm": (S.REFUSED, "SERIES_GATE_CLOSED"),
                      "resolve": (S.REFUSED, "SERIES_GATE_CLOSED")}
    assert http == {"detail": {"code": "series_gate_closed", "message": "These records cannot be read here"}}
    assert any(p.startswith(f"projects/{SERIES_PROJECT}/rc3Characters/") for p in before)
    assert canonical(after) == canonical(before)


@pytest.mark.parametrize("backend", BACKENDS)
def test_a5_a_link_carrying_a_series_confirmation_reads_as_not_approved_in_the_package(server, backend):
    """A5 through the package (the one gated reader of an episode, K-3), on a project record that is approved: once its
    link carries a series confirmation (written around the store; the store never writes one while the gate is closed),
    the record does not count for the episode. Without it, the same record counts: the confirmation alone is what
    differs."""

    async def scenario(world):
        await world.resolve(1, "X")
        key = (await world.episode()).ids["C_MIRA"]
        listed = (await world.get()).json()
        record = next(r for r in listed["records"] if r["recordKey"] == key)
        approve = await world.post("/approve", {"record_key": key, "request_id": "approve_mira", "decisions":
                                                record["decisions"], "version": record["pendingVersion"],
                                                "named": record["waiting"]})
        assert approve.status_code == 200, approve.json()
        counted = await package.build_for_episode(world.store, ROOT, script=SCRIPT, paragraphs=[])
        link_at = P.link_path(ROOT, key)
        stored = await world.backend.get(link_at)
        confirmed = copy.deepcopy(stored)
        confirmed["doc"]["seriesRecord"] = {"confirmedVersion": 1, "by": OWNER, "at": "2026-12-05T09:00:00.000000+00:00"}
        await world.backend.put(link_at, confirmed)
        try:
            refused = await package.build_for_episode(world.store, ROOT, script=SCRIPT, paragraphs=[])
        except P.PlanError as err:
            refused = err.code
        return key, counted, refused

    key, counted, refused = play(backend, server, scenario)
    assert key in counted["entries"] and key not in {m["recordKey"] for m in counted["notApproved"]}
    assert not isinstance(refused, str), refused  # the read is taken; the record is left out, with its reason
    assert key not in refused["entries"]
    assert [m["reason"] for m in refused["notApproved"] if m["recordKey"] == key] == [package.SERIES]
    assert (counted["lookup"]["C_MIRA"]["approved"], refused["lookup"]["C_MIRA"]["approved"]) == (True, False)


# === A6 ==============================================================================================================


@pytest.mark.parametrize("backend", BACKENDS)
def test_a6_one_id_is_never_held_by_two_records_through_the_store_and_the_route(server, backend):
    """A6 without concurrency: a run that gives one ID to two entries is asked about, never written twice; an answer over
    HTTP that would give an ID one record holds to another record is refused; a link written around the store that
    holds an ID twice makes every later write and read of the episode refuse. Each ID stands for one record."""
    twice = [{"name": "하윤", "type": "CHARACTER", "role": "main", "variants": [{"id": "C_HAYUN", "ageCategory": TEEN}]},
             {"name": "도겸", "type": "CHARACTER", "role": "supporting", "variants": [{"id": "C_HAYUN", "ageCategory": TEEN}]}]
    server.setitem(RUNS, "TWICE", twice)

    async def scenario(world):
        await world.resolve(1, "X")
        await world.resolve(2, "Y")
        before = await world.dump()
        report = await world.store.questions(ROOT, resolver.entries(twice))
        asked = await world.resolve(3, "TWICE")
        after_twice = await world.dump()
        episode = await world.episode()
        other = next(k for i, k in episode.ids.items() if i == "C_DOGYEOM")
        stolen = await world.post("/answer", {"request_id": "answer_steal", "question_ids": ["C_YUN"],
                                              "reply": {"answer": "same", "record_key": other, "states": {"C_YUN": None}}})
        after_steal = await world.dump()
        # a link written around the store, holding C_YUN twice
        links = episode.stored
        theirs = copy.deepcopy(links[other])
        theirs["doc"]["ids"].append(next(e for e in episode.links[episode.ids["C_YUN"]]["ids"] if e["id"] == "C_YUN"))
        await world.backend.put(P.link_path(ROOT, other), theirs)
        broken = await world.resolve(4, "Y")
        try:
            await world.store.questions(ROOT, resolver.entries(Y))
            read = None
        except P.PlanError as err:
            read = err.code
        return before, report, asked, after_twice, episode, stolen, after_steal, broken, read

    before, report, asked, after_twice, episode, stolen, after_steal, broken, read = play(backend, server, scenario)
    asked_twice = [i["why"] for q in report["questions"] for i in q["ids"] if i["id"] == "C_HAYUN"]
    assert asked_twice == [resolver.ID_TWICE, resolver.ID_TWICE]  # each entry that carries it is asked about
    assert asked.outcome == S.WRITTEN and asked.answer["new"] == 0
    assert {p for p in after_twice if p not in before} <= {p for p in after_twice if "/rc3LinkRequests/" in p}
    assert records.id_conflicts(list(episode.links.values())) == []
    assert (stolen.status_code, stolen.json()["detail"]["code"]) == (409, "question_gone")
    assert canonical(after_steal) == canonical(after_twice)
    assert (broken.outcome, broken.code) == (S.REFUSED, L.ID_CONFLICT)
    assert read == L.ID_CONFLICT


@pytest.mark.slow
@pytest.mark.parametrize("backend", [EMULATOR])
@pytest.mark.parametrize("resolves", [2, 5])
def test_a6_simultaneous_resolves_of_one_run_make_one_record_per_id(server, backend, resolves):
    """A6 under simultaneous saves on the emulator: several resolves of the same first run at once, on an empty project,
    each would make the same new records. They meet at the guard and the scope pin: one writes four records; each other
    collides, is planned again and finds every ID held. Four records, each ID in one link."""

    async def scenario(world):
        results = await asyncio.gather(*(world.resolve(n, "X") for n in range(1, resolves + 1)))
        return results, await world.record_keys(), await world.episode()

    results, keys, episode = play(backend, server, scenario)
    assert all(r.outcome == S.WRITTEN for r in results), results
    assert sorted(r.answer["new"] for r in results) == [0] * (resolves - 1) + [4], [r.answer for r in results]
    assert len(keys) == 4 and sorted(set(episode.ids.values())) == keys
    assert set(episode.ids) == {"C_HAYUN", "C_MIRA", "C_DOGYEOM", "I_NECKLACE"}
    assert records.id_conflicts(list(episode.links.values())) == []


@pytest.mark.slow
@pytest.mark.parametrize("backend", [EMULATOR])
def test_a6_simultaneous_answers_over_http_leave_one_record_per_id(server, backend):
    """A6 under simultaneous saves on the emulator, at the route: six answers about 태오 at once over HTTP, each naming
    another record or a new one. Exactly one is taken; every other is refused (409 ``question_gone``); 태오's ID is in one
    link."""

    async def scenario(world):
        await world.resolve(1, "X")
        await world.resolve(2, "Y")
        episode = await world.episode()
        people = sorted({k for i, k in episode.ids.items() if i.startswith("C_")})
        replies = [{"answer": "new"}] + [{"answer": "same", "record_key": k, "states": {"C_TAEO": None}} for k in people]
        answers = await asyncio.gather(*(world.post("/answer", {"request_id": f"answer_at_once_{n}",
                                                                "question_ids": ["C_TAEO"],
                                                                "reply": replies[n % len(replies)]}) for n in range(6)))
        return answers, await world.episode()

    answers, episode = play(backend, server, scenario)
    codes = sorted((a.status_code, a.json().get("outcome") or a.json()["detail"]["code"]) for a in answers)
    assert codes == [(200, "written")] + [(409, "question_gone")] * 5, codes
    assert "C_TAEO" in episode.ids and records.id_conflicts(list(episode.links.values())) == []
    assert episode.answers == 1


# === A7 ==============================================================================================================


async def full_m1_run(world) -> dict[str, Any]:
    """Everything M1 does on a project, as its callers do it: the import plan on copies of what the project holds (pure;
    nothing carries an import out yet), two resolves by the server, then the page over HTTP: list, change, approve,
    answer, read one record, the cast; and the questions read. Returns what each step answered."""
    out: dict[str, Any] = {}
    data = await world.backend.get(f"{ROOT}/idConverter/data")
    docs = await world.dump()
    cards = [{**d, "id": p.rsplit("/", 1)[1]} for p, d in docs.items() if p.startswith(f"{ROOT}/propDesigner/settings/props/")]
    backgrounds = [{**d, "id": p.rsplit("/", 1)[1]} for p, d in docs.items()
                   if p.startswith(f"{ROOT}/bgSheet/settings/backgrounds/")]
    identity = {p.rsplit("/", 1)[1]: d for p, d in docs.items() if re.fullmatch(rf"{ROOT}/rc3Identity/[^/]+", p)}
    given = copy.deepcopy({"glossary": data["glossary"], "previous": data["glossaryPrevious"], "cards": cards,
                           "backgrounds": backgrounds, "identity": identity})
    out["import"] = imp.plan(PROJECT_ID, **given)
    out["import_inputs_unchanged"] = typed(given) == typed({"glossary": data["glossary"], "previous": data["glossaryPrevious"],
                                                            "cards": cards, "backgrounds": backgrounds, "identity": identity})
    out["resolve_1"] = await world.resolve(1, "X")
    out["resolve_2"] = await world.resolve(2, "Y")
    listed = (await world.get()).json()
    out["listed"] = listed
    hayun = next(r for r in listed["records"] if r["content"]["names"]["display"]["ko"] == "하윤")
    changed = await world.post("/change", {"record_key": hayun["recordKey"], "request_id": "page_change_1",
                                           "decisions": hayun["decisions"], "reason": "typed on the page",
                                           "ops": [{"op": "design", "where": "shared.build", "text": {"ko": "큰 키"}}]})
    out["change"] = changed
    read = (await world.get("/record", record_key=hayun["recordKey"])).json()["record"]
    out["approved_version"] = read["pendingVersion"]
    out["approve"] = await world.post("/approve", {"record_key": hayun["recordKey"], "request_id": "page_approve_1",
                                                   "decisions": read["decisions"], "version": read["pendingVersion"],
                                                   "named": read["waiting"]})
    out["answer"] = await world.post("/answer", {"request_id": "page_answer_1", "question_ids": ["C_TAEO"],
                                                 "reply": {"answer": "new"}})
    out["read"] = await world.get("/record", record_key=hayun["recordKey"])
    out["cast"] = await world.get("/cast", run_id="run_1")
    out["questions"] = await world.store.questions(ROOT, resolver.entries(Y))
    return out


@pytest.mark.parametrize("backend", BACKENDS)
def test_a7_a_full_m1_run_changes_no_existing_document(server, backend):
    """A7, before and after: every document of the seeded app (this project's cards, glossary, Background Bible, sheets,
    identity records, room records, runs and ledger; another project; a series and its characterMasters) is byte for
    byte as it was, in kind too, after a full M1 run; nothing is deleted; and every new document is one of M1's own."""

    async def scenario(world):
        before = await world.dump()
        steps = await full_m1_run(world)
        return before, steps, await world.dump()

    before, steps, after = play(backend, server, scenario)
    # the run did what M1 does
    assert steps["import_inputs_unchanged"] and steps["import"]["requests"]
    assert {s["what"] for s in steps["import"]["skipped"]} == {imp.PLACE}
    assert (steps["resolve_1"].outcome, steps["resolve_2"].outcome) == (S.WRITTEN, S.WRITTEN)
    for name in ("change", "approve", "answer", "read", "cast"):
        assert steps[name].status_code == 200, (name, steps[name].json())
    assert steps["read"].json()["record"]["approvedVersion"] == steps["approved_version"]
    assert steps["cast"].json()["scenes"][0]["cast"] and steps["questions"]["questions"] == []
    # before and after
    assert sorted(set(before) - set(after)) == []  # nothing deleted
    kept = canonical({p: after[p] for p in before})
    assert kept == canonical(before), sorted(p for p in before if kept[p] != canonical(before)[p])
    new = sorted(set(after) - set(before))
    assert new and [p for p in new if not M1_PATHS.fullmatch(p)] == []
    assert {p.split("/")[2] for p in new} == {"rc3Characters", "rc3Items", "rc3Links", "rc3LinkGuard", "rc3LinkHistory",
                                               "rc3LinkAnswers", "rc3LinkRequests", "rc3Step3"}


# === A8 ==============================================================================================================


SWITCHES_OFF = {"rc3_step3_records_enabled": "step3_records_disabled", "rc3_step3_foundation_enabled":
                "step3_records_disabled", "rc3_enabled": None}


@pytest.mark.parametrize("backend", BACKENDS)
@pytest.mark.parametrize("switch", list(SWITCHES_OFF))
def test_a8_with_a_switch_off_every_route_answers_as_before_and_nothing_is_read_or_written(server, backend, switch):
    """A8 over HTTP: with M1's switch (or the foundation switch, or RC3 itself) off, every record route answers 404 as it
    did before M1 (the RC3 gate's plain 404, or ``step3_records_disabled``), before anything is read: not the project,
    not the glossary, not a record; the Store answers only its own server calls; the package refuses ``OFF``. Every
    document stays as it was, and the page's config says the records are off."""

    async def scenario(world):
        await world.resolve(1, "X")  # records exist: the switch hides them, it does not empty them
        server.setattr(get_settings(), switch, False)
        before = await world.dump()
        asked_before = len(world.services.asked)
        calls_before = len(world.counted.calls)
        calls = [await world.get(), await world.get("/record", record_key="chr_x"), await world.get("/cast", run_id="run_1"),
                 await world.post("/change", {"record_key": "chr_x", "request_id": "off_change", "decisions": 1,
                                              "reason": "r", "ops": [{"op": "design", "where": "shared.build",
                                                                      "text": {"ko": "큰 키"}}]}),
                 await world.post("/approve", {"record_key": "chr_x", "request_id": "off_approve", "decisions": 1,
                                               "version": 1, "named": ["record"]}),
                 await world.post("/answer", {"request_id": "off_answer", "question_ids": ["C_TAEO"],
                                              "reply": {"answer": "new"}})]
        read_nothing = (world.services.asked[asked_before:], world.counted.calls[calls_before:])
        try:
            await package.build_for_episode(world.store, ROOT, script=SCRIPT, paragraphs=[])
            built = None
        except package.PackageError as err:
            built = err.code
        config = await world.http.get("/api/v1/rc3-approvals/config", headers=SIGNED_IN)
        return before, calls, built, read_nothing, config, await world.dump()

    before, calls, built, read_nothing, config, after = play(backend, server, scenario)
    expected = SWITCHES_OFF[switch]
    for answer in calls:
        assert answer.status_code == 404
        assert answer.json() == ({"detail": "Not Found"} if expected is None else
                                 {"detail": {"code": expected, "message": "Step 3 records are off for this deployment"}})
    assert built == (package.OFF if switch != "rc3_enabled" else None)
    assert read_nothing == ([], [])  # no project, run or glossary read; no reference, listing or transaction made
    if switch != "rc3_enabled":
        assert config.status_code == 200 and config.json()["step3Records"] is False
    assert canonical(after) == canonical(before)


@pytest.mark.parametrize("switches", ["off", "on"])
def test_a8_the_s3_008_requests_are_byte_identical_with_m1s_switch_off_and_on(server, switches):
    """A8 and S3-008: every request the backend builds from the recorded runs (S3-008's own builder) is the golden one,
    with M1's switches off (the default) and on. M1 changes no request of Steps 1, 2, Direction or the storyboard."""
    from tests.test_rc3_step3_regression import GOLDEN_PATH, _digest, built_requests

    settings = get_settings()
    for name in ("rc3_step3_records_enabled", "rc3_step3_foundation_enabled"):
        server.setattr(settings, name, switches == "on")
    golden = json.loads(GOLDEN_PATH.read_text(encoding="utf-8"))["requests"]
    current = {name: _digest(text) for name, text in built_requests().items()}
    assert sorted(current) == sorted(golden)
    assert [name for name in golden if current[name] != golden[name]] == []
