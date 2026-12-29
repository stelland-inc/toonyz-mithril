"""#983 step 4 — RC3 video request handler: plan → plan check → 06 → reply check → plan doc."""

import copy
import json
from types import SimpleNamespace

import pytest

from app.models.job import JobStatus
from app.prompts.rc3 import contracts
from app.providers.llm.base import Usage
from app.workers.handlers import rc3_calls
from app.workers.handlers import rc3_video_request_generation as handler

TESTS = contracts.ROOT / "tests"
SCRIPT = json.loads((TESTS / "script_fixture.json").read_text(encoding="utf-8"))
DIRECTION = json.loads((TESTS / "direction_fixture.json").read_text(encoding="utf-8"))
BRIEF = json.loads((contracts.ROOT / "data" / "brief.example.json").read_text(encoding="utf-8"))
ISSUE = {"code": "C", "path": "p", "message": "m", "repair_owner": "o"}
PREFIX = "rc3/proj-1/run-1/video/plan-1/06_video_request.json"
STORYBOARD = {"frames": [{"shot_id": "SH1", "start_state": "S", "visual_instruction": "V"}]}


def generation_reply(status="ready", job_id="VJ-SH1", shot_ids=("SH1",)):
    if status == "blocked":
        return {"status": "blocked", "payload": None, "issues": [ISSUE]}
    return {
        "status": status,
        "payload": {
            "jobs": [{"job_id": job_id, "shot_ids": list(shot_ids), "provider_prompt": "A prompt."}]
        },
        "issues": [ISSUE] if status == "review" else [],
    }


class FakeProvider:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_structured(self, model, prompt, response_schema, **kwargs):
        self.calls.append({"model": model, "prompt": prompt, "schema": response_schema, **kwargs})
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return copy.deepcopy(reply), Usage(10, 20, 30)


class FakeQueue:
    def __init__(self, job):
        self.job = job
        self.statuses = []
        self.failures = []

    async def get_job(self, job_id):
        return self.job

    async def update_job_status(self, job_id, status, **kwargs):
        self.statuses.append(status)

    async def fail_job(self, job_id, code, message, retryable=False):
        self.failures.append((code, message))


class FakeRuns:
    def __init__(self):
        self.run = {
            "brief": {**BRIEF, "target_duration_sec": 5},
            "script": SCRIPT,
            "model": {"provider": "gemini", "model": "gemini-test-pro"},
        }
        self.run["views"] = {"scriptDigest": "d0"}
        self.direction = {
            "direction": DIRECTION, "assets": [], "directionDigest": "dd", "scriptDigest": "d0",
        }
        self.storyboard = {"storyboard": STORYBOARD, "storyboardDigest": "sd"}
        self.frames = [
            {
                "shotId": "SH1",
                "status": "done",
                "imageKey": "k1",
                "prompt": "S\n\nV",
                "approval": {"imageKey": "k1", "storyboardDigest": "sd"},
            }
        ]
        self.doc = {"status": "running", "budgetUsd": 20, "aspectRatio": "16:9", "frameAspectRatio": "16:9"}
        self.writes = []
        self.earlier_plans = []  # (plan doc with "id", [clip docs])
        self.clips_written = []

    async def list_directions(self, project_id, run_id):
        return [{"id": "dir-1"}]

    async def list_storyboards(self, project_id, run_id, direction_id):
        return [{"id": "sb-1", **self.storyboard}]

    async def list_video_plans(self, project_id, run_id, direction_id, storyboard_id):
        return [p for p, _ in self.earlier_plans]

    async def list_clips(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return next(c for p, c in self.earlier_plans if p["id"] == plan_id)

    async def upsert_clip(self, project_id, run_id, direction_id, storyboard_id, plan_id, shot_id, fields):
        assert "approval" not in fields
        self.clips_written.append((plan_id, shot_id, fields))

    async def get_run(self, project_id, run_id):
        return self.run

    async def get_direction(self, project_id, run_id, direction_id):
        return self.direction

    async def get_storyboard(self, project_id, run_id, direction_id, storyboard_id):
        return self.storyboard

    async def list_frames(self, project_id, run_id, direction_id, storyboard_id):
        return self.frames

    async def get_video_plan(self, project_id, run_id, direction_id, storyboard_id, plan_id):
        return self.doc

    async def update_video_plan(
        self, project_id, run_id, direction_id, storyboard_id, plan_id, fields
    ):
        assert "approval" not in fields
        self.writes.append(fields)
        self.doc.update(fields)


@pytest.fixture
def env(monkeypatch):
    uploads = {}

    async def fake_upload(key, payload, **_):
        uploads[key] = payload

    job = SimpleNamespace(
        id="plan-1",
        project_id="proj-1",
        rc3_run_id="run-1",
        rc3_direction_id="dir-1",
        rc3_storyboard_id="sb-1",
        user_id="u1",
        status=JobStatus.PENDING,
        cancellation_requested=False,
    )
    queue = FakeQueue(job)
    runs = FakeRuns()
    state = SimpleNamespace(job=job, queue=queue, runs=runs, uploads=uploads, provider=None)

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: queue)
    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: runs)
    monkeypatch.setattr(rc3_calls, "upload_json_object", fake_upload)
    monkeypatch.setattr(handler, "bind_job_context", lambda job: None)
    monkeypatch.setattr(handler, "get_llm_provider", lambda provider_id: state.provider)
    monkeypatch.setattr(handler.settings, "gemini_api_key", "key")
    return state


