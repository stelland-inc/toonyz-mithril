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
from tests.test_rc3_inflight import runs  # noqa: F401 - the run service fake is a fixture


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
    # Without the split, all input is priced at the picture rate: an upper bound, so an estimate, never "actual".
    [upper] = cost_ledger.image_records(CostContext(task="k"), {**call, "inputTextTokens": None,
                                                                "inputImageTokens": None}, provider="openai")
    assert upper.estimated_cost_usd == pytest.approx((1_500 * 8 + 4_000 * 30) / 1e6)
    assert upper.actual_cost_usd is None and upper.cost_source == cost_ledger.PRICE_TABLE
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
    # One booking charges; the others find its ledger record and charge nothing (and say so).
    assert sorted(results) == ["booked"] + [cost_ledger.DUPLICATE] * 4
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
    # The same attempts reported again: those with a provider request id are recognised and charged nothing; the
    # timeout (no id) cannot be told from a new call, so it is a new uncharged record (it was never charged).
    await rc3_calls.book_rc3_call(job, provider_id="openai", model="gpt-6.2-sol", task="rc3_direction",
                                  usage=None, attempts=attempts, call_key="runs/run-1/direction.json")
    assert len(db.ledger()) == 5 and len(db.rows()) == 2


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
    report = cost_report.build_report(records, approved_shots={"S01_SH01"}, include_calls=True)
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
    records, truncated = await cost_report.project_records("proj-1")
    assert [r["project_id"] for r in records] == ["proj-1"] and truncated is False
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


# ------------------------------------------------------------------------------------------------- review round 2


def _gemini_draw() -> dict:
    # A Gemini draw's IMAGE_USAGE: no request id, so nothing outside the job names it.
    return {"model": "gemini-3-pro-image", "inputTokens": 1_000, "outputTokens": 1_120}


def test_two_draws_of_one_job_are_two_operations():
    """R2-1: a prop or character sheet style retry draws again inside the same job: a second paid call, a second id."""
    from app.workers.handlers import rc3_calls

    job = _job(type=SimpleNamespace(value="prop_design_sheet"), prop_id="prop-7")
    first = rc3_calls.image_ledger(job, "gemini", task="character_sheet_image", call=_gemini_draw())
    retry = rc3_calls.image_ledger(job, "gemini", task="character_sheet_image", call=_gemini_draw())
    assert first.operation_id != retry.operation_id
    # The prop sheet handler names each draw with its own key, never the prop id alone.
    import inspect

    from app.workers.handlers import prop_design_sheet_generation as handler

    source = inspect.getsource(handler)
    assert source.count('#{uuid.uuid4().hex}"') == 2 and 'call_key=getattr(job, "prop_id", None)' not in source


def rc3_calls_image(job) -> str:
    from app.workers.handlers import rc3_calls

    return rc3_calls.image_ledger(job, "gemini", task="keyframe_image", call=_gemini_draw()).operation_id


def test_a_job_the_reaper_requeued_is_a_new_execution():
    """R2-2: ``reclaim_rc3_job`` bumps only ``reclaim_count``; the re-run's calls are new operations."""
    first = CostContext.from_job(_job(reclaim_count=0), task="keyframe_image", call_key="S02_SH03")
    again = CostContext.from_job(_job(reclaim_count=1), task="keyframe_image", call_key="S02_SH03")
    assert first.job_execution != again.job_execution
    assert (cost_ledger.operation_id(first, task="keyframe_image", call_key="S02_SH03", attempt=1)
            != cost_ledger.operation_id(again, task="keyframe_image", call_key="S02_SH03", attempt=1))
    # A job document with no reclaim count (every job before it) is its first execution.
    assert CostContext.from_job(_job(), task="t").job_execution == first.job_execution
    # ``JobDocument`` does not carry ``reclaim_count`` today: a re-run's calls are new operations through their fresh
    # call keys (no external id), whatever the context says.
    rerun = [rc3_calls_image(_job()) for _ in range(2)]
    assert rerun[0] != rerun[1]


