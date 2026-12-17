"""12-17 (cost ledger, CONTRACTS §4/§6): one ledger record per paid attempt, deduplicated, priced from the provider's
usage where it was reported, with the failure rule and the reports. An in-memory Firestore; no provider, no network.
Invented stories only."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import deps
from app.api.routes import credits as credits_route
from app.services import cost_ledger, cost_report
from app.services import credits as credits_mod
from app.services.cost_ledger import CostContext
from app.services.credits import CreditsService
from tests.rc4_ledger_firestore import FakeLedgerFirestore


class _Batch:
    def __init__(self, db: LedgerDb):
        self.db, self.ops = db, []

    def set(self, ref, data, merge=False):
        self.ops.append((ref.parts, data, merge))

    async def commit(self):
        for parts, data, merge in self.ops:
            current = self.db.docs.get(parts, {}) if merge else {}
            self.db.docs[parts] = {**current, **data}


class LedgerDb(FakeLedgerFirestore):
    """The ledger fake plus what ``record_credit`` needs: its balance transaction fails (the documented batch fallback
    books the row) and a batch that stores what it sets."""

    def transaction(self):
        raise RuntimeError("no transactions in this fake: record_credit falls back to its batch")

    def batch(self):
        return _Batch(self)

    def ledger(self) -> list[dict]:
        return [d for p, d in sorted(self.docs.items()) if p[0] == cost_ledger.COLLECTION]

    def rows(self) -> list[dict]:
        return [d for p, d in sorted(self.docs.items()) if p[0] == "credit_transactions"]


@pytest.fixture
def db(monkeypatch):
    store = LedgerDb()
    monkeypatch.setattr(cost_ledger, "get_db", lambda: store)
    service = CreditsService.__new__(CreditsService)
    service.db = store
    monkeypatch.setattr(credits_mod, "get_credits_service", lambda: service)
    monkeypatch.setattr(credits_route, "get_credits_service", lambda: service)
    from app.workers.handlers import rc3_calls

    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: service)
    store.docs[("job_queue", "job-1")] = {}  # the job doc a booking adds its cost to
    store.service = service
    return store


def _job(**over: Any) -> SimpleNamespace:
    base = dict(id="job-1", project_id="proj-1", user_id="user-1", type=SimpleNamespace(value="rc3_frame"),
                rc3_run_id="run-1", rc3_shot_id="S02_SH03", retry_count=0)
    return SimpleNamespace(**{**base, **over})


def _usage(**counts: Any) -> dict:
    return {"input_tokens": 0, "output_tokens": 0, **counts}


# ------------------------------------------------------------------------------------------------- pricing by hand


def test_openai_text_actual_cost_by_hand():
    # gpt-6.2-sol: $2 input, $0.10 cached input, $10 output per 1M. 100k input of which 20k cached, 10k output
    # (reasoning inside output): (80,000 x 2 + 20,000 x 0.10 + 10,000 x 10) / 1M = 0.16 + 0.002 + 0.1 = 0.262
    ctx = CostContext(job_id="j", project_id="p", user_id="u", task="story_analysis")
    record = cost_ledger.text_record(ctx, provider="openai", model="gpt-6.2-sol", usage=_usage(
        input_tokens=100_000, cached_input_tokens=20_000, output_tokens=10_000, reasoning_tokens=4_000,
        request_id="req_a"))
    assert record.actual_cost_usd == pytest.approx(0.262)
    assert record.cost_source == cost_ledger.PROVIDER_USAGE and record.pricing_version == "openai-2026-12-17"
    assert (record.cached_input_tokens, record.reasoning_tokens, record.provider_request_id) == (20_000, 4_000,
                                                                                                 "req_a")
    # gpt-6.1-terra: $1 / $0.05 / $5: (9,000 x 1 + 1,000 x 0.05 + 2,000 x 5) / 1M = 0.01905
    terra = cost_ledger.text_record(ctx, provider="openai", model="gpt-6.1-terra",
                                    usage=_usage(input_tokens=10_000, cached_input_tokens=1_000, output_tokens=2_000))
    assert terra.actual_cost_usd == pytest.approx(0.01905)


def test_astra_long_context_tier_applies_to_the_whole_request():
    # gpt-6.3-astra over 272K input: $16 input, $0.80 cached, $60 output for the whole request.
    # (290,000 x 16 + 10,000 x 0.80 + 5,000 x 60) / 1M = 4.64 + 0.008 + 0.3 = 4.948
    ctx = CostContext(job_id="j", task="t")
    record = cost_ledger.text_record(ctx, provider="openai", model="gpt-6.3-astra",
                                     usage=_usage(input_tokens=300_000, cached_input_tokens=10_000,
                                                  output_tokens=5_000))
    assert record.actual_cost_usd == pytest.approx(4.948)
    assert any("long-context" in n for n in record.notes)
    short = cost_ledger.text_record(ctx, provider="openai", model="gpt-6.3-astra",
                                    usage=_usage(input_tokens=1_000, output_tokens=1_000))
    assert short.actual_cost_usd == pytest.approx((1_000 * 8 + 1_000 * 40) / 1e6)


def test_gemini_thinking_tokens_are_billed_on_top_at_the_output_rate():
    # gemini-3.8-flash: $1.50 / $7.50. 10k in, 1k out, 3k thoughts: (10,000 x 1.5 + 4,000 x 7.5) / 1M = 0.045
    record = cost_ledger.text_record(CostContext(task="t"), provider="gemini", model="gemini-3.8-flash",
                                     usage=_usage(input_tokens=10_000, output_tokens=1_000, thinking_tokens=3_000))
    assert record.actual_cost_usd == pytest.approx(0.045)
    assert record.thinking_tokens == 3_000
    assert record.actual_cost_usd == pytest.approx(credits_mod.get_text_cost("gemini-3.8-flash", 10_000, 1_000, 3_000))


def test_openai_image_actual_cost_by_hand():
    # gpt-image-2.6-sunburst: text input $5, picture input $8, output $30 per 1M.
    # 500 text + 1,000 picture in, 4,000 out: (500 x 5 + 1,000 x 8 + 4,000 x 30) / 1M = 0.0025 + 0.008 + 0.12 = 0.1305
    call = {"model": "gpt-image-2.6-sunburst", "inputTokens": 1_500, "outputTokens": 4_000, "inputTextTokens": 500,
            "inputImageTokens": 1_000, "requestId": "req_img"}
    [record] = cost_ledger.image_records(CostContext(task="keyframe_image"), call, provider="openai")
    assert record.actual_cost_usd == pytest.approx(0.1305)
    assert (record.input_text_tokens, record.input_image_tokens, record.output_images) == (500, 1_000, 1)
    # Without the split, all input is priced at the picture rate: an upper bound, said in a note.
    [upper] = cost_ledger.image_records(CostContext(task="k"), {**call, "inputTextTokens": None,
                                                                "inputImageTokens": None}, provider="openai")
    assert upper.actual_cost_usd == pytest.approx((1_500 * 8 + 4_000 * 30) / 1e6)
    assert any("upper bound" in n for n in upper.notes)
    # The frontend's AiUsage (picture tokens part of input_tokens): text = input - picture.
    assert cost_ledger.image_call_from_usage({"input_tokens": 1_500, "output_tokens": 4_000, "input_image_tokens": 1_000},
                                             "gpt-image-2.6-sunburst")["inputTextTokens"] == 500


def test_an_unknown_model_is_flagged_and_estimated_high_never_a_silent_cent():
    record = cost_ledger.text_record(CostContext(task="t"), provider="openai", model="gpt-9-imaginary",
                                     usage=_usage(input_tokens=1_000_000, output_tokens=0))
    assert record.cost_source == cost_ledger.UNKNOWN and record.actual_cost_usd is None
    dearest_openai_input = max(p[0] for m, p in credits_mod.TOKEN_PRICING.items()
                               if cost_ledger.provider_of_model(m) == "openai")
    assert record.estimated_cost_usd == pytest.approx(dearest_openai_input)
    assert record.estimated_cost_usd > credits_mod.DEFAULT_COST_USD
    assert any("no price for model" in n for n in record.notes)


def test_seedance_by_billed_tokens_and_by_seconds_without_them():
    ctx = CostContext.from_job(_job(), task="video_render").replace(job_execution=None)
    actual = cost_ledger.video_record(ctx, provider="seedance", model="seedance-x", tokens=250_000, seconds=5,
                                      call_key="task-9")
    assert actual.actual_cost_usd == pytest.approx(250_000 * 5.6 / 1e6)  # 1.40
    assert (actual.video_tokens, actual.provider_request_id, actual.pricing_version) == (250_000, "task-9",
                                                                                        "seedance-2026-12-17")
    estimate = cost_ledger.video_record(ctx, provider="seedance", model="seedance-x", tokens=None, seconds=5,
                                        call_key="task-10")
    assert estimate.actual_cost_usd is None and estimate.cost_source == cost_ledger.FLAT_ESTIMATE
    assert estimate.estimated_cost_usd == pytest.approx(5 * credits_mod.SEEDANCE_ESTIMATE_PER_SECOND)
    # A resumed job (another execution) polling the same task: the same operation.
    again = cost_ledger.video_record(CostContext.from_job(_job(retry_count=1), task="video_render").replace(
        job_execution=None), provider="seedance", model="seedance-x", tokens=250_000, seconds=5, call_key="task-9")
    assert again.operation_id == actual.operation_id


def test_the_price_entries_the_frontend_books_under_exist():
    assert credits_mod.TOKEN_PRICING["gpt-6.2-sol"] == (2.00, 10.00)
    assert credits_mod.TOKEN_PRICING["gpt-6.1-terra"] == (1.00, 5.00)
    for job_type in ("character_sheet_master", "character_sheet_profile", "prop_design_sheet", "background"):
        assert credits_mod.get_credit_cost(job_type, "openai") == credits_mod.OPENAI_IMAGE_FLAT_USD
        assert job_type in credits_route.DIRECT_CREDIT_LABELS["job_type"]
    assert "openai" in credits_route.DIRECT_CREDIT_LABELS["provider_id"]


# ------------------------------------------------------------------------------------------------- the failure rule


@pytest.mark.parametrize("attempt, status", [
    ({"status": "completed"}, cost_ledger.COMPLETED),
    ({"status": "failed", "http_status": 400, "error_kind": "http"}, cost_ledger.FAILED_UNCHARGED),
    ({"status": "failed", "http_status": 503}, cost_ledger.FAILED_UNCHARGED),
    ({"status": "failed", "error_kind": "refused"}, cost_ledger.FAILED_UNCHARGED),
    ({"status": "failed", "error_kind": "timeout"}, cost_ledger.FAILED_UNKNOWN),
    ({"status": "failed", "error_kind": "connection"}, cost_ledger.FAILED_UNKNOWN),
    ({"status": "failed", "error_kind": "invalid_reply"}, cost_ledger.FAILED_UNKNOWN),
    ({"status": "failed", "error": "something odd"}, cost_ledger.FAILED_UNKNOWN),
    ({"status": "failed", "http_status": 400, "usage": _usage(input_tokens=10, output_tokens=5)},
     cost_ledger.FAILED_CHARGED),
], ids=["completed", "4xx", "5xx", "refused", "timeout", "connection", "invalid-reply", "no-detail", "4xx-with-usage"])
def test_the_failure_rule(attempt, status):
    assert cost_ledger.attempt_status(attempt) == status


def test_failed_records_carry_their_cost_or_say_it_is_not_known():
    ctx = CostContext(job_id="j", user_id="u", task="t")
    uncharged, unknown, charged = cost_ledger.records_from_attempts(ctx, [
        {"attempt": 1, "status": "failed", "http_status": 429, "error": "rate limited", "request_id": "r1"},
        {"attempt": 2, "status": "failed", "error_kind": "timeout"},
        {"attempt": 3, "status": "failed", "http_status": 500, "usage": _usage(input_tokens=1_000, output_tokens=0)},
    ], provider="openai", model="gpt-6.1-terra")
    assert (uncharged.status, uncharged.actual_cost_usd, uncharged.charged) == (cost_ledger.FAILED_UNCHARGED, 0.0,
                                                                                False)
    assert (unknown.status, unknown.actual_cost_usd, unknown.estimated_cost_usd) == (cost_ledger.FAILED_UNKNOWN, None,
                                                                                     None)
    assert unknown.cost_source == cost_ledger.UNKNOWN and not unknown.charged
    assert (charged.status, charged.charged) == (cost_ledger.FAILED_CHARGED, True)
    assert charged.actual_cost_usd == pytest.approx(1_000 * 1.0 / 1e6)
    assert len({uncharged.operation_id, unknown.operation_id, charged.operation_id}) == 3


# ------------------------------------------------------------------------------------------------- dedupe


@pytest.mark.asyncio
async def test_the_same_operation_written_twice_is_one_record(db):
    record = cost_ledger.text_record(CostContext(job_id="j", task="t", call_key="k"), provider="gemini",
                                     model="gemini-3.8-flash", usage=_usage(input_tokens=10, output_tokens=10))
    assert await cost_ledger.record_operation(record) == cost_ledger.WRITTEN
    assert await cost_ledger.record_operation(record) == cost_ledger.DUPLICATE
    assert len(db.ledger()) == 1


@pytest.mark.asyncio
async def test_concurrent_bookings_of_one_operation_charge_once(db):
    """Two workers book the same attempt at once: one ledger record, one credit row (the create is the lock)."""
    record = cost_ledger.text_record(CostContext.from_job(_job(), task="story_analysis", call_key="k"),
                                     provider="gemini", model="gemini-3.8-flash",
                                     usage=_usage(input_tokens=1_000, output_tokens=100))
    results = await asyncio.gather(*[cost_ledger.book(record, update_job_doc=False) for _ in range(5)])
    assert results == ["booked"] * 5  # each booking returns; the duplicate ones charge nothing
    assert len(db.ledger()) == 1 and len(db.rows()) == 1
    [row], [doc] = db.rows(), db.ledger()
    assert row["operation_id"] == doc["operation_id"] == record.operation_id
    assert doc["credit_transaction_id"] == row["id"] and doc["booked_usd"] == pytest.approx(row["cost_usd"])


@pytest.mark.asyncio
async def test_retries_are_separate_records_and_each_charged_one_is_booked(db):
    from app.workers.handlers import rc3_calls

    job = _job()
    attempts = [
        {"attempt": 1, "provider": "openai", "model": "gpt-6.2-sol", "status": "failed", "http_status": 429,
         "error_kind": "http", "usage": None, "request_id": "r1"},
        {"attempt": 2, "provider": "openai", "model": "gpt-6.2-sol", "status": "failed", "error_kind": "timeout",
         "usage": None},
        {"attempt": 3, "provider": "openai", "model": "gpt-6.2-sol", "status": "completed", "request_id": "r3",
         "usage": _usage(input_tokens=2_000, output_tokens=500, request_id="r3")},
        # the Gemini-style JSON repair is its own attempt with its own usage
        {"attempt": 4, "provider": "openai", "model": "gpt-6.2-sol", "status": "completed", "request_id": "r4",
         "usage": _usage(input_tokens=1_000, output_tokens=100, request_id="r4")},
    ]
    await rc3_calls.book_rc3_call(job, provider_id="openai", model="gpt-6.2-sol", task="rc3_direction",
                                  usage=None, attempts=attempts, call_key="runs/run-1/direction.json")
    ledger = {d["attempt"]: d for d in db.ledger()}
    assert sorted(ledger) == [1, 2, 3, 4]
    assert [ledger[n]["status"] for n in (1, 2, 3, 4)] == ["failed_uncharged", "failed_unknown", "completed",
                                                           "completed"]
    assert [ledger[n]["booked_usd"] for n in (1, 2)] == [None, None]
    assert ledger[3]["booked_usd"] == pytest.approx((2_000 * 2 + 500 * 10) / 1e6)
    assert ledger[4]["booked_usd"] == pytest.approx((1_000 * 2 + 100 * 10) / 1e6)
    assert len(db.rows()) == 2  # only the two completed attempts charged
    # The same call reported again (a retried task re-reading its meta): nothing new.
    await rc3_calls.book_rc3_call(job, provider_id="openai", model="gpt-6.2-sol", task="rc3_direction",
                                  usage=None, attempts=attempts, call_key="runs/run-1/direction.json")
    assert len(db.ledger()) == 4 and len(db.rows()) == 2


@pytest.mark.asyncio
async def test_book_rc3_call_without_attempts_books_the_usage_as_before(db):
    from app.workers.handlers import rc3_calls

    await rc3_calls.book_rc3_call(_job(), provider_id="gemini", model="gemini-3.8-flash", task="rc3_script",
                                  usage=_usage(input_tokens=10_000, output_tokens=1_000, thinking_tokens=3_000))
    [doc], [row] = db.ledger(), db.rows()
    assert row["cost_usd"] == pytest.approx(0.045) and row["provider_id"] == "gemini_text"
    assert doc["thinking_tokens"] == 3_000 and doc["shot_id"] == "S02_SH03" and doc["scene_id"] == "S02"


@pytest.mark.asyncio
async def test_a_ledger_write_failure_never_breaks_the_booking(db, caplog):
    class Broken:
        def collection(self, name):
            raise RuntimeError("firestore down")

    record = cost_ledger.text_record(CostContext(task="t"), provider="gemini", model="gemini-3.8-flash",
                                     usage=_usage(input_tokens=1, output_tokens=1))
    assert await cost_ledger.record_operation(record, db=Broken()) == cost_ledger.FAILED
    assert "[COST-LEDGER] could not write" in caplog.text


@pytest.mark.asyncio
async def test_a_plain_booking_still_writes_a_record(db):
    """A booking with no detail (an untouched call site) gets a plain record tied to its credit row."""
    await db.service.record_credit(user_id="u", project_id="p", job_id="j", job_type="anime_bg",
                                   provider_id="krea", cost_usd=0.05, update_job_doc=False)
    [doc], [row] = db.ledger(), db.rows()
    assert doc["operation_id"] == f"credit-{row['id']}" == row["operation_id"]
    assert (doc["provider"], doc["cost_source"], doc["booked_usd"]) == ("krea", cost_ledger.PRICE_TABLE, 0.05)


# ------------------------------------------------------------------------------------------------- audio and video paths


@pytest.mark.asyncio
async def test_elevenlabs_tts_is_booked_by_characters(db, monkeypatch):
    from app.core import dialogue_mux

    job = _job(type=SimpleNamespace(value="rc3_clip"))
    db.docs[("job_queue", "job-1")] = {}
    await dialogue_mux.record_tts_credit(job, 1_200)
    [doc], [row] = db.ledger(), db.rows()
    assert (doc["provider"], doc["task_type"], doc["characters"]) == ("elevenlabs", "tts", 1_200)
    assert doc["pricing_version"] == "elevenlabs-2026-12-17" and doc["actual_cost_usd"] is None
    assert row["cost_usd"] == pytest.approx(credits_mod.get_tts_cost(1_200)) == pytest.approx(doc["cost_usd"])


@pytest.mark.asyncio
async def test_a_seedance_render_is_booked_once_per_task(db):
    from app.workers.handlers import rc3_calls, rc3_clip_generation

    job = _job(type=SimpleNamespace(value="rc3_clip"))
    for execution in (0, 1):  # the job resumed after a crash polls the same task
        record = rc3_clip_generation._render_ledger(_job(type=job.type, retry_count=execution), 250_000, "task-9", 5)
        with rc3_calls.ledger_scope(record):
            await db.service.record_credit(user_id="user-1", project_id="proj-1", job_id="job-1", job_type="rc3_clip",
                                           provider_id="seedance", cost_usd=record.cost_usd, update_job_doc=False)
    [doc], [row] = db.ledger(), db.rows()
    assert doc["video_tokens"] == 250_000 and doc["actual_cost_usd"] == pytest.approx(1.4)
    assert row["cost_usd"] == pytest.approx(1.4)


@pytest.mark.asyncio
async def test_a_render_that_never_finished_is_recorded_not_charged(db):
    from app.workers.handlers import rc3_clip_generation

    await rc3_clip_generation._record_failed_render(_job(type=SimpleNamespace(value="rc3_clip")), "task-7",
                                                    "Seedance task failed")
    [doc] = db.ledger()
    assert (doc["status"], doc["provider_request_id"], doc["booked_usd"]) == ("failed_unknown", "task-7", None)
    assert db.rows() == []


@pytest.mark.asyncio
async def test_story_splitter_pass_calls_are_booked(db, monkeypatch):
    from app.workers.handlers import story_splitter_generation as ssg

    monkeypatch.setattr(ssg.settings, "story_splitter_llm_provider", "gemini")
    monkeypatch.setattr(ssg.settings, "story_splitter_llm_model", "gemini-3.8-flash")
    usages: list = []
    token = ssg._PASS_USAGES.set(usages)
    try:
        ssg._note_pass_usage("story_splitter_pass2", _usage(input_tokens=10_000, output_tokens=1_000))
        ssg._note_pass_usage("episode_batch_summary", _usage(input_tokens=2_000, output_tokens=200))
    finally:
        ssg._PASS_USAGES.reset(token)
    db.docs[("job_queue", "job-1")] = {}
    await ssg._book_pass_usages(_job(type=SimpleNamespace(value="story_splitter")), usages)
    assert sorted(d["task_type"] for d in db.ledger()) == ["episode_batch_summary", "story_splitter_pass2"]
    assert sum(r["cost_usd"] for r in db.rows()) == pytest.approx((12_000 * 1.5 + 1_200 * 7.5) / 1e6)


# ------------------------------------------------------------------------------------------------- the frontend route


@pytest.fixture
def client(db, monkeypatch):
    async def access(project_id, user):
        return project_id == "proj-1"

    monkeypatch.setattr(credits_route, "has_project_access", access)
    app = FastAPI()
    app.include_router(credits_route.router)
    app.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid="user-1", role="user")
    return TestClient(app)


def test_the_record_route_keeps_the_old_body(client, db):
    reply = client.post("/credits/record", json={"model": "gemini-3.8-flash", "input_tokens": 10_000,
                                                 "output_tokens": 1_000, "job_type": "prop_detect",
                                                 "project_id": "proj-1"})
    assert reply.json() == {"recorded": True, "cost_usd": pytest.approx((10_000 * 1.5 + 1_000 * 7.5) / 1e6)}
    [doc], [row] = db.ledger(), db.rows()
    assert (doc["source"], doc["provider"], doc["project_id"], doc["user_id"]) == ("frontend", "gemini", "proj-1",
                                                                                   "user-1")
    assert row["operation_id"] == doc["operation_id"]


def test_the_record_route_dedupes_on_the_callers_operation_key(client, db):
    body = {"model": "gpt-6.2-sol", "input_tokens": 1_200, "output_tokens": 300, "cached_input_tokens": 1_000,
            "job_type": "bg_analyze", "provider_id": "openai", "operation_key": "call-1", "request_id": "req_1"}
    first, second = client.post("/credits/record", json=body), client.post("/credits/record", json=body)
    # (200 x 2 + 1,000 x 0.10 + 300 x 10) / 1M = 0.0035
    assert first.json()["cost_usd"] == pytest.approx(0.0035)
    assert len(db.ledger()) == 1 and len(db.rows()) == 1
    assert second.status_code == 200
    assert db.ledger()[0]["cached_input_tokens"] == 1_000 and db.ledger()[0]["provider_request_id"] == "req_1"


def test_the_record_route_records_a_failed_call_without_charging(client, db):
    reply = client.post("/credits/record", json={"model": "gpt-6.1-terra", "job_type": "bg_analyze",
                                                 "provider_id": "openai", "status": "failed", "http_status": 400,
                                                 "error_kind": "http"})
    assert reply.json() == {"recorded": True, "cost_usd": 0.0}
    [doc] = db.ledger()
    assert (doc["status"], doc["http_status"], doc["booked_usd"]) == ("failed_uncharged", 400, None)
    assert db.rows() == []


def test_the_record_route_books_each_reported_attempt(client, db):
    """F's ``callText`` attempts: a 429 then a success. One record each; only the success is charged."""
    body = {
        "model": "gpt-6.1-terra", "input_tokens": 100, "output_tokens": 10, "job_type": "bg_analyze",
        "provider_id": "gemini", "provider": "openai", "operation_key": "call-2",
        "attempts": [
            {"attempt": 1, "provider": "openai", "model": "gpt-6.1-terra", "status": "failed", "usage": None,
             "error": "HTTP 429", "http_status": 429, "request_id": "r1", "started_at": "2026-12-17T00:00:00Z",
             "ended_at": "2026-12-17T00:00:01Z"},
            {"attempt": 2, "provider": "openai", "model": "gpt-6.1-terra", "status": "completed",
             "usage": {"input_tokens": 100, "output_tokens": 10, "cached_input_tokens": 0, "provider": "openai",
                       "model": "gpt-6.1-terra", "request_id": "r2"},
             "error": None, "http_status": 200, "request_id": "r2"},
        ],
    }
    reply = client.post("/credits/record", json=body)
    assert reply.json()["cost_usd"] == pytest.approx((100 * 1 + 10 * 5) / 1e6)
    ledger = {d["attempt"]: d for d in db.ledger()}
    assert (ledger[1]["status"], ledger[2]["status"]) == ("failed_uncharged", "completed")
    assert ledger[1]["provider_request_id"] == "r1" and ledger[2]["provider_request_id"] == "r2"
    [row] = db.rows()
    assert row["provider_id"] == "openai"  # the provider that answered, through the closed set
    client.post("/credits/record", json=body)  # reported twice: booked once
    assert len(db.ledger()) == 2 and len(db.rows()) == 1


