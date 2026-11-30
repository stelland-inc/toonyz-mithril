"""#1059 step 4 - the review document and its job are created together, and the run is never written."""

import pytest

from app.services import firestore as fs
from app.services.firestore import JobQueueService, Rc3RunService, Rc3SemanticReviewRefused
from tests.rc3_bible_fake_firestore import FakeFirestore

RUN = "projects/p/rc3Runs/r"
READY = {"status": "ready", "views": {"scriptDigest": "d1"}}


def _service(monkeypatch, docs):
    db = FakeFirestore(docs)
    runs = Rc3RunService.__new__(Rc3RunService)
    runs._doc_ref = lambda p, r: db.document(f"projects/{p}/rc3Runs/{r}")
    runs._semantic_reviews = lambda p, r: db.collection(f"projects/{p}/rc3Runs/{r}/semanticReviews")
    runs._semantic_review_ref = lambda p, r, i: db.document(f"projects/{p}/rc3Runs/{r}/semanticReviews/{i}")
    service = JobQueueService.__new__(JobQueueService)
    service.db = db
    service._job_ref = lambda job_id: db.document(f"job_queue/{job_id}")
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    return service, db


async def _create(service, digest="d1", trigger="manual"):
    return await service.create_rc3_semantic_review_job("p", "r", digest, "u1", trigger)


@pytest.mark.asyncio
async def test_the_job_and_its_document_share_an_id_and_the_run_is_untouched(monkeypatch):
    service, db = _service(monkeypatch, {RUN: READY})
    job = await _create(service)
    doc = db.docs[f"{RUN}/semanticReviews/{job.id}"]
    assert (doc["status"], doc["scriptDigest"], doc["trigger"], doc["requestedBy"]) == ("running", "d1", "manual", "u1")
    stored = db.docs[f"job_queue/{job.id}"]
    assert (stored["type"], stored["rc3_run_id"], stored["rc3_script_digest"], stored["rc3_review_trigger"]) == (
        "rc3_semantic_review", "r", "d1", "manual",
    )
    assert db.docs[RUN] == READY and db.versions[RUN] == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "docs, digest, reason",
    [
        ({}, "d1", "run_not_found"),
        ({RUN: {**READY, "status": "running"}}, "d1", "run_not_ready"),
        ({RUN: READY}, "d0", "script_changed"),
        ({RUN: READY, f"{RUN}/semanticReviews/x": {"status": "running", "scriptDigest": "d1"}}, "d1", "review_running"),
    ],
)
async def test_a_refusal_writes_nothing(monkeypatch, docs, digest, reason):
    service, db = _service(monkeypatch, docs)
    before = db.snapshot()
    with pytest.raises(Rc3SemanticReviewRefused) as refused:
        await _create(service, digest)
    assert refused.value.reason == reason
    assert db.snapshot() == before


@pytest.mark.asyncio
async def test_two_starts_at_once_make_one_review(monkeypatch):
    service, db = _service(monkeypatch, {RUN: READY})

    async def other_start():
        db.write(f"{RUN}/semanticReviews/other", {"status": "running", "scriptDigest": "d1"})

    db.before_commit = other_start
    with pytest.raises(Rc3SemanticReviewRefused) as refused:
        await _create(service)
    assert refused.value.reason == "review_running"
    assert not [p for p in db.docs if p.startswith("job_queue/")]


@pytest.mark.asyncio
async def test_a_finished_review_may_be_run_again(monkeypatch):
    done = {"status": "done", "scriptDigest": "d1"}
    service, db = _service(monkeypatch, {RUN: READY, f"{RUN}/semanticReviews/x": done})
    job = await _create(service)
    assert job.id != "x" and db.docs[f"{RUN}/semanticReviews/x"] == done


@pytest.mark.asyncio
async def test_a_not_run_document_needs_no_job_and_is_finished_when_written():
    writes = []

    class Ref:
        async def set(self, fields):
            writes.append(fields)

        async def update(self, fields):
            writes.append(fields)

    runs = Rc3RunService.__new__(Rc3RunService)
    runs._semantic_review_ref = lambda *a: Ref()
    await runs.create_semantic_review("p", "r", "x", {"status": "not_run", "refusalCode": "no_credits"})
    await runs.update_semantic_review("p", "r", "x", {"calls": []})
    await runs.update_semantic_review("p", "r", "x", {"status": "failed"})
    assert writes[0]["refusalCode"] == "no_credits" and "createdAt" in writes[0] and "finishedAt" in writes[0]
    assert writes[1] == {"calls": []}
    assert "finishedAt" in writes[2]