def test_a_provider_request_id_names_the_operation_wherever_it_is_reported():
    ctx = CostContext.from_job(_job(), task="story_analysis")
    elsewhere = CostContext.from_job(_job(id="job-2", retry_count=3), task="story_analysis")
    assert (cost_ledger.operation_id(ctx, task="story_analysis", call_key="a", attempt=1, request_id="req_1")
            == cost_ledger.operation_id(elsewhere, task="story_analysis", call_key="b", attempt=1, request_id="req_1"))


def test_only_already_exists_is_a_duplicate():
    """R2-3: ``Aborted`` (contention) is a ``Conflict`` subclass like ``AlreadyExists``, and is not a duplicate."""
    from google.api_core.exceptions import Aborted, AlreadyExists, Conflict

    assert cost_ledger._already_exists(AlreadyExists("exists"))
    assert not cost_ledger._already_exists(Aborted("contention"))
    assert not cost_ledger._already_exists(Conflict("conflict"))


async def _book(db, record, cost=0.01) -> bool:
    with cost_ledger.ledger_scope(record):
        return await db.service.record_credit(user_id="user-1", project_id="proj-1", job_id="job-1",
                                              job_type="rc3_script", provider_id="gemini_text", cost_usd=cost,
                                              update_job_doc=False)


def _text(key="k"):
    return cost_ledger.text_record(CostContext.from_job(_job(), task="story_analysis", call_key=key),
                                   provider="gemini", model="gemini-3.8-flash",
                                   usage=_usage(input_tokens=1_000, output_tokens=100))


@pytest.mark.asyncio
async def test_a_charged_operation_reported_again_is_skipped_with_a_warning(db, caplog):
    record = _text()
    assert await _book(db, record) is True
    assert await _book(db, record) is False
    assert len(db.ledger()) == 1 and len(db.rows()) == 1
    assert "already booked (charged); not charged again" in caplog.text


@pytest.mark.asyncio
async def test_a_booking_cut_off_before_its_credit_row_is_finished_once(db, monkeypatch):
    """R2-3: the worker died between the ledger record and the credit row. The next report of the operation (after the
    grace period) charges it, under the row id the record names; a third report charges nothing."""
    from datetime import UTC, datetime, timedelta

    record = _text()
    record.credit_transaction_id, record.booked_usd = "tx-lost", 0.01
    record.created_at = (datetime.now(UTC) - timedelta(seconds=cost_ledger.CHARGE_GRACE_SECONDS + 5)).isoformat()
    assert await cost_ledger.record_operation(record) == cost_ledger.WRITTEN  # ... and then the crash
    assert db.rows() == []
    assert await _book(db, _text()) is True
    [row] = db.rows()
    assert row["id"] == "tx-lost" and row["cost_usd"] == pytest.approx(0.01)
    assert await _book(db, _text()) is False
    assert len(db.rows()) == 1 and len(db.ledger()) == 1


@pytest.mark.asyncio
async def test_a_booking_still_being_written_is_not_charged_twice(db, caplog):
    record = _text()
    record.credit_transaction_id = "tx-writing"  # another worker: ledger record written a moment ago, row not yet
    assert await cost_ledger.record_operation(record) == cost_ledger.WRITTEN
    assert await _book(db, _text()) is False
    assert db.rows() == [] and "already booked (in_flight)" in caplog.text


@pytest.mark.asyncio
async def test_an_unreadable_earlier_booking_charges_nothing(db, monkeypatch):
    record = _text()
    await _book(db, record)

    async def unreadable(operation_id, *, db=None, now=None):
        return cost_ledger.CHARGE_UNREADABLE, None

    monkeypatch.setattr(cost_ledger, "earlier_charge", unreadable)
    assert await _book(db, _text()) is False and len(db.rows()) == 1


def test_a_duplicate_report_adds_nothing_to_the_routes_total(client, db):
    body = {"model": "gpt-6.2-sol", "input_tokens": 1_200, "output_tokens": 300, "job_type": "bg_analyze",
            "provider_id": "openai", "operation_key": "call-9"}
    assert client.post("/credits/record", json=body).json()["cost_usd"] > 0
    assert client.post("/credits/record", json=body).json() == {"recorded": True, "cost_usd": 0.0}