def test_the_record_route_prices_an_openai_picture_from_its_tokens(client, db):
    body = {"job_type": "character_sheet_master", "provider_id": "gemini", "provider": "openai",
            "cost_kind": "image", "model": "gpt-image-2.6-sunburst", "image_input_tokens_total": 1_500,
            "image_output_tokens": 4_000, "input_image_tokens": 1_000, "request_id": "req_img"}
    assert client.post("/credits/record", json=body).json()["cost_usd"] == pytest.approx(0.1305)
    [doc] = db.ledger()
    assert (doc["input_text_tokens"], doc["input_image_tokens"], doc["cost_source"]) == (500, 1_000,
                                                                                        "provider_usage")
    # Without usage, an OpenAI picture keeps the flat price.
    flat = client.post("/credits/record", json={"job_type": "background", "provider_id": "openai",
                                                "cost_kind": "image"})
    assert flat.json()["cost_usd"] == pytest.approx(credits_mod.OPENAI_IMAGE_FLAT_USD)


# ------------------------------------------------------------------------------------------------- the reports


def _doc(**fields: Any) -> dict:
    base = {"provider": "openai", "model": "gpt-6.2-sol", "status": "completed", "attempt": 1,
            "created_at": "2026-12-17T01:00:00+00:00", "created_date": "2026-12-17", "project_id": "proj-1"}
    return {**base, **fields}


