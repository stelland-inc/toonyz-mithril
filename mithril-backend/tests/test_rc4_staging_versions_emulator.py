"""Stage 2F against a Firestore EMULATOR: of two changes of one Staging made at once, one is kept and the other refused, and a
kept version is never written over. Only Firestore itself can show the transaction. Skipped unless
``FIRESTORE_EMULATOR_HOST`` names this machine; anonymous credentials and a ``demo-`` project, never ``get_db``. A run
that skips proves nothing.
"""

from __future__ import annotations

import asyncio

import pytest

from app.core import rc4_staging_versions as sv
from tests.test_rc4_shot_record_v2_emulator import LOCAL, _service
from tests.test_rc4_staging_versions import T2, T3, A, B, C, _direction, _moved, _scenes

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")]
D = ("p", "r", "d")


def _to(scenes, base, at=T2):
    return lambda doc: sv.versioned(doc, {"sceneGraphs": scenes, "checkErrors": []}, at=at, reason="restaged", base=base)


async def _stored(store):
    ref = store._direction_ref(*D)
    return (await ref.get()).to_dict(), {v.id: v.to_dict() async for v in ref.collection("sceneVersions").stream()}


def test_two_changes_at_once_keep_one_whole_and_refuse_the_other(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        first = _direction()
        await store._direction_ref(*D).set(first)
        base = first[sv.FIELD]["digest"]
        ways = [_moved(A), _moved(B), _moved(C)]
        for _ in range(8):
            out = await asyncio.gather(*(store.change_staging(*D, _to(s, base)) for s in ways), return_exceptions=True)
            kept = [i for i, o in enumerate(out) if not isinstance(o, Exception)]
            # Refused, or given up by the client after five tries: the emulator lets all three hold the read and wait.
            assert all(isinstance(o, sv.StagingChangedError) or "Failed to commit transaction" in str(o)
                       for i, o in enumerate(out) if i not in kept), out
            now, versions = await _stored(store)
            if kept:
                break
            assert now == first and versions == {}  # nobody got through: nothing of anybody is there, and it is tried again
        assert len(kept) == 1, out
        assert now["sceneGraphs"] == ways[kept[0]]
        assert now[sv.FIELD] == sv.record_for(ways[kept[0]], first["direction"], first, T2)
        assert set(versions) == {now[sv.FIELD]["scenes"]["S03"]}  # nothing of the refused ones
        assert versions[now[sv.FIELD]["scenes"]["S03"]]["content"] == ways[kept[0]]["S03"]

    asyncio.run(go())


def test_a_version_used_again_is_not_written_over(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        first = _direction()
        await store._direction_ref(*D).set(first)
        await store.change_staging(*D, _to(_moved(), first[sv.FIELD]["digest"]))
        moved, versions = await _stored(store)
        await store.change_staging(*D, _to(_scenes(), moved[sv.FIELD]["digest"], T3))
        back, _ = await _stored(store)
        assert back[sv.FIELD]["digest"] == first[sv.FIELD]["digest"]
        await store.change_staging(*D, _to(_moved(), back[sv.FIELD]["digest"], T3))
        _, after = await _stored(store)
        assert after == {**after, **versions}  # the first copy of it, with its own time, is still there
        assert (await store.get_scene_version(*D, moved[sv.FIELD]["scenes"]["S03"]))["content"] == _moved()["S03"]

    asyncio.run(go())


def test_versions_of_a_direction_job_put_twice_are_kept_once(monkeypatch):
    async def go():
        store = _service(monkeypatch)
        await store._direction_ref(*D).set({"status": "running"})
        first = _direction()
        docs = sv.version_docs(first["sceneGraphs"], first[sv.FIELD], at=T2, reason="direction")
        await store.put_scene_versions(*D, docs)
        await store.put_scene_versions(*D, {k: {**v, "createdAt": T3} for k, v in docs.items()})
        _, versions = await _stored(store)
        assert versions == docs

    asyncio.run(go())
