"""Steps 6-7 audit, 2026-12-19, voices and words: whose mouth says a line (gap 2, ``rc4_native_line_wording_enabled``),
the approved voice for voice-overs and people out of the picture (gap 3, ``rc4_revoice_layers_enabled``) and wrong words
noticed (gap 12). Offline, $0."""

from __future__ import annotations

import copy

import pytest

from app.core import dialogue_mux, rc3_dialogue
from app.core import rc3_native_audio as native_core
from app.core import rc4_first_frame_voice as core
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync, rc4_voice_after
from app.workers.handlers import rc3_native_audio as native
from app.workers.handlers.lipsync_dialogue import RenderOutcome
from tests import test_audio_v5 as v5
from tests import test_rc3_clip_handler as ct
from tests.test_rc3_clip_lipsync import PREPARED
from tests.test_rc4_cc13_first_frame_voice import BedMedia, provider_accepts, switches, voices
from tests.test_rc4_cc13_off_baseline import native_env


def _line(beat, speaker, text, *, on_screen=None, delivery="spoken"):
    return {"lineId": beat, "beatIds": [beat], "shotId": "SH1", "speaker": speaker, "delivery": delivery, "text": text,
            "onScreen": on_screen, "interrupts": None, "pauses": 0, "voiceable": bool(speaker)}


SEEN = _line("B1", "C_A", "누구야", on_screen=True)
UNSEEN = _line("B2", "C_B", "나야", on_screen=False)
INNER = _line("B3", "C_A", "그날 밤이었다", on_screen=True, delivery="voiceover")
BOTH_SEEN = _line("B2", "C_B", "나야", on_screen=True)


def _lines(monkeypatch, *lines):
    """The shot speaks ``lines``: ``shot_lines`` for the native prompt, ``job_lines`` for who is seen saying them."""
    main = [0] if lines[0]["speaker"] and rc3_dialogue.line_source(lines[0]) == rc3_dialogue.MOUTH else []
    found = {"mode": "lipsync" if main else "layers", "lines": list(lines), "main": main,
             "layers": [i for i, x in enumerate(lines) if x["voiceable"] and i not in main]}
    monkeypatch.setattr(rc3_dialogue, "job_lines", lambda *a, **k: found)
    return {"mode": "mux", "speaker": None, "reason": "multi_speaker",
            "lines": [{"beat_id": x["lineId"], "text": x["text"], "speaker": x["speaker"]} for x in lines]}


def _on(monkeypatch, *names):
    for name in names:
        monkeypatch.setattr(handler.settings, name, True)


# --- gap 2: whose mouth says the line ---------------------------------------------------------------------------------


def test_a_line_is_said_by_a_mouth_in_the_picture_unless_known_otherwise():
    assert [rc3_dialogue.line_source(x) for x in (SEEN, UNSEEN, INNER, {**SEEN, "onScreen": None}, _line("B", None, "x"))] == [
        "mouth", "offscreen", "narration", "mouth", "narration"]


def test_the_prompt_says_whose_mouth_moves():
    lines = [{"beat_id": x["lineId"], "text": x["text"], "speaker": x["speaker"]} for x in (SEEN, UNSEEN, INNER)]
    labels = {None: "Narrator", "C_A": "Narin", "C_B": "Host"}
    prompt = native_core.native_prompt("A hall", lines, labels, [], {"B1": "mouth", "B2": "offscreen", "B3": "narration"})
    assert ("in order, Narin says: {누구야}, only Narin's mouth moves; "
            "Host, not visible, says: {나야}, nobody in the picture speaks it; "
            "Narin in voice-over, heard only, nobody's mouth moves: {그날 밤이었다}; Sound:") in prompt
    assert native_core.native_prompt("A hall", lines, labels, []) == native_core.native_prompt("A hall", lines, labels, [], None)


async def _clip(monkeypatch, *lines, wording=True, layers=False, first=True, cc13=True):
    found = _lines(monkeypatch, *lines)
    state, refs = native_env(monkeypatch, found, key=True)
    calls = voices(monkeypatch)
    switches(monkeypatch, first=first, cc13=cc13)
    monkeypatch.setattr(handler.settings, "rc4_native_line_wording_enabled", wording)
    monkeypatch.setattr(handler.settings, "rc4_revoice_layers_enabled", layers)
    monkeypatch.setattr(handler.settings, "rc3_dialogue_director_enabled", True)
    state.calls, state.refs = calls, refs
    return state


async def _prompt(state):
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed", result
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    await provider_accepts(request)
    return request.prompt