async def _process(env, replies):
    env.provider = FakeProvider(replies)
    return await handler.process_rc3_video_request("plan-1")


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_ready_writes_plan_checks_brief_overlay_and_generation(env, dialogue):
    """Lip-sync is always on: the #1030 path measures the plan's lines (``dialogue`` fakes ElevenLabs)."""
    result = await _process(env, [generation_reply()])

    assert result["plan_status"] == "ready"
    doc = env.runs.doc
    assert doc["status"] == "ready" and doc["planChecks"] == []
    assert doc["waived"] == ["AUDIO_MEASUREMENT_MISSING"]
    assert doc["plan"]["jobs"][0]["job_id"] == "VJ-SH1"
    assert (doc["totalSec"], doc["targetSec"]) == (8, 5)
    assert doc["lengthsFilled"] == {}
    # #1027 S6: one 06-context pin per shot
    assert list(doc["shotContexts"]) == ["SH1"]
    assert doc["brief"]["limits"]["budget"] == 20
    assert env.runs.run["brief"]["limits"]["budget"] is None  # stored brief unchanged
    assert doc["generation"]["jobs"][0]["provider_prompt"] == "A prompt."
    assert env.queue.statuses == [JobStatus.GENERATING, JobStatus.COMPLETED]


@pytest.mark.asyncio
async def test_frame_assets_reach_the_clip_references_only_with_the_gate(env, monkeypatch):
    frame = {**STORYBOARD["frames"][0], "asset_ids": ["A1", "CHAR:LISTENER"]}
    env.runs.storyboard = {**env.runs.storyboard, "storyboard": {"frames": [frame]}}

    monkeypatch.setattr(handler.settings, "rc3_frame_refs_in_clip_enabled", False)
    await _process(env, [generation_reply()])
    assert env.runs.doc["plan"]["jobs"][0]["reference_ids"] == ["A1"]
    assert env.runs.doc["frameRefExtras"] == {}

    env.runs.doc = {"status": "running", "budgetUsd": 20, "aspectRatio": "16:9", "frameAspectRatio": "16:9"}
    monkeypatch.setattr(handler.settings, "rc3_frame_refs_in_clip_enabled", True)
    await _process(env, [generation_reply()])
    doc = env.runs.doc
    assert doc["plan"]["jobs"][0]["reference_ids"] == ["A1", "CHAR:LISTENER"]
    assert doc["frameRefExtras"] == {"SH1": ["CHAR:LISTENER"]} and doc["frameRefDropped"] == {}
    assert doc["planChecks"] == []


