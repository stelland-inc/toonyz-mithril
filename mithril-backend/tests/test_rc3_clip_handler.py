"""#983 step 6 — RC3 clip handler: budget → Seedance submit → poll → upload → clip doc → chain."""

import copy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.models.job import JobStatus, JobType
from app.models.provider import VideoStatusResult, VideoSubmitResult
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_clip_generation as handler

SHOTS = ["SH1", "SH2", "SH3"]
PLAN = {
    "jobs": [
        {
            "job_id": f"VJ-{s}",
            "shot_ids": [s],
            "request_duration_sec": 8,
            "reference_ids": ["CHAR:P1", "BG:L1"],
        }
        for s in SHOTS
    ]
}
GENERATION = {
    "jobs": [
        {"job_id": f"VJ-{s}", "shot_ids": [s], "provider_prompt": f"Prompt {s}."} for s in SHOTS
    ]
}
PREFIX = "rc3/proj-1/run-1/video/plan-1/clips"
# #1216: the clip fields that name the video model; the older "equals the base" recordings do not have them.
MODEL_FIELDS = frozenset({"videoProvider", "drawnProvider"})


class FakeCredits:
    """#1014: records ledger rows; ``raises`` simulates a ledger outage."""

    def __init__(self):
        self.rows = []
        self.raises = False
        self.admin = False
        self.doc: dict = {}

    async def is_admin(self, user_id):
        return self.admin

    async def get_user_summary(self, user_id):
        return self.doc

    async def record_credit(self, **kwargs):
        if self.raises:
            raise RuntimeError("ledger down")
        self.rows.append(kwargs)


class FakeSeedance:
    instances = []
    statuses = None
    tokens = 1_000_000
    failure = "moderation"

    def __init__(self):
        self.submits = []
        self.polls = 0
        FakeSeedance.instances.append(self)

    def get_constraints(self):
        return SimpleNamespace(polling=SimpleNamespace(interval_ms=0, max_attempts=3))

    async def submit_job(self, request, api_key):
        self.submits.append((request, api_key))
        return VideoSubmitResult(job_id=f"task-{len(FakeSeedance.instances)}")

    async def check_status(self, job_id, api_key):
        self.polls += 1
        wanted = (FakeSeedance.statuses or ["completed"])[min(self.polls - 1, len(FakeSeedance.statuses or [1]) - 1)]
        if wanted == "failed":
            return VideoStatusResult(job_id=job_id, status="failed", error=FakeSeedance.failure)
        if wanted == "completed":
            return VideoStatusResult(job_id=job_id, status="completed", total_tokens=FakeSeedance.tokens)
        return VideoStatusResult(job_id=job_id, status="running")

    async def download_video(self, job_id, api_key):
        return b"mp4"


class FakeQueue:
    def __init__(self, job):
        self.jobs = {job.id: job}
        self.statuses = []
        self.failures = []
        self.created = []
        self.refuse = None

    async def get_job(self, job_id):
        return self.jobs.get(job_id)

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))

    async def create_rc3_clip_job(self, request, user_id):
        if self.refuse:
            raise self.refuse
        self.created.append(request)
        job = make_job(f"clip-{request.shot_id}", request.shot_id, chain=request.chain)
        self.jobs[job.id] = job
        return job


class FakeRuns:
    def __init__(self):
        self.storyboard = {"storyboardDigest": "sd", "storyboard": {"frames": [{"shot_id": s, "start_state": "S", "visual_instruction": "V"} for s in SHOTS]}}
        self.frames = [
            {
                "shotId": s,
                "status": "done",
                "imageKey": f"k-{s}",
                "prompt": "S\n\nV",
                "imageUrl": f"https://cdn/{s}.png",
                "approval": {"imageKey": f"k-{s}", "storyboardDigest": "sd"},
            }
            for s in SHOTS
        ]
        self.run = {"views": {"scriptDigest": "d0"}}
        self.direction = {
            "scriptDigest": "d0",
            "assetSources": {
                "CHAR:P1": {"name": "P1", "imageRef": "https://cdn/p1.png"},
                "BG:L1": {"name": "Alley", "imageRef": "https://cdn/l1.png"},
            }
        }
        self.plan = {
            "status": "ready",
            "plan": PLAN,
            "generation": GENERATION,
            "budgetUsd": 10.0,
            "aspectRatio": "16:9",
            "storyboardDigest": "sd",
        }
        self.clips = {
            s: {"shotId": s, "order": i, "status": "queued"} for i, s in enumerate(SHOTS)
        }
        self.writes = []
        self.props = []
        self.backgrounds = []

    async def list_character_props(self, project_id):
        return self.props

    async def list_object_props(self, project_id):
        return []

    async def list_backgrounds(self, project_id):
        return self.backgrounds

    async def get_run(self, *args):
        return self.run

    async def get_direction(self, *args):
        return self.direction

    async def get_storyboard(self, *args):
        return self.storyboard

    async def get_video_plan(self, *args):
        return self.plan

    async def list_frames(self, *args):
        return self.frames

    async def list_clips(self, *args):
        return sorted(self.clips.values(), key=lambda c: c["order"])

    async def upsert_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields):
        assert "approval" not in fields
        self.writes.append((shot_id, fields))
        self.clips.setdefault(shot_id, {"shotId": shot_id, "order": 0}).update(fields)