def test_the_report_totals_by_hand():
    records = [
        _doc(task_type="rc3_script", actual_cost_usd=0.30, estimated_cost_usd=0.30, booked_usd=0.30,
             input_tokens=1000, output_tokens=100, provider_request_id="r1"),
        _doc(task_type="keyframe_image", model="gpt-image-2.6-sunburst", shot_id="S01_SH01", scene_id="S01",
             actual_cost_usd=0.13, estimated_cost_usd=0.13, output_images=1, provider_request_id="r2"),
        _doc(task_type="keyframe_image", model="gpt-image-2.6-sunburst", shot_id="S01_SH01", scene_id="S01",
             attempt=2, actual_cost_usd=0.12, estimated_cost_usd=0.12, output_images=1, provider_request_id="r3"),
        _doc(task_type="keyframe_image", model="gpt-image-2.6-sunburst", shot_id="S01_SH02", scene_id="S01",
             status="failed_uncharged", actual_cost_usd=0.0, estimated_cost_usd=0.0, http_status=400),
        _doc(task_type="keyframe_image", model="gpt-image-2.6-sunburst", shot_id="S01_SH02", scene_id="S01",
             attempt=2, status="failed_unknown", actual_cost_usd=None, estimated_cost_usd=None,
             provider_request_id="r5"),
        _doc(task_type="video_render", provider="seedance", model="seedance-x", shot_id="S01_SH01", scene_id="S01",
             actual_cost_usd=1.40, estimated_cost_usd=1.40, seconds=5.0, video_tokens=250_000,
             provider_request_id="task-9"),
        _doc(task_type="tts", provider="elevenlabs", model=None, actual_cost_usd=None, estimated_cost_usd=0.05,
             characters=1000, created_date="2026-12-18", created_at="2026-12-18T00:00:00+00:00"),
    ]
    report = cost_report.build_report(records, approved_shots={"S01_SH01"})
    t = report["totals"]
    assert t["calls"] == 7
    assert t["cost_usd"] == pytest.approx(0.30 + 0.13 + 0.12 + 1.40 + 0.05)  # 2.00
    assert t["actual_usd"] == pytest.approx(1.95) and t["estimated_usd"] == pytest.approx(0.05)
    assert (t["failed_calls"], t["unknown_exposure_calls"]) == (2, 1)
    assert (t["retry_calls"], t["retry_cost_usd"]) == (2, pytest.approx(0.12))
    assert report["by_provider"]["openai"]["cost_usd"] == pytest.approx(0.55)
    assert report["by_scene"]["S01"]["cost_usd"] == pytest.approx(1.65)
    assert report["keyframes"]["drawn"] == 2 and report["keyframes"]["cost_usd"] == pytest.approx(0.25)
    assert report["approved_images"] == {"approved_images": 1, "cost_usd": pytest.approx(0.25),
                                         "cost_per_approved_image_usd": pytest.approx(0.25),
                                         "unapproved_keyframe_cost_usd": pytest.approx(0.0)}
    assert report["videos"]["cost_per_second_usd"] == pytest.approx(0.28)
    assert report["estimate_vs_actual"]["actual_share"] == pytest.approx(0.975)
    assert len(report["calls"]) == 7

    rows = {(r["date"], r["provider"], r["model"]): r for r in cost_report.reconciliation(records)}
    image_day = rows[("2026-12-17", "openai", "gpt-image-2.6-sunburst")]
    assert (image_day["calls"], image_day["uncharged_failures"]) == (2, 1)
    assert image_day["cost_usd"] == pytest.approx(0.25)
    assert image_day["request_ids"] == ["r2", "r3"] and image_day["unknown_exposure_request_ids"] == ["r5"]
    assert rows[("2026-12-18", "elevenlabs", "(no model)")]["characters"] == 1000


