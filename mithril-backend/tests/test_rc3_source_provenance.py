"""Step 3 M1, review H-1 option (i): U3 binds a run only against inputs the server fixed for it.

Three parts, each with the acceptance criteria it pins:

- **The conversion worker** records the original it read (``JobDocument.rc3_original``), for a span-tagged batch only
  (AC-7: every other conversion writes nothing new).
- **The submit** fixes the run's record (``JobDocument.rc3_provenance``) from the conversion the page names, only when
  that job is a completed ID-converter batch of the same project with a recorded original (AC-4). Anything else leaves no
  record and the submit goes ahead (AC-5, AC-7).
- **U3** binds against that record alone. ``idConverter/data`` and the run document's ``source`` are never read for it
  (AC-1); changing them after the submit, before the bind, neither verifies another reading (AC-2, C2) nor plants a
  refusal (AC-3, C3). A run with no record is never bound (AC-6), and anything that does not agree with the record leaves
  the run unbound with nothing written, so a later honest bind is still possible.

Not covered, and not claimed (review of H-1, M-1): which conversion the record names is the page's choice at submit, read
from ``idConverter/data.batchJobId``, which clients can write until blocker B is closed.
"""

from __future__ import annotations

import copy
import hashlib
import inspect
import json
from types import SimpleNamespace
from typing import Any

import pytest

from app.core import rc3_step3_text_context as tc
from app.models import job as job_models
from app.models.job import RC3_ORIGINAL_MAX_CHAPTERS, JobDocument, JobStatus, JobType, Rc3ScriptJobSubmitRequest
from app.services import rc3_source_binding as sb
from app.workers.handlers import id_converter_generation as h
from tests import test_id_converter_span_tagging as span
from tests import test_rc3_source_version as sv
from tests.test_rc3_source_binding import (  # noqa: F401  (fresh_pool: a new U3 pool for each test, checked after)
    CONVERSION, O_A, PROJECT, chunk_key, fresh_pool, left_unbound, report_key, stored_without_time, world,
)
from tests.test_rc3_step3_text_context import NARIN, WORDS, chunks_of, tag


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# --- the conversion worker records what it read --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_span_tagged_one_file_batch_records_the_original_it_read(monkeypatch):
    env = span._wire(monkeypatch, span._job())
    await h.process_batch_conversion("job1")
    assert span._job_update(env, "tagging_mode") == ["span"]
    assert span._job_update(env, "rc3_original") == [{"kind": "file", "digest": _sha(span.SOURCE)}]


@pytest.mark.asyncio
async def test_a_span_tagged_chapter_batch_records_each_chapter_in_order(monkeypatch):
    one, two = span.LINE * 30, "그날 밤 나린은 다시 꿈을 꾸었다.\n" * 40
    job = span._job(source_key=False)
    job.chapter_sources = [{"id": "c2", "key": "mithril/proj/chapters/c2.txt"},
                           {"id": "c1", "key": "mithril/proj/chapters/c1.txt"}]
    env = span._wire(monkeypatch, job, store={"mithril/proj/chapters/c2.txt": two, "mithril/proj/chapters/c1.txt": one})
    await h.process_batch_conversion("job1")
    assert span._job_update(env, "rc3_original") == [
        {"kind": "chapters", "chapters": [{"id": "c2", "digest": _sha(two)}, {"id": "c1", "digest": _sha(one)}]}]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["pipeline_a_project", "switch_off", "legacy_inline_repair"])
async def test_every_other_conversion_writes_no_record(monkeypatch, case):
    """AC-7: a conversion that is not span-tagged runs exactly as before, with nothing new written on its job."""
    if case == "pipeline_a_project":
        env = span._wire(monkeypatch, span._job(), project_type="text-to-video")
    elif case == "switch_off":
        env = span._wire(monkeypatch, span._job(), enabled=False)
    else:  # as ``test_the_legacy_inline_path_of_an_rc3_project_is_repaired``: repaired, never span-tagged
        original = span.NAMED + span.FACELESS[0] + "\n" + span.PURE_SWAP[0]
        env = span._wire(monkeypatch, span._job(source_key=False, chunks=[{"originalIndex": 0, "originalText": original}]))
        env.convert.reply = lambda text: (span.NAMED.replace("나린은", "C_NARIN_PRESENT은") + span.FACELESS[1] + "\n"
                                          + span.PURE_SWAP[1])
    await h.process_batch_conversion("job1")
    assert span._job_update(env, "rc3_original") == []