def make_job(job_id="clip-SH1", shot="SH1", chain=False):
    return SimpleNamespace(
        id=job_id,
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        rc3_storyboard_id="sb-1",
        rc3_plan_id="plan-1",
        rc3_shot_id=shot,
        rc3_chain=chain,
        user_id="u1",
        type=JobType.RC3_CLIP,
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )


class FakeIdConverter:
    def __init__(self, glossary=None, fail=False):
        self.glossary = glossary
        self.fail = fail

    async def get_data(self, project_id):
        if self.fail:
            raise RuntimeError("firestore down")
        return {"glossary": self.glossary} if self.glossary is not None else None


@pytest.fixture
def env(monkeypatch):
    FakeSeedance.instances = []
    FakeSeedance.statuses = None
    FakeSeedance.tokens = 1_000_000
    FakeSeedance.failure = "moderation"
    job = make_job()
    queue = FakeQueue(job)
    runs = FakeRuns()
    converter = FakeIdConverter([{"type": "CHARACTER", "name": "Elisa", "variants": [{"id": "P1"}]}])
    state = SimpleNamespace(
        job=job, queue=queue, runs=runs, json={}, videos={}, enqueued=[], converter=converter
    )

    async def upload_json(key, payload, **_):
        state.json[key] = payload

    async def upload_video(data, key, content_type="video/mp4"):
        state.videos[key] = data
        return f"https://cdn/{key}"

    async def enqueue(job_id):
        state.enqueued.append(job_id)

    state.credits = FakeCredits()
    monkeypatch.setattr(rc3_calls, "get_credits_service", lambda: state.credits)
    # record_tts_credit (shared with the audio stages) imports the service lazily.
    monkeypatch.setattr("app.services.credits.get_credits_service", lambda: state.credits)
    # #1053 step 16: unfinished jobs held against the balance; none unless a test says so.
    state.committed = AsyncMock(return_value=0.0)
    monkeypatch.setattr("app.services.rc3_inflight.committed_usd", state.committed)
    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(handler, "get_id_converter_service", lambda: state.converter)
    monkeypatch.setattr(handler, "SeedanceProvider", FakeSeedance)
    monkeypatch.setattr(handler, "upload_json_object", upload_json)
    monkeypatch.setattr(handler, "upload_video", upload_video)
    monkeypatch.setattr(handler, "enqueue_clip", enqueue)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler.settings, "ark_api_key", "ark")
    return state


@pytest.mark.asyncio
async def test_done_writes_clip_fields_cost_and_exact_submit(env):
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done"
    assert clip["providerPrompt"] == "Prompt SH1." and clip["durationSec"] == 8
    assert clip["startImage"] == {"imageKey": "k-SH1", "imageUrl": "https://cdn/SH1.png"}
    assert [r["assetId"] for r in clip["references"]] == ["CHAR:P1", "BG:L1"]
    assert clip["frameImageKey"] == "k-SH1" and clip["storyboardDigest"] == "sd"
    # Native audio is always on (intent/1080-rc3-switches-are-too-many-to-set): Seedance makes the clip's sound.
    assert clip["generateAudio"] is True and clip["seedanceTaskId"] == "task-1"
    assert clip["videoKey"] == f"{PREFIX}/SH1/clip-SH1.mp4"
    assert clip["videoUrl"] == "https://cdn/" + clip["videoKey"]
    assert clip["totalTokens"] == 1_000_000 and clip["costUsd"] > 0
    assert clip["history"] == []

    request, key = FakeSeedance.instances[0].submits[0]
    assert key == "ark"
    assert request.generate_audio is True
    assert request.reference_audio_url is None and request.send_reference_audio is False
    assert request.model_override is None
    assert request.image_url == "https://cdn/SH1.png"
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    assert request.prompt == (
        "Image 1 is the opening frame.\n"
        "Image 2: Elisa (character sheet).\n"
        "Image 3: Alley (background).\n\n"
        "Prompt SH1.\n"
        "One continuous shot from a single camera: no cuts, no scene changes.; Sound: natural sound effects and ambience of "
        "the scene; no music; no speech."
    )
    assert clip["sentPrompt"] == request.prompt and clip["imageBinding"] is True
    assert [(r["n"], r["role"]) for r in clip["imageRoster"]] == [(1, "start"), (2, "sheet"), (3, "sheet")]
    assert clip["unboundTags"] == []
    assert env.json[f"{PREFIX}/SH1/clip-SH1.json"]["submit"]["generate_audio"] is True
    assert env.queue.statuses[-1] == JobStatus.COMPLETED


