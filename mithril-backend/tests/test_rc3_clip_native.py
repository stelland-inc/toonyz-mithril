"""#1041: the RC3 clip handler with native audio on. Seedance owns the soundtrack: one render
with generate_audio, no ElevenLabs line measured, warped, muxed or stripped."""

import pytest

from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_native_audio as rc3_native
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import _applied, lip  # noqa: F401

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

    async def prepare_references(**kwargs):
        groups = list(kwargs["found"]["lines"])
        speakers = [x["speaker"] for x in groups if x["speaker"]]
        urls = {"C_A": "https://cdn/ref-a.mp3", "C_B": "https://cdn/ref-b.mp3"}
        out = []
        for sp in dict.fromkeys(speakers):
            out.append(rc3_native.SpeakerReference(sp, f"voice-{sp[-1].lower()}", kwargs["labels"][sp], urls[sp]))
        return out

    monkeypatch.setattr(handler, "_transcribe", transcribe)
    monkeypatch.setattr(handler.rc3_native, "prepare_references", prepare_references)
    return lip


# --- gate -----------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gate_off_submit_json_and_clip_doc_are_unchanged(lip):  # noqa: F811
    async def script(render_fn, before_regen, params):
        return _applied((await render_fn(1)).video_path)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_audio_urls == [] and "Sound:" not in request.prompt
    stored = next(v for k, v in lip.json.items() if k.endswith("clip-SH1.json"))
    assert "reference_audio_urls" not in stored["submit"]
    clip = lip.runs.clips["SH1"]
    assert not any(k in clip for k in ("audioSource", "nativeReason", "referenceAudio"))


# --- every path is Seedance's own audio ---------------------------------------------------


@pytest.mark.asyncio
async def test_native_works_without_the_lipsync_gate_and_never_warps_or_muxes(native, monkeypatch):
    monkeypatch.setattr(handler.settings, "rc3_dialogue_lipsync_enabled", False)
    native.heard = [_words("도와줘")]
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is True
    assert request.reference_audio_url is None
    assert request.reference_audio_urls == ["https://cdn/ref-a.mp3"]
    assert request.prompt.endswith(handler.native_core.SOUND_SUFFIX)
    assert "Elisa says: {도와줘!}" in request.prompt or "says: {도와줘!}" in request.prompt
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "native" and clip["generateAudio"] is True
    assert clip["lipsyncStatus"] == "applied" and clip["dialogueTiming"]
    assert native.videos[clip["videoKey"]] == b"mp4"
    assert not native.fakes.mux_calls and "rawVideoKey" not in clip


@pytest.mark.asyncio
async def test_two_speakers_get_one_reference_each_and_ship_as_is(native):
    native.found = MULTI
    native.heard = [_words("누구야", "나야")]
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.reference_audio_urls == ["https://cdn/ref-a.mp3", "https://cdn/ref-b.mp3"]
    assert request.send_reference_audio and request.generate_audio
    assert "Audio 1:" in request.prompt and "Audio 2:" in request.prompt
    clip = native.runs.clips["SH1"]
    assert [t["beatId"] for t in clip["dialogueTiming"]] == ["B1", "B2"]
    assert native.videos[clip["videoKey"]] == b"mp4" and not native.fakes.mux_calls


@pytest.mark.asyncio
async def test_narrator_line_goes_native_too(native):
    native.found = NARRATOR
    native.heard = [_words("누구야", "밤이었다")]
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is True and "Narrator says: {밤이었다}" in request.prompt
    assert request.reference_audio_urls == ["https://cdn/ref-a.mp3"]   # the narrator has no reference
    assert native.runs.clips["SH1"]["audioSource"] == "native"
    assert not native.fakes.mux_calls


@pytest.mark.asyncio
async def test_no_dialogue_keeps_whatever_sound_seedance_made(native):
    native.found = NONE
    await handler.process_rc3_clip("clip-SH1")

    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is True and request.send_reference_audio is False
    assert request.prompt.endswith(handler.native_core.SOUND_SUFFIX_NO_LINE)
    clip = native.runs.clips["SH1"]
    assert clip["audioSource"] == "native" and "lipsyncStatus" not in clip
    assert len(FakeSeedance.instances[0].submits) == 1
    assert native.videos[clip["videoKey"]] == b"mp4"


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