@pytest.mark.asyncio
@pytest.mark.parametrize("on", [False, True])
async def test_who_comes_in_later_is_sent_with_their_sheet_though_the_shot_does_not_list_them(env, monkeypatch, on):
    """Stage 6: neither the picture nor the shot's own list had her, and the clip had to make up her looks."""
    clips = handler.rc4_approved_clip
    monkeypatch.setattr(handler.settings, "rc3_frame_refs_in_clip_enabled", False)
    monkeypatch.setattr(clips, "enabled", lambda settings: on)
    monkeypatch.setattr(clips, "opened", lambda doc: {**doc, clips.KEY: {"SH1": {"later": ["LATE", "NOSHEET"]}}})
    read = handler.live_asset_sources

    async def sources(*a, **kw):
        return {**await read(*a, **kw), "CHAR:LATE": {"imageRef": "http://x/late.png", "name": "Late"}}

    monkeypatch.setattr(handler, "live_asset_sources", sources)
    await _process(env, [generation_reply()])
    assert env.runs.doc["plan"]["jobs"][0]["reference_ids"] == ["A1", *(["CHAR:LATE"] if on else [])]
    assert env.runs.doc["planChecks"] == []
    # where not everybody fits, it is somebody the picture shows who goes without
    monkeypatch.setattr(handler.settings, "rc3_frame_refs_in_clip_enabled", True)
    monkeypatch.setattr(handler.rc3_video, "REFERENCE_LIMIT", 2)
    env.runs.storyboard = copy.deepcopy(env.runs.storyboard)  # shared by the test files
    env.runs.storyboard["storyboard"]["frames"][0]["asset_ids"] = ["A1", "CHAR:LISTENER"]
    env.runs.doc["status"], env.queue.job.status = "running", JobStatus.PENDING
    await _process(env, [generation_reply()])
    assert env.runs.doc["frameRefExtras"] == {"SH1": ["CHAR:LATE" if on else "CHAR:LISTENER"]}


@pytest.mark.asyncio
async def test_short_plan_is_filled_to_the_target_instead_of_failing(env):
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 10}
    result = await _process(env, [generation_reply()])

    assert result["plan_status"] == "ready"
    doc = env.runs.doc
    assert doc["planChecks"] == []
    assert (doc["totalSec"], doc["targetSec"]) == (10, 10)
    assert doc["lengthsFilled"] == {"SH1": 8}
    assert doc["plan"]["jobs"][0]["request_duration_sec"] == 10


@pytest.mark.asyncio
async def test_payload_sent_to_06_has_exactly_the_seven_inputs(env):
    await _process(env, [generation_reply()])

    sent = env.uploads[PREFIX]["request"]["user"]
    assert sorted(sent) == sorted(
        ["script", "direction", "storyboard", "assets", "brief", "job_context", "generation_plan"]
    )
    assert sent["storyboard"] == STORYBOARD
    assert sent["brief"]["provider_profile"]["model_id"] == "dreamina-seedance-2-0-fast-260128"


@pytest.mark.asyncio
async def test_neighbour_states_and_their_block_reach_06_only_with_the_gate(env, monkeypatch):
    from app.prompts.rc3_neighbour_rules import RC3_NEIGHBOUR_RULES

    monkeypatch.setattr(handler.settings, "rc3_neighbour_context_enabled", True)
    await _process(env, [generation_reply()])

    sent = env.uploads[PREFIX]["request"]["user"]
    assert [s["job_id"] for s in sent["neighbour_states"]] == ["VJ-SH1"]
    assert sent["neighbour_states"][0]["shot_ids"] == ["SH1"]
    assert RC3_NEIGHBOUR_RULES in env.provider.calls[0]["system_instruction"]
    assert env.runs.doc["neighbourContext"] is True


@pytest.mark.asyncio
async def test_without_the_gate_06_gets_no_neighbour_states_or_block(env, monkeypatch):
    from app.prompts.rc3_neighbour_rules import RC3_NEIGHBOUR_RULES

    monkeypatch.setattr(handler.settings, "rc3_neighbour_context_enabled", False)
    await _process(env, [generation_reply()])

    assert "neighbour_states" not in env.uploads[PREFIX]["request"]["user"]
    assert RC3_NEIGHBOUR_RULES not in env.provider.calls[0]["system_instruction"]
    assert env.runs.doc["neighbourContext"] is False


