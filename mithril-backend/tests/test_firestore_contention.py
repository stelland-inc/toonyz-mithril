"""Two requests writing one claim at the same instant: Firestore may answer Aborted, which is a lost claim, not a
broken store (found on the emulator, 2026-12-18)."""

import pytest
from google.api_core.exceptions import Aborted, ServiceUnavailable

from app.core.firestore_contention import ATTEMPTS, settle


def attempts(*answers):
    left = list(answers)

    async def run():
        answer = left.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    return run, left


@pytest.mark.asyncio
async def test_aborted_is_tried_again_and_the_next_answer_counts():
    run, left = attempts(Aborted("lock"), False, True)
    assert await settle(run, pause=0) is False and left == [True]
    run, _ = attempts(Aborted("lock"), Aborted("lock"), True)
    assert await settle(run, pause=0) is True


@pytest.mark.asyncio
async def test_aborted_to_the_end_is_a_lost_claim():
    run, left = attempts(*[Aborted("lock")] * ATTEMPTS)
    assert await settle(run, pause=0) is False and left == []


@pytest.mark.asyncio
async def test_a_broken_store_is_still_an_error():
    run, left = attempts(ServiceUnavailable("down"), True)
    with pytest.raises(ServiceUnavailable):
        await settle(run, pause=0)
    assert left == [True]


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["start claim", "replay key"])
async def test_both_claims_refuse_when_the_document_stays_contended(monkeypatch, which):
    import app.core.firestore_contention as contention
    import app.services.firestore as firestore
    from app.core import idempotency
    from app.services import rc3_running_guard as guard

    class Ref:
        async def create(self, data):
            raise Aborted("Transaction lock timeout.")

    class Db:
        def collection(self, name):
            return self

        def document(self, name):
            return Ref()

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(firestore, "get_db", lambda: Db())
    monkeypatch.setattr(contention.asyncio, "sleep", no_wait)
    claimed = guard.FirestoreClaims().claim("k") if which == "start claim" else idempotency.firestore_claim("k", {})
    assert await claimed is False


@pytest.mark.asyncio
async def test_a_contended_release_is_tried_again_so_the_next_start_is_not_held(monkeypatch):
    import app.core.firestore_contention as contention
    import app.services.firestore as firestore
    from app.services import rc3_running_guard as guard

    answers = [Aborted("lock"), None]

    class Db:
        def collection(self, name):
            return self

        def document(self, name):
            return self

        async def delete(self):
            answer = answers.pop(0)
            if answer:
                raise answer

    async def no_wait(seconds):
        return None

    monkeypatch.setattr(firestore, "get_db", lambda: Db())
    monkeypatch.setattr(contention.asyncio, "sleep", no_wait)
    await guard.FirestoreClaims().release("k")
    assert answers == []
