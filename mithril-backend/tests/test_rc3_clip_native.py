"""#1041 step 5: the RC3 clip handler with native audio on.

The loops have their own tests (test_rc3_native_audio_handler.py, test_lipsync_dialogue.py);
here the handler's wiring is under test: gate, routing, the submit, the clip doc.
"""

import pytest

from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_native_audio as rc3_native
from app.workers.handlers.lipsync_dialogue import LipsyncResult
from app.workers.handlers.rc3_lipsync import MuxOnly, VoicedLine
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, _applied, lip  # noqa: F401

SINGLE = {
    "mode": "lipsync",
    "speaker": "C_A",
    "reason": None,
    "lines": [{"beat_id": "B2", "text": "도와줘!", "speaker": "C_A"}],
}
MULTI = {
    "mode": "mux",
    "speaker": None,
    "reason": "multi_speaker",
    "lines": [
        {"beat_id": "B1", "text": "누구야", "speaker": "C_A"},
        {"beat_id": "B2", "text": "나야", "speaker": "C_B"},
    ],
}
NARRATOR = {
    "mode": "mux",
    "speaker": None,
    "reason": "unknown_speaker",
    "lines": [{"beat_id": "B1", "text": "누구야", "speaker": "C_A"}, {"beat_id": "B2", "text": "밤이었다", "speaker": None}],
}
NONE = {"mode": None, "reason": None, "speaker": None, "lines": []}
MUX_LINES = [VoicedLine("B1", "누구야", "C_A", "voice-a"), VoicedLine("B2", "나야", "C_B", "voice-b")]


class MediaStub:
    def __init__(self):
        self.calls = []

    async def video_duration(self, path):
        return 5.0

    async def extract_wav(self, media_path, wav_path):
        with open(wav_path, "wb") as f:
            f.write(media_path.encode())

    async def run_ffmpeg(self, args, label):
        self.calls.append(label)
        if "strip audio" in label:
            with open(args[-1], "wb") as f:
                f.write(b"STRIPPED")

    async def audio_stream(self, path):
        return None


def _words(*texts):
    return [{"text": t, "start": i * 0.5, "end": i * 0.5 + 0.4} for i, t in enumerate(texts)]


@pytest.fixture
def native(lip, monkeypatch):  # noqa: F811
    lip.heard = []   # per transcribe call
    lip.found = SINGLE
    lip.media = MediaStub()
    monkeypatch.setattr(handler.settings, "rc3_native_audio_enabled", True)
    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines", lambda *a, **k: lip.found)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: lip.media)

    async def transcribe(audio, filename):
        return lip.heard.pop(0)

    async def prepare_multi(**kwargs):
        return [
            rc3_native.SpeakerReference("C_A", "voice-a", "Elisa", "https://cdn/ref-a.mp3"),
            rc3_native.SpeakerReference("C_B", "voice-b", "Speaker 2", "https://cdn/ref-b.mp3"),
        ]

    monkeypatch.setattr(handler, "_transcribe", transcribe)
    monkeypatch.setattr(handler.rc3_native, "prepare_multi", prepare_multi)
    return lip