# --- the submit fixes the run's record --------------------------------------------------------------------------------


RECORD = {"kind": "file", "digest": "a" * 64}


def _conversion(**over: Any) -> SimpleNamespace:
    fields = {"id": "conv-1", "project_id": "p", "type": JobType.ID_CONVERTER_BATCH, "status": JobStatus.COMPLETED,
              "rc3_original": copy.deepcopy(RECORD), **over}
    return SimpleNamespace(**fields)


def _submit_env(monkeypatch, conversion: Any = None, error: BaseException | None = None):
    """The real ``create_rc3_script_job`` on the fakes of ``tests/test_rc3_source_version.py``, keeping the job document
    it writes and every job it reads."""
    service, runs = sv._queue(monkeypatch, "rev-now")
    written: dict[str, dict] = {}
    asked: list[Any] = []

    class Ref:
        def __init__(self, job_id: str) -> None:
            self.job_id = job_id

        async def set(self, doc: dict) -> None:
            written[self.job_id] = doc

    async def get_job(job_id: Any) -> Any:
        asked.append(job_id)
        if error:
            raise error
        return conversion

    service._job_ref = lambda job_id: Ref(job_id)
    service.get_job = get_job
    return SimpleNamespace(service=service, runs=runs, written=written, asked=asked)


async def _submit(env, **request: Any) -> dict:
    job = await env.service.create_rc3_script_job(sv._request(source_revision="rev-now", **request), "u1")
    assert job.id in env.written and env.runs.created  # the submit went ahead: job and run both made
    return env.written[job.id]


@pytest.mark.asyncio
async def test_a_completed_conversion_of_the_project_is_recorded_from_its_own_document(monkeypatch):
    conversion = _conversion()
    env = _submit_env(monkeypatch, conversion)
    doc = await _submit(env, conversion_job_id="conv-1")
    assert doc["rc3_provenance"] == {"conversionJobId": "conv-1", "original": RECORD, "textDigest": sv.DIGEST}
    assert JobDocument(**doc).rc3_provenance == doc["rc3_provenance"]  # it reads back from the stored job document
    assert env.asked == ["conv-1"]
    conversion.rc3_original["digest"] = "b" * 64  # a copy: a later change of the conversion's document is not the run's
    assert doc["rc3_provenance"]["original"] == RECORD
    # The run document is written as before: its ``source`` is unchanged and carries no part of the record.
    assert env.runs.created[0]["source"] == {"partIndex": None, "textDigest": sv.DIGEST, "paragraphCount": None,
                                             "sourceRevision": "rev-now"}