def test_the_route_keeps_the_reported_attempt_of_a_picture(client, db):
    """R2-9: a flat-priced picture's completed attempt keeps its own number and request id."""
    body = {"job_type": "background", "provider_id": "gemini", "cost_kind": "image", "operation_key": "draw-1",
            "attempts": [
                {"attempt": 1, "provider": "gemini", "model": "gemini-3-pro-image", "status": "failed",
                 "http_status": 503, "error_kind": "http", "request_id": None},
                {"attempt": 2, "provider": "gemini", "model": "gemini-3-pro-image", "status": "completed",
                 "usage": None, "request_id": "req_draw"},
            ]}
    client.post("/credits/record", json=body)
    ledger = {d["attempt"]: d for d in db.ledger()}
    assert sorted(ledger) == [1, 2]
    assert (ledger[2]["status"], ledger[2]["provider_request_id"]) == ("completed", "req_draw")
    assert len(db.rows()) == 1


def test_unreported_usage_stays_unknown_and_never_actual():
    """R2-5: a field the provider did not report stays None; a call with no usage at all is never "actual"."""
    gemini = cost_ledger.text_record(CostContext(task="t"), provider="gemini", model="gemini-3.8-flash",
                                     usage={"input_tokens": 10, "output_tokens": 5})
    assert (gemini.reasoning_tokens, gemini.cached_input_tokens, gemini.input_image_tokens) == (None, None, None)
    nothing = cost_ledger.text_record(CostContext(task="t"), provider="gemini", model="gemini-3.8-flash",
                                      usage={"input_tokens": 0, "output_tokens": 0})
    assert nothing.actual_cost_usd is None and nothing.cost_source == cost_ledger.UNKNOWN
    # A Gemini ``Usage`` holds 0 for counts Gemini does not report: they read as unreported.
    from app.providers.llm.base import Usage

    usage = cost_ledger.token_usage(Usage(10, 5, 15, provider="gemini"))
    assert (usage.cached_input_tokens, usage.reasoning_tokens, usage.input_image_tokens) == (None, None, None)
    # OpenAI reports its breakdown, 0 included.
    assert cost_ledger.token_usage(Usage(10, 5, 15, provider="openai")).cached_input_tokens == 0
    # The frontend's AiUsage names its provider and holds 0 the same way.
    reported = cost_ledger.token_usage({"input_tokens": 10, "output_tokens": 5, "cached_input_tokens": 0,
                                        "reasoning_tokens": 0, "provider": "gemini"})
    assert (reported.cached_input_tokens, reported.reasoning_tokens) == (None, None)


def test_a_frontend_body_with_no_usage_is_not_actual(client, db):
    client.post("/credits/record", json={"model": "gemini-3.8-flash", "job_type": "prop_detect",
                                         "project_id": "proj-1"})
    [doc] = db.ledger()
    assert doc["actual_cost_usd"] is None and doc["cost_source"] == cost_ledger.UNKNOWN
    assert doc["input_image_tokens"] is None


def test_openai_picture_cached_input_by_hand():
    """R2-6: 600 text (200 of it cached) + 1,000 picture (300 of it cached... none left after text: cached 200 comes
    off the text first) in, 4,000 out:
    (400 x 5 + 200 x 1.25 + 1,000 x 8 + 4,000 x 30) / 1M = (2,000 + 250 + 8,000 + 120,000) / 1M = 0.13025"""
    call = {"model": "gpt-image-2.6-sunburst", "inputTokens": 1_600, "outputTokens": 4_000, "inputTextTokens": 600,
            "inputImageTokens": 1_000, "cachedInputTokens": 200}
    [record] = cost_ledger.image_records(CostContext(task="k"), call, provider="openai")
    assert record.actual_cost_usd == pytest.approx(0.13025) and record.cached_input_tokens == 200
    # More cached than text: the rest at the cached picture rate.
    # (0 x 5 + 600 x 1.25 + 700 x 8 + 300 x 2 + 4,000 x 30) / 1M = (750 + 5,600 + 600 + 120,000) / 1M = 0.12695
    [more] = cost_ledger.image_records(CostContext(task="k"), {**call, "cachedInputTokens": 900}, provider="openai")
    assert more.actual_cost_usd == pytest.approx(0.12695)


