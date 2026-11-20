"""#1041: Seedance owns the soundtrack. Pure prompt logic and the one-render loop."""

import pytest

from app.core import rc3_native_audio as core
from app.workers.handlers import rc3_native_audio as handler
from app.workers.handlers.lipsync_dialogue import RenderOutcome

LINES = [
    {"beat_id": "B1", "text": "누구야", "speaker": "C_A"},
    {"beat_id": "B2", "text": "밤이었다", "speaker": None},
    {"beat_id": "B3", "text": "나야", "speaker": "C_B"},
]


def test_labels_name_known_speakers_and_the_narrator():
    labels = core.label_map(LINES, {"C_A": "Elisa"})
    assert labels == {None: "Narrator", "C_A": "Elisa", "C_B": "Speaker 2"}


def test_prompt_names_every_line_with_its_speaker_and_the_roster():
    labels = core.label_map(LINES, {"C_A": "Elisa"})
    prompt = core.native_prompt("A hall", LINES, labels, ["Elisa", "Speaker 2"])
    assert "Elisa says: {누구야}; Narrator says: {밤이었다}; Speaker 2 says: {나야}" in prompt
    assert "Audio 1: Elisa (voice). Audio 2: Speaker 2 (voice)." in prompt
    assert prompt.endswith(core.SOUND_SUFFIX)


def test_no_line_prompt_asks_for_effects_and_no_speech():
    assert core.native_prompt("A hall", [], {None: "Narrator"}, []).endswith(core.SOUND_SUFFIX_NO_LINE)


def test_references_are_only_for_known_speakers():
    assert list(core.speaker_groups(LINES)) == ["C_A", "C_B"]


class Media:
    async def extract_wav(self, media_path, wav_path):
        open(wav_path, "wb").write(b"x")


def _render(outcomes):
    calls = []

    async def render(attempt):
        calls.append(attempt)
        return outcomes.pop(0)

    render.calls = calls
    return render


async def _words(audio, name):
    return [{"text": "누구야", "start": 0.5, "end": 1.0}]


async def _run(tmp_path, render, no_ref, lines=LINES[:1], refs=False, veto=None):
    return await handler.run_seedance_only(
        lines=lines, tmpdir=str(tmp_path), label="SH1", has_references=refs,
        render_fn=render, no_ref_render_fn=no_ref, transcribe_fn=_words, media=Media(),
        before_regen=veto,
    )


@pytest.mark.asyncio
async def test_one_render_ships_as_is_with_caption_timing(tmp_path):
    render, no_ref = _render([RenderOutcome("a.mp4")]), _render([])
    r = await _run(tmp_path, render, no_ref)
    assert r.video_path == "a.mp4" and r.renders == 1 and r.native_reason is None
    assert r.dialogue_timing and no_ref.calls == []


@pytest.mark.asyncio
async def test_wrong_words_are_not_gated(tmp_path):
    async def other(audio, name):
        return [{"text": "전혀 다른 말", "start": 0.0, "end": 1.0}]

    render = _render([RenderOutcome("a.mp4")])
    r = await handler.run_seedance_only(
        lines=LINES[:1], tmpdir=str(tmp_path), label="SH1", has_references=False,
        render_fn=render, no_ref_render_fn=_render([]), transcribe_fn=other, media=Media(),
    )
    assert r.video_path == "a.mp4" and r.renders == 1


@pytest.mark.asyncio
async def test_no_line_clip_ships_without_a_transcript(tmp_path):
    render = _render([RenderOutcome("a.mp4")])
    r = await _run(tmp_path, render, _render([]), lines=[])
    assert r.video_path == "a.mp4" and r.dialogue_timing == []


@pytest.mark.asyncio
async def test_transcript_failure_never_stops_the_clip(tmp_path):
    async def boom(audio, name):
        raise RuntimeError("stt")

    r = await handler.run_seedance_only(
        lines=LINES[:1], tmpdir=str(tmp_path), label="SH1", has_references=False,
        render_fn=_render([RenderOutcome("a.mp4")]), no_ref_render_fn=_render([]),
        transcribe_fn=boom, media=Media(),
    )
    assert r.video_path == "a.mp4" and r.dialogue_timing == []


@pytest.mark.asyncio
async def test_refusal_re_renders_once_without_references(tmp_path):
    render = _render([RenderOutcome(None, moderation=True)])
    no_ref = _render([RenderOutcome("b.mp4")])
    r = await _run(tmp_path, render, no_ref, refs=True)
    assert r.video_path == "b.mp4" and r.renders == 2 and r.native_reason == "refused"


@pytest.mark.asyncio
async def test_refusal_without_references_does_not_retry(tmp_path):
    render = _render([RenderOutcome(None, moderation=True, error="refused")])
    no_ref = _render([])
    r = await _run(tmp_path, render, no_ref, refs=False)
    assert r.video_path is None and r.stopped == "refused" and no_ref.calls == []


@pytest.mark.asyncio
async def test_budget_veto_stops_the_refusal_retry(tmp_path):
    async def veto(attempt):
        return "budget"

    render = _render([RenderOutcome(None, moderation=True)])
    no_ref = _render([])
    r = await _run(tmp_path, render, no_ref, refs=True, veto=veto)
    assert r.video_path is None and r.stopped == "budget" and no_ref.calls == []