NOT_USABLE = {
    "no_such_job": lambda: None,
    "another_jobs_document": lambda: _conversion(id="conv-2"),
    "another_projects_job": lambda: _conversion(project_id="p2"),
    "not_a_conversion": lambda: _conversion(type=JobType.RC3_SCRIPT),
    "glossary_job": lambda: _conversion(type=JobType.ID_CONVERTER_GLOSSARY),
    **{f"conversion_{s.value}": (lambda s=s: _conversion(status=s)) for s in JobStatus if s is not JobStatus.COMPLETED},
    "no_recorded_original": lambda: _conversion(rc3_original=None),
    "an_original_of_no_known_kind": lambda: _conversion(rc3_original={"kind": "url", "digest": "a" * 64}),
    # Review of H-1, M-2: a record of a known kind that is not exactly what the worker writes is never copied: before the
    # fix, a value Firestore or JSON cannot hold failed the whole submit when the run's job document was serialised.
    "a_digest_that_is_no_text": lambda: _conversion(rc3_original={"kind": "file", "digest": object()}),
    "a_digest_of_bytes": lambda: _conversion(rc3_original={"kind": "file", "digest": b"\xff" * 64}),
    "a_file_record_with_another_key": lambda: _conversion(rc3_original={**RECORD, "note": "x" * 2_000_000}),
    "chapters_over_the_cap": lambda: _conversion(rc3_original={"kind": "chapters", "chapters": [
        {"id": f"c{i}", "digest": "a" * 64} for i in range(RC3_ORIGINAL_MAX_CHAPTERS + 1)]}),
    # Review re-check, L-7: chapters that are no list at all are refused, not counted.
    "chapters_that_are_null": lambda: _conversion(rc3_original={"kind": "chapters", "chapters": None}),
    "chapters_that_are_a_number": lambda: _conversion(rc3_original={"kind": "chapters", "chapters": 5}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(NOT_USABLE))
async def test_a_conversion_that_is_not_usable_leaves_no_record_and_the_submit_goes_ahead(monkeypatch, caplog, case):
    """AC-4 and AC-5: finding a document is not enough. Its ID, project, type, completion and record are each checked."""
    env = _submit_env(monkeypatch, NOT_USABLE[case]())
    doc = await _submit(env, conversion_job_id="conv-1")
    assert doc["rc3_provenance"] is None and env.asked == ["conv-1"]
    assert "the run will not be bound" in caplog.text


@pytest.mark.asyncio
async def test_a_chapter_storys_conversion_is_recorded_too(monkeypatch):
    chapters = {"kind": "chapters", "chapters": [{"id": "c1", "digest": "a" * 64}, {"id": "c2", "digest": "b" * 64}]}
    env = _submit_env(monkeypatch, _conversion(rc3_original=copy.deepcopy(chapters)))
    doc = await _submit(env, conversion_job_id="conv-1")
    assert doc["rc3_provenance"]["original"] == chapters


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [1, RC3_ORIGINAL_MAX_CHAPTERS], ids=["one_chapter", "the_cap"])
async def test_a_chapter_record_of_one_chapter_up_to_the_cap_is_recorded(monkeypatch, count):
    """The record check's edges (mutation of the M-2 fix): one chapter and exactly the cap are both well formed."""
    chapters = {"kind": "chapters", "chapters": [{"id": f"c{i}", "digest": "a" * 64} for i in range(count)]}
    env = _submit_env(monkeypatch, _conversion(rc3_original=copy.deepcopy(chapters)))
    doc = await _submit(env, conversion_job_id="conv-1")
    assert doc["rc3_provenance"]["original"] == chapters


@pytest.mark.asyncio
async def test_an_id_of_128_characters_is_still_looked_up(monkeypatch):
    """The limit's edge (mutation round of H-1): 128 characters is a job ID that is read, 129 is not (below)."""
    env = _submit_env(monkeypatch, None)
    await _submit(env, conversion_job_id="x" * 128)
    assert env.asked == ["x" * 128]


@pytest.mark.asyncio
@pytest.mark.parametrize("named", [None, "", 123, ["conv-1"], "a/b", "x" * 129],
                         ids=["none", "empty", "number", "list", "slash", "too_long"])
async def test_a_conversion_id_that_is_no_job_id_is_never_read_and_the_submit_goes_ahead(monkeypatch, named):
    """AC-5 and AC-7: older pages send no ID, and nothing is read for them, exactly as before H-1."""
    env = _submit_env(monkeypatch, _conversion())
    doc = await _submit(env, conversion_job_id=named)
    assert doc["rc3_provenance"] is None and env.asked == []


@pytest.mark.asyncio
async def test_a_failed_read_of_the_conversion_leaves_no_record_and_the_submit_goes_ahead(monkeypatch):
    env = _submit_env(monkeypatch, error=RuntimeError("firestore down"))
    doc = await _submit(env, conversion_job_id="conv-1")
    assert doc["rc3_provenance"] is None


