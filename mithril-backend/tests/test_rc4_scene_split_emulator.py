"""Stage 4D against a Firestore EMULATOR: new shots and their staging are written whole or not at all beside another change, and an undo puts
all of it back but the numbers already given. Skipped unless ``FIRESTORE_EMULATOR_HOST`` names this machine (see
tests/test_rc4_scene_restage_emulator.py). A run that skips proves nothing.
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

OLD = {"direction": {"shots": [{"shot_id": "A1", "scene_id": "S1"}, {"shot_id": "B1", "scene_id": "S2"}]}, "directionDigest": "old", "sceneGraphDigest": "old",
       pos.KEY: {"shots": {"A1": {"start": {}}, "B1": {"start": {}}}}}


def _split(doc, name):
    """What an approval writes: the shots of one scene replaced, with everything that is kept by shot."""
    direction = {"shots": [{"shot_id": f"{name}{n}", "scene_id": "S1"} for n in (2, 3)] + [doc["direction"]["shots"][-1]]}
    digest = rc3_direction.direction_digest(direction)
    return {"direction": direction, "directionDigest": digest, "sceneGraphDigest": digest, rs.SPLITS: {"S1": {"since": digest, "last": 3}},
            pos.KEY: {"shots": {f"{name}2": {"start": {}}, f"{name}3": {"start": {}}, "B1": {"start": {}}}}}


def test_new_shots_are_written_whole_and_put_back_but_for_the_numbers(monkeypatch):
    async def go():
        store, _ = await _made(monkeypatch)
        await store._direction_ref(*D).update(OLD)
        await _starts(store, "a")()
        first, _ = await _now(store)
        await store.scene_restaging(*D, "a", lambda at: {"attempt": {**at.attempt, "status": core.APPROVED}, "fields": _split(at.doc, "A")})
        doc, attempts = await _now(store)
        assert [s["shot_id"] for s in doc["direction"]["shots"]] == ["A2", "A3", "B1"]
        assert set(doc[pos.KEY]["shots"]) == {"A2", "A3", "B1"}, "what is kept by shot is replaced, not merged"
        assert attempts["a"]["status"] == doc[core.FIELD]["status"] == core.APPROVED

        def undo(at):
            return {"attempt": {**at.attempt, "status": core.UNDONE}, "fields": {**{k: first[k] for k in OLD}, rs.SPLITS: {"S1": {"since": None, "last": 3}}}}
        await store.scene_restaging(*D, "a", undo)
        doc, _ = await _now(store)
        assert doc.pop(rs.SPLITS) == {"S1": {"since": None, "last": 3}}
        assert {k: v for k, v in doc.items() if k != core.FIELD} == {k: v for k, v in first.items() if k != core.FIELD}

    asyncio.run(go())


def test_new_shots_and_an_edit_at_once_keep_one_whole(monkeypatch):
    async def go():
        store, _ = await _made(monkeypatch)
        await store._direction_ref(*D).update(OLD)
        await _starts(store, "a")()

        def only_once(doc):
            if doc["directionDigest"] != "old":
                raise core.SceneRestageError("changed", "changed")

        def approve(at):
            only_once(at.doc)
            return {"attempt": {**at.attempt, "status": core.APPROVED}, "fields": _split(at.doc, "OURS")}

        def other(doc):
            only_once(doc)
            return _split(doc, "THEIRS")
        out = await _until_one([lambda: store.scene_restaging(*D, "a", approve), lambda: store.transact_direction(*D, other)])
        doc, attempts = await _now(store)
        ours = not isinstance(out[0], Exception)
        assert ours != (not isinstance(out[1], Exception)), out
        name = "OURS" if ours else "THEIRS"
        assert [s["shot_id"] for s in doc["direction"]["shots"]] == [f"{name}2", f"{name}3", "B1"] and set(doc[pos.KEY]["shots"]) == {f"{name}2", f"{name}3", "B1"}
        assert doc["directionDigest"] == rc3_direction.direction_digest(doc["direction"])
        assert attempts["a"]["status"] == doc[core.FIELD]["status"] == (core.APPROVED if ours else core.RUNNING)

    asyncio.run(go())