def test_the_openai_provider_hands_its_input_split_to_the_ledger():
    from app.providers.image.openai import OpenAIImageProvider

    usage = {"input_tokens": 1_600, "output_tokens": 4_000,
             "input_tokens_details": {"text_tokens": 600, "image_tokens": 1_000, "cached_tokens": 200}}
    call = OpenAIImageProvider()._usage_fields(usage, "req_x")
    assert (call["inputTextTokens"], call["inputImageTokens"], call["cachedInputTokens"]) == (600, 1_000, 200)
    [record] = cost_ledger.image_records(CostContext(task="k"), {**call, "model": "gpt-image-2.6-sunburst"},
                                         provider="openai")
    assert record.actual_cost_usd == pytest.approx(0.13025)


def test_a_charged_failed_openai_picture_is_priced_from_its_split():
    """An OpenAI reply with usage and no picture: the call-level split prices it, not a ``Usage`` that holds 0."""
    from app.providers.llm.base import Usage

    call = {"model": "gpt-image-2.6-sunburst", "inputTokens": 1_500, "outputTokens": 4_000, "inputTextTokens": 500,
            "inputImageTokens": 1_000, "requestId": "req_f",
            "attempts": [{"attempt": 1, "status": "failed", "error_kind": "invalid_reply", "http_status": 200,
                          "request_id": "req_f", "usage": Usage(1_500, 4_000, 5_500, provider="openai",
                                                                model="gpt-image-2.6-sunburst")}]}
    [record] = cost_ledger.image_records(CostContext(task="k"), call, provider="openai")
    assert record.status == cost_ledger.FAILED_CHARGED and record.actual_cost_usd == pytest.approx(0.1305)


def test_a_failed_and_a_finished_render_of_one_task_are_two_records():
    """R2-8: a render first written as failed (the poll gave up) that later finishes is not swallowed."""
    from app.workers.handlers import rc3_clip_generation as clip

    job = _job(type=SimpleNamespace(value="rc3_clip"))
    finished = clip._render_ledger(job, 250_000, "task-9", 5)
    ctx = CostContext.from_job(job, task="video_render").replace(job_execution=None)
    [failed] = cost_ledger.records_from_attempts(ctx, [{"attempt": 1, "status": "failed", "request_id": "task-9"}],
                                                 provider="seedance", model=clip.SEEDANCE_MODEL, call_key="task-9")
    assert failed.operation_id != finished.operation_id
    # ... and the finished render is still booked once however often it is polled.
    assert clip._render_ledger(_job(type=job.type, retry_count=2), 250_000, "task-9", 5).operation_id == \
        finished.operation_id


@pytest.mark.asyncio
async def test_call_stage_books_each_attempt_the_provider_reports(db, monkeypatch):
    """R2-4: the RC3 text path. A 429 then a success: two records, one charge at the success's usage."""
    from app.providers.llm.base import CALL_ATTEMPTS, Usage, now_iso, record_attempt
    from app.workers.handlers import rc3_calls

    async def no_upload(key, payload, **_):
        return None

    monkeypatch.setattr(rc3_calls, "upload_json_object", no_upload)

    class Provider:
        async def generate_structured(self, model, prompt, schema, **kwargs):
            attempts = CALL_ATTEMPTS.get()
            record_attempt(attempts, provider="openai", model=model, started_at=now_iso(), error="HTTP 429",
                           error_kind="http", http_status=429, request_id="r1")
            usage = Usage(2_000, 500, 2_500, reasoning_tokens=100, provider="openai", model=model, request_id="r2")
            record_attempt(attempts, provider="openai", model=model, started_at=now_iso(), usage=usage)
            return {}, usage

    class Template:
        id, version = "t", "v1"

        def render(self):
            return "system"

    async def update(fields):
        return None

    recorder = rc3_calls.CallRecorder("rc3/proj-1/run-1", update, job=_job(type=SimpleNamespace(value="rc3_script")))
    with pytest.raises(rc3_calls.RunStoppedError):  # {} is not a story pack: still a billed call
        await rc3_calls.call_stage(recorder, provider=Provider(), provider_id="openai", model="gpt-6.2-sol",
                                   api_key="k", template=Template(), stage="story_analysis", schema_name="story",
                                   file_name="01.json", payload={})
    ledger = {d["attempt"]: d for d in db.ledger()}
    assert (ledger[1]["status"], ledger[2]["status"]) == ("failed_uncharged", "completed")
    assert (ledger[1]["provider_request_id"], ledger[2]["provider_request_id"]) == ("r1", "r2")
    [row] = db.rows()
    assert row["cost_usd"] == pytest.approx((2_000 * 2 + 500 * 10) / 1e6) and row["provider_id"] == "openai_text"