@pytest.mark.asyncio
async def test_shot_budget_gate_allows_four_to_ten_seconds_and_warns_over_target(env, monkeypatch):
    env.runs.run["brief"] = {**env.runs.run["brief"], "target_duration_sec": 4}

    await _process(env, [generation_reply()])

    doc = env.runs.doc
    assert doc["brief"]["provider_profile"]["request_durations_sec"] == [4, 5, 6, 7, 8, 9, 10]
    assert doc["planChecks"] == []
    # The one shot is still longer than 4 s * 1.15.
    assert doc["totalSec"] > 4.6 and doc["planWarnings"] == ["OVER_TARGET"]


@pytest.mark.asyncio
async def test_plan_error_stops_before_any_llm_call(env):
    env.runs.doc["frameAspectRatio"] = "9:16"
    result = await _process(env, [])

    assert result["status"] == "failed"
    assert env.provider.calls == []
    doc = env.runs.doc
    assert doc["status"] == "failed" and doc["planChecks"] == ["ASPECT_MISMATCH"]
    assert doc["plan"] is not None
    assert env.queue.failures[0][0] == "invalid_request"
    assert env.uploads == {}


@pytest.mark.asyncio
async def test_unapproved_storyboard_fails_before_any_call(env):
    env.runs.frames[0]["approval"]["imageKey"] = "old"
    result = await _process(env, [])

    assert result["status"] == "failed" and env.provider.calls == []
    assert "approved" in env.runs.doc["error"]["message"]


@pytest.mark.asyncio
async def test_schema_failure_marks_failed_and_keeps_raw_reply(env):
    bad = generation_reply()
    del bad["payload"]["jobs"][0]["provider_prompt"]
    result = await _process(env, [bad])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert env.runs.doc["error"]["stage"] == "rc3_video_request"
    assert env.uploads[PREFIX]["error"]
    assert env.queue.failures[0][0] == "provider_error"