@pytest.mark.asyncio
async def test_the_clip_asks_for_each_line_once_with_its_mouth(monkeypatch):
    state = await _clip(monkeypatch, SEEN, {**INNER, "text": "그날 밤이었다."})
    state.runs.run["script"] = {"scenes": [{"beats": [{"beat_id": "B3", "text": "그날 밤이었다..."}]}]}
    state.runs.plan = copy.deepcopy(state.runs.plan)
    job = next(j for j in state.runs.plan["generation"]["jobs"] if j["shot_ids"] == ["SH1"])
    job["provider_prompt"] += ' She says "누구야" and thinks "그날 밤이었다...".'
    prompt = await _prompt(state)
    assert prompt.count("누구야") == 1 and prompt.count("그날 밤이었다") == 1
    assert prompt.count(handler.LINE_BELOW) == 2 and "nobody's mouth moves: {그날 밤이었다.}" in prompt


@pytest.mark.asyncio
async def test_with_the_wording_off_the_prompt_is_todays(monkeypatch):
    prompt = await _prompt(await _clip(monkeypatch, SEEN, INNER, wording=False))
    assert "says: {누구야}; " in prompt and "mouth moves" not in prompt and handler.LINE_BELOW not in prompt


@pytest.mark.asyncio
async def test_a_line_laid_afterwards_is_not_asked_of_the_video_model(monkeypatch):
    prompt = await _prompt(state := await _clip(monkeypatch, SEEN, UNSEEN, layers=True))
    assert "{누구야}" in prompt and "나야" not in prompt
    assert state.runs.clips["SH1"]["voiceAfter"]["status"] == core.NEEDED

    # Nobody in the picture speaks: no line at all, and what the render says all the same is known.
    state = await _clip(monkeypatch, UNSEEN, INNER, layers=True)
    prompt = await _prompt(state)
    assert handler.NOBODY_SPEAKS in prompt and prompt.endswith(native_core.SOUND_SUFFIX_NO_LINE)
    clip = state.runs.clips["SH1"]
    assert clip["voiceAfter"]["ownSpeech"] == [{"startSec": 0.0, "endSec": 0.4}] and not clip.get("dialogueTiming")


# --- gap 3: the plan --------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("lines,status,speakers", [
    ((UNSEEN, INNER), core.NEEDED, ["C_B", "C_A"]),
    ((INNER,), core.NEEDED, ["C_A"]),
    ((SEEN, UNSEEN), core.NEEDED, ["C_A", "C_B"]),
    ((SEEN, BOTH_SEEN), core.UNAVAILABLE, None),      # two mouths in the picture: still needs a listen
    ((SEEN, _line("B4", None, "밤이었다")), core.UNAVAILABLE, None),  # a line of nobody known would be lost
])
async def test_the_voice_step_plans_every_line_nobody_is_seen_saying(monkeypatch, lines, status, speakers):
    state = await _clip(monkeypatch, *lines, layers=True)
    await handler.process_rc3_clip("clip-SH1")
    mark = state.runs.clips["SH1"]["voiceAfter"]
    assert mark["status"] == status
    if speakers:
        assert [v["speaker"] for v in mark["voices"]] == speakers and mark["queued"] is True
        assert all(v["voiceId"] == "voice-a-bible" and v["profile"]["version"] == 3 for v in mark["voices"])


@pytest.mark.asyncio
async def test_with_the_switch_off_those_shots_need_a_listen_as_before(monkeypatch):
    state = await _clip(monkeypatch, UNSEEN, INNER)
    await handler.process_rc3_clip("clip-SH1")
    mark = state.runs.clips["SH1"]["voiceAfter"]
    assert (mark["status"], mark["why"]) == (core.UNAVAILABLE, "layered") and "voices" not in mark


@pytest.mark.asyncio
@pytest.mark.parametrize("layers", [False, True])
async def test_a_clip_drawn_from_its_references_is_voiced_afterwards_too(monkeypatch, layers):
    state = await _clip(monkeypatch, SEEN, UNSEEN, layers=layers)
    for frame in state.runs.frames:
        frame["references"] = [{"assetId": "BG:L1"}]  # the person is not in the keyframe: the reference mode
    await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["SH1"]
    assert clip["frameMode"] == "omni_reference"
    assert (clip.get("voiceAfter") or {}).get("status") == (core.NEEDED if layers else None)


# --- gap 3: the voice step itself -------------------------------------------------------------------------------------


class Media(BedMedia):
    """Every command writes what it is: the laid lines, or the room sound under them."""

    async def run_ffmpeg(self, args, label):
        self.calls.append((label, args))
        with open(args[-1], "wb") as f:
            f.write({"rc3 dialogue layers": b"LAID", "rc3 bed": b"BED"}.get(label, b"OTHER"))