def test_the_record_check_uses_u1s_patterns():
    """The submit's and U3's one record check (``rc3_original_problem``) reads digests and chapter IDs as U1's ``bind``
    does, so a record it accepts is never refused by ``bind`` for its form."""
    assert job_models._RC3_DIGEST.pattern == tc.DIGEST.pattern
    assert job_models._RC3_CHAPTER_ID.pattern == tc._CHAPTER_ID.pattern
    assert sb._original_problem is not None and sb.rc3_original_problem is job_models.rc3_original_problem


def test_the_request_takes_a_conversion_id_and_never_refuses_one_that_is_not_text():
    base = {"project_id": "p", "text": "t", "brief": {}}
    assert Rc3ScriptJobSubmitRequest(**base).conversion_job_id is None
    assert Rc3ScriptJobSubmitRequest(**base, conversion_job_id="conv-1").conversion_job_id == "conv-1"
    assert Rc3ScriptJobSubmitRequest(**base, conversion_job_id={"id": 1}).conversion_job_id is None


# --- U3 binds against the record alone ---------------------------------------------------------------------------------


class Poison:
    """A value U3 must never look into: any attribute, key or ``get`` fails the test."""

    def __deepcopy__(self, memo: dict) -> Poison:
        return self

    def __getattr__(self, name: str) -> Any:
        raise AssertionError(f"U3 read {name!r} of a page-written document")

    def __getitem__(self, key: Any) -> Any:
        raise AssertionError(f"U3 read {key!r} of a page-written document")


@pytest.mark.asyncio
async def test_u3_reads_neither_the_story_document_nor_the_runs_source(monkeypatch):
    """AC-1: with both replaced by values that fail on any read, the binding is the same as an untouched run's."""
    honest = world(monkeypatch)
    assert await honest.bind() == sb.WRITTEN and stored_without_time(honest)["status"] == tc.VERIFIED
    w = world(monkeypatch)
    w.runs.run = {"status": "running", "source": Poison()}
    assert await w.bind(id_converter_doc=Poison()) == sb.WRITTEN
    assert stored_without_time(w) == stored_without_time(honest)


def test_u3s_decision_code_names_no_page_written_field():
    """AC-1, by its source: ``_prepare`` reads nothing of ``id_converter_doc`` nor any field of the run document."""
    body = inspect.getsource(sb._prepare).split('"""', 2)[2]  # the code, without its docstring
    for forbidden in ("id_converter_doc.", "id_converter_doc[", "run.get(", "run[", "batchJobId", "sourceRevision",
                      '"source"', "'source'"):
        assert forbidden not in body, forbidden


@pytest.mark.asyncio
async def test_c2_another_completed_conversion_named_by_the_story_changes_nothing(monkeypatch):
    """AC-2 (review probe C2): the story document names a second completed conversion of the same project and file,
    whose glossary tagged differently. U3 never asks for it; the run binds against the conversion its record names."""
    honest = world(monkeypatch)
    await honest.bind()
    w = world(monkeypatch)
    for i, chunk in enumerate(chunks_of(O_A, tag(O_A, {"나린": NARIN})[1], 500)):
        w.s3.objects[chunk_key(i, "conv-2")] = chunk["text"]
        w.s3.objects[report_key(i, "conv-2")] = json.dumps(chunk["report"], ensure_ascii=False)
    w.queue.jobs["conv-2"] = SimpleNamespace(**{**vars(w.conversion_job), "id": "conv-2"})
    w.id_doc["batchJobId"] = "conv-2"  # the only change: a field the page writes
    assert await w.bind() == sb.WRITTEN
    assert stored_without_time(w) == stored_without_time(honest) and w.queue.asked == [CONVERSION]
    assert not any("conv-2" in key for key in w.s3.reads)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["story", "run"])
async def test_c3_a_revision_changed_just_before_the_bind_plants_no_refusal(monkeypatch, field):
    """AC-3 (review probe C3): ``sourceRevision`` changed just before the bind, then put back. The binding kept is the
    honest one, and the run's later bind finds it equal (before H-1 a ``STORY_CHANGED`` refusal was kept for good)."""
    honest = world(monkeypatch)
    await honest.bind()
    w = world(monkeypatch)
    place = w.id_doc if field == "story" else w.runs.run["source"]
    real = place["sourceRevision"]
    place["sourceRevision"] = "0" * 64
    assert await w.bind() == sb.WRITTEN
    place["sourceRevision"] = real
    assert await w.bind() == sb.EQUAL
    assert stored_without_time(w) == stored_without_time(honest) and stored_without_time(w)["status"] == tc.VERIFIED


