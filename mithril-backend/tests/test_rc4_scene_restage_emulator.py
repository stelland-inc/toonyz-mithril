"""Stage 4B against a Firestore EMULATOR: of two starts at once one is kept, a task delivered twice at once is taken once, and of an
approval and a change made at once one whole is kept. Only Firestore itself can show the transaction. Skipped unless
``FIRESTORE_EMULATOR_HOST`` names this machine; anonymous credentials and a ``demo-`` project, never ``get_db``. A run that skips
proves nothing.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime

import pytest

from app.core import rc4_scene_restage as core
from app.core import rc4_staging_versions as sv
from app.services import rc4_scene_restage as service
from tests.test_rc4_shot_record_v2_emulator import LOCAL, _service
from tests.test_rc4_staging_versions import T2, A, B, _direction, _moved

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")]
D = ("p", "r", "d")


async def _made(monkeypatch):
    store = _service(monkeypatch)
    first = {**_direction(), "createdAt": datetime(2026, 12, 25, tzinfo=UTC)}
    await store._doc_ref("p", "r").set({"script": {}})
    await store._direction_ref(*D).set(first)
    return store, first


async def _now(store):
    ref = store._direction_ref(*D)
    return (await ref.get()).to_dict(), {a.id: a.to_dict() async for a in ref.collection(core.COLLECTION).stream()}


def _gave_up(error):
    """Given up by the client after its tries: the emulator lets both hold the read and wait."""
    return isinstance(error, Exception) and "Failed to commit transaction" in str(error)


async def _until_one(calls):
    for _ in range(8):
        out = await asyncio.gather(*(c() for c in calls), return_exceptions=True)
        if not all(_gave_up(o) for o in out):
            return out
    raise AssertionError(out)


def _attempt(name, **more):
    return {"id": name, "sceneId": "S03", "status": core.RUNNING, "startedAt": service._now(), "by": "u", "takenAt": None, **more}


def _starts(store, name):
    def keep(at):
        if service.is_running(at.latest):
            raise core.SceneRestageError("already_running", "running")
        return {"attempt": _attempt(name)}
    return lambda: store.scene_restaging(*D, name, keep)


def test_two_starts_at_once_keep_one(monkeypatch):
    async def go():
        store, first = await _made(monkeypatch)
        out = await _until_one([_starts(store, "a"), _starts(store, "b")])
        doc, attempts = await _now(store)
        assert sum(isinstance(o, dict) for o in out) == 1 and len(attempts) == 1, out
        assert doc[core.FIELD]["id"] in attempts and doc["sceneGraphs"] == first["sceneGraphs"]

    asyncio.run(go())


def test_a_task_delivered_twice_at_once_is_taken_once(monkeypatch):
    async def go():
        store, _ = await _made(monkeypatch)
        await _starts(store, "a")()
        out = await _until_one([lambda: service.take(store, D, "a", "u")] * 2)
        assert sum(isinstance(o, dict) for o in out) == 1, out
        assert await service.take(store, D, "a", "u") is None

    asyncio.run(go())


def test_an_approval_and_another_change_at_once_keep_one_whole(monkeypatch):
    async def go():
        store, first = await _made(monkeypatch)
        await _starts(store, "a")()
        base = first[sv.FIELD]["digest"]

        def approve(at):
            if sv.digest_now(at.doc) != base:
                raise core.SceneRestageError("changed", "changed")
            fields = sv.versioned(at.doc, {"sceneGraphs": _moved(A)}, at=T2, reason="scene_restaged", base=base, restagingId="a")
            return {"attempt": {**at.attempt, "status": core.APPROVED}, "fields": fields}

        def other(doc):
            return sv.versioned(doc, {"sceneGraphs": _moved(B)}, at=T2, reason="restaged", base=base)
        out = await _until_one([lambda: store.scene_restaging(*D, "a", approve), lambda: store.change_staging(*D, other)])
        doc, attempts = await _now(store)
        ours = not isinstance(out[0], Exception)
        assert ours != (not isinstance(out[1], Exception)), out
        assert doc["sceneGraphs"] == (_moved(A) if ours else _moved(B))
        assert attempts["a"]["status"] == doc[core.FIELD]["status"] == (core.APPROVED if ours else core.RUNNING)
        assert doc[sv.FIELD]["digest"] == sv.digest_now(doc)
        assert "approval" not in doc

    asyncio.run(go())