async def _revoice(monkeypatch, prepared, *, duration=8, own=None, lines_sec=1.0, ack=None):
    state = v5.lip.__wrapped__(ct.env.__wrapped__(monkeypatch), monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    _on(monkeypatch, "rc3_dialogue_director_enabled", "rc4_revoice_layers_enabled")
    mark = core.queued(core.shipped(core.needed("C_A", "v", None, None), "ff.mp4", "k"), "clip-SH1")
    if own is not None:
        mark["ownSpeech"] = own
    v5.revoice_env(state, monkeypatch, v5.done_clip(videoKey="ff.mp4", rawVideoKey="ff.mp4", voiceAfter=mark,
                                                    durationSec=duration, lipsyncStatus=None, dialogueTiming=None))
    state.job.rc3_revoice_reason = core.REASON_FIRST_FRAME
    state.fakes.prepare_result = prepared
    media = Media()
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: media)
    asked = []

    async def voice_layer(project_id, line, direction_doc, plan_job, **kwargs):
        asked.append((line["lineId"], kwargs.get("acknowledged")))
        return {"audio": b"A", "words": [{"text": line["text"], "start": 0.0, "end": lines_sec}], "profile": {"key": "p"},
                "voiceId": f"voice-{line['speaker']}", "language": None}

    async def speech_onset(*a, **k):
        return 0.5

    monkeypatch.setattr(handler.rc3_lipsync, "voice_layer", voice_layer)
    monkeypatch.setattr(handler, "_speech_onset", speech_onset)
    if ack is not None:
        _on(monkeypatch, "rc3_voice_identity_enabled")
        state.runs.plan["voiceAcknowledged"] = ack
    out = await handler.process_rc3_clip("clip-SH1")
    return out, state.runs.clips["SH1"], media, asked, state


@pytest.mark.asyncio
async def test_lines_nobody_is_seen_saying_are_laid_in_their_voices_over_the_room_sound(monkeypatch):
    skipped = rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[UNSEEN, INNER])
    ack = {"p": {"version": 1}}
    out, clip, media, asked, state = await _revoice(monkeypatch, skipped, own=[], ack=ack)
    assert out["status"] == "completed", out
    assert asked == [("B2", ack), ("B3", ack)] and ct.FakeSeedance.instances == []
    assert [label for label, _ in media.calls if label.startswith("rc3")] == ["rc3 dialogue layers", "rc3 bed"]
    assert state.videos[clip["videoKey"]] == b"BED" and clip["voiceAfter"]["status"] == core.DONE
    assert [(p["speaker"], p["voiceId"]) for p in clip["dialogueLayers"]["placed"]] == [("C_B", "voice-C_B"), ("C_A", "voice-C_A")]
    assert [t["beatId"] for t in clip["dialogueTiming"]] == ["B2", "B3"]
    assert clip["lipsyncVoice"] is None and clip["dialogueAudio"] == "voice" and clip["lipsyncFallback"] == "closed_mouth"
    # The render was asked for no speech and made none: its room sound steps back, it does not vanish.
    bed = clip["voiceAfter"]["bed"]
    assert bed["gain"] == core.QUIET_GAIN and bed["windows"][-1]["endSec"] < 8


@pytest.mark.asyncio
async def test_speech_the_render_made_all_the_same_is_kept_down(monkeypatch):
    skipped = rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[INNER])
    _, clip, _, _, _ = await _revoice(monkeypatch, skipped, own=[{"startSec": 5.0, "endSec": 6.0}])
    bed = clip["voiceAfter"]["bed"]
    assert bed["gain"] == core.DUCK_GAIN and {"startSec": 5.0, "endSec": 6.0} in bed["windows"]


@pytest.mark.asyncio
async def test_a_second_unseen_line_follows_the_one_the_mouth_says(monkeypatch):
    prepared = rc3_lipsync.Prepared(**{**PREPARED.__dict__, "extras": [UNSEEN]})
    out, clip, media, asked, _ = await _revoice(monkeypatch, prepared)
    assert out["status"] == "completed", out
    assert asked == [("B2", None)] and clip["lipsyncVoice"]["speaker"] == PREPARED.speaker
    placed = clip["dialogueLayers"]["placed"][0]
    first = clip["dialogueTiming"][0]
    assert placed["speaker"] == "C_B" and placed["startSec"] > first["endSec"]
    layer = next(args for label, args in media.calls if label == "rc3 dialogue layers")
    assert "[0:a]" in " ".join(layer)  # the main line is kept under it


