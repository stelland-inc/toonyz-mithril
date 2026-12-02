"""Audit P0.1 (VOX-01/02/06/13, PERF-08; intent rc3-a-refused-key-still-pays-for-renders).

On 2026-11-13 ElevenLabs answered 401 invalid_api_key. The key was found only at the first TTS call
of each clip; each clip then rendered silent on Seedance, was marked done, and the chain went on:
$9.76 for 16 silent clips. With RC3_PROVIDER_READINESS_ENABLED a provider's key is a precondition
of Generate, a refused voice stops the clip before Seedance and the chain with it, a refusal is
remembered so later calls fail fast, and a checker that cannot run never buys another render.
"""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import rc3_clip_jobs as clip_route
from app.models.job import Rc3ClipJobSubmitRequest
from app.services import provider_readiness as pr
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.rc3_lipsync import Skipped
from tests.test_lipsync_dialogue import SEED, Harness
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401  (fixture)
from tests.test_rc3_clip_lipsync import lip  # noqa: F401  (fixture)
from tests.test_rc3_lipsync_tts_booking import _prepare, tts  # noqa: F401  (fixture)

# Phase 0 P0-4e: these tests reach past the RC3 job routes' project check (tested on its own).
pytestmark = pytest.mark.usefixtures("rc3_project_access_allowed")

INVALID = 'ElevenLabs TTS error 401: {"detail":{"status":"invalid_api_key","message":"Invalid API key"}}'
QUOTA = 'ElevenLabs TTS error 401: {"detail":{"status":"quota_exceeded","message":"This request exceeds your quota"}}'


@pytest.fixture(autouse=True)
def no_redis(monkeypatch):
    """No Redis in tests: the process cache is the cache, and it starts empty."""
    import app.core.rate_limiter as rl

    def unavailable():
        raise ConnectionError("no redis in tests")

    monkeypatch.setattr(rl, "get_redis", unavailable)
    pr._local.clear()
    yield
    pr._local.clear()


@pytest.mark.parametrize("message,kind", [
    (INVALID, "auth"),
    (QUOTA, "quota"),
    ("ElevenLabs TTS error 403: forbidden", "auth"),
    ("ElevenLabs STT error 429: too_many_concurrent_requests", "rate_limited"),
    ('ElevenLabs TTS error 404: {"detail":{"status":"voice_not_found"}}', "voice_missing"),
    ("ElevenLabs STT error 503: upstream", "transient"),
    ("ElevenLabs TTS error 422: bad text", "other"),
])
def test_elevenlabs_errors_are_classified(message, kind):
    assert pr.classify_elevenlabs(message) == kind


class FakeResponse:
    def __init__(self, status, body):
        self.status_code, self._body = status, body

    def json(self):
        return self._body


class FakeClient:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    async def get(self, url, **kwargs):
        self.calls.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return FakeResponse(*answer)


@pytest.fixture
def keys(monkeypatch):
    settings = pr.get_settings()
    for name in ("elevenlabs_api_key", "ark_api_key", "gemini_api_key"):
        monkeypatch.setattr(settings, name, "set")
    return settings


@pytest.mark.asyncio
async def test_a_rejected_key_is_refused_and_remembered(keys):
    client = FakeClient({pr.ELEVENLABS_USER: (401, {"detail": {"status": "invalid_api_key"}})})
    record = await pr.check("elevenlabs", client=client)
    assert (record["status"], record["reason"]) == ("refused", "invalid_api_key")
    assert await pr.check("elevenlabs", client=FakeClient({})) == record  # cached: no second call


@pytest.mark.asyncio
async def test_quota_is_its_own_verdict(keys):
    client = FakeClient({pr.ELEVENLABS_USER: (200, {}),
                         pr.ELEVENLABS_SUBSCRIPTION: (200, {"character_count": 100, "character_limit": 100})})
    assert (await pr.check("elevenlabs", client=client))["status"] == "quota"
    pr._local.clear()
    client = FakeClient({pr.ELEVENLABS_USER: (401, {"detail": {"status": "quota_exceeded"}})})
    assert (await pr.check("elevenlabs", client=client))["status"] == "quota"


@pytest.mark.asyncio
async def test_a_good_key_reports_its_remaining_characters(keys):
    client = FakeClient({pr.ELEVENLABS_USER: (200, {}),
                         pr.ELEVENLABS_SUBSCRIPTION: (200, {"character_count": 40, "character_limit": 100})})
    record = await pr.check("elevenlabs", client=client)
    assert record["status"] == "ok" and record["remainingChars"] == 60


@pytest.mark.asyncio
async def test_a_failed_check_never_blocks_and_is_not_remembered(keys):
    client = FakeClient({pr.ARK_PROBE: TimeoutError("network")})
    assert (await pr.check("ark", client=client))["status"] == "error"
    assert "ark" not in pr._local


