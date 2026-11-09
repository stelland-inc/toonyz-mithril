"""#1014 R5: `on_tts` fires once per fresh ElevenLabs synthesis through prepare and plain_mux."""

import pytest

from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LineAudio

PLAN_JOB = {"job_id": "VJ-S02_SH05", "shot_ids": ["S02_SH05"]}
DIRECTION = {"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1"]}]}}
SCRIPT = {
    "scenes": [
        {"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "안돼", "actor_refs": ["C_A"]}]}
    ]
}


class FakeMedia:
    async def video_duration(self, path):
        return 3.0  # long enough: no padding

    async def run_ffmpeg(self, *a, **k):
        return None


@pytest.fixture
def tts(monkeypatch):
    state = {"cache_v3": False, "cache_v2": False, "synth": [], "chars": []}

    async def get_v3(project_id, h):
        return b"v3" if state["cache_v3"] else None

    async def put_any(*a, **k):
        return None

    async def get_words(project_id, h):
        return [{"text": "안돼", "start": 0.0, "end": 1.0}]

    async def try_download(project_id, h, dest):
        if state["cache_v2"]:
            open(dest, "wb").write(b"v2")
            return True
        return False

    async def synth(text, voice_id, api_key, model_id=None):
        state["synth"].append(text)
        return b"audio"

    async def on_tts(n):
        state["chars"].append(n)

    d = rc3_lipsync.dialogue_mux
    monkeypatch.setattr(d, "get_tts_v3_cache", get_v3)
    monkeypatch.setattr(d, "put_tts_v3_cache", put_any)
    monkeypatch.setattr(d, "get_tts_v3_transcript", get_words)
    monkeypatch.setattr(d, "put_tts_v3_transcript", put_any)
    monkeypatch.setattr(d, "try_download_tts_cache", try_download)
    monkeypatch.setattr(d, "upload_tts_cache", put_any)
    monkeypatch.setattr(rc3_lipsync, "synthesize_dialogue", synth)
    monkeypatch.setattr(rc3_lipsync, "speaker_gender", lambda p, s: _none())
    monkeypatch.setattr(rc3_lipsync, "get_video_url", lambda key: f"https://cdn/{key}")
    monkeypatch.setattr(rc3_lipsync.get_settings(), "elevenlabs_api_key", "key", raising=False)
    state["on_tts"] = on_tts
    return state


async def _none():
    return None


async def _prepare(tts, on_tts="default", tmp="."):
    return await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job=PLAN_JOB, direction_doc=DIRECTION, script=SCRIPT,
        duration_sec=5, tmpdir=tmp, media=FakeMedia(),
        on_tts=tts["on_tts"] if on_tts == "default" else on_tts,
    )


@pytest.mark.asyncio
async def test_prepare_books_the_v3_line_and_the_v2_reference(tts, tmp_path):
    out = await _prepare(tts, tmp=str(tmp_path))

    assert isinstance(out, rc3_lipsync.Prepared)
    assert len(tts["chars"]) == 2 and len(tts["synth"]) == 2
    assert tts["chars"][0] == len(tts["synth"][0])  # v3: the tagged spoken line
    assert tts["chars"][1] == len("안돼")  # v2 reference: the plain text


@pytest.mark.asyncio
async def test_prepare_full_cache_hit_books_nothing(tts, tmp_path):
    tts["cache_v3"] = tts["cache_v2"] = True
    await _prepare(tts, tmp=str(tmp_path))

    assert tts["chars"] == [] and tts["synth"] == []


@pytest.mark.asyncio
async def test_prepare_without_a_callback_still_works(tts, tmp_path):
    out = await _prepare(tts, on_tts=None, tmp=str(tmp_path))

    assert isinstance(out, rc3_lipsync.Prepared) and tts["chars"] == []


@pytest.mark.asyncio
async def test_plain_mux_books_a_fresh_v2_line_and_not_a_cached_one(tts, tmp_path, monkeypatch):
    async def mux(*a, **k):
        return None

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_cached_audio", mux)
    kwargs = dict(
        raw_path="r.mp4", out_path="o.mp4", project_id="p1", text="안돼", voice_id="v",
        tmpdir=str(tmp_path), media=FakeMedia(), on_tts=tts["on_tts"],
    )
    assert await rc3_lipsync.plain_mux(**kwargs) is True
    assert tts["chars"] == [len("안돼")]

    tts["cache_v2"] = True
    await rc3_lipsync.plain_mux(**kwargs)
    assert tts["chars"] == [len("안돼")]