@pytest.mark.asyncio
async def test_a_failed_gemini_draw_lists_its_attempt_for_the_ledger(db, monkeypatch):
    """R2-4: the Gemini image provider writes a failed draw's attempt, as the OpenAI one does; the frame handler's
    ``book_rc3_image_failures`` records it. A refusal with no usage is uncharged; usage with no picture is charged."""
    from contextlib import asynccontextmanager

    from app.core.errors import ContentPolicyBlockedError
    from app.providers.image import gemini as gemini_module
    from app.providers.image.base import ImageGenerateRequest
    from app.providers.image.gemini import IMAGE_USAGE, GeminiImageProvider
    from app.workers.handlers import rc3_calls

    class Types:
        class Part:
            from_text = staticmethod(lambda text: SimpleNamespace(text=text))
            from_bytes = staticmethod(lambda data, mime_type: SimpleNamespace(data=data))

        Content = staticmethod(lambda role, parts: SimpleNamespace(role=role, parts=parts))
        GenerateContentConfig = staticmethod(lambda **kw: SimpleNamespace(**kw))
        ImageConfig = staticmethod(lambda **kw: SimpleNamespace(**kw))

    @asynccontextmanager
    async def no_limit(_name):
        yield

    replies: list = []

    class Models:
        def generate_content(self, model, contents, config):
            return replies.pop(0)

    monkeypatch.setattr(gemini_module, "types", Types)
    monkeypatch.setattr(gemini_module, "distributed_rate_limit", no_limit)
    monkeypatch.setattr(gemini_module.genai, "Client", lambda api_key: SimpleNamespace(models=Models()))
    blocked = SimpleNamespace(candidates=[SimpleNamespace(content=None,
                                                          finish_reason=SimpleNamespace(name="IMAGE_SAFETY"))],
                              usage_metadata=None, prompt_feedback=None, text=None)
    empty = SimpleNamespace(candidates=[SimpleNamespace(content=None, finish_reason=SimpleNamespace(name="STOP"))],
                            usage_metadata=SimpleNamespace(prompt_token_count=1_000, candidates_token_count=1_120,
                                                           thoughts_token_count=None),
                            prompt_feedback=None, text=None)
    job = _job()

    async def draw(reply, error):
        replies.append(reply)
        with pytest.raises(error):
            await GeminiImageProvider().generate_image(ImageGenerateRequest(prompt="a quiet harbour"), "key")
        listed = IMAGE_USAGE.get()
        await rc3_calls.book_rc3_image_failures(job, "gemini", task="keyframe_image")
        return listed

    refused = await draw(blocked, ContentPolicyBlockedError)
    assert [a["status"] for a in refused["attempts"]] == ["failed"] and refused["attempts"][0]["usage"] is None
    nothing_drawn = await draw(empty, RuntimeError)
    assert nothing_drawn["attempts"][0]["usage"].input_tokens == 1_000
    statuses = sorted(d["status"] for d in db.ledger())
    assert statuses == ["failed_charged", "failed_uncharged"]
    [row] = db.rows()  # only the reply that came back with usage is charged: (1,000 x 2 + 1,120 x 120) / 1M
    assert row["cost_usd"] == pytest.approx(0.1364)