@pytest.mark.asyncio
async def test_a_missing_key_is_missing(monkeypatch):
    monkeypatch.setattr(pr.get_settings(), "ark_api_key", "")
    assert (await pr.check("ark", client=FakeClient({})))["status"] == "missing"


@pytest.mark.asyncio
async def test_the_ark_probe_passes_on_a_404(keys):
    assert (await pr.check("ark", client=FakeClient({pr.ARK_PROBE: (404, {})})))["status"] == "ok"


# --- what Generate asks ------------------------------------------------------------------------

def _plan(speaks: bool):
    return {"plan": {"jobs": [{"job_id": "J1", "shot_ids": ["SH1"]}]}, "speaks": speaks}


@pytest.fixture
def ready(monkeypatch):
    """Readiness answers from a table instead of the network; and the dialogue test is stubbed."""
    table = {"ark": "ok", "elevenlabs": "ok"}

    async def check(provider, **kwargs):
        return {"provider": provider, "status": table[provider], "reason": ""}

    monkeypatch.setattr(pr, "check", check)
    monkeypatch.setattr(pr, "plan_has_dialogue", lambda plan, *a, **k: plan["speaks"])
    monkeypatch.setattr(pr.get_settings(), "rc3_dialogue_lipsync_enabled", True)
    return table


@pytest.mark.asyncio
async def test_a_speaking_plan_needs_the_voice(ready):
    ready["elevenlabs"] = "refused"
    problem = await pr.plan_problem(_plan(True), {}, {})
    assert problem["code"] == pr.AUDIO_PROVIDER_UNAVAILABLE and problem["provider"] == "elevenlabs"
    assert "Nothing was rendered or charged" in problem["message"]
    assert await pr.plan_problem(_plan(False), {}, {}) is None  # no line, no voice needed
    assert await pr.plan_problem(_plan(True), {}, {}, audio_mode=pr.SILENT_DRAFT) is None
    assert await pr.plan_problem({**_plan(True), "audioMode": pr.SILENT_DRAFT}, {}, {}) is None


@pytest.mark.asyncio
async def test_seedance_is_always_needed_and_a_revoice_needs_only_the_voice(ready):
    ready["ark"] = "missing"
    assert (await pr.plan_problem(_plan(False), {}, {}))["code"] == pr.VIDEO_PROVIDER_UNAVAILABLE
    assert await pr.plan_problem(_plan(False), {}, {}, revoice=True) is None


# --- the clip stops before Seedance ------------------------------------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("reason", [rc3_lipsync.REASON_AUTH_FAILED, rc3_lipsync.REASON_QUOTA])
async def test_a_refused_voice_stops_the_clip_and_the_chain_before_seedance(lip, monkeypatch, reason):  # noqa: F811
    """VOX-T03."""
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", True)
    lip.job.rc3_chain = True
    lip.fakes.prepare_result = Skipped(reason)

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == [] or FakeSeedance.instances[0].submits == []
    for shot in ("SH1", "SH2", "SH3"):
        assert lip.runs.clips[shot]["status"] == "failed"
        assert lip.runs.clips[shot]["error"]["code"] == handler.VOICE_UNAVAILABLE
    assert lip.enqueued == []


@pytest.mark.asyncio
async def test_a_silent_draft_still_renders(lip, monkeypatch):  # noqa: F811
    """VOX-T04: the PD's explicit choice."""
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", True)
    lip.runs.plan["audioMode"] = pr.SILENT_DRAFT
    lip.fakes.prepare_result = Skipped(rc3_lipsync.REASON_AUTH_FAILED)
    await handler.process_rc3_clip("clip-SH1")
    assert lip.runs.clips["SH1"]["status"] == "done"
    assert lip.runs.clips["SH1"]["dialogueAudio"] == "none"


@pytest.mark.asyncio
async def test_without_the_gate_the_clip_ships_silent_as_before(lip):  # noqa: F811
    lip.fakes.prepare_result = Skipped(rc3_lipsync.REASON_AUTH_FAILED)
    await handler.process_rc3_clip("clip-SH1")
    assert lip.runs.clips["SH1"]["status"] == "done"


# --- prepare: quota and the breaker ------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_quota_error_is_not_reported_as_a_rejected_key(tts, tmp_path, monkeypatch):  # noqa: F811
    async def out_of_quota(*a, **k):
        raise RuntimeError(QUOTA)

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", out_of_quota)
    out = await _prepare(tts, tmp=str(tmp_path))
    assert isinstance(out, Skipped) and out.reason == rc3_lipsync.REASON_QUOTA