@pytest.mark.asyncio
async def test_it_books_only_through_the_rc3_helper(env, monkeypatch):
    # The handler never reaches the credits service itself, so it cannot write A's docs.
    assert not hasattr(handler, "get_credits_service")
    assert not hasattr(handler, "get_credit_cost")
    await handler.process_rc3_clip("clip-SH1")


@pytest.mark.asyncio
async def test_completed_render_is_booked_at_token_cost(env):
    await handler.process_rc3_clip("clip-SH1")

    assert len(env.credits.rows) == 1
    row = env.credits.rows[0]
    assert (row["job_type"], row["provider_id"]) == ("rc3_clip", "seedance")
    assert row["cost_usd"] == pytest.approx(env.runs.clips["SH1"]["costUsd"])
    assert "estimated" not in row or row["estimated"] is False
    assert (row["user_id"], row["project_id"], row["job_id"]) == ("u1", "proj-1", "clip-SH1")


@pytest.mark.asyncio
async def test_render_without_token_usage_is_booked_as_a_flagged_estimate(env):
    FakeSeedance.tokens = None
    await handler.process_rc3_clip("clip-SH1")

    row = env.credits.rows[0]
    assert row["estimated"] is True
    assert row["cost_usd"] == pytest.approx(8 * 0.121968)  # request_duration_sec is 8
    # The clip doc and the cap still see an unknown cost, exactly as before.
    assert env.runs.clips["SH1"]["costUsd"] is None
    assert env.runs.clips["SH1"]["costUnknown"] is True


@pytest.mark.asyncio
async def test_failed_poll_books_nothing(env):
    FakeSeedance.statuses = ["failed"]
    await handler.process_rc3_clip("clip-SH1")

    assert env.credits.rows == []


@pytest.mark.asyncio
async def test_ledger_outage_leaves_the_clip_and_the_chain_unchanged(env):
    env.credits.raises = True
    env.job.rc3_chain = True
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["totalTokens"] == 1_000_000 and clip["costUsd"] > 0
    assert env.enqueued == ["clip-SH2"]
    assert env.credits.rows == []


@pytest.mark.asyncio
async def test_redo_pushes_the_old_clip_and_its_cost_to_history(env):
    env.runs.clips["SH1"].update(
        {
            "status": "done",
            "videoKey": "old.mp4",
            "videoUrl": "https://cdn/old.mp4",
            "seedanceTaskId": "old-task",
            "costUsd": 0.5,
            "drawnAt": "t0",
        }
    )
    await handler.process_rc3_clip("clip-SH1")

    clip = env.runs.clips["SH1"]
    assert clip["history"] == [
        {
            "videoKey": "old.mp4",
            "videoUrl": "https://cdn/old.mp4",
            "taskId": "old-task",
            "costUsd": 0.5,
            "drawnAt": "t0",
            "lipsyncStatus": None,
            "dialogueTiming": None,
            # Owner decision R3: a history draw keeps the voice it was spoken with (none here).
            "lipsyncVoice": None,
        }
    ]
    assert clip["videoKey"].endswith("clip-SH1.mp4")


@pytest.mark.asyncio
async def test_redo_keeps_the_old_draws_line_data_in_history(env):
    """#1017 R9: captions are timed from the draw the cut uses, so history carries them."""
    timing = [{"text": "Hi", "startSec": 0.5, "endSec": 1.5}]
    env.runs.clips["SH1"].update(
        {
            "status": "done",
            "videoKey": "old.mp4",
            "lipsyncStatus": "applied",
            "dialogueTiming": timing,
        }
    )
    await handler.process_rc3_clip("clip-SH1")

    entry = env.runs.clips["SH1"]["history"][0]
    assert entry["lipsyncStatus"] == "applied" and entry["dialogueTiming"] == timing


@pytest.mark.asyncio
async def test_a_new_draw_clears_the_pages_pick(env):
    """#1017 R3: a redraw returns the cut to the latest draw."""
    env.runs.clips["SH1"].update(
        {"status": "done", "videoKey": "old.mp4", "chosenVideoKey": "older.mp4"}
    )
    await handler.process_rc3_clip("clip-SH1")

    assert env.runs.clips["SH1"]["chosenVideoKey"] is None