@pytest.mark.asyncio
async def test_approved_images_count_the_latest_storyboard_of_each_shot(db):
    """R2-9: a shot approved in an old storyboard and redrawn unapproved in a newer one is not approved."""
    base = ("projects", "proj-1", "rc3Runs", "run-1", "directions", "d-1", "storyboards")
    db.docs[("projects", "proj-1")] = {}
    db.docs[base[:4]] = {}
    db.docs[base[:6]] = {}
    db.docs[(*base, "sb-old")] = {"createdAt": "2026-12-16T00:00:00+00:00"}
    db.docs[(*base, "sb-new")] = {"createdAt": "2026-12-17T00:00:00+00:00"}
    db.docs[(*base, "sb-old", "frames", "S01_SH01")] = {"approval": {"by": "owner"}}
    db.docs[(*base, "sb-old", "frames", "S01_SH02")] = {"approval": {"by": "owner"}}
    db.docs[(*base, "sb-new", "frames", "S01_SH01")] = {"approval": None}
    assert await cost_report.approved_shot_ids("proj-1") == {"S01_SH02"}


@pytest.mark.asyncio
async def test_the_report_read_is_bounded_and_says_when_it_stopped(db):
    for n in range(3):
        record = cost_ledger.priced_record(CostContext(project_id="proj-1", task="t", call_key=f"k{n}"),
                                           provider="openai", model="gpt-6.2-sol", cost_usd=0.1, estimated=False)
        await cost_ledger.record_operation(record)
    records, truncated = await cost_report.project_records("proj-1", limit=2)
    assert len(records) == 2 and truncated is True
    report = cost_report.build_report(records, truncated=truncated)
    assert report["truncated"] is True and "calls" not in report  # the per-call table is opt-in
    assert "calls" in cost_report.build_report(records, include_calls=True)


def test_the_script_estimate_counts_the_narrative_plan_call():
    """R2-10: with ``rc4_narrative_plan_enabled`` Step 2 makes one more call."""
    from app.core import credit_limit

    plain = credit_limit.estimate_usd("rc3_script")
    assert plain == credit_limit.JOB_ESTIMATE_USD["rc3_script"]
    assert credit_limit.estimate_usd("rc3_script", {"narrative_plan": False}) == plain
    assert credit_limit.estimate_usd("rc3_script", {"narrative_plan": True}) == pytest.approx(
        plain + credit_limit.NARRATIVE_PLAN_USD)
    assert 0.10 <= credit_limit.NARRATIVE_PLAN_USD <= 0.25


@pytest.mark.asyncio
async def test_the_running_jobs_hold_the_narrative_plan_call(monkeypatch, runs):  # noqa: F811
    from datetime import UTC, datetime

    from app.core import credit_limit
    from app.services import rc3_inflight
    from tests.test_rc3_inflight import _db

    job = SimpleNamespace(id="s-1", to_dict=lambda: {"type": "rc3_script", "created_at": datetime.now(UTC)})
    store, _ = _db([job])
    monkeypatch.setattr(rc3_inflight, "get_db", lambda: store)
    monkeypatch.setattr(rc3_inflight, "_narrative_plan_on", lambda: False)
    assert await rc3_inflight.committed_usd("u") == pytest.approx(credit_limit.JOB_ESTIMATE_USD["rc3_script"])
    monkeypatch.setattr(rc3_inflight, "_narrative_plan_on", lambda: True)
    assert await rc3_inflight.committed_usd("u") == pytest.approx(
        credit_limit.JOB_ESTIMATE_USD["rc3_script"] + credit_limit.NARRATIVE_PLAN_USD)


@pytest.mark.asyncio
async def test_the_spend_gate_estimates_step_2_with_the_narrative_switch(monkeypatch):
    from fastapi import HTTPException

    from app.api import rc3_spend

    class Service:
        async def is_admin(self, uid):
            return False

        async def get_user_summary(self, uid):
            return {"granted_usd": 0.30, "total_used_usd": 0.0}

    async def nothing_running(uid):
        return 0.0

    monkeypatch.setattr(rc3_spend, "get_credits_service", lambda: Service())
    monkeypatch.setattr(rc3_spend, "committed_usd", nothing_running)
    settings = SimpleNamespace(credit_limit_enabled=True, rc4_narrative_plan_enabled=False)
    monkeypatch.setattr(rc3_spend, "get_settings", lambda: settings)
    await rc3_spend.enforce_spend("u", "rc3_script")  # $0.17 fits $0.30
    settings.rc4_narrative_plan_enabled = True
    with pytest.raises(HTTPException) as refused:  # $0.17 + $0.25 does not
        await rc3_spend.enforce_spend("u", "rc3_script")
    assert refused.value.status_code == 402