@pytest.mark.asyncio
async def test_the_report_reads_one_projects_records(db):
    for project, cost in (("proj-1", 0.2), ("proj-2", 9.0)):
        record = cost_ledger.priced_record(CostContext(project_id=project, task="t", call_key=project),
                                           provider="openai", model="gpt-6.2-sol", cost_usd=cost, estimated=False)
        await cost_ledger.record_operation(record)
    records = await cost_report.project_records("proj-1")
    assert [r["project_id"] for r in records] == ["proj-1"]
    assert cost_report.build_report(records)["totals"]["cost_usd"] == pytest.approx(0.2)


def test_the_cost_report_route_is_the_owners_only(db, monkeypatch):
    from fastapi import HTTPException

    from app.api.routes import cost_report as route

    async def access(project_id, user):
        if user.uid != "owner":
            raise HTTPException(status_code=403, detail={"code": "forbidden"})

    async def approved(project_id, db=None):
        return set()

    monkeypatch.setattr(route, "require_project_access", access)
    monkeypatch.setattr(cost_report, "approved_shot_ids", approved)
    app = FastAPI()
    app.include_router(route.router)
    caller = {"uid": "owner"}
    app.dependency_overrides[deps.get_current_user] = lambda: deps.CurrentUser(uid=caller["uid"], role="user")
    test = TestClient(app)
    assert test.get("/projects/proj-1/cost-report").json()["totals"]["calls"] == 0
    caller["uid"] = "stranger"
    assert test.get("/projects/proj-1/cost-report").status_code == 403