@pytest.mark.asyncio
async def test_redo_after_a_prompt_edit_sends_and_records_the_edited_prompt(env):
    """#998 O4/D7: the handler reads the prompt from the plan when it starts."""
    env.runs.clips["SH1"].update(
        {"status": "done", "videoKey": "old.mp4", "providerPrompt": "Prompt SH1.", "costUsd": 0.5}
    )
    env.runs.plan = dict(env.runs.plan, generation={
        "jobs": [
            dict(job, provider_prompt="Edited prompt.") if job["shot_ids"] == ["SH1"] else job
            for job in GENERATION["jobs"]
        ]
    })

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert "\n\nEdited prompt.\n" in request.prompt
    assert env.runs.clips["SH1"]["providerPrompt"] == "Edited prompt."
    assert env.runs.clips["SH1"]["sentPrompt"] == request.prompt
    assert env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_budget_reached_stops_the_chain_and_fails_the_queued_shots(env):
    env.job.rc3_chain = True
    env.runs.clips["SH1"].update({"status": "failed", "costUsd": 6.0, "history": [{"costUsd": 4.0}]})
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == []
    for shot in ("SH1", "SH2", "SH3"):
        assert env.runs.clips[shot]["status"] == "failed"
        assert env.runs.clips[shot]["error"]["code"] == "BUDGET_REACHED"
    assert env.queue.created == [] and env.enqueued == []


@pytest.mark.asyncio
async def test_balance_too_low_stops_the_chain_before_any_provider_call(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "credit_limit_enabled", True)
    env.credits.doc = {"granted_usd": 0.05}
    env.job.rc3_chain = True
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == []
    for shot in ("SH1", "SH2", "SH3"):
        assert env.runs.clips[shot]["status"] == "failed"
        assert env.runs.clips[shot]["error"]["code"] == "BALANCE_TOO_LOW"
    assert env.queue.created == [] and env.enqueued == []


@pytest.mark.asyncio
async def test_clips_still_rendering_are_held_against_the_balance(env, monkeypatch):
    """#1053 step 16: $0.86 left with another clip still rendering ($0.61) cannot start a $0.61 clip."""
    monkeypatch.setattr(handler.settings, "credit_limit_enabled", True)
    env.credits.doc = {"granted_usd": 0.86}
    env.committed.return_value = 0.60984
    env.job.rc3_chain = True
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed" and FakeSeedance.instances == []
    assert env.runs.clips["SH1"]["error"]["code"] == "BALANCE_TOO_LOW"
    # The clip asking is itself unfinished, so it is left out of what is held.
    env.committed.assert_awaited_once_with(env.job.user_id, env.job.id)


@pytest.mark.asyncio
async def test_balance_gate_off_or_admin_renders(env, monkeypatch):
    env.credits.doc = {}  # no grant
    await handler.process_rc3_clip("clip-SH1")  # gate OFF (default)
    assert env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_admin_with_no_grant_renders_with_gate_on(env, monkeypatch):
    monkeypatch.setattr(handler.settings, "credit_limit_enabled", True)
    env.credits.admin = True
    await handler.process_rc3_clip("clip-SH1")
    assert env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_redo_that_hits_the_cap_leaves_the_running_chains_queued_shots_alone(env):
    env.runs.clips["SH1"].update({"status": "done", "costUsd": 11.0})
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed" and FakeSeedance.instances == []
    assert env.runs.clips["SH1"]["error"]["code"] == "BUDGET_REACHED"
    assert env.runs.clips["SH2"]["status"] == "queued"
    assert env.runs.clips["SH3"]["status"] == "queued"


@pytest.mark.asyncio
async def test_missing_token_usage_marks_the_clip_and_the_next_chained_job_stops(env):
    env.job.rc3_chain = True
    FakeSeedance.tokens = None
    await handler.process_rc3_clip("clip-SH1")

    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["costUsd"] is None and clip["costUnknown"] is True
    assert env.enqueued == ["clip-SH2"]

    # The chained job for SH2 refuses to submit: the cap cannot be enforced.
    next_job = env.queue.jobs["clip-SH2"]
    FakeSeedance.instances.clear()
    result = await handler.process_rc3_clip(next_job.id)
    assert result["status"] == "failed" and FakeSeedance.instances == []
    for shot in ("SH2", "SH3"):
        assert env.runs.clips[shot]["status"] == "failed"
        assert env.runs.clips[shot]["error"]["code"] == "COST_UNKNOWN"
    assert env.queue.failures[-1][0] == "invalid_request"


@pytest.mark.asyncio
async def test_a_redo_is_not_blocked_by_an_unknown_cost(env):
    env.runs.clips["SH1"].update({"status": "done", "costUsd": None})
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    assert env.runs.clips["SH1"]["costUnknown"] is False


