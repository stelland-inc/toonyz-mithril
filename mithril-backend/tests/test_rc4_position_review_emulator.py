"""Stage 4A against a Firestore EMULATOR: of two answers to one question given at once one is kept and the other refused, and
answers to different questions are all kept. Only Firestore itself can show the transaction. Skipped unless
``FIRESTORE_EMULATOR_HOST`` names this machine; anonymous credentials and a ``demo-`` project, never ``get_db``. A run that
skips proves nothing."""

from __future__ import annotations

import asyncio

import pytest

from app.core import rc3_scene_graph as sg
from app.core import rc4_position_review as pr
from tests.test_rc4_direction_positions import person, said
from tests.test_rc4_position_review import RUN, made
from tests.test_rc4_shot_agreement import JUN, MINA
from tests.test_rc4_shot_record_v2_emulator import LOCAL, _service

pytestmark = [pytest.mark.slow, pytest.mark.skipif(not LOCAL, reason="no local Firestore emulator (FIRESTORE_EMULATOR_HOST)")]
D = ("p", "r", "d")


def _answer(question, name, **more):
    more = {"supersedes": None, **more}
    return lambda doc: pr.decided(doc, run=RUN, item=question["id"], basis=question["basis"], direction_digest="d", choice="both_fit",
                                  decision_id=name, by={"uid": name}, at="2026-12-24T00:00:00Z", **more)


def test_answers_at_once(monkeypatch):
    monkeypatch.setattr(sg, "_V2_READERS", {})

    async def go():
        store = _service(monkeypatch)
        first = made(said([person(MINA, posture="sitting"), person(JUN, posture="lying")]))
        await store._direction_ref(*D).set(first)
        mina, jun = pr.review(first)["questions"]

        async def give(question, name, **more):
            for _ in range(8):  # the client may give up after five tries: the emulator lets both hold the read and wait
                try:
                    return await store.decide_position(*D, _answer(question, name, **more))
                except pr.PositionDecisionError as refused:
                    return refused
                except Exception as gone:  # noqa: BLE001
                    assert "Failed to commit transaction" in str(gone), gone
            raise AssertionError("never got through")

        out = await asyncio.gather(give(mina, "a"), give(mina, "b"), give(jun, "c"))
        kept = [o["decisionId"] for o in out if isinstance(o, dict)]
        assert len(kept) == 2 and "c" in kept and [o.code for o in out if not isinstance(o, dict)] == ["decision_changed"]
        ref = store._direction_ref(*D)
        now = (await ref.get()).to_dict()
        assert {t["decisionId"] for t in now[pr.FIELD]["decisions"].values()} == set(kept) and pr.review(now)["holding"] == 0
        assert {k: v for k, v in now.items() if k != pr.FIELD} == first, "nothing else of the Direction is touched"

        winner = next(k for k in kept if k != "c")
        await give(mina, "again", supersedes=winner)
        stored = {v.id: v.to_dict() async for v in ref.collection(pr.DECISIONS).stream()}
        assert set(stored) == {*kept, "again"} and stored["again"]["supersedes"] == winner and stored[winner]["by"] == {"uid": winner}

    asyncio.run(go())
