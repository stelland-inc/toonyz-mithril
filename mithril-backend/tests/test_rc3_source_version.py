"""Audit RC3-03: which story an RC3 script was written from — the rules, the stamp at submit, the stale-page refusal."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_script_jobs as route
from app.core import rc3_source_version as sv
from app.models.job import Rc3ScriptJobSubmitRequest
from app.services import firestore as fs
from app.services.firestore import JobQueueService, Rc3ScriptRefused

PART = "나린은 문을 열었다."
DIGEST = sv.part_digests([PART])[0]
EARLY, LATE = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 11, 20, tzinfo=UTC)


def match(source, *, revision=None, digests=None, applied_at=None, created=None):
    return sv.source_match({"source": source, "createdAt": created}, current_revision=revision, digests=digests,
                           applied_at=applied_at)[0]


# --- the rules ---------------------------------------------------------------------------------------------------


def test_a_known_revision_mismatch_is_outdated_even_with_no_split():
    assert match({"sourceRevision": "old", "textDigest": DIGEST}, revision="new") == sv.OUTDATED


def test_with_parts_loaded_the_part_text_decides():
    assert match({"textDigest": DIGEST}, digests=[DIGEST]) == sv.CURRENT
    assert match({"textDigest": "other"}, digests=[DIGEST]) == sv.OUTDATED
    assert match({"sourceRevision": "same", "textDigest": "other"}, revision="same", digests=[DIGEST]) == sv.OUTDATED


def test_the_same_revision_with_no_split_loaded_is_current():
    assert match({"sourceRevision": "same", "textDigest": DIGEST}, revision="same") == sv.CURRENT


def test_an_old_run_with_no_split_loaded_is_never_taken_for_current():
    # made before the current story was applied: known to be from an earlier story
    assert match({"textDigest": DIGEST}, applied_at=LATE, created=EARLY) == sv.OUTDATED
    # nothing can tell: unknown, never current
    assert match({"textDigest": DIGEST}) == sv.UNKNOWN
    assert match({"textDigest": DIGEST}, applied_at=EARLY, created=LATE) == sv.UNKNOWN


def test_timestamps_in_any_stored_form():
    assert match({"textDigest": "x"}, applied_at=LATE.isoformat(), created=EARLY.timestamp() * 1000) == sv.OUTDATED


# --- the stamp at submit, and the stale page ---------------------------------------------------------------------


class _Story:
    def __init__(self, revision):
        self.revision = revision

    async def get_data(self, project_id):
        return {"sourceRevision": self.revision} if self.revision else {}


class _Runs:
    def __init__(self):
        self.created = []

    async def create_run(self, project_id, run_id, data):
        self.created.append(data)


class _Ref:
    async def set(self, doc):
        self.doc = doc


def _queue(monkeypatch, revision):
    runs = _Runs()
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: _Story(revision))
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)

    async def upload(key, text, **kw):
        return None

    monkeypatch.setattr("app.services.s3.upload_text_object", upload)
    service = JobQueueService.__new__(JobQueueService)
    service._job_ref = lambda job_id: _Ref()
    return service, runs


def _request(**overrides):
    return Rc3ScriptJobSubmitRequest(project_id="p", text=PART, brief={"package_version": "RC3"}, **overrides)


@pytest.mark.asyncio
async def test_every_new_run_is_stamped_with_the_applied_story(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now")
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created[0]["source"] == {"partIndex": None, "textDigest": DIGEST, "paragraphCount": None,
                                         "sourceRevision": "rev-now"}


@pytest.mark.asyncio
async def test_an_older_page_or_project_still_submits(monkeypatch):
    service, runs = _queue(monkeypatch, None)
    await service.create_rc3_script_job(_request(source_revision="anything"), "u1")
    assert runs.created[0]["source"]["sourceRevision"] is None
    service, runs = _queue(monkeypatch, "rev-now")
    await service.create_rc3_script_job(_request(), "u1")  # no revision sent: not checked
    assert runs.created[0]["source"]["sourceRevision"] == "rev-now"


@pytest.mark.asyncio
async def test_a_page_that_read_an_earlier_story_is_refused(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now")
    with pytest.raises(Rc3ScriptRefused) as exc:
        await service.create_rc3_script_job(_request(source_revision="rev-before"), "u1")
    assert exc.value.reason == "source_changed" and runs.created == []


@pytest.mark.asyncio
async def test_the_route_answers_409_with_a_readable_message(monkeypatch):
    class _Refusing:
        async def create_rc3_script_job(self, request, user_id):
            raise Rc3ScriptRefused("source_changed", "The story changed after this page loaded.")

    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Refusing())
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(_request(source_revision="x"), SimpleNamespace(uid="u1"))
    assert exc.value.status_code == 409 and exc.value.detail == "The story changed after this page loaded."
