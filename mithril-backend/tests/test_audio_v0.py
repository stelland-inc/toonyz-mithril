"""Audio V0, intent rc3-dialogue-audio-breaks-on-ordinary-lines."""

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.core import dialogue_mux, http_retry, loudness, speech_language
from app.models.provider import VideoSubmitResult
from app.prompts.rc3_shot_rules import NOBODY_SPEAKS
from app.services import stt
from app.workers.handlers import lipsync_dialogue as loop
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import (
    LineAudio,
    LipsyncParams,
    LipsyncResult,
    RenderOutcome,
)
from tests import test_rc3_cut_handler as cut_tests
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, lip  # noqa: F401


@pytest.fixture(autouse=True)
def fast_retries(monkeypatch):
    monkeypatch.setattr(http_retry, "RETRY_BASE_SEC", 0.0)


# --- language -----------------------------------------------------------------------------------


def test_a_lines_language_comes_from_its_script():
    assert speech_language.detect("지금 당장 나가!") == {"primary": "ko", "secondary": []}
    assert speech_language.detect("Run, now!") == {"primary": "en", "secondary": []}
    assert speech_language.detect("이건 정말 위험한 계획이야, okay?") == {"primary": "ko", "secondary": ["en"]}
    assert speech_language.detect("이건 Plan B야, okay?") == {"primary": "en", "secondary": ["ko"]}  # mostly Latin
    assert speech_language.detect("A 구역으로 가") == {"primary": "ko", "secondary": []}  # one letter
    assert speech_language.detect("...!") == {"primary": None, "secondary": []}
    assert speech_language.cache_suffix({"primary": "ko", "secondary": ["en"]}) == "ko+en"
    assert speech_language.cache_suffix(None) == "auto"


# --- retries --------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_rate_limits_and_server_errors_are_retried_and_client_errors_are_not():
    answers = [httpx.Response(429), httpx.Response(503), httpx.Response(200)]
    calls = []

    async def send():
        calls.append(1)
        return answers[len(calls) - 1]

    assert (await http_retry.send_with_retries(send, "t")).status_code == 200 and len(calls) == 3

    calls.clear()
    answers[:] = [httpx.Response(400)]
    assert (await http_retry.send_with_retries(send, "t")).status_code == 400 and len(calls) == 1

    async def broken():
        calls.append(1)
        raise httpx.ConnectTimeout("slow")

    calls.clear()
    with pytest.raises(httpx.ConnectTimeout):
        await http_retry.send_with_retries(broken, "t")
    assert len(calls) == 3


# --- STT request -------------------------------------------------------------------------------------


@pytest.fixture
def stt_client(monkeypatch):
    sent = []

    class Client:
        def __init__(self, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, headers, data, files):
            sent.append(dict(data))
            return httpx.Response(200, json={"words": [{"text": "Run", "start": 0.2, "end": 0.5, "type": "word"}]})

    @asynccontextmanager
    async def no_limit(provider):
        yield

    monkeypatch.setattr(stt.httpx, "AsyncClient", Client)
    monkeypatch.setattr(stt, "distributed_rate_limit", no_limit)
    return sent


@pytest.mark.asyncio
async def test_stt_detects_the_language_when_none_is_given_and_sends_secondaries_only_to_scribe_v3(stt_client, monkeypatch):
    settings = stt.get_settings()
    await stt.transcribe_words(b"wav", "k", language_code=None)
    assert stt_client[-1] == {"model_id": "scribe_v1", "timestamps_granularity": "word"}
    await stt.transcribe_words(b"wav", "k", language_code="ko", secondary_language_codes=["en"])
    assert "secondary_language_codes" not in stt_client[-1]
    monkeypatch.setattr(settings, "elevenlabs_stt_model", "scribe_v3")
    await stt.transcribe_words(b"wav", "k", language_code="ko", secondary_language_codes=["en"])
    assert stt_client[-1] == {"model_id": "scribe_v3", "timestamps_granularity": "word", "language_code": "ko",
                              "secondary_language_codes": ["en"]}