@pytest.mark.asyncio
async def test_a_known_refusal_fails_fast_without_a_tts_call(tts, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(rc3_lipsync.get_settings(), "rc3_provider_readiness_enabled", True)
    calls = []

    async def rejected(*a, **k):
        calls.append(1)
        raise RuntimeError(INVALID)

    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", rejected)
    first = await _prepare(tts, tmp=str(tmp_path))
    second = await _prepare(tts, tmp=str(tmp_path))
    assert first.reason == second.reason == rc3_lipsync.REASON_AUTH_FAILED
    assert len(calls) == 1  # the second clip never called ElevenLabs


# --- the lip-sync loop: a checker that cannot run buys no render -------------------------------

@pytest.mark.asyncio
@pytest.mark.parametrize("error", ["ElevenLabs STT error 401: invalid_api_key", "ElevenLabs STT error 503: upstream"])
async def test_a_checker_outage_costs_no_regeneration(tmp_path, error):
    """VOX-T12 / VOX-T13."""
    h = Harness(tmp_path, [SEED, SEED, SEED])

    async def down(data, name):
        raise RuntimeError(error)

    h.transcribe = down
    r = await h.run()
    assert h.submits == 1 and r.renders == 1
    assert r.status == "fallback" and r.reason == "checker_unavailable"


@pytest.mark.asyncio
async def test_a_render_the_checker_cannot_read_still_regenerates(tmp_path):
    h = Harness(tmp_path, [SEED, SEED])
    calls = []

    async def flaky(data, name):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("ElevenLabs alignment returned no words")  # not an HTTP answer
        return await Harness.transcribe(h, data, name)

    h.transcribe = flaky
    r = await h.run()
    assert h.submits == 2 and r.status == "applied"


# --- the Generate route ------------------------------------------------------------------------

class _Queue:
    def __init__(self):
        self.created = []

    async def create_rc3_clip_job(self, request, user_id):
        self.created.append(request)
        return SimpleNamespace(id="clip-1", status="pending", created_at=datetime.now(UTC))


class _Runs:
    def __init__(self):
        self.plan = {"plan": {"jobs": [{"job_id": "J1", "shot_ids": ["SH1"]}, {"job_id": "J2", "shot_ids": ["SH2"]}]}}
        self.updates = []

    async def get_video_plan(self, *ids):
        return self.plan

    async def get_direction(self, *ids):
        return {}

    async def get_run(self, *ids):
        return {"script": {}}

    async def update_video_plan(self, *args):
        self.updates.append(args[-1])
        self.plan.update(args[-1])


USER = SimpleNamespace(uid="u1", email="")


@pytest.fixture
def route(monkeypatch, ready):
    state = SimpleNamespace(module=clip_route, queue=_Queue(), runs=_Runs(), kiq=[], shots=[])
    monkeypatch.setattr(clip_route, "get_job_queue_service", lambda: state.queue)
    monkeypatch.setattr(clip_route, "get_rc3_run_service", lambda: state.runs)
    monkeypatch.setattr(clip_route.get_settings(), "rc3_provider_readiness_enabled", True)

    async def kiq(job_id):
        state.kiq.append(job_id)

    monkeypatch.setattr(clip_route.process_rc3_clip_job, "kiq", kiq)

    def speaks(plan, direction, script, shot_ids=None):
        state.shots.append(shot_ids)
        return True

    monkeypatch.setattr(pr, "plan_has_dialogue", speaks)
    return state


def _request(**kw):
    return Rc3ClipJobSubmitRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s",
                                   plan_id="v", shot_id="SH1", chain=True, **kw)


@pytest.mark.asyncio
async def test_generate_is_refused_with_a_reason_and_nothing_is_queued(route, ready):
    """VOX-T01."""
    ready["elevenlabs"] = "refused"
    with pytest.raises(HTTPException) as refused:
        await clip_route.submit_rc3_clip_job(_request(), USER)
    assert refused.value.status_code == 409
    assert refused.value.detail["code"] == pr.AUDIO_PROVIDER_UNAVAILABLE
    assert route.queue.created == [] and route.kiq == []
    assert route.shots == [{"SH1", "SH2"}]  # Generate checks every shot from this one on


@pytest.mark.asyncio
async def test_a_silent_draft_is_recorded_on_the_plan_and_generates(route, ready):
    ready["elevenlabs"] = "refused"
    await clip_route.submit_rc3_clip_job(_request(audio_mode="silent_draft"), USER)
    assert route.runs.plan["audioMode"] == "silent_draft" and route.runs.updates[0]["audioModeBy"] == "u1"
    assert route.kiq == ["clip-1"]


@pytest.mark.asyncio
async def test_a_ready_plan_generates_as_before(route):
    await clip_route.submit_rc3_clip_job(_request(), USER)
    assert route.kiq == ["clip-1"] and route.runs.updates == []
