"""Audit RC3-01: the A2 batch handler in span mode (RC3 projects, rc3_span_tagging_enabled) and its boundaries."""

import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core import span_tagging as st
from app.models.job import JobStatus
from app.services.s3 import get_id_converter_chunk_key, get_id_converter_converted_key
from app.workers.handlers import id_converter_generation as h
from tests.rc3_tagging_fixtures import FACELESS, GLOSSARY, NAMED, PURE_SWAP

# A story of three chunks made of real lines: every line names 나린 once, so the original is easy to check.
LINE = "사실 나린은 이런 꿈을 자주 꾸었다. 지금처럼, 마치 제3자나 관객이 된 것 같은 시선이었다.\n"
SOURCE = NAMED + "\n" + LINE * 120 + "\n" + LINE * 20


def _job(*, source_key=True, completed=0, tagging_mode=None, chunks=None):
    return SimpleNamespace(
        id="job1", project_id="proj", user_id="u", type=SimpleNamespace(value="id_converter_batch"),
        status=JobStatus.PENDING, source_key="mithril/proj/id-converter/source.txt" if source_key else None,
        chunks_data=chunks, completed_chunks=completed, total_chunks=None, current_chunk_index=0,
        glossary_result=GLOSSARY, cancellation_requested=False, tagging_mode=tagging_mode,
    )


def _references(prompt: str) -> str:
    """What a well-behaved model would answer: every 나린은 on the numbered lines, as a name."""
    lines = prompt.split("STORY LINES:\n", 1)[1]
    refs = [
        {"line": int(m.group(1)), "text": "나린은", "occurrence": 1, "id": "C_NARIN_PRESENT", "kind": "name"}
        for m in re.finditer(r"^(\d+)\| (.*)$", lines, re.M) if "나린은" in m.group(2)
    ]
    return json.dumps({"references": refs, "unresolved": []}, ensure_ascii=False)


