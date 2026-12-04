"""#1014 R5: `on_tts` fires once per fresh ElevenLabs synthesis through prepare and plain_mux."""

import pytest

from app.workers.handlers import rc3_lipsync

PLAN_JOB = {"job_id": "VJ-S02_SH05", "shot_ids": ["S02_SH05"]}
DIRECTION = {"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1"]}]}}
SCRIPT = {
    "scenes": [
        {"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "안돼", "actor_refs": ["C_A"]}]}
    ]
}


class FakeMedia:
    def __init__(self, line_sec=3.0, clip_sec=5.0):
        self.line_sec, self.clip_sec = line_sec, clip_sec

    async def video_duration(self, path):
        # 3.0 s lines are long enough: no reference padding.
        return self.clip_sec if path.endswith(".mp4") else self.line_sec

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
@pytest.mark.rc4_audio
async def test_plain_mux_lays_the_paid_take_and_synthesizes_nothing(tts, tmp_path, monkeypatch):
    """Owner decision R1: the mux lays the take prepare already paid for; it never synthesizes (no v2 read)."""
    calls = []

    async def mux(*a, **k):
        calls.append(k)

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_cached_audio", mux)
    take = rc3_lipsync.LineAudio(audio=b"v3", words=[])
    assert await rc3_lipsync.plain_mux(
        raw_path="r.mp4", out_path="o.mp4", tmpdir=str(tmp_path), media=FakeMedia(), take=take
    ) is True
    assert tts["synth"] == [] and tts["chars"] == []


# --- From sandbox (merged 2026-11-24) ---


@pytest.mark.asyncio
async def test_plain_mux_books_a_fresh_v2_line_and_not_a_cached_one(tts, tmp_path, monkeypatch):
    calls = []

    async def mux(*a, **k):
        calls.append(k)

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_lines", mux)
    kwargs = dict(
        raw_path="r.mp4", out_path="o.mp4", project_id="p1",
        lines=[rc3_lipsync.VoicedLine("B1", "안돼", "C_A", "v")],
        tmpdir=str(tmp_path), media=FakeMedia(), on_tts=tts["on_tts"],
    )
    assert await rc3_lipsync.plain_mux_lines(**kwargs) == 1.0
    assert tts["chars"] == [len("안돼")]

    tts["cache_v2"] = True
    await rc3_lipsync.plain_mux_lines(**kwargs)
    assert tts["chars"] == [len("안돼")]
    assert calls[0]["gap_s"] == 0.3 and calls[0]["speedup"] == 1.0


@pytest.mark.asyncio
async def test_plain_mux_speeds_up_two_lines_to_fit(tts, tmp_path, monkeypatch):
    seen = {}

    async def mux(raw, paths, secs, duration, out, tmpdir, **k):
        seen.update(paths=paths, secs=secs, duration=duration, **k)

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_lines", mux)
    lines = [
        rc3_lipsync.VoicedLine("B1", "하나", "C_A", "va"),
        rc3_lipsync.VoicedLine("B2", "둘", None, rc3_lipsync.NARRATOR_VOICE_ID),
    ]
    out = await rc3_lipsync.plain_mux_lines(
        raw_path="r.mp4", out_path="o.mp4", project_id="p1", lines=lines,
        tmpdir=str(tmp_path), media=FakeMedia(line_sec=2.5), on_tts=tts["on_tts"],
    )
    # 2.5 + 0.3 + 2.5 = 5.3 s on 5 s: 5.3 / 4.7.
    assert out == pytest.approx(5.3 / 4.7)
    assert len(seen["paths"]) == 2 and seen["duration"] == 5.0


# ---------------------------------------------------------------------------
# #1030 step 4: mux shots, narrator, D6 stop
# ---------------------------------------------------------------------------


MUX_SCRIPT = {
    "scenes": [
        {
            "beats": [
                {"beat_id": "B1", "kind": "dialogue", "text": "누구야", "actor_refs": ["C_A"]},
                {"beat_id": "B2", "kind": "dialogue", "text": "나야", "actor_refs": ["C_B"]},
            ]
        }
    ]
}


MUX_DIRECTION = {"direction": {"shots": [{"shot_id": "S02_SH05", "primary_beat_ids": ["B1", "B2"]}]}}


UNKNOWN_SCRIPT = {
    "scenes": [{"beats": [{"beat_id": "B1", "kind": "dialogue", "text": "거기 누구", "actor_refs": []}]}]
}


async def _prepare_with(tts, tmp, script, direction=DIRECTION, media=None):
    return await rc3_lipsync.prepare(
        project_id="p1", plan_doc={}, plan_job=PLAN_JOB,
        direction_doc=direction, script=script,
        duration_sec=5, tmpdir=tmp, media=media or FakeMedia(line_sec=1.5),
        on_tts=tts["on_tts"],
    )


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_two_speakers_prepare_mux_only_and_book_each_line_once(tts, tmp_path):
    out = await _prepare_with(tts, str(tmp_path), MUX_SCRIPT, MUX_DIRECTION)

    assert isinstance(out, rc3_lipsync.MuxOnly)
    assert out.reason == "multi_speaker"
    assert [(ln.beat_id, ln.speaker) for ln in out.lines] == [("B1", "C_A"), ("B2", "C_B")]
    assert tts["synth"] == ["누구야", "나야"]  # v2 only, no v3
    assert tts["chars"] == [len("누구야"), len("나야")]
    assert out.speedup == 1.0


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_mux_shot_full_cache_hit_books_nothing(tts, tmp_path):
    tts["cache_v2"] = True
    out = await _prepare_with(tts, str(tmp_path), MUX_SCRIPT, MUX_DIRECTION)

    assert isinstance(out, rc3_lipsync.MuxOnly)
    assert tts["chars"] == [] and tts["synth"] == []


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_unknown_speaker_takes_the_narrator(tts, tmp_path):
    out = await _prepare_with(tts, str(tmp_path), UNKNOWN_SCRIPT)

    assert isinstance(out, rc3_lipsync.MuxOnly)
    assert out.reason == "unknown_speaker"
    assert out.lines[0].voice_id == rc3_lipsync.NARRATOR_VOICE_ID


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_mux_too_long_even_sped_up_is_a_stop(tts, tmp_path):
    out = await _prepare_with(tts, str(tmp_path), MUX_SCRIPT, MUX_DIRECTION, FakeMedia(line_sec=3.0))

    # 3.0 + 0.3 + 3.0 = 6.3 s > 4.7 * 1.15 = 5.405.
    assert isinstance(out, rc3_lipsync.Skipped)
    assert out.reason == "line_too_long" and out.speedup is None
    assert out.line_sec == pytest.approx(6.3)
    assert out.limit_sec == pytest.approx(4.7 * 1.15)
    assert len(out.mux_lines()) == 2


@pytest.mark.asyncio
async def test_lipsync_v3_too_long_keeps_a_speedup_for_the_mux(tts, tmp_path, monkeypatch):
    async def long_words(project_id, h):
        return [{"text": "안돼", "start": 0.0, "end": 4.5}]

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_transcript", long_words)
    out = await _prepare_with(tts, str(tmp_path), SCRIPT, media=FakeMedia(line_sec=3.0))

    assert isinstance(out, rc3_lipsync.Skipped)
    assert out.reason == "line_too_long" and out.speedup == 1.0
    assert out.line_sec == 4.5 and out.voice_id


@pytest.mark.asyncio
@pytest.mark.dialogue_1030  # merge of integration/rc4-redesign: sandbox #1030, off by default
async def test_no_key_skips(tts, tmp_path, monkeypatch):
    monkeypatch.setattr(rc3_lipsync.get_settings(), "elevenlabs_api_key", "", raising=False)
    out = await _prepare_with(tts, str(tmp_path), MUX_SCRIPT, MUX_DIRECTION)
    assert isinstance(out, rc3_lipsync.Skipped) and out.reason == rc3_lipsync.REASON_NO_KEY