COPYRIGHT_REFUSAL = (
    "The request failed because the output audio may be related to copyright restrictions. "
    "Request id: 02179731798487200000000000000000000ffffc0a8b429b1fe08"
)


@pytest.mark.asyncio
async def test_a_copyright_refusal_gets_its_own_code_and_keeps_the_request_id(env):
    # 2026-12-15 (owner): the page says "try again" for it; support still reads the provider's text.
    FakeSeedance.statuses = ["failed"]
    FakeSeedance.failure = COPYRIGHT_REFUSAL
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    error = env.runs.clips["SH1"]["error"]
    assert error["code"] == handler.AUDIO_COPYRIGHT_REFUSED
    assert "Request id: 0217973179848720" in error["message"]


@pytest.mark.asyncio
async def test_another_provider_failure_keeps_the_provider_error_code(env):
    FakeSeedance.statuses = ["failed"]
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert env.runs.clips["SH1"]["error"]["code"] == "provider_error"


def test_the_copyright_filter_counts_as_a_refusal():
    # So the native fallback (#1041) and the reference-audio fallback re-render without the voice references.
    from app.runtime import errors as runtime_errors

    assert handler._is_moderation(COPYRIGHT_REFUSAL)
    assert runtime_errors.classify(RuntimeError(COPYRIGHT_REFUSAL)) == runtime_errors.POLICY
    assert not runtime_errors.retryable(RuntimeError(COPYRIGHT_REFUSAL))


@pytest.mark.asyncio
async def test_failure_still_starts_the_next_shot_when_chained(env):
    env.job.rc3_chain = True
    FakeSeedance.statuses = ["failed"]
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["message"] == "Native audio produced no clip (moderation)"
    assert [r.shot_id for r in env.queue.created] == ["SH2"]
    assert env.queue.created[0].chain is True
    assert env.enqueued == ["clip-SH2"]


@pytest.mark.asyncio
async def test_success_starts_the_next_queued_shot_and_the_last_one_ends_the_chain(env):
    env.job.rc3_chain = True
    await handler.process_rc3_clip("clip-SH1")
    assert env.enqueued == ["clip-SH2"]

    env.runs.clips["SH2"]["status"] = "done"
    env.runs.clips["SH3"]["status"] = "done"
    env.enqueued.clear()
    await handler.process_rc3_clip("clip-SH1")
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_not_chained_starts_nothing_else(env):
    await handler.process_rc3_clip("clip-SH1")
    assert env.enqueued == [] and env.queue.created == []


@pytest.mark.asyncio
async def test_chain_that_cannot_continue_fails_the_queued_shots_visibly(env):
    env.job.rc3_chain = True
    env.queue.refuse = RuntimeError("storyboard changed")
    await handler.process_rc3_clip("clip-SH1")

    assert env.runs.clips["SH2"]["status"] == "failed"
    assert env.runs.clips["SH2"]["error"]["code"] == "STORYBOARD_CHANGED"
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_unapproved_storyboard_fails_before_any_submit(env):
    env.runs.frames[0]["approval"]["imageKey"] = "stale"
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed" and FakeSeedance.instances == []
    assert env.runs.clips["SH1"]["error"]["code"] == "STORYBOARD_CHANGED"


@pytest.mark.asyncio
async def test_poll_timeout_fails_the_clip(env):
    FakeSeedance.statuses = ["running"]
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert env.runs.clips["SH1"]["error"]["message"].endswith("(Polling timed out)")
    assert env.runs.clips["SH1"].get("videoKey") is None


@pytest.mark.asyncio
async def test_cancelled_before_start_fails_without_chaining(env):
    env.job.cancellation_requested = True
    env.job.rc3_chain = True
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed" and FakeSeedance.instances == []
    assert env.runs.clips["SH1"]["error"]["code"] == "CANCELLED"
    assert env.enqueued == []
    # The chain ends visibly: the shots still queued are failed with the same code.
    for shot in ("SH2", "SH3"):
        assert env.runs.clips[shot]["status"] == "failed"
        assert env.runs.clips[shot]["error"]["code"] == "CANCELLED"


@pytest.mark.asyncio
async def test_cancelled_redo_leaves_the_running_chains_queued_shots_alone(env):
    env.job.cancellation_requested = True
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert env.runs.clips["SH1"]["error"]["code"] == "CANCELLED"
    assert env.runs.clips["SH2"]["status"] == "queued"
    assert env.runs.clips["SH3"]["status"] == "queued"


