"""Shot record v2's store against a Firestore EMULATOR: the record read from the store last is the one kept (independent
review of 2026-12-22, M3). Only Firestore itself can show the transaction. Skipped unless ``FIRESTORE_EMULATOR_HOST`` names
this machine; anonymous credentials and a ``demo-`` project, never ``get_db``. A run that skips proves nothing.
"""

from __future__ import annotations

import asyncio
import os
import uuid

import pytest

from app.services import firestore as fs

HOST = os.environ.get("FIRESTORE_EMULATOR_HOST", "")
LOCAL = HOST.rsplit(":", 1)[0] in ("localhost", "127.0.0.1", "[::1]")
pytestmark = pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")

KEY = ("p", "r", "d", "B1")


def _service(monkeypatch):
    from google.auth.credentials import AnonymousCredentials

    client = fs.firestore.AsyncClient(project=f"demo-rc4-sr-{uuid.uuid4().hex[:8]}", credentials=AnonymousCredentials())
    monkeypatch.setattr(fs, "get_db", lambda: client)
    return fs.Rc3RunService()


def _record(at, reason):
    return {"readAt": f"2026-01-01T00:00:{at:02d}.000000+00:00", "reason": reason, "shots": {"SH1": {"n": at}}}


def test_the_record_read_last_is_kept_whichever_build_ends_last(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        assert await store.put_shot_record_v2(*KEY, _record(1, "storyboard")) is True  # none was there
        assert await store.put_shot_record_v2(*KEY, _record(5, "edit")) is True
        assert await store.put_shot_record_v2(*KEY, _record(3, "a long build")) is False  # it read before the edit
        assert await store.get_shot_record_v2(*KEY) == _record(5, "edit")
        again = {**_record(5, "again"), "shots": {}}
        assert await store.put_shot_record_v2(*KEY, again) is True
        assert await store.get_shot_record_v2(*KEY) == again  # replaced whole, nothing of the old one left

    asyncio.run(go())


def test_a_record_from_before_the_reading_times_is_replaced(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        await store._shot_record_v2_ref(*KEY).set({"reason": "builder 2.1.2"})
        assert await store.put_shot_record_v2(*KEY, _record(1, "storyboard")) is True
        assert (await store.get_shot_record_v2(*KEY))["reason"] == "storyboard"

    asyncio.run(go())


def test_two_records_put_at_once_leave_the_one_read_last(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        await store.put_shot_record_v2(*KEY, _record(0, "first"))
        await asyncio.gather(*(store.put_shot_record_v2(*KEY, _record(i, str(i))) for i in (2, 9, 4)))
        assert (await store.get_shot_record_v2(*KEY))["reason"] == "9"

    asyncio.run(go())