@pytest.mark.asyncio
async def test_a_tool_draw_that_charges_nothing_is_recorded(db):
    """C12/C13: the anime-background and 3D-render tools charge no credits; their draws are on the ledger only."""
    from app.providers.image.gemini import IMAGE_USAGE

    token = IMAGE_USAGE.set({"model": "gemini-3-pro-image-preview", "inputTokens": 1_000, "outputTokens": 1_120})
    try:
        await cost_ledger.record_tool_image(user_id="user-1", job_type="render_3d", task="render_3d_enhance",
                                            caller_key=True)
    finally:
        IMAGE_USAGE.reset(token)
    await cost_ledger.record_tool_image(user_id="user-1", job_type="anime_bg", task="anime_bg_image",
                                        provider="grok", flat_usd=0.02)
    docs = {d["task_type"]: d for d in db.ledger()}
    # gemini-3-pro-image: $2 input, $120 output per 1M: (1,000 x 2 + 1,120 x 120) / 1M = 0.1364
    assert docs["render_3d_enhance"]["actual_cost_usd"] == pytest.approx(0.1364)
    assert any("caller's own provider key" in n for n in docs["render_3d_enhance"]["notes"])
    assert docs["anime_bg_image"]["estimated_cost_usd"] == pytest.approx(0.02)
    assert docs["anime_bg_image"]["actual_cost_usd"] is None
    assert db.rows() == []  # nothing charged