@pytest.mark.asyncio
async def test_script_edited_mid_job_fails_the_clip_and_stops_the_chain(env):
    env.runs.run["views"] = {"scriptDigest": "d1"}
    env.job.rc3_chain = True

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == "script_changed"
    assert "videoKey" not in clip and "videoUrl" not in clip
    assert env.enqueued == []
    # the queued shots of the chain fail visibly instead of being started
    assert {c["status"] for s, c in env.runs.clips.items() if s != "SH1"} == {"failed"}
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_direction_edited_mid_job_fails_the_clip_and_stops_the_chain(env):
    env.runs.direction["directionDigest"] = "edited"
    env.runs.storyboard["directionDigest"] = "dd"
    env.job.rc3_chain = True

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == "direction_changed"
    assert "videoKey" not in clip and "videoUrl" not in clip
    assert env.enqueued == []


@pytest.mark.asyncio
async def test_storyboard_edited_mid_job_fails_the_clip_and_stops_the_chain(env):
    env.job.rc3_chain = True
    _edit_text_after_submit(env, "SH1")  # the clip's own frame text moves mid-render

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "failed" and "storyboard was edited" in clip["error"]["message"]
    assert "videoKey" not in clip and "videoUrl" not in clip
    assert env.enqueued == []


def _edit_text_after_submit(env, shot_id):
    """Move one frame's text in the storyboard at the final check, after the start-up reads.

    The handler reads the storyboard at start and again just before saving; the edit lands
    between the two (#1026 R6).
    """
    runs = env.runs
    original = runs.get_storyboard
    calls = {"n": 0}

    async def get_storyboard(*args):
        calls["n"] += 1
        board = await original(*args)
        if calls["n"] == 1:
            return board
        edited = copy.deepcopy(board)
        for frame in edited["storyboard"]["frames"]:
            if frame["shot_id"] == shot_id:
                frame["start_state"] = "edited mid-render"
        edited["storyboardDigest"] = "moved"
        return edited

    runs.get_storyboard = get_storyboard


@pytest.mark.asyncio
async def test_another_frame_edited_mid_job_does_not_throw_the_clip_away(env):
    # #1026 R6: shot SH1 renders; frame SH2's text is edited meanwhile (digest moves). SH1 saves.
    _edit_text_after_submit(env, "SH2")

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["videoKey"]


@pytest.mark.asyncio
async def test_the_plans_digest_pin_no_longer_decides_the_final_check(env):
    env.runs.plan["storyboardDigest"] = "pinned-at-submit"  # storyboard is now at "sd"

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"


def _with_prompt(env, text):
    env.runs.plan = dict(env.runs.plan, generation={
        "jobs": [
            dict(job, provider_prompt=text) if job["shot_ids"] == ["SH1"] else job
            for job in GENERATION["jobs"]
        ]
    })


@pytest.mark.asyncio
async def test_tags_in_the_prompt_are_rewritten_and_provider_prompt_is_kept(env):
    text = "(CHAR:P1) walks past (ITEM:I_GONE) in (BG:L1)."
    _with_prompt(env, text)

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert "(Image 2) walks past in (Image 3).\n" in request.prompt
    clip = env.runs.clips["SH1"]
    assert clip["providerPrompt"] == text
    assert clip["unboundTags"] == ["ITEM:I_GONE"]


@pytest.mark.asyncio
async def test_glossary_read_failure_still_submits_with_generic_names(env):
    env.converter.fail = True

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert "Image 2: a character sheet." in request.prompt
    assert env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_clip_records_provider_text_check_on_the_sent_prompt(env):
    await handler.process_rc3_clip("clip-SH1")

    clip = env.runs.clips["SH1"]
    assert clip["providerTextCheck"] == {"hangulShare": 0.0, "flagged": False}


@pytest.mark.asyncio
async def test_clip_with_korean_prompt_is_flagged_but_still_submitted(env):
    _with_prompt(env, "2D 한국 웹툰풍. 병실에서 기사가 검을 든다.")

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"  # warn-only: never blocks
    check = env.runs.clips["SH1"]["providerTextCheck"]
    assert check["flagged"] is True and check["hangulShare"] > 0.05
    request, _ = FakeSeedance.instances[0].submits[0]
    assert "병실" in request.prompt  # the text is sent unchanged


@pytest.mark.asyncio
async def test_clip_check_is_not_flagged_for_an_english_prompt_with_roster_names(env):
    _with_prompt(env, "Elisa turns to face the door.")
    await handler.process_rc3_clip("clip-SH1")

    assert env.runs.clips["SH1"]["providerTextCheck"]["flagged"] is False


