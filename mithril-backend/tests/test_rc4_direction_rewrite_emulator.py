"""Stage 4C against a Firestore EMULATOR: new words are written whole or not at all beside another change, and an undo takes away the
fields that were not there. Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine (see tests/test_rc4_scene_restage_emulator.py).
A run that skips proves nothing.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import rc3_direction
from app.core import rc3_state_review as rs
from app.core import rc4_direction_positions as pos
from app.core import rc4_scene_restage as core
from tests.test_rc4_scene_restage_emulator import D, _made, _now, _starts, _until_one
from tests.test_rc4_shot_record_v2_emulator import LOCAL

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")]


def _words(doc, text):
    direction = {**doc["direction"], "shots": [{**s, "exit_state": text} for s in doc["direction"].get("shots") or [{"shot_id": "A"}]]}
    digest = rc3_direction.direction_digest(direction)
    return {"direction": direction, "directionDigest": digest, "sceneGraphDigest": digest, pos.KEY: {"shots": {}}, rs.EARLIER_DIGESTS: [doc["directionDigest"]]}


def test_new_words_are_written_whole_and_put_back_exactly(monkeypatch):
    async def go():
        store, _ = await _made(monkeypatch)
        await store._direction_ref(*D).update({"direction": {"shots": [{"shot_id": "A"}]}, "directionDigest": "old"})
        await _starts(store, "a")()
        first, _ = await _now(store)

        def approve(at):
            return {"attempt": {**at.attempt, "status": core.APPROVED}, "fields": _words(at.doc, "new")}
        await store.scene_restaging(*D, "a", approve)
        doc, attempts = await _now(store)
        assert doc["direction"]["shots"] == [{"shot_id": "A", "exit_state": "new"}] and doc["sceneGraphs"] == first["sceneGraphs"]
        assert attempts["a"]["status"] == doc[core.FIELD]["status"] == core.APPROVED

        def undo(at):
            fields = {k: first[k] for k in ("direction", "directionDigest")}
            absent = [k for k in ("sceneGraphDigest", pos.KEY, rs.EARLIER_DIGESTS) if k not in first]
            return {"attempt": {**at.attempt, "status": core.UNDONE}, "absent": absent,
                    "fields": {**fields, "sceneGraphDigest": first.get("sceneGraphDigest"), pos.KEY: first.get(pos.KEY)}}
        await store.scene_restaging(*D, "a", undo)
        doc, _ = await _now(store)
        assert {k: v for k, v in doc.items() if k != core.FIELD} == {k: v for k, v in first.items() if k != core.FIELD}

    asyncio.run(go())


def test_new_words_and_an_edit_at_once_keep_one_whole(monkeypatch):
    async def go():
        store, _ = await _made(monkeypatch)
        await store._direction_ref(*D).update({"direction": {"shots": [{"shot_id": "A"}]}, "directionDigest": "old"})
        await _starts(store, "a")()

        def approve(at):
            if at.doc["directionDigest"] != "old":
                raise core.SceneRestageError("changed", "changed")
            return {"attempt": {**at.attempt, "status": core.APPROVED}, "fields": _words(at.doc, "ours")}

        def other(doc):
            if doc["directionDigest"] != "old":
                raise core.SceneRestageError("changed", "changed")
            return _words(doc, "theirs")
        out = await _until_one([lambda: store.scene_restaging(*D, "a", approve), lambda: store.transact_direction(*D, other)])
        doc, attempts = await _now(store)
        ours = not isinstance(out[0], Exception)
        assert ours != (not isinstance(out[1], Exception)), out
        text = "ours" if ours else "theirs"
        assert doc["direction"]["shots"][0]["exit_state"] == text and doc["directionDigest"] == rc3_direction.direction_digest(doc["direction"])
        assert attempts["a"]["status"] == doc[core.FIELD]["status"] == (core.APPROVED if ours else core.RUNNING)

    asyncio.run(go())