# --- the line and its transcript -----------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_line_with_a_language_is_transcribed_in_it_under_its_own_cache_key(monkeypatch):
    transcripts, heard, stt_seconds = {}, [], []

    async def get_audio(project_id, key):
        return b"mp3"

    async def get_transcript(project_id, key):
        return transcripts.get(key)

    async def put_transcript(project_id, key, words):
        transcripts[key] = words

    async def transcribe(audio, api_key, language_code="kor", secondary_language_codes=None, **_):
        heard.append((language_code, secondary_language_codes))
        return [{"text": "Run", "start": 0.1, "end": 0.9}]

    async def on_stt(seconds):
        stt_seconds.append(seconds)

    monkeypatch.setattr(dialogue_mux, "get_tts_v3_cache", get_audio)
    monkeypatch.setattr(dialogue_mux, "get_tts_v3_transcript", get_transcript)
    monkeypatch.setattr(dialogue_mux, "put_tts_v3_transcript", put_transcript)
    monkeypatch.setattr(rc3_lipsync, "transcribe_words", transcribe)

    language = {"primary": "en", "secondary": []}
    await rc3_lipsync.v3_line("p1", "Run!", "v1", "", "k", language=language, on_stt=on_stt)
    await rc3_lipsync.v3_line("p1", "Run!", "v1", "", "k")
    assert heard == [("en", None), ("kor", None)]
    assert len(transcripts) == 2 and any(k.endswith(".en") for k in transcripts)
    assert stt_seconds == [0.9]


@pytest.mark.asyncio
async def test_prepare_maps_a_korean_tag_and_detects_the_language_only_with_the_gate(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "job_line", lambda *a: {"text": "Run now!", "speaker": "P1", "beats": []})
    monkeypatch.setattr(rc3_lipsync, "listed_voice", lambda project_id, speaker: asyncio.sleep(0, "v1"))

    async def gender(project_id, speaker):
        return None

    seen = []

    async def v3_line(project_id, text, voice_id, tag, api_key, on_tts=None, **kwargs):
        seen.append((tag, kwargs.get("language")))
        raise RuntimeError("stop")

    monkeypatch.setattr(rc3_lipsync, "speaker_gender", gender)
    monkeypatch.setattr(rc3_lipsync, "v3_line", v3_line)
    args = dict(project_id="p1", plan_doc={"dialogueDelivery": {"J1": "화난"}}, plan_job={"job_id": "J1", "shot_ids": ["SH1"]},
                direction_doc={}, script={}, duration_sec=5, tmpdir="/tmp", media=None)
    monkeypatch.setattr(settings, "rc3_audio_fixes_enabled", True)
    await rc3_lipsync.prepare(**args)
    monkeypatch.setattr(settings, "rc3_audio_fixes_enabled", False)
    await rc3_lipsync.prepare(**args)
    assert seen == [("[angry]", {"primary": "en", "secondary": []}), ("[화난]", None)]


# --- the loop: a mismatched transcript and a refused submit --------------------------------------


def _line(words):
    return LineAudio(audio=b"v3", words=[{"text": w, "start": i * 0.3, "end": i * 0.3 + 0.2} for i, w in enumerate(words)])


@pytest.mark.asyncio
async def test_a_mismatched_line_renders_once_for_the_fallback_instead_of_leaving_no_clip(tmp_path):
    renders = []

    async def render(attempt):
        renders.append(attempt)
        return RenderOutcome(str(tmp_path / "raw.mp4"), 0.6)

    params = LipsyncParams(spoken_text="지금 당장 나가", tmpdir=str(tmp_path), render_on_mismatch=True)
    result = await loop.run_lipsync(params, line=_line(["지금당장", "나가"]), render_fn=render, transcribe_fn=None, media=None)
    assert (result.status, result.reason, result.raw_video_path, renders) == ("fallback", loop.REASON_REF_MISMATCH,
                                                                            str(tmp_path / "raw.mp4"), [1])
    old = await loop.run_lipsync(LipsyncParams(spoken_text="지금 당장 나가", tmpdir=str(tmp_path)),
                                 line=_line(["지금당장", "나가"]), render_fn=render, transcribe_fn=None, media=None)
    assert (old.status, old.raw_video_path, renders) == ("skipped", None, [1])