# --- #1027 S9: the render reads the sheets as they are now -----------------------------------


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_clip_uses_a_redrawn_sheet_without_a_new_direction(env):
    env.runs.direction = {
        "scriptDigest": "d0",
        "assetSources": {
            "CHAR:P1": {"sheetType": "prop", "docId": "d1", "name": "P1", "imageRef": "https://cdn/p1.png"},
            "BG:L1": {"sheetType": "background", "docId": "b1", "name": "Alley", "imageRef": "https://cdn/l1.png"},
        },
        "sheetPin": {
            "CHAR:P1": {"description": "hero", "drawnAt": None},
            "BG:L1": {"description": "alley", "drawnAt": None},
        },
    }
    env.runs.props = [
        {"id": "d1", "description": "hero", "designSheetImageRef": "https://cdn/p1-redrawn.png"}
    ]
    env.runs.backgrounds = [
        {"id": "b1", "description": "alley", "angles": [{"angle": "front", "imageRef": "https://cdn/l1.png"}]}
    ]

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    clip = env.runs.clips["SH1"]
    assert [(r["assetId"], r["imageRef"]) for r in clip["references"]] == [
        ("CHAR:P1", "https://cdn/p1-redrawn.png"),
        ("BG:L1", "https://cdn/l1.png"),
    ]


# --- #1027 S12: the clip records what it said --------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_clip_records_a_null_spoken_line_when_the_shot_is_silent(env):
    await handler.process_rc3_clip("clip-SH1")
    assert env.runs.clips["SH1"]["spokenLine"] is None


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_clip_records_the_shots_spoken_line(env, monkeypatch):
    env.runs.run = {
        "views": {"scriptDigest": "d0"},
        "script": {
            "scenes": [
                {"beats": [{"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_A"], "text": "Hello."}]}
            ]
        },
    }
    env.runs.direction["direction"] = {
        "shots": [{"shot_id": s, "primary_beat_ids": ["B1"] if s == "SH1" else []} for s in SHOTS]
    }

    await handler.process_rc3_clip("clip-SH1")

    assert env.runs.clips["SH1"]["spokenLine"] == "C_A\tHello."


# --- #1027 S13 / R6: only this clip's own inputs can void its render -------------------------


def _per_shot(env):
    env.runs.storyboard["shotDirections"] = {s: "pinned" for s in SHOTS}
    env.runs.storyboard["directionDigest"] = "old"
    env.runs.direction["directionDigest"] = "new"  # another shot was edited since the storyboard


def _at_the_final_check(env, change):
    """Run ``change`` the second time the plan is read: the final check, after the render."""
    original = env.runs.get_video_plan
    calls = {"n": 0}

    async def get_video_plan(*args):
        calls["n"] += 1
        if calls["n"] == 2:
            change()
        return await original(*args)

    env.runs.get_video_plan = get_video_plan


@pytest.mark.asyncio
async def test_a_direction_shot_edit_elsewhere_does_not_throw_the_render_away(env):
    _per_shot(env)

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed" and env.runs.clips["SH1"]["status"] == "done"


@pytest.mark.asyncio
async def test_the_clips_own_prompt_edited_mid_render_fails_it_and_stops_the_chain(env):
    _per_shot(env)

    def edit():
        _with_prompt(env, "A prompt edited while it rendered.")

    _at_the_final_check(env, edit)
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert env.runs.clips["SH1"]["status"] == "failed"
    assert env.runs.clips["SH1"]["error"]["code"] == "shot_input_changed"


@pytest.mark.asyncio
async def test_another_shots_prompt_edited_mid_render_does_not_matter(env):
    _per_shot(env)

    def edit():
        env.runs.plan = dict(env.runs.plan, generation={
            "jobs": [
                dict(job, provider_prompt="Edited.") if job["shot_ids"] == ["SH2"] else job
                for job in GENERATION["jobs"]
            ]
        })

    _at_the_final_check(env, edit)
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"