@pytest.mark.asyncio
async def test_a_line_that_does_not_fit_holds_the_clip(monkeypatch):
    skipped = rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[UNSEEN, INNER])
    out, clip, _, _, _ = await _revoice(monkeypatch, skipped, duration=4, lines_sec=2.5)
    assert out["status"] == "failed" and "do not fit in the clip" in out["error"]
    assert clip["videoKey"] == "ff.mp4" and clip["voiceAfter"]["status"] == core.FAILED
    assert core.cut_refusal([{"shot_id": "SH1", "video_key": "ff.mp4"}], {"SH1": clip})


@pytest.mark.asyncio
async def test_the_lines_are_read_from_the_direction_the_render_was_made_from(monkeypatch):
    """2026-12-20, shot 1-4: read as staged, somebody only heard was taken for a mouth in the picture and was not voiced."""
    given = []
    _on(monkeypatch, "rc3_dialogue_director_enabled")
    monkeypatch.setattr(handler.rc4_shot_agreement, "enabled", lambda settings: True)
    monkeypatch.setattr(handler.rc4_shot_agreement, "loaded", lambda doc, board, names: {**doc, "agreed": True})
    real = handler._lay_dialogue

    async def lay(*args, **kwargs):
        given.append(args[6].get("agreed"))
        return await real(*args, **kwargs)

    monkeypatch.setattr(handler, "_lay_dialogue", lay)
    out, _, _, _, _ = await _revoice(monkeypatch, rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[INNER]), own=[])
    assert out["status"] == "completed" and given == [True], out


def test_nothing_is_laid_with_the_switch_off(monkeypatch):
    skipped = rc3_lipsync.Skipped(rc3_dialogue.LAYERED, layers=[UNSEEN])
    _on(monkeypatch, "rc3_dialogue_director_enabled")
    monkeypatch.setattr(handler.settings, "rc4_revoice_layers_enabled", False)
    assert rc4_voice_after.layers_of(skipped) == []
    _on(monkeypatch, "rc4_revoice_layers_enabled")
    assert rc4_voice_after.layers_of(skipped) == [UNSEEN]
    monkeypatch.setattr(handler.settings, "rc3_dialogue_director_enabled", False)
    assert rc4_voice_after.layers_of(skipped) == []


def test_the_laid_lines_command():
    args = dialogue_mux.build_layer_args("raw.mp4", False, [("a.mp3", 0.4), ("b.mp3", 2.0)], "o.mp4", 5.0)
    assert "[0:a]" not in " ".join(args) and "adelay=400" in " ".join(args)


# --- gap 12: wrong words are noticed ----------------------------------------------------------------------------------


async def _heard(tmp_path, *said, lines=({"beat_id": "B1", "text": "누구야 거기", "speaker": "C_A"},), **kwargs):
    async def render(attempt):
        return RenderOutcome("/r/v.mp4", 0.5, None)

    async def transcribe(audio, name):
        return [{"text": t, "start": float(i), "end": i + 0.5} for i, t in enumerate(said)]

    class Wav:
        async def extract_wav(self, media_path, wav_path):
            open(wav_path, "wb").write(b"x")

    return await native.run_seedance_only(
        lines=list(lines), tmpdir=str(tmp_path), label="SH1", has_references=False, render_fn=render,
        no_ref_render_fn=render, transcribe_fn=transcribe, media=Wav(), **kwargs)


@pytest.mark.asyncio
async def test_the_words_heard_are_compared_with_the_script(tmp_path):
    assert (await _heard(tmp_path, "누구야", "거기!")).report["attempts"][-1]["cer"] == 0.0
    assert (await _heard(tmp_path, "안녕하세요", "여러분")).report["attempts"][-1]["cer"] > 0.5
    silent = await _heard(tmp_path, lines=())
    assert "cer" not in silent.report["attempts"][-1] and silent.own_speech is None
    assert (await _heard(tmp_path, lines=(), listen=True)).own_speech == []


@pytest.mark.asyncio
async def test_a_clip_in_the_models_own_voice_is_warned_about_wrong_words(tmp_path, monkeypatch):
    async def measured(path):
        return {"lufs": -18.0, "truePeak": -3.0, "peakDb": -3.0, "flatFactor": 0.0, "duration": 5.0, "silences": []}

    monkeypatch.setattr(handler.rc3_audio_qa, "run_measure", measured)
    fields = {"audioSource": "native", "dialogueTiming": [{"endSec": 1.5}]}

    async def kinds(report):
        qa = await handler._audio_qa(b"v", str(tmp_path), fields, report)
        return {c["kind"]: c["level"] for c in qa["checks"]}

    wrong = await kinds((await _heard(tmp_path, "안녕하세요", "여러분")).report)
    assert wrong["intelligibility"] == "warn"
    assert (await kinds((await _heard(tmp_path, "누구야", "거기")).report))["intelligibility"] == "ok"
    assert "intelligibility" not in await kinds((await _heard(tmp_path, lines=())).report)
