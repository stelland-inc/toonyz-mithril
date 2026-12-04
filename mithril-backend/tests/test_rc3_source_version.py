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

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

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
    def __init__(self, revision, step=None):
        self.revision, self.step = revision, step

    async def get_data(self, project_id):
        if isinstance(self.step, Exception):
            raise self.step
        doc = {"sourceRevision": self.revision} if self.revision else {}
        return {**doc, "currentStep": self.step} if self.step else doc


class _Runs:
    def __init__(self):
        self.created = []

    async def create_run(self, project_id, run_id, data):
        self.created.append(data)


class _Ref:
    async def set(self, doc):
        self.doc = doc


class _Splits:
    def __init__(self, parts):
        self.parts = parts

    async def get_story_splits(self, project_id):
        if isinstance(self.parts, Exception):
            raise self.parts
        return {"parts": [{"text": text} for text in self.parts]} if self.parts is not None else None


def _queue(monkeypatch, revision, parts=None, chapter=None, step=None):
    runs = _Runs()
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: _Story(revision, step))
    monkeypatch.setattr(fs, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(fs, "get_story_splits_service", lambda: _Splits(parts))

    async def chapter_text(project_id):
        if isinstance(chapter, Exception):
            raise chapter
        return chapter

    monkeypatch.setattr(fs, "_rc3_chapter_text", chapter_text, raising=False)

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


# --- Audit F4: a page that still holds the old text ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_page_holding_the_old_text_is_refused_even_with_the_new_revision(monkeypatch):
    # The tab loaded its text before the story changed, but reads the revision live (RC3-03 alone let it through).
    service, runs = _queue(monkeypatch, "rev-now", parts=["새 이야기의 첫 문단."])
    with pytest.raises(Rc3ScriptRefused) as exc:
        await service.create_rc3_script_job(_request(source_revision="rev-now", part_index=0), "u1")
    assert exc.value.reason == "source_changed" and runs.created == []


@pytest.mark.asyncio
async def test_the_current_part_text_is_accepted_and_only_for_its_own_part(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now", parts=["다른 부분.", PART])
    await service.create_rc3_script_job(_request(source_revision="rev-now", part_index=1), "u1")
    assert runs.created[0]["source"]["textDigest"] == DIGEST
    service, runs = _queue(monkeypatch, "rev-now", parts=[PART, "다른 부분."])
    with pytest.raises(Rc3ScriptRefused):
        await service.create_rc3_script_job(_request(source_revision="rev-now", part_index=1), "u1")


@pytest.mark.asyncio
async def test_in_chapter_mode_the_current_chapter_decides(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now", chapter=PART)
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created
    service, runs = _queue(monkeypatch, "rev-now", chapter="새 이야기의 첫 문단.")
    with pytest.raises(Rc3ScriptRefused):
        await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")


@pytest.mark.asyncio
async def test_a_chapter_page_is_not_refused_because_an_older_split_differs(monkeypatch):
    # The splitter was skipped: the page sends the chapter, so a leftover multi-part split must not refuse it.
    service, runs = _queue(monkeypatch, "rev-now", parts=["1부.", "2부."], chapter=PART)
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created


@pytest.mark.asyncio
async def test_with_no_known_text_or_an_unreadable_one_the_submit_goes_ahead_as_before(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now")
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created
    service, runs = _queue(monkeypatch, "rev-now", parts=RuntimeError("firestore down"), chapter=RuntimeError("x"))
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created


# --- Audit N3: a new story still being prepared -------------------------------------------------------------------


@pytest.mark.parametrize("step", ["upload", "analysis", "processing"])
@pytest.mark.asyncio
async def test_while_a_new_story_is_prepared_a_text_that_cannot_be_checked_is_refused(monkeypatch, step):
    # "Apply" removed the split and the chapter; a page that missed it sends the previous story's text with the new
    # revision. Nothing is created, nothing is uploaded, nothing is queued.
    uploads = []
    service, runs = _queue(monkeypatch, "rev-new", step=step)

    async def upload(key, text, **kw):
        uploads.append(key)

    monkeypatch.setattr("app.services.s3.upload_text_object", upload)
    with pytest.raises(Rc3ScriptRefused) as exc:
        await service.create_rc3_script_job(_request(source_revision="rev-new"), "u1")
    assert exc.value.reason == "source_preparing" and "still being prepared" in str(exc.value)
    assert runs.created == [] and uploads == []


@pytest.mark.asyncio
async def test_a_prepared_story_or_none_with_no_text_known_goes_ahead_as_before(monkeypatch):
    for step in ("completed", None):
        service, runs = _queue(monkeypatch, "rev-now", step=step)
        await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
        assert runs.created
    service, runs = _queue(monkeypatch, None)  # no applied-story doc at all (older projects, other ingest paths)
    await service.create_rc3_script_job(_request(), "u1")
    assert runs.created


@pytest.mark.asyncio
async def test_an_unreadable_story_status_goes_ahead_as_before(monkeypatch):
    service, runs = _queue(monkeypatch, "rev-now", step=RuntimeError("firestore down"))
    await service.create_rc3_script_job(_request(source_revision="rev-now"), "u1")
    assert runs.created


@pytest.mark.asyncio
async def test_while_preparing_a_known_text_is_still_judged_by_its_text(monkeypatch):
    # A re-preparation that kept the current part: the text can be checked, so the text decides (F4).
    service, runs = _queue(monkeypatch, "rev-now", parts=[PART], step="processing")
    await service.create_rc3_script_job(_request(source_revision="rev-now", part_index=0), "u1")
    assert runs.created
    service, runs = _queue(monkeypatch, "rev-now", parts=["새 이야기의 첫 문단."], step="processing")
    with pytest.raises(Rc3ScriptRefused) as exc:
        await service.create_rc3_script_job(_request(source_revision="rev-now", part_index=0), "u1")
    assert exc.value.reason == "source_changed"


@pytest.mark.parametrize("reason", ["source_preparing", "source_changed"])
@pytest.mark.asyncio
async def test_the_route_names_the_refusal_in_a_header_and_queues_nothing(monkeypatch, reason):
    queued = []

    class _Refusing:
        async def create_rc3_script_job(self, request, user_id):
            raise Rc3ScriptRefused(reason, "A readable message.")

    class _Kiq:
        async def kiq(self, job_id):
            queued.append(job_id)

    monkeypatch.setattr(route, "get_job_queue_service", lambda: _Refusing())
    monkeypatch.setattr(route, "process_rc3_script_job", _Kiq())
    with pytest.raises(HTTPException) as exc:
        await route.submit_rc3_script_job(_request(source_revision="x"), SimpleNamespace(uid="u1"))
    assert exc.value.status_code == 409 and exc.value.detail == "A readable message."
    assert exc.value.headers == {"X-Rc3-Refusal": reason}
    assert queued == []


# --- Audit F5: the glossary, and a story that was removed --------------------------------------------------------

GLOSSARY = [{"name": "나린", "type": "CHARACTER", "variants": [{"id": "C_NARIN"}]}]
SAMPLE = [  # shared with sourceVersion.test.ts: the page must compute the same digest
    {"name": "나린", "type": "CHARACTER", "tags": ["주인공", "🌙"],
     "variants": [{"id": "C_NARIN_PRESENT", "gender": "female",
                   "description": "\"따옴표\"와 \\ 백슬래시\n줄바꿈\t탭"}]},
    {"type": "LOCATION", "name": "역", "variants": [{"id": "L_STATION", "description": "plain"}]},
]


def test_a_run_made_with_another_glossary_is_outdated():
    run = {"source": {"sourceRevision": "same", "textDigest": DIGEST, "glossaryDigest": sv.glossary_digest(GLOSSARY)}}
    other = sv.glossary_digest([*GLOSSARY, {"name": "역", "type": "LOCATION", "variants": [{"id": "L_STATION"}]}])
    assert sv.source_match(run, current_revision="same", digests=[DIGEST], current_glossary_digest=other) == (
        sv.OUTDATED, "glossary_changed")
    assert sv.source_match(run, current_revision="same", digests=[DIGEST],
                           current_glossary_digest=sv.glossary_digest(GLOSSARY))[0] == sv.CURRENT


def test_a_run_with_no_glossary_record_is_judged_as_before():
    run = {"source": {"sourceRevision": "same", "textDigest": DIGEST}}
    assert sv.source_match(run, current_revision="same", digests=[DIGEST], current_glossary_digest="any")[0] == sv.CURRENT


def test_a_changed_story_or_part_is_still_named_first():
    run = {"source": {"sourceRevision": "old", "textDigest": "x", "glossaryDigest": "g1"}}
    assert sv.source_match(run, current_revision="new", digests=None, current_glossary_digest="g2") == (
        sv.OUTDATED, "story_changed")
    run = {"source": {"sourceRevision": "same", "textDigest": "x", "glossaryDigest": "g1"}}
    assert sv.source_match(run, current_revision="same", digests=[DIGEST], current_glossary_digest="g2") == (
        sv.OUTDATED, "part_changed")


def test_after_a_reset_a_run_of_the_removed_story_is_outdated_not_unknown():
    assert sv.source_match({"source": {"sourceRevision": "rev", "textDigest": DIGEST}}, current_revision=None,
                           digests=None) == (sv.OUTDATED, "story_removed")
    # A run made before revisions were stamped still cannot be placed.
    assert sv.source_match({"source": {"textDigest": DIGEST}}, current_revision=None, digests=None)[0] == sv.UNKNOWN


def test_the_glossary_digest_is_the_one_the_source_checks_use_and_the_page_computes():
    from app.core import rc3_source_checks

    for glossary in (GLOSSARY, [], None, SAMPLE):
        assert sv.glossary_digest(glossary) == rc3_source_checks.glossary_digest(glossary)
    assert sv.glossary_digest(SAMPLE) == "775147398c336d0966d39c2dac7a21897d711d5e201047d9fc92baa34bb32487"
    assert sv.glossary_digest(None) == sv.glossary_digest([]) == (
        "4f53cda18c2baa0c0354bb5f9a3ecbe5ed12ab4d8e11ba873c2f11161202b945")


@pytest.mark.asyncio
async def test_the_direction_check_counts_the_current_glossary_and_a_reset(monkeypatch):
    class Story:
        def __init__(self, doc):
            self.doc = doc

        async def get_data(self, project_id):
            return self.doc

    monkeypatch.setattr(fs, "get_story_splits_service", lambda: _Splits([PART]))
    run = {"source": {"sourceRevision": "rev", "textDigest": DIGEST, "glossaryDigest": sv.glossary_digest(GLOSSARY)}}
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: Story({"sourceRevision": "rev", "glossary": SAMPLE}))
    assert await fs._script_source_match("p", run) == (sv.OUTDATED, "glossary_changed")
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: Story({"sourceRevision": "rev", "glossary": GLOSSARY}))
    assert (await fs._script_source_match("p", run))[0] == sv.CURRENT
    monkeypatch.setattr(fs, "get_story_splits_service", lambda: _Splits(None))
    monkeypatch.setattr(fs, "get_id_converter_service", lambda: Story({}))  # reset: no story applied any more
    assert await fs._script_source_match("p", run) == (sv.OUTDATED, "story_removed")
