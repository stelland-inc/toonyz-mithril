"""#1009 step 7: RC3 clip handler with lip-sync on (R1, R4, R11-R13, R16-R20).

The attempts loop has its own tests (test_lipsync_dialogue.py); here `run_lipsync`, `prepare`
and `plain_mux` are replaced so the test sees only what the handler wires around them.
"""

import pytest

from app.core.rc3_video import spent_usd
from app.services.credits import get_tts_cost
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncResult
from app.workers.handlers.rc3_lipsync import MuxOnly, Prepared, Skipped, VoicedLine
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401

SUFFIX = "; the character speaks: {도와줘!}"
PREPARED = Prepared(
    text="도와줘!",
    speaker="C_A",
    beats=[{"id": "B2", "text": "도와줘!"}],
    voice_id="voice-1",
    tag="[angry]",
    line=LineAudio(audio=b"v3", words=[{"text": "도와줘!", "start": 0.0, "end": 1.0}]),
    reference_url="https://cdn/ref.mp3",
)


def off_screen(monkeypatch):
    """E2E 2026-11-18 (L-2): the line's speaker (C_A) is not in the shot, so a line too long to sync is still laid
    over the render; with the speaker on screen the clip stops before Seedance (``LINE_DOES_NOT_FIT``)."""
    monkeypatch.setattr(handler.rc3_scene_graph, "in_frame_of", lambda direction_doc, shot_id: ["C_OTHER"])


class Fakes:
    def __init__(self):
        self.prepare_result = PREPARED
        self.prepare_calls = []
        self.mux_calls = []
        self.script = None  # async (render_fn, before_regen, params) -> LipsyncResult
        self.before_regen_answers = []
        self.mux_speedup = 1.0


@pytest.fixture
def lip(env, monkeypatch):  # noqa: F811
    fakes = Fakes()
    monkeypatch.setattr(handler.settings, "rc3_dialogue_lipsync_enabled", True)

    async def prepare(**kwargs):
        fakes.prepare_calls.append(kwargs)
        return fakes.prepare_result

    async def plain_mux(**kwargs):
        fakes.mux_calls.append(kwargs)
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return fakes.mux_speedup

    async def fake_run(params, *, line, render_fn, before_regen, **_):
        return await fakes.script(render_fn, before_regen, params)

    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux", plain_mux)
    # The #1030 path's mux of lines (merge 2026-11-24): the same fake.
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux_lines", plain_mux)
    monkeypatch.setattr(handler, "run_lipsync", fake_run)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: object())
    env.fakes = fakes
    return env