BAD_RECORDS = {
    "no_record": None,
    "not_a_dict": "conv-1",
    "no_text_digest": lambda p: p.pop("textDigest"),
    "text_digest_not_hex": lambda p: p.__setitem__("textDigest", "Z" * 64),
    "no_original": lambda p: p.pop("original"),
    "original_of_no_kind": lambda p: p.__setitem__("original", {"kind": "url", "digest": "a" * 64}),
    "file_digest_malformed": lambda p: p.__setitem__("original", {"kind": "file", "digest": "a" * 63}),
    "original_with_another_key": lambda p: p["original"].__setitem__("sourceKey", "elsewhere"),
    "no_chapters": lambda p: p.__setitem__("original", {"kind": "chapters", "chapters": []}),
    "chapter_id_not_an_id": lambda p: p.__setitem__("original", {"kind": "chapters",
                                                                  "chapters": [{"id": "a/b", "digest": "a" * 64}]}),
    "chapter_ids_repeated": lambda p: p.__setitem__("original", {"kind": "chapters", "chapters": [
        {"id": "c1", "digest": "a" * 64}, {"id": "c1", "digest": "b" * 64}]}),
    # Mutation round of H-1: each part of a chapters record is checked on its own.
    "chapters_record_with_another_key": lambda p: p.__setitem__("original", {
        "kind": "chapters", "chapters": [{"id": "c1", "digest": "a" * 64}], "sourceKey": "elsewhere"}),
    "chapter_entry_not_a_dict": lambda p: p.__setitem__("original", {"kind": "chapters", "chapters": [["id", "digest"]]}),
    "chapter_entry_with_another_key": lambda p: p.__setitem__("original", {
        "kind": "chapters", "chapters": [{"id": "c1", "digest": "a" * 64, "key": "elsewhere"}]}),
    "chapter_id_not_text": lambda p: p.__setitem__("original", {"kind": "chapters",
                                                                 "chapters": [{"id": 123, "digest": "a" * 64}]}),
    "chapter_digest_malformed": lambda p: p.__setitem__("original", {"kind": "chapters",
                                                                     "chapters": [{"id": "c1", "digest": "a" * 63}]}),
    "chapters_over_the_cap": lambda p: p.__setitem__("original", {"kind": "chapters", "chapters": [
        {"id": f"c{i}", "digest": "a" * 64} for i in range(RC3_ORIGINAL_MAX_CHAPTERS + 1)]}),
    "chapters_that_are_null": lambda p: p.__setitem__("original", {"kind": "chapters", "chapters": None}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(BAD_RECORDS))
async def test_a_run_without_a_whole_record_is_never_bound_and_nothing_is_read(monkeypatch, caplog, case):
    """AC-5 and AC-6: a run submitted before H-1, or by a page that named no usable conversion, has no record (or a
    broken one). Nothing is bound, nothing is written, no conversion is looked up and nothing is read from S3."""
    w = world(monkeypatch)
    bad = BAD_RECORDS[case]
    if callable(bad):
        bad(w.job.rc3_provenance)
    else:
        w.job.rc3_provenance = bad
    assert await w.bind() == sb.SKIPPED and left_unbound(w)
    assert w.queue.asked == [] and w.s3.attempts == [] and "nothing is bound" in caplog.text


def _rerecorded(w) -> None:
    w.conversion_job.rc3_original = {"kind": "file", "digest": "b" * 64}  # the conversion's own record changed


DISAGREEING = {
    # (what is changed, what it says, whether S3 is read before it is found)
    "the_runs_text_is_not_the_one_submitted": (lambda w: setattr(w, "text", w.text + "덧붙인 줄"),
                                               "the run's text is not the one submitted", False),
    "the_conversions_record_changed": (_rerecorded, "its record of the original is not the one", False),
    "the_conversion_has_no_record": (lambda w: setattr(w.conversion_job, "rc3_original", None),
                                     "its record of the original is not the one", False),
    "the_original_was_replaced": (lambda w: w.s3.objects.__setitem__(w.conversion_job.source_key, O_A + "덧붙임"),
                                  "the original read now is not the one the conversion read", True),
    "the_original_is_gone": (lambda w: w.s3.objects.pop(w.conversion_job.source_key),
                             "the original read now is not the one the conversion read", True),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("case", sorted(DISAGREEING))
async def test_anything_that_disagrees_with_the_record_leaves_the_run_unbound_and_can_be_bound_later(monkeypatch, caplog,
                                                                                                    case):
    """Guardrail 4: nothing partial or untrusted is kept. The run is left unbound with nothing written, so once the
    disagreement is gone the same run binds as an untouched one does: no refusal could have been planted."""
    honest = world(monkeypatch)
    await honest.bind()
    w = world(monkeypatch)
    saved = (w.text, copy.deepcopy(w.conversion_job.rc3_original), dict(w.s3.objects))
    change, why, reads_s3 = DISAGREEING[case]
    change(w)
    assert await w.bind() == sb.SKIPPED and left_unbound(w) and why in caplog.text
    assert bool(w.s3.attempts) is reads_s3
    w.text, w.conversion_job.rc3_original, w.s3.objects = saved[0], saved[1], saved[2]
    assert await w.bind() == sb.WRITTEN and stored_without_time(w) == stored_without_time(honest)


CHAPTERS = [("c1", "나린은 웃었다.\n그녀는 걸었다.\n"), ("c2", "다음 날 나린은 떠났다.\n")]


@pytest.mark.asyncio
@pytest.mark.parametrize("case", ["a_chapter_changed", "chapters_reordered", "a_chapter_added", "a_chapter_renamed"])
async def test_chapters_that_are_not_the_recorded_ones_leave_the_run_unbound(monkeypatch, caplog, case):
    """A chapter renamed with the same text (mutation round of H-1) is not the recorded chapter either: ``bind`` would
    otherwise keep a ``CHAPTERS_CHANGED`` refusal, computed from the new name."""
    chapters = [(i, t, tag(t, WORDS)[1]) for i, t in CHAPTERS]
    w = world(monkeypatch, chapters=chapters)
    if case == "a_chapter_changed":
        w.s3.objects[w.conversion_job.chapter_sources[1]["key"]] = "다음 날 나린은 돌아왔다.\n"
    elif case == "chapters_reordered":
        w.conversion_job.chapter_sources = list(reversed(w.conversion_job.chapter_sources))
    elif case == "a_chapter_renamed":
        w.conversion_job.chapter_sources[0] = {**w.conversion_job.chapter_sources[0], "id": "c9"}
    else:
        key = f"mithril/{PROJECT}/id-converter/chapters/c3.txt"
        w.s3.objects[key] = "셋째 날.\n"
        w.conversion_job.chapter_sources = [*w.conversion_job.chapter_sources, {"id": "c3", "key": key}]
    assert await w.bind() == sb.SKIPPED and left_unbound(w)
    assert "the chapters read now are not the ones the conversion read" in caplog.text


@pytest.mark.asyncio
async def test_the_recorded_chapters_bind_and_the_binding_names_the_records_conversion(monkeypatch):
    chapters = [(i, t, tag(t, WORDS)[1]) for i, t in CHAPTERS]
    w = world(monkeypatch, chapters=chapters, text=tag(CHAPTERS[0][1], WORDS)[0])  # the run's part: the first chapter
    assert await w.bind() == sb.WRITTEN
    kept = stored_without_time(w)
    assert kept == w.expected() and kept["status"] == tc.VERIFIED and kept["origin"]["kind"] == "chapters"
    assert kept["origin"]["sourceRevision"] == tc.text_digest("chapters:c1,c2")  # the revision the page computes
    assert kept["conversion"] == {"jobId": CONVERSION, "mode": "span"}