@pytest.mark.parametrize(
    "reply",
    [
        generation_reply(job_id="VJ-OTHER"),
        generation_reply(shot_ids=("SH9",)),
    ],
)
@pytest.mark.asyncio
async def test_id_mismatch_marks_plan_failed_with_the_reply(env, reply):
    result = await _process(env, [reply])

    assert result["plan_status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed" and "GENERATION_JOB_MISMATCH" in doc["error"]["message"]
    assert doc["generation"] is not None


@pytest.mark.asyncio
async def test_review_and_blocked_keep_their_issues(env):
    result = await _process(env, [generation_reply("review")])
    assert result["plan_status"] == "review"
    assert env.runs.doc["status"] == "review" and env.runs.doc["issues"] == [ISSUE]

    env.runs.doc["issues"] = []
    result = await _process(env, [generation_reply("blocked")])
    assert env.runs.doc["status"] == "blocked" and env.runs.doc["issues"] == [ISSUE]
    assert env.runs.doc["generation"] is None


@pytest.mark.asyncio
async def test_uses_the_runs_model_and_records_it(env):
    env.runs.run["model"] = {"provider": "anthropic", "model": "claude-test"}
    await _process(env, [generation_reply()])

    call = env.provider.calls[0]
    assert call["model"] == "claude-test" and "schema_format" not in call
    assert env.runs.doc["model"] == {"provider": "anthropic", "model": "claude-test"}


@pytest.mark.asyncio
async def test_script_edited_mid_job_fails_closed_and_stores_no_generation(env):
    env.runs.run["views"] = {"scriptDigest": "d1"}

    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed" and "script_changed" in doc["error"]["message"]
    assert "generation" not in doc
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_direction_edited_mid_job_fails_closed_and_stores_no_generation(env):
    env.runs.direction["directionDigest"] = "edited"
    env.runs.doc["directionDigest"] = "dd"  # the plan pinned it at submit (#1027)

    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed" and "direction_changed" in doc["error"]["message"]
    assert "generation" not in doc
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_storyboard_edited_mid_job_fails_closed_and_stores_no_generation(env):
    env.runs.doc["storyboardDigest"] = "pinned-at-submit"  # the storyboard is now at "sd"

    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    doc = env.runs.doc
    assert doc["status"] == "failed" and "storyboard_changed" in doc["error"]["message"]
    assert "generation" not in doc
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
async def test_matching_or_missing_storyboard_pin_does_not_fail_the_plan(env):
    env.runs.doc["storyboardDigest"] = "sd"
    assert (await _process(env, [generation_reply()]))["plan_status"] == "ready"

@pytest.mark.asyncio
async def test_unexpected_crash_fails_job_and_doc_instead_of_hanging(env, monkeypatch):
    # The task wrapper only logs; an uncaught crash used to leave the job GENERATING and
    # the doc in progress, so the stage loaded forever.
    def boom(*args, **kwargs):
        raise IndexError("list index out of range")

    monkeypatch.setattr(handler, "call_stage", boom)
    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    assert env.runs.doc["status"] == "failed"
    assert "IndexError" in env.runs.doc["error"]["message"]
    assert env.queue.failures == [("internal_error", "IndexError: list index out of range")]


# ---------------------------------------------------------------------------
# #1030 step 5: dialogue measured and fitted before 06 (D2-D5, D9, D10)
# ---------------------------------------------------------------------------


@pytest.fixture
def dialogue(env, monkeypatch):
    from app.workers.handlers import rc3_lipsync

    state = SimpleNamespace(v3_sec=3.0, v2_secs=[2.5], measured=[], booked=[], fresh=12)

    async def measure(*, project_id, mode, lines, tag, api_key, tmpdir, media, on_tts=None, on_stt=None):
        state.measured.append((mode, [ln.text for ln in lines], api_key))
        if on_tts is not None and state.fresh:
            await on_tts(state.fresh)
        return rc3_lipsync.Measure(
            mode, lines, None, state.v3_sec, ["p"] * len(lines), list(state.v2_secs)
        )

    async def gender(project_id, speaker):
        return None

    async def book(job, characters):
        state.booked.append((job.id, characters))
    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "eleven")
    monkeypatch.setattr(rc3_lipsync, "measure", measure)
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(handler, "record_tts_credit", book)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: object())
    return state


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_dialogue_shot_that_fits_keeps_its_length_and_records_the_fit(env, dialogue):
    result = await _process(env, [generation_reply()])

    assert result["plan_status"] == "ready"
    assert dialogue.measured == [("lipsync", ["도와줘!"], "eleven")]
    assert env.runs.doc["dialogueFit"] == {
        "SH1": {"mode": "lipsync", "lineSec": 3.0, "plannedSec": 8, "minSec": 5, "lengthSec": 8}
    }
    assert env.runs.doc["plan"]["jobs"][0]["request_duration_sec"] == 8


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_long_line_lengthens_the_shot_before_06(env, dialogue):
    dialogue.v3_sec = 6.0  # over 8 s's 5.56 s, within 10 s's 7.04 s
    await _process(env, [generation_reply()])

    doc = env.runs.doc
    assert doc["plan"]["jobs"][0]["request_duration_sec"] == 10
    assert doc["totalSec"] == 10
    assert doc["dialogueFit"]["SH1"]["minSec"] == 10
    assert env.provider.calls  # 06 ran on the fitted plan


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_too_long_fails_before_06_with_each_shot(env, dialogue):
    dialogue.v3_sec = 8.0
    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    assert env.provider.calls == []
    doc = env.runs.doc
    assert doc["status"] == "failed"
    assert doc["dialogueTooLong"] == [
        {"shotId": "SH1", "beatIds": ["B2"], "lineSec": 8.0, "limitSec": round(9.5 / 1.35, 2)}
    ]
    assert doc["planChecks"] == ["DIALOGUE_TOO_LONG"]
    assert "DIALOGUE_TOO_LONG" in env.queue.failures[0][1]
    assert env.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_missing_elevenlabs_key_fails_before_measuring(env, dialogue, monkeypatch):
    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "")
    result = await _process(env, [generation_reply()])

    assert result["status"] == "failed"
    assert dialogue.measured == [] and env.provider.calls == []
    assert env.queue.failures == [("invalid_request", "ElevenLabs key missing")]


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_fresh_tts_is_booked_on_the_plan_job_and_a_cache_hit_books_nothing(env, dialogue):
    await _process(env, [generation_reply()])
    assert dialogue.booked == [("plan-1", 12)]

    dialogue.booked.clear()
    dialogue.fresh = 0
    env.runs.doc["status"] = "running"
    await _process(env, [generation_reply()])
    assert dialogue.booked == []