@pytest.mark.asyncio
async def test_a_render_made_without_refused_audio_is_kept_for_the_fallback(tmp_path):
    async def render(attempt):
        return RenderOutcome(str(tmp_path / "silent.mp4"), 0.6, moderation=True)

    result = await loop.run_lipsync(LipsyncParams(spoken_text="Run", tmpdir=str(tmp_path)), line=_line(["Run"]),
                                    render_fn=render, transcribe_fn=None, media=None)
    assert (result.status, result.reason, result.raw_video_path) == ("fallback", loop.REASON_MODERATION, str(tmp_path / "silent.mp4"))


def test_without_audio_closes_every_mouth_and_drops_the_reference():
    submit = handler.VideoSubmitRequest(
        prompt="Mira at the door.; Mira speaks: {도와줘!}; everyone else keeps their mouth closed\nSTAGING …",
        image_url="https://cdn/f.png", duration=5, aspect_ratio="16:9", generate_audio=True,
        reference_audio_url="https://cdn/ref.mp3", send_reference_audio=True,
    )
    silent = handler._without_audio(submit, "도와줘!")
    assert silent.prompt == f"Mira at the door.\nSTAGING …\n{NOBODY_SPEAKS}"
    assert (silent.generate_audio, silent.reference_audio_url, silent.send_reference_audio) == (False, None, False)
    plain = handler.VideoSubmitRequest(prompt="Hall; the character speaks: {Run}", image_url="https://cdn/f.png",
                                       duration=5, aspect_ratio="16:9")
    assert handler._without_audio(plain, "Run").prompt == f"Hall\n{NOBODY_SPEAKS}"


# --- placing the fallback line --------------------------------------------------------------------


def test_the_mux_can_start_the_line_later():
    assert dialogue_mux.build_mux_args("v.mp4", "a.mp3", "o.mp4", 1.25)[dialogue_mux.build_mux_args("v.mp4", "a.mp3", "o.mp4", 1.25).index("-af") + 1] == "adelay=1250:all=1,apad"
    plain = dialogue_mux.build_mux_args("v.mp4", "a.mp3", "o.mp4")
    assert plain[plain.index("-af") + 1] == "apad"


@pytest.mark.asyncio
async def test_the_onset_comes_from_the_renders_own_words_else_one_transcript_else_zero(tmp_path):
    with_words = SimpleNamespace(report={"attempts": [{"seed_words": [{"start": 0.9}]}, {"seed_words": [{"start": 1.4}]}]})
    assert await handler._speech_onset(with_words, None, str(tmp_path), None) == 1.4

    class Media:
        async def extract_wav(self, src, dst):
            Path(dst).write_bytes(b"wav")

    async def transcribe(audio, name):
        return [{"start": 0.7}]

    bare = SimpleNamespace(report={"attempts": [{}]}, raw_video_path="raw.mp4")
    assert await handler._speech_onset(bare, Media(), str(tmp_path), transcribe) == 0.7

    class Broken:
        async def extract_wav(self, src, dst):
            raise RuntimeError("no audio stream")

    assert await handler._speech_onset(bare, Broken(), str(tmp_path), transcribe) == 0.0


@pytest.mark.asyncio
async def test_the_placed_line_is_timed_from_its_own_words_at_the_onset(tmp_path):
    path = tmp_path / "plain_v2.mp3"
    path.write_bytes(b"mp3")

    async def transcribe(audio, name):
        return [{"text": "도와줘", "start": 0.1, "end": 0.6}, {"text": "빨리", "start": 0.7, "end": 1.1}]

    timing = await rc3_lipsync.placed_timing(str(path), [{"id": "B1", "text": "도와줘 빨리"}], 1.5, transcribe)
    assert timing == [{"beatId": "B1", "startSec": 1.6, "endSec": 2.6}]
    assert await rc3_lipsync.placed_timing(str(tmp_path / "missing.mp3"), [{"id": "B1", "text": "x"}], 1.0, transcribe) == []