def _wire(monkeypatch, job, *, project_type="text-to-video-rc3", enabled=True, replies=None, store=None):
    store = {} if store is None else store
    jq = MagicMock()
    jq.get_job = AsyncMock(return_value=job)
    jq.update_job = AsyncMock()
    jq.update_job_status = AsyncMock()
    ic = MagicMock()
    ic.update_step = AsyncMock()
    ic.set_converted_text = AsyncMock()
    ic.update_chunks = AsyncMock()
    runs = MagicMock()
    runs.get_project = AsyncMock(return_value={"projectType": project_type})

    async def download(key, bucket=None):
        return SOURCE if key == job.source_key else store[key]

    async def upload(key, text, **kw):
        store[key] = text

    async def upload_json(key, payload, **kw):
        store[key] = json.dumps(payload, ensure_ascii=False)

    async def download_json(key, **kw):
        return json.loads(store[key])

    async def span_call(prompt, api_key):
        span_call.prompts.append(prompt)
        reply = (replies or {}).get(len(span_call.prompts) - 1)
        return (reply if reply is not None else _references(prompt)), {}

    async def convert(chunk_text, glossary, prev, api_key, template=None):
        convert.calls += 1
        return convert.reply(chunk_text), {}

    span_call.prompts = []
    convert.calls = 0
    convert.reply = lambda text: text.replace("나린은", "C_NARIN_PRESENT은")
    monkeypatch.setattr(h.settings, "pictures_bucket", "pics", raising=False)
    monkeypatch.setattr(h.settings, "rc3_span_tagging_enabled", enabled)
    monkeypatch.setattr(h, "get_job_queue_service", lambda: jq)
    monkeypatch.setattr(h, "get_id_converter_service", lambda: ic)
    monkeypatch.setattr("app.services.firestore.get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(h, "download_text_object", download)
    monkeypatch.setattr(h, "upload_text_object", upload)
    monkeypatch.setattr(h, "upload_json_object", upload_json)
    monkeypatch.setattr(h, "download_json_object", download_json)
    monkeypatch.setattr(h, "_call_span_tagger", span_call)
    monkeypatch.setattr(h, "_convert_chunk_with_gemini", convert)
    monkeypatch.setattr(h, "_get_api_key", lambda *a, **k: "key")
    monkeypatch.setattr(h, "bind_job_context", lambda j: None)
    monkeypatch.setattr(h, "record_prompt_call", AsyncMock())
    return SimpleNamespace(jq=jq, ic=ic, runs=runs, store=store, span=span_call, convert=convert)


def _converted(env):
    return env.store[get_id_converter_converted_key("proj", "job1")]


def _job_update(env, field):
    return [c.kwargs[field] for c in env.jq.update_job.await_args_list if field in c.kwargs]


@pytest.mark.asyncio
async def test_rc3_span_mode_tags_the_original_and_keeps_its_layout(monkeypatch):
    env = _wire(monkeypatch, _job())
    result = await h.process_batch_conversion("job1")

    assert result["status"] == "completed"
    total = result["total_chunks"]
    assert total >= 2
    assert len(env.span.prompts) == total and env.convert.calls == 0  # one reference call per chunk, no rewrite
    converted = _converted(env)
    assert converted.replace("C_NARIN_PRESENT", "나린") == SOURCE  # every other byte, seams included, is the original
    assert converted.count("C_NARIN_PRESENT은") == SOURCE.count("나린은")
    assert _job_update(env, "tagging_mode") == ["span"]
    summary = _job_update(env, "tag_report")[0]
    assert summary["mode"] == "span" and summary["chunksFallback"] == [] and summary["accepted"] == SOURCE.count("나린은")
    assert env.ic.set_converted_text.await_args.kwargs["tag_report"] == summary
    report = json.loads(env.store["mithril/proj/id-converter/job1/tag-report.json"])
    assert [c["index"] for c in report["chunks"]] == list(range(total))
    assert "STORY LINES:\n1| " in env.span.prompts[0] and "나린" in env.span.prompts[1].split("NAMED BEFORE")[1][:40]


@pytest.mark.asyncio
async def test_an_unreadable_reply_keeps_the_original_chunk_and_is_never_sent_again(monkeypatch):
    env = _wire(monkeypatch, _job(), replies={0: "Sorry, I can't help with that."})
    result = await h.process_batch_conversion("job1")

    assert len(env.span.prompts) == result["total_chunks"]  # no second call for chunk 0
    chunk0 = env.store[get_id_converter_chunk_key("proj", "job1", 0)]
    assert chunk0 == h.create_chunks(SOURCE)[0]["originalText"]  # the original, never ""
    assert _job_update(env, "tag_report")[0]["chunksFallback"] == [0]
    assert _converted(env).replace("C_NARIN_PRESENT", "나린") == SOURCE


@pytest.mark.asyncio
async def test_a_bad_reference_is_dropped_and_the_rest_applied(monkeypatch):
    bad = json.dumps({"references": [
        {"line": 1, "text": "나린은", "occurrence": 1, "id": "C_NARIN_PRESENT", "kind": "name"},
        {"line": 2, "text": "꿈을", "occurrence": 1, "id": "L_DREAM_OUTDOORS", "kind": "name"},
    ], "unresolved": []}, ensure_ascii=False)
    env = _wire(monkeypatch, _job(), replies={0: bad})
    await h.process_batch_conversion("job1")

    chunk0 = env.store[get_id_converter_chunk_key("proj", "job1", 0)]
    assert chunk0.startswith(NAMED.replace("나린은", "C_NARIN_PRESENT은"))
    assert "이런 꿈을 자주" in chunk0
    report = json.loads(env.store[h._tag_report_key("proj", "job1", 0)])
    assert report["rejectedByReason"] == {"not_a_name": 1}


@pytest.mark.asyncio
async def test_a_pipeline_a_project_runs_exactly_as_before(monkeypatch):
    env = _wire(monkeypatch, _job(), project_type="text-to-video")
    result = await h.process_batch_conversion("job1")

    assert env.span.prompts == [] and env.convert.calls == result["total_chunks"]
    assert "\n\n" in _converted(env)  # the old "\n\n" join
    assert _job_update(env, "tagging_mode") == [] and _job_update(env, "tag_report") == []
    assert "tag_report" not in env.ic.set_converted_text.await_args.kwargs


@pytest.mark.asyncio
async def test_with_the_switch_off_an_rc3_project_runs_exactly_as_before(monkeypatch):
    env = _wire(monkeypatch, _job(), enabled=False)
    await h.process_batch_conversion("job1")

    env.runs.get_project.assert_awaited_once()  # read only to tell a comic (#1209) from a novel
    assert env.span.prompts == [] and env.convert.calls > 0
    assert _job_update(env, "tagging_mode") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("project_type", ["manga-to-video-rc3", "webtoon-to-video-rc3"])
@pytest.mark.parametrize("enabled", [True, False])
async def test_a_comic_tags_by_reference_whatever_the_switch_says(monkeypatch, project_type, enabled):
    env = _wire(monkeypatch, _job(), project_type=project_type, enabled=enabled)
    await h.process_batch_conversion("job1")

    assert env.span.prompts and env.convert.calls == 0
    assert _job_update(env, "tagging_mode") == ["span"]


@pytest.mark.asyncio
async def test_a_job_started_under_the_old_code_keeps_its_format(monkeypatch):
    store = {get_id_converter_chunk_key("proj", "job1", 0): "PREVIOUS-TAGGED"}
    env = _wire(monkeypatch, _job(completed=1), store=store)
    await h.process_batch_conversion("job1")

    env.runs.get_project.assert_not_awaited()
    assert env.span.prompts == [] and _converted(env).startswith("PREVIOUS-TAGGED\n\n")


@pytest.mark.asyncio
async def test_a_resumed_span_job_stays_in_span_mode_and_reports_every_chunk(monkeypatch):
    first = h.create_chunks(SOURCE)[0]["originalText"]
    store = {
        get_id_converter_chunk_key("proj", "job1", 0): first,
        h._tag_report_key("proj", "job1", 0): json.dumps({"index": 0, "status": "fallback_original",
                                                          "accepted": 0, "rejected": 0, "unresolved": 0}),
    }
    env = _wire(monkeypatch, _job(completed=1, tagging_mode="span"), store=store)
    result = await h.process_batch_conversion("job1")

    assert len(env.span.prompts) == result["total_chunks"] - 1
    summary = _job_update(env, "tag_report")[0]
    assert summary["chunks"] == result["total_chunks"] and summary["chunksFallback"] == [0]
    assert _converted(env).startswith(first)


@pytest.mark.asyncio
async def test_the_legacy_inline_path_of_an_rc3_project_is_repaired(monkeypatch):
    original = NAMED + FACELESS[0] + "\n" + PURE_SWAP[0]
    chunks = [{"originalIndex": 0, "originalText": original}]
    env = _wire(monkeypatch, _job(source_key=False, chunks=chunks))
    env.convert.reply = lambda text: (NAMED.replace("나린은", "C_NARIN_PRESENT은") + FACELESS[1] + "\n" + PURE_SWAP[1])
    await h.process_batch_conversion("job1")

    stored = chunks[0]["translatedText"]
    assert "얼굴이 보이지 않는 그 남자아이는 어린 C_NARIN_CHILD을" in stored
    assert st.restore(stored, st.repair(original, env.convert.reply(""), GLOSSARY).spans) == original
    assert _job_update(env, "tagging_mode") == ["repair"]
    assert _job_update(env, "tag_report")[0]["mode"] == "repair"