@pytest.mark.asyncio
async def test_an_older_storyboard_direction_pin_does_not_fail_a_current_plan(env):
    # #1027: a direction shot edit after the storyboard was made leaves the storyboard current,
    # but its own pin is now old. The plan pinned the direction as it was at submit.
    env.runs.storyboard["directionDigest"] = "older"
    env.runs.doc["directionDigest"] = "dd"

    result = await _process(env, [generation_reply()])

    assert result["status"] == "completed" and env.runs.doc["status"] == "ready"


def _earlier_plan_with_clip(env, **clip_changes):
    """Make an earlier ready plan from this run's own plan, with a done clip drawn from it."""
    from app.core import rc3_dialogue, rc3_video

    old = {**copy.deepcopy(env.runs.doc), "id": "plan-0", "status": "ready"}
    job = old["plan"]["jobs"][0]
    frame = env.runs.frames[0]
    prompt = old["generation"]["jobs"][0]["provider_prompt"]
    clip = {
        "shotId": "SH1",
        "status": "done",
        "videoKey": "v0.mp4",
        "aspectRatio": "16:9",
        "frameImageKey": frame["imageKey"],
        "spokenLine": rc3_dialogue.spoken_line(job, DIRECTION, SCRIPT),
        "jobId": "clip-old",
        **rc3_video.clip_request(job, frame, {}, prompt),
        **clip_changes,
    }
    # Merge of integration/rc4-redesign: a #1027 clip records what carry compares in ``inputReferences``.
    clip.setdefault("inputReferences", clip.get("references"))
    env.runs.earlier_plans.append((old, [clip]))


async def _second_run(env, **clip_changes):
    await _process(env, [generation_reply()])
    _earlier_plan_with_clip(env, **clip_changes)
    env.runs.doc = {"status": "running", "budgetUsd": 20, "aspectRatio": "16:9", "frameAspectRatio": "16:9"}
    env.queue.job.status = JobStatus.PENDING
    return await _process(env, [generation_reply()])


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
async def test_identical_current_clip_is_carried_when_the_plan_turns_ready(env):
    result = await _second_run(env)

    assert result["plan_status"] == "ready" and result["clips_carried"] == ["SH1"]
    (plan_id, shot_id, doc), = env.runs.clips_written
    assert (plan_id, shot_id) == ("plan-1", "SH1")
    assert doc["videoKey"] == "v0.mp4" and doc["carriedFrom"] == {"planId": "plan-0"}
    assert doc["jobKey"] == "VJ-SH1" and "jobId" not in doc


@pytest.mark.asyncio
async def test_clip_with_a_different_length_is_not_carried(env):
    result = await _second_run(env, durationSec=99)

    assert result["clips_carried"] == [] and env.runs.clips_written == []


def _live_voices(monkeypatch, picks=None, descriptions=None):
    from app.workers.handlers import rc3_lipsync

    async def read(project_id):
        return {}, descriptions or {}, picks or {}

    monkeypatch.setattr(rc3_lipsync, "read_voice_context", read)


@pytest.mark.asyncio
async def test_a_clip_whose_speaker_now_has_another_voice_is_not_carried(env, monkeypatch):
    # #1033 R7: the clip spoke C_A in "retired"; C_A's voice now is the automatic one.
    _live_voices(monkeypatch)
    result = await _second_run(
        env, lipsyncVoice=[{"speaker": "C_A", "voiceId": "retired"}], voiceList="rc3-v1"
    )

    assert result["clips_carried"] == [] and env.runs.clips_written == []


@pytest.mark.asyncio
@pytest.mark.per_shot_currency  # merge of integration/rc4-redesign: sandbox #1027, off by default
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_an_older_clip_is_carried_until_the_pd_picks_a_voice(env, dialogue, monkeypatch):
    from app.core import rc3_voices

    _live_voices(monkeypatch)
    recorded = [{"speaker": "C_A", "voiceId": "retired"}]
    result = await _second_run(env, lipsyncVoice=recorded)
    assert result["clips_carried"] == ["SH1"]

    env.runs.clips_written.clear()
    pick = rc3_voices.character_voices()[0]["id"]
    _live_voices(monkeypatch, picks={"C_A": pick})
    result = await _second_run(env, lipsyncVoice=recorded)
    assert result["clips_carried"] == [] and env.runs.clips_written == []