@pytest.mark.asyncio
async def test_the_clips_own_line_edited_mid_render_fails_it(env, monkeypatch):
    _per_shot(env)
    script = {"scenes": [{"beats": [
        {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_A"], "text": "Hello."}
    ]}]}
    env.runs.run = {"views": {"scriptDigest": "d0"}, "script": script}
    env.runs.direction["direction"] = {
        "shots": [{"shot_id": s, "primary_beat_ids": ["B1"] if s == "SH1" else []} for s in SHOTS]
    }

    def edit_line():
        env.runs.run = {"views": {"scriptDigest": "d0"}, "script": {"scenes": [{"beats": [
            {"beat_id": "B1", "kind": "dialogue", "actor_refs": ["C_A"], "text": "Goodbye."}
        ]}]}}

    _at_the_final_check(env, edit_line)
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert env.runs.clips["SH1"]["error"]["code"] == "shot_input_changed"


# --- #1037 D7: the text card in the clip request -------------------------------------------

SCENE_SCRIPT = {"scenes": [{"scene_id": "S1", "beats": [{"beat_id": "B1", "actor_refs": [], "text": "x"}]}]}
SCENE_ENTRIES = [{"id": "ST1", "beatId": "B1", "itemId": "I_NOTE", "text": "가자", "source": "auto"}]


def _with_scene_text(env, monkeypatch):
    env.runs.run.update({"script": SCENE_SCRIPT, "sceneText": SCENE_ENTRIES})
    env.runs.direction["direction"] = {"shots": [{"shot_id": "SH1", "primary_beat_ids": ["B1"]}]}

    async def fake_cards(project_id, texts):
        return [{"itemId": i, "text": t, "imageRef": "https://cdn/card.png"} for i, t in texts.items()]

    monkeypatch.setattr(handler, "upload_scene_cards", fake_cards)


@pytest.mark.asyncio
async def test_gate_on_text_shot_sends_card_after_the_sheets_with_the_roster_line(env, monkeypatch):
    _with_scene_text(env, monkeypatch)

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png", "https://cdn/card.png"]
    assert request.prompt == (
        "Image 1 is the opening frame.\n"
        "Image 2: Elisa (character sheet).\n"
        "Image 3: Alley (background).\n"
        "Image 4: the words written on the item. Show exactly '가자' on it; add no other writing.\n\n"
        "Prompt SH1.\n"
        "One continuous shot from a single camera: no cuts, no scene changes.; Sound: natural sound effects and ambience of "
        "the scene; no music; no speech."
    )
    clip = env.runs.clips["SH1"]
    assert clip["sceneText"] == {"I_NOTE": "가자"} and clip["sceneTextNoRoom"] is False
    assert clip["sceneTextRefs"] == [{"itemId": "I_NOTE", "text": "가자", "imageRef": "https://cdn/card.png"}]
    assert clip["providerPrompt"] == "Prompt SH1."  # stored text never carries the card line
    assert [(r["n"], r["role"]) for r in clip["imageRoster"]][-1] == (4, "scene_text")


@pytest.mark.asyncio
async def test_gate_on_clip_without_text_is_unchanged_and_records_empty_text(env, monkeypatch):
    _with_scene_text(env, monkeypatch)
    env.runs.run["sceneText"] = []

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    assert "words written" not in request.prompt
    assert env.runs.clips["SH1"]["sceneText"] == {}


@pytest.mark.asyncio
async def test_gate_on_no_room_keeps_the_sheets_and_flags_the_clip(env, monkeypatch):
    _with_scene_text(env, monkeypatch)
    monkeypatch.setattr(handler.rc3_video, "REFERENCE_LIMIT", 2)  # two sheets already fill it

    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_image_urls == ["https://cdn/p1.png", "https://cdn/l1.png"]
    clip = env.runs.clips["SH1"]
    assert clip["sceneTextNoRoom"] is True and clip["sceneTextRefs"] == []
    assert clip["sceneText"] == {"I_NOTE": "가자"}


# --- #1037 D8: read-back check on the stored clip --------------------------------------------


def _fake_check(env, calls, result):
    async def fake(path, media, expected, api_key, book=None):
        calls.append({"expected": expected, "key": api_key, "bytes": open(path, "rb").read()})
        return result

    return fake


@pytest.mark.asyncio
async def test_text_shot_clip_stores_the_check(env, monkeypatch):
    _with_scene_text(env, monkeypatch)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "gem")
    calls = []
    result = {"expected": ["가자"], "frames": [], "ok": True}
    monkeypatch.setattr(handler.rc3_scene_text_check, "check_clip", _fake_check(env, calls, result))

    await handler.process_rc3_clip("clip-SH1")

    assert calls == [{"expected": ["가자"], "key": "gem", "bytes": calls[0]["bytes"]}] and calls[0]["bytes"]
    clip = env.runs.clips["SH1"]
    assert clip["sceneTextCheck"] == result and clip["status"] == "done"


@pytest.mark.asyncio
async def test_mismatch_and_unreadable_results_are_stored_as_they_are(env, monkeypatch):
    for result in ({"expected": ["가자"], "frames": [], "ok": False}, {"expected": ["가자"], "frames": [], "ok": None}):
        _with_scene_text(env, monkeypatch)
        calls = []
        monkeypatch.setattr(handler.rc3_scene_text_check, "check_clip", _fake_check(env, calls, result))
        FakeSeedance.instances = []

        await handler.process_rc3_clip("clip-SH1")

        assert env.runs.clips["SH1"]["sceneTextCheck"] == result


@pytest.mark.asyncio
async def test_no_text_shot_makes_no_check_call_and_stores_no_check(env, monkeypatch):
    _with_scene_text(env, monkeypatch)
    env.runs.run["sceneText"] = []
    calls = []
    monkeypatch.setattr(handler.rc3_scene_text_check, "check_clip", _fake_check(env, calls, {}))

    await handler.process_rc3_clip("clip-SH1")

    assert calls == [] and "sceneTextCheck" not in env.runs.clips["SH1"]


