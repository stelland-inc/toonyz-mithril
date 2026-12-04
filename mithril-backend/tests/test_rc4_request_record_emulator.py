"""C-04: the request-record store (``app/services/rc3_request_record.store``) against a Firestore EMULATOR.

``test_rc4_request_record_handlers.py`` covers the store with a fake client. Only Firestore itself can show the real
``create()`` path: the document lands at ``projects/{id}/rc3RequestRecords/{recordId}`` with the server timestamp, a
second ``create()`` of the same ID raises the SDK's own ``AlreadyExists`` (reported as ``existing``, never an
overwrite), and a different request is a second document (review M-5 / activation precondition AP-1, the emulator part;
the rules part is the rules owner's).

Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine. It can never reach a real project: the client is built
here with anonymous credentials and a ``demo-`` project, never through ``get_db`` (which is made to fail). Each test uses
a project of its own, so nothing needs cleaning up. A run that skips proves nothing.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.core import rc3_request_record as core
from app.services import firestore as fs
from app.services import rc3_request_record as svc

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
pytestmark = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")


def _client():
    from google.auth.credentials import AnonymousCredentials

    assert os.environ.get("FIRESTORE_EMULATOR_HOST") == HOST, "the emulator host changed since collection"
    return fs.firestore.AsyncClient(project=f"demo-rc4-rr-{uuid.uuid4().hex[:8]}", credentials=AnonymousCredentials())


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    monkeypatch.setattr(fs, "get_db", lambda: (_ for _ in ()).throw(AssertionError("a real client was asked for")))


def _record(instruction="Draw it."):
    return core.build(kind=core.KEYFRAME, job_id="job-1", model="m", instruction=instruction,
                      references=[core.reference(b"img", role="sheet", asset_id="CHAR:P1", address="https://cdn/p1")],
                      ids={"projectId": "proj-1", "shotId": "SH1"}, switch_state={"on": [], "count": 0, "digest": "d"},
                      prompt="Draw it.")


async def _doc(client, record):
    snap = await client.collection("projects").document("proj-1").collection(core.COLLECTION).document(
        record["id"]).get()
    return snap.to_dict() if snap.exists else None


def test_create_then_the_same_request_again_is_existing_never_an_overwrite():
    async def run():
        client = _client()
        rec = _record()
        assert await svc.store(rec, client) == {"id": rec["id"], "written": True}
        stored = await _doc(client, rec)
        assert {k: v for k, v in stored.items() if k != "createdAt"} == rec
        assert stored["createdAt"] is not None  # the server timestamp, resolved by Firestore
        changed = {**rec, "model": "tampered"}  # same ID, different payload: must not replace the first
        assert await svc.store(changed, client) == {"id": rec["id"], "written": False, "existing": True}
        assert (await _doc(client, rec))["model"] == "m"
        other = _record("Draw it again.")
        assert other["id"] != rec["id"]
        assert await svc.store(other, client) == {"id": other["id"], "written": True}
        docs = [d.id async for d in client.collection("projects").document("proj-1").collection(
            core.COLLECTION).stream()]
        assert sorted(docs) == sorted([rec["id"], other["id"]])
    asyncio.run(run())


def test_record_builds_and_stores_through_the_emulator():
    async def run():
        client = _client()
        out = await svc.record(client, kind=core.CLIP, job_id="clip-1", model="seedance", instruction="go",
                               references=[core.reference("https://cdn/f.png", role="start")],
                               ids={"projectId": "proj-1"}, switch_state={})
        assert out["written"] is True
        snap = await client.collection("projects").document("proj-1").collection(core.COLLECTION).document(
            out["id"]).get()
        assert snap.exists and snap.to_dict()["clientId"] == core.INTERNAL_CLIENT_ID
    asyncio.run(run())