@pytest.mark.asyncio
async def test_with_the_gate_the_fallback_is_laid_at_the_onset_and_timed(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_audio_fixes_enabled", True)

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        result = LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                               reason="wrong_line", renders=1)
        result.report = {"attempts": [{"seed_words": [{"text": "도와줘", "start": 0.8, "end": 1.3}]}]}
        return result

    async def placed(path, beats, onset, transcribe):
        raise AssertionError("a laid take is timed from its own words")

    lip.fakes.script = script
    monkeypatch.setattr(handler.rc3_lipsync, "placed_timing", placed)
    await handler.process_rc3_clip("clip-SH1")

    assert lip.fakes.mux_calls[-1]["delay_sec"] == 0.8
    # Owner decision R1: the take is laid in every mode, timed from its own words at the onset (0.8 + 1.0).
    assert lip.fakes.mux_calls[-1]["take"] is PREPARED.line
    clip = lip.runs.clips["SH1"]
    assert clip["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.8, "endSec": pytest.approx(1.8)}]
    assert clip["dialogueAudio"] == "voice"


@pytest.mark.asyncio
async def test_with_the_gate_a_refused_submit_renders_without_audio(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_audio_fixes_enabled", True)
    refused = []

    async def submit_job(self, request, api_key):
        self.submits.append((request, api_key))
        if request.send_reference_audio:
            refused.append(1)
            raise RuntimeError("input audio 'content[2]' may contain sensitive information")
        return VideoSubmitResult(job_id="task-silent")

    monkeypatch.setattr(FakeSeedance, "submit_job", submit_job)
    outcomes = []

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        outcomes.append(outcome)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason=loop.REASON_MODERATION, renders=1)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    silent, _ = FakeSeedance.instances[-1].submits[-1]
    assert refused == [1] and silent.generate_audio is False and silent.prompt.endswith(NOBODY_SPEAKS)
    assert outcomes[0].moderation is True and lip.runs.clips["SH1"]["status"] == "done"


# --- master loudness --------------------------------------------------------------------------------

MEASURED = '''[Parsed_loudnorm_0 @ 0x1]
{
	"input_i" : "-31.20",
	"input_tp" : "-12.40",
	"input_lra" : "6.10",
	"input_thresh" : "-41.50",
	"output_i" : "-16.10",
	"output_tp" : "-1.60",
	"output_lra" : "5.90",
	"output_thresh" : "-26.40",
	"normalization_type" : "linear",
	"target_offset" : "0.10"
}'''


def test_the_loudnorm_report_and_the_second_pass():
    report = loudness.parse_report("noise\n" + MEASURED)
    assert report["input_i"] == -31.2 and report["normalization_type"] == "linear"
    args = loudness.normalize_args("in.mp4", "out.mp4", report, loudness.Target())
    af = args[args.index("-af") + 1]
    assert af.startswith("loudnorm=I=-16.0:TP=-1.5:LRA=11.0:measured_I=-31.2:") and "linear=true" in af
    assert args[args.index("-c:v") + 1] == "copy"
    with pytest.raises(ValueError):
        loudness.parse_report("nothing here")


@pytest.mark.asyncio
async def test_the_cut_is_mastered_with_the_gate_and_ships_unmastered_when_it_fails(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    monkeypatch.setattr(cut_handler.get_settings(), "rc3_master_loudness_enabled", True)
    runs = []

    async def stderr(args):
        runs.append(args)
        if "-y" in args:
            Path(args[-1]).write_bytes(b"mastered")
        return MEASURED

    monkeypatch.setattr(cut_handler, "_ffmpeg_stderr", stderr)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))
    await cut_handler.process_rc3_cut("cut-1234567890")
    cut = cut_env.runs.cut()
    assert cut["status"] == "completed" and len(runs) == 2
    assert (cut["loudness"]["lufs"], cut["loudness"]["truePeak"], cut["loudness"]["error"]) == (-16.1, -1.6, None)
    assert cut["loudness"]["before"] == {"lufs": -31.2, "truePeak": -12.4}

    async def broken(args):
        raise RuntimeError("ffmpeg exited 1")

    monkeypatch.setattr(cut_handler, "_ffmpeg_stderr", broken)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    cut = cut_env.runs.cut()
    assert cut["status"] == "completed" and "ffmpeg exited 1" in cut["loudness"]["error"]