def _applied(render_path, tmp_name="shipped.mp4"):
    import os

    shipped = os.path.join(os.path.dirname(render_path), tmp_name)
    with open(shipped, "wb") as f:
        f.write(b"SHIPPED")
    return LipsyncResult(
        status="applied",
        video_path=shipped,
        raw_video_path=render_path,
        renders=1,
        dialogue_timing=[{"beatId": "B2", "startSec": 0.5, "endSec": 1.4}],
        report_key="rk",
    )


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_pass_sends_suffix_reference_and_audio_but_keeps_provider_prompt(lip):
    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is True and request.send_reference_audio is True
    assert request.reference_audio_url == "https://cdn/ref.mp3"
    assert request.prompt.endswith(SUFFIX)

    clip = lip.runs.clips["SH1"]
    assert clip["providerPrompt"] == "Prompt SH1."          # R4: untouched
    assert clip["sentPrompt"] == request.prompt
    assert clip["generateAudio"] is True
    assert clip["lipsyncStatus"] == "applied" and clip["lipsyncReportKey"] == "rk"
    assert clip["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.5, "endSec": 1.4}]
    assert clip["lipsyncVoice"] == {"speaker": "C_A", "voiceId": "voice-1", "profile": None}
    assert clip["voiceList"] == "rc3-v1"                      # #1033 R7
    assert clip["rawVideoKey"].endswith(".raw.mp4")
    assert lip.videos[clip["videoKey"]] == b"SHIPPED"       # R3: shipped replaces videoKey
    assert lip.videos[clip["rawVideoKey"]] == b"mp4"
    assert lip.fakes.mux_calls == []


@pytest.mark.asyncio
async def test_text_check_ignores_the_suffix(lip, monkeypatch):
    # R19: the Hangul line is in sentPrompt on purpose; the check must not see it.
    seen = []
    real = handler.rc3_language.provider_text_check
    monkeypatch.setattr(
        handler.rc3_language, "provider_text_check", lambda p, n: seen.append(p) or real(p, n)
    )

    async def script(render_fn, before_regen, params):
        return _applied((await render_fn(1)).video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert seen and "도와줘" not in seen[0]
    assert "도와줘" in lip.runs.clips["SH1"]["sentPrompt"]


@pytest.mark.asyncio
async def test_regeneration_costs_land_in_history_so_spent_sees_them(lip):
    FakeSeedance.tokens = 100_000   # well under the $10 cap, so the regeneration is allowed
    async def script(render_fn, before_regen, params):
        await render_fn(1)
        assert await before_regen(2) is None
        outcome = await render_fn(2)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    one = clip["costUsd"]
    assert one > 0 and len(FakeSeedance.instances[0].submits) == 2
    assert len(clip["history"]) == 1 and clip["history"][0]["costUsd"] == one
    assert clip["history"][0]["videoKey"] is None
    assert spent_usd([clip]) == pytest.approx(2 * one)
    assert clip["costUnknown"] is False
    # #1014: every completed render is booked, including the regeneration the clip doc keeps in history.
    assert [r["cost_usd"] for r in lip.credits.rows] == [pytest.approx(one), pytest.approx(one)]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_budget_stops_the_regeneration_and_falls_back_to_the_plain_mux(lip):
    lip.runs.plan["budgetUsd"] = 0.01   # one render already passes it
    answers = []

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        answers.append(await before_regen(2))
        return LipsyncResult(
            status="fallback",
            video_path=outcome.video_path,
            raw_video_path=outcome.video_path,
            reason=answers[0],
            renders=1,
        )

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert answers == ["budget"]
    assert len(FakeSeedance.instances[0].submits) == 1          # no extra paid render
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncStatus"] == "fallback" and clip["lipsyncReason"] == "budget"
    assert lip.videos[clip["videoKey"]] == b"MUXED"
    # Owner decision R1: the fallback lays the line's own take; it carries no text or voice to read again.
    assert lip.fakes.mux_calls[0]["take"] is PREPARED.line and "text" not in lip.fakes.mux_calls[0]


@pytest.mark.asyncio
async def test_render_without_token_usage_marks_the_clip_cost_unknown(lip):
    FakeSeedance.tokens = None

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["costUsd"] is None and clip["costUnknown"] is True
    assert len(lip.credits.rows) == 1 and lip.credits.rows[0]["estimated"] is True


@pytest.mark.asyncio
async def test_a_render_that_fails_its_poll_in_a_lipsync_run_books_nothing(lip):
    FakeSeedance.statuses = ["failed"]

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        assert outcome.video_path is None
        return LipsyncResult(status="failed", video_path=None, raw_video_path=None, reason="render")

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert lip.credits.rows == []


@pytest.mark.asyncio
async def test_prepare_books_fresh_tts_and_the_fallback_mux_books_none(lip, monkeypatch):
    """#1014 R5: prepare books its fresh lines. Owner decision R1: the fallback mux lays the paid take, so it is
    given no booking callback and books nothing."""

    async def prepare(**kwargs):
        lip.fakes.prepare_calls.append(kwargs)
        await kwargs["on_tts"](40)  # a fresh v3 line
        await kwargs["on_tts"](30)  # a fresh v2 reference (the legacy mode's Seedance reference, never shipped)
        return PREPARED

    async def plain_mux(**kwargs):
        assert "on_tts" not in kwargs
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return True

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(
            status="fallback",
            video_path=outcome.video_path,
            raw_video_path=outcome.video_path,
            reason="cer",
            renders=1,
        )

    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux", plain_mux)
    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    tts = [r for r in lip.credits.rows if r["provider_id"] == "elevenlabs"]
    assert [r["job_type"] for r in tts] == ["rc3_clip"] * 2
    assert [r["cost_usd"] for r in tts] == [
        pytest.approx(get_tts_cost(c)) for c in (40, 30)
    ]
    assert len([r for r in lip.credits.rows if r["provider_id"] == "seedance"]) == 1


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_skipped_branch_lays_the_paid_take_and_books_no_new_line(lip, monkeypatch):
    """Owner decision R1: a line too long to sync lays the take prepare paid for; the mux books nothing (L-2: its
    speaker off screen)."""
    off_screen(monkeypatch)
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1", take=PREPARED.line, speaker="C_A")

    async def plain_mux(**kwargs):
        assert "on_tts" not in kwargs and kwargs["take"] is PREPARED.line
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return True

    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux", plain_mux)
    await handler.process_rc3_clip("clip-SH1")

    assert [r for r in lip.credits.rows if r["provider_id"] == "elevenlabs"] == []
    assert lip.runs.clips["SH1"]["dialogueAudio"] == "voice"


@pytest.mark.asyncio
async def test_cancel_before_a_regeneration_ends_the_clip(lip):
    async def script(render_fn, before_regen, params):
        await render_fn(1)
        lip.job.cancellation_requested = True
        await before_regen(2)

    lip.fakes.script = script
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert lip.runs.clips["SH1"]["error"]["code"] == handler.CANCELLED


@pytest.mark.asyncio
async def test_line_too_long_records_the_measured_fit(lip):
    lip.fakes.prepare_result = Skipped(
        "line_too_long", "긴 대사", "voice-1", line_sec=4.3456, limit_sec=4.0
    )
    await handler.process_rc3_clip("clip-SH1")

    assert lip.runs.clips["SH1"]["lipsyncFit"] == {"lineSec": 4.35, "limitSec": 4.0}


@pytest.mark.asyncio
async def test_skipped_without_a_measurement_has_no_fit(lip):
    lip.fakes.prepare_result = Skipped("multi_speaker")
    await handler.process_rc3_clip("clip-SH1")

    assert "lipsyncFit" not in lip.runs.clips["SH1"]


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_skipped_line_ships_the_plain_mux_on_a_silent_render(lip, monkeypatch):
    off_screen(monkeypatch)  # L-2: an off-screen speaker's line is laid as before
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1", take=PREPARED.line, speaker="C_A")
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.reference_audio_url is None
    assert request.prompt.endswith("Prompt SH1.")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncStatus"] == "skipped" and clip["lipsyncReason"] == "line_too_long"
    assert "rawVideoKey" not in clip
    assert lip.videos[clip["videoKey"]] == b"MUXED"
    # Owner decision R3: the take's voice, as for a lip-synced line; not a #1033 list voice, so no `voiceList`.
    assert clip["lipsyncVoice"] == {"speaker": "C_A", "voiceId": "voice-1", "profile": None}
    assert "voiceList" not in clip


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_skipped_line_ships_the_plain_mux_on_a_silent_render_1030(lip):
    """The #1030 default path (no RC4 audio switch)."""
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1")
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.reference_audio_url is None
    assert request.prompt.endswith("Prompt SH1.")
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncStatus"] == "skipped" and clip["lipsyncReason"] == "line_too_long"
    assert "rawVideoKey" not in clip
    assert lip.videos[clip["videoKey"]] == b"MUXED"
    # #1033 R7: the single-line mux fallback records who spoke, like the other mux paths
    assert clip["lipsyncVoice"] == [{"speaker": None, "voiceId": "voice-1"}]
    assert clip["voiceList"] == "rc3-v1"


@pytest.mark.asyncio
async def test_skipped_without_a_voice_ships_the_silent_clip(lip):
    lip.fakes.prepare_result = Skipped("multi_speaker")
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncReason"] == "multi_speaker"
    assert lip.fakes.mux_calls == []
    assert lip.videos[clip["videoKey"]] == b"mp4"


@pytest.mark.asyncio
async def test_clip_without_dialogue_is_byte_identical_to_gate_off(lip):
    lip.fakes.prepare_result = None
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["generateAudio"] is False and clip["sentPrompt"].endswith("Prompt SH1.")
    assert not any(k.startswith("lipsync") for k in clip) and "dialogueTiming" not in clip
    assert lip.videos[clip["videoKey"]] == b"mp4"


@pytest.mark.asyncio
async def test_gate_off_never_prepares(env, monkeypatch):  # noqa: F811
    calls = []

    async def prepare(**kwargs):
        calls.append(kwargs)

    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    monkeypatch.setattr(handler.settings, "rc3_dialogue_lipsync_enabled", False)
    await handler.process_rc3_clip("clip-SH1")

    assert calls == []
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.send_reference_audio is False
    assert not any(k.startswith("lipsync") for k in env.runs.clips["SH1"])


# ---------------------------------------------------------------------------
# #1030 step 6: every line ships; stops before the render
# ---------------------------------------------------------------------------

TWO_LINES = [
    VoicedLine("B1", "누구야", "C_A", "voice-a"),
    VoicedLine("B2", "나야", None, "narrator"),
]


@pytest.mark.asyncio
async def test_mux_only_renders_silent_with_every_line_and_muxes_them(lip):
    lip.fakes.prepare_result = MuxOnly("multi_speaker", TWO_LINES)
    lip.fakes.mux_speedup = 1.08
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.reference_audio_url is None
    assert request.send_reference_audio is False
    assert "누구야 나야" in request.prompt
    clip = lip.runs.clips["SH1"]
    assert clip["providerPrompt"] == "Prompt SH1."
    assert clip["lipsyncStatus"] == "fallback" and clip["lipsyncReason"] == "multi_speaker"
    assert clip["lipsyncVoice"] == [
        {"speaker": "C_A", "voiceId": "voice-a"},
        {"speaker": None, "voiceId": "narrator"},
    ]
    assert clip["lipsyncSpeedup"] == 1.08
    assert clip["voiceList"] == "rc3-v1"
    assert lip.fakes.mux_calls[0]["lines"] == TWO_LINES
    assert lip.videos[clip["videoKey"]] == b"MUXED"


@pytest.mark.asyncio
async def test_mux_only_unknown_speaker_ships_voiced(lip):
    lip.fakes.prepare_result = MuxOnly("unknown_speaker", TWO_LINES[1:])
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncReason"] == "unknown_speaker"
    assert clip["lipsyncSpeedup"] is None  # 1.0 = not sped up
    assert lip.videos[clip["videoKey"]] == b"MUXED"


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_line_too_long_with_room_muxes_sped_up(lip):
    lip.fakes.prepare_result = Skipped(
        "line_too_long", "긴 대사", "voice-1", line_sec=4.5, limit_sec=4.0,
        lines=[VoicedLine("B1", "긴 대사", "C_A", "voice-1")], speedup=1.1,
    )
    lip.fakes.mux_speedup = 1.1
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["status"] == "done"
    assert clip["lipsyncReason"] == "line_too_long" and clip["lipsyncSpeedup"] == 1.1
    assert lip.videos[clip["videoKey"]] == b"MUXED"


@pytest.mark.asyncio
async def test_dialogue_that_cannot_fit_stops_before_any_render(lip):
    lip.fakes.prepare_result = Skipped(
        "line_too_long", line_sec=6.3, limit_sec=5.405, lines=TWO_LINES, speedup=None
    )
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == [] or FakeSeedance.instances[0].submits == []
    clip = lip.runs.clips["SH1"]
    assert clip["error"]["code"] == handler.LINE_TOO_LONG
    assert "6.30s" in clip["error"]["message"]
    assert lip.credits.rows == []


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_missing_elevenlabs_key_never_calls_the_provider(lip):
    lip.fakes.prepare_result = Skipped("no_key")
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "failed"
    assert FakeSeedance.instances == [] or FakeSeedance.instances[0].submits == []
    clip = lip.runs.clips["SH1"]
    assert clip["error"] == {"code": handler.ELEVENLABS_KEY_MISSING, "message": "ElevenLabs key missing"}
    assert lip.queue.failures[0][0] == "invalid_request"


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_lipsync_fallback_records_its_speedup(lip):
    lip.fakes.mux_speedup = 1.12

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(
            status="fallback",
            video_path=outcome.video_path,
            raw_video_path=outcome.video_path,
            reason="cer",
            renders=1,
        )

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncStatus"] == "fallback" and clip["lipsyncSpeedup"] == 1.12
    # The merge with RC4 also records the Voice Bible profile (None here, owner decision R3).
    assert {k: clip["lipsyncVoice"][k] for k in ("speaker", "voiceId")} == {"speaker": "C_A", "voiceId": "voice-1"}


@pytest.mark.asyncio
async def test_lipsync_applied_has_no_speedup(lip):
    async def script(render_fn, before_regen, params):
        return _applied((await render_fn(1)).video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert lip.runs.clips["SH1"]["lipsyncSpeedup"] is None


# --- From sandbox (merged 2026-11-24) ---


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_prepare_and_the_lipsync_fallback_mux_book_fresh_tts(lip, monkeypatch):
    """#1014 R5: the handler hands the same booking callback to prepare and plain_mux."""

    async def prepare(**kwargs):
        lip.fakes.prepare_calls.append(kwargs)
        await kwargs["on_tts"](40)  # a fresh v3 line
        await kwargs["on_tts"](30)  # a fresh v2 reference
        return PREPARED

    async def plain_mux(**kwargs):
        await kwargs["on_tts"](30)  # a fresh plain v2 line
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return True

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(
            status="fallback",
            video_path=outcome.video_path,
            raw_video_path=outcome.video_path,
            reason="cer",
            renders=1,
        )

    monkeypatch.setattr(handler.rc3_lipsync, "prepare", prepare)
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux_lines", plain_mux)
    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    tts = [r for r in lip.credits.rows if r["provider_id"] == "elevenlabs"]
    assert [r["job_type"] for r in tts] == ["rc3_clip"] * 3
    assert [r["cost_usd"] for r in tts] == [
        pytest.approx(get_tts_cost(c)) for c in (40, 30, 30)
    ]
    assert len([r for r in lip.credits.rows if r["provider_id"] == "seedance"]) == 1


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_skipped_branch_plain_mux_books_its_fresh_line(lip, monkeypatch):
    lip.fakes.prepare_result = Skipped("line_too_long", "긴 대사", "voice-1")

    async def plain_mux(**kwargs):
        await kwargs["on_tts"](12)
        with open(kwargs["out_path"], "wb") as f:
            f.write(b"MUXED")
        return True

    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux_lines", plain_mux)
    await handler.process_rc3_clip("clip-SH1")

    tts = [r for r in lip.credits.rows if r["provider_id"] == "elevenlabs"]
    assert len(tts) == 1 and tts[0]["cost_usd"] == pytest.approx(get_tts_cost(12))