# --- R1: gate -----------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gate_off_submit_json_and_clip_doc_are_unchanged(lip):  # noqa: F811
    async def script(render_fn, before_regen, params):
        assert params.native_first is False
        return _applied((await render_fn(1)).video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_audio_urls == [] and not request.prompt.__contains__("Sound:")
    stored = next(v for k, v in lip.json.items() if k.endswith("clip-SH1.json"))
    assert "reference_audio_urls" not in stored["submit"]
    clip = lip.runs.clips["SH1"]
    assert not any(k in clip for k in ("audioSource", "nativeReason", "referenceAudio"))


@pytest.mark.asyncio
async def test_native_gate_needs_the_dialogue_gate(native, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_dialogue_lipsync_enabled", False)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and "audioSource" not in native.runs.clips["SH1"]


# --- R2: single ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_single_sends_the_suffix_and_asks_for_native_first(native):
    seen = {}

    async def script(render_fn, before_regen, params):
        seen["native_first"] = params.native_first
        result = _applied((await render_fn(1)).video_path)
        result.native = True
        return result

    native.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    assert seen["native_first"] is True
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.prompt.endswith(
        "; the character speaks: {도와줘!}; " + handler.native_core.SOUND_SUFFIX
    )
    assert request.generate_audio and request.reference_audio_url == "https://cdn/ref.mp3"
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "native" and clip["nativeReason"] is None
    assert clip["lipsyncStatus"] == "applied" and clip["generateAudio"] is True
    assert clip["lipsyncVoice"] == [{"speaker": "C_A", "voiceId": "voice-1"}]
    assert clip["referenceAudio"] == [
        {"speaker": "C_A", "voiceId": "voice-1", "url": "https://cdn/ref.mp3"}
    ]


@pytest.mark.asyncio
async def test_single_warp_on_the_same_render_is_marked_warp(native):
    async def script(render_fn, before_regen, params):
        return _applied((await render_fn(1)).video_path)   # applied, not native

    native.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "warp" and clip["nativeReason"] == "check_failed"
    assert clip["lipsyncVoice"] == {"speaker": "C_A", "voiceId": "voice-1"}


@pytest.mark.asyncio
async def test_single_all_attempts_fail_ships_the_mux(native):
    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult("fallback", outcome.video_path, outcome.video_path, renders=1, reason="wrong_line")

    native.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "mux" and clip["nativeReason"] == "check_failed"
    assert native.fakes.mux_calls and native.videos[clip["videoKey"]] == b"MUXED"


@pytest.mark.asyncio
async def test_single_refusal_re_renders_once_silent_and_muxes(native):
    async def script(render_fn, before_regen, params):
        return LipsyncResult("fallback", None, None, renders=1, reason="moderation")

    native.fakes.script = script
    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    request, _ = FakeSeedance.instances[0].submits[0]    # the silent re-render is the only submit
    assert request.generate_audio is False and request.reference_audio_url is None
    assert request.send_reference_audio is False and "Sound:" not in request.prompt
    assert request.prompt.endswith("; the character speaks: {도와줘!}")
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "mux" and clip["nativeReason"] == "refused"
    assert clip["lipsyncStatus"] == "fallback" and clip["lipsyncReason"] == "moderation"
    assert native.videos[clip["videoKey"]] == b"MUXED" and native.fakes.mux_calls


# --- R3/R4: multi, narrator ---------------------------------------------------------------


@pytest.mark.asyncio
async def test_multi_sends_one_reference_per_speaker_and_the_roster(native):
    native.found = MULTI
    native.fakes.prepare_result = MuxOnly("multi_speaker", MUX_LINES)
    native.heard = [_words("누구야", "나야")]
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_audio_urls == ["https://cdn/ref-a.mp3", "https://cdn/ref-b.mp3"]
    assert request.send_reference_audio and request.generate_audio and request.reference_audio_url is None
    assert "Speaker 2 says: {나야}" in request.prompt
    assert "Audio 1: Elisa (voice). Audio 2: Speaker 2 (voice)." in request.prompt
    assert request.prompt.endswith(handler.native_core.SOUND_SUFFIX)
    stored = next(v for k, v in native.json.items() if k.endswith("clip-SH1.json"))
    assert len(stored["submit"]["reference_audio_urls"]) == 2

    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "native" and clip["lipsyncStatus"] == "applied"
    assert [t["beatId"] for t in clip["dialogueTiming"]] == ["B1", "B2"]
    assert clip["lipsyncVoice"] == [
        {"speaker": "C_A", "voiceId": "voice-a"}, {"speaker": "C_B", "voiceId": "voice-b"},
    ]
    assert [r["url"] for r in clip["referenceAudio"]] == ["https://cdn/ref-a.mp3", "https://cdn/ref-b.mp3"]
    assert native.videos[clip["videoKey"]] == b"mp4" and not native.fakes.mux_calls


@pytest.mark.asyncio
async def test_multi_check_fail_ends_on_the_plain_mux(native):
    native.found = MULTI
    native.fakes.prepare_result = MuxOnly("multi_speaker", MUX_LINES)
    FakeSeedance.tokens = 100_000
    native.heard = [_words("누구"), _words("누구"), _words("누구")]
    await handler.process_rc3_clip("clip-SH1")

    clip = native.runs.clips["SH1"]
    assert len(FakeSeedance.instances[0].submits) == 3        # 1 + 2 regenerations
    assert clip["audioSource"] == "mux" and clip["nativeReason"] == "check_failed"
    assert clip["lipsyncStatus"] == "fallback" and clip["lipsyncReason"] == "multi_speaker"
    assert native.videos[clip["videoKey"]] == b"MUXED"
    assert len(clip["history"]) == 2                          # the two earlier paid renders


@pytest.mark.asyncio
async def test_multi_reference_failure_falls_back_to_todays_mux(native, monkeypatch):
    native.found = MULTI
    native.fakes.prepare_result = MuxOnly("multi_speaker", MUX_LINES)

    async def boom(**kwargs):
        raise RuntimeError("ffmpeg")

    monkeypatch.setattr(handler.rc3_native, "prepare_multi", boom)
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.reference_audio_urls == []
    assert "audioSource" not in native.runs.clips["SH1"]


@pytest.mark.asyncio
async def test_narrator_line_stays_on_todays_path(native):
    native.found = NARRATOR
    native.fakes.prepare_result = MuxOnly("unknown_speaker", MUX_LINES)
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and "Sound:" not in request.prompt
    assert "audioSource" not in native.runs.clips["SH1"]
    assert native.fakes.mux_calls


# --- R5: no dialogue ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_no_dialogue_keeps_seedance_sound_when_no_speech_is_heard(native):
    native.found = NONE
    native.fakes.prepare_result = None
    native.heard = [[]]
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is True and request.send_reference_audio is False
    assert request.prompt.endswith(handler.native_core.SOUND_SUFFIX_NO_LINE)
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "native" and clip["generateAudio"] is True
    assert "lipsyncStatus" not in clip
    assert native.videos[clip["videoKey"]] == b"mp4"


@pytest.mark.asyncio
async def test_no_dialogue_speech_twice_strips_to_silent_after_one_re_render(native):
    native.found = NONE
    native.fakes.prepare_result = None
    FakeSeedance.tokens = 100_000
    native.heard = [_words("네"), _words("네")]
    await handler.process_rc3_clip("clip-SH1")

    clip = native.runs.clips["SH1"]
    assert len(FakeSeedance.instances[0].submits) == 2
    assert clip["audioSource"] == "silent" and clip["nativeReason"] == "invented_speech"
    assert native.videos[clip["videoKey"]] == b"STRIPPED"


@pytest.mark.asyncio
async def test_every_native_render_is_booked_on_the_ledger(native):
    native.found = NONE
    native.fakes.prepare_result = None
    FakeSeedance.tokens = 100_000
    native.heard = [_words("네"), []]
    await handler.process_rc3_clip("clip-SH1")

    assert len(FakeSeedance.instances[0].submits) == 2
    seedance_rows = [r for r in native.credits.rows if "seedance" in str(r).lower()]
    assert len(seedance_rows) == 2


# --- R9: old clips ------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_redo_without_native_audio_clears_the_old_audio_fields(lip):  # noqa: F811
    lip.runs.clips["SH1"] = {
        "shotId": "SH1", "order": 0, "status": "failed",
        "audioSource": "native", "nativeReason": None, "referenceAudio": [{"speaker": "x"}],
    }
    lip.fakes.prepare_result = None
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["audioSource"] is None and clip["referenceAudio"] is None
