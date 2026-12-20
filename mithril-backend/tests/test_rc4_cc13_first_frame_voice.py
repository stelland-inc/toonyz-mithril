"""CC-13 (owner decision D-CC-3): the approved keyframe is every clip's real first frame, voiced clips included, and the
approved voice comes afterwards through the re-voice.

Every submit below goes through the **real** Seedance payload builder with a fake HTTP client, so a request the
provider would refuse (first-frame mode with reference audio) fails here. No provider call; $0.
"""

from __future__ import annotations

import itertools
import os
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core import rc3_voice_identity
from app.core import rc4_first_frame_voice as core
from app.providers.seedance import SeedanceProvider
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc4_voice_after
from tests import test_rc3_clip_handler as ct
from tests.test_rc4_cc13_off_baseline import FOUND, native_env

PROFILE = {"key": "C_A", "version": 3, "status": "approved"}


async def provider_accepts(request) -> dict:
    """The JSON the real Seedance provider would post for ``request`` (raises where the provider refuses it)."""
    response = MagicMock()
    response.status_code = 200
    response.is_success = True
    response.json.return_value = {"id": "task-1"}
    client = MagicMock()
    client.post = AsyncMock(return_value=response)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    with patch("app.providers.seedance.httpx.AsyncClient", return_value=client):
        await SeedanceProvider().submit_job(request, api_key="k")
    call = client.post.call_args
    return call.kwargs.get("json") or call.args[1]


def voices(monkeypatch, *, listed="voice-a", refuse=False):
    """The re-voice's voice choice as reads only (``rc3_lipsync``); records the calls."""
    calls = []

    async def listed_voice(project_id, speaker):
        calls.append(("listed", speaker))
        return listed

    async def speaker_gender(project_id, speaker):
        return "female"

    async def choose_voice(project_id, speaker, gender, hashed, **kw):
        calls.append(("choose", speaker, gender, hashed, kw))
        if refuse:
            raise rc3_voice_identity.VoiceNotAllowedError(speaker, rc3_voice_identity.DRAFT)
        return "voice-a-bible", dict(PROFILE)

    monkeypatch.setattr(handler.rc3_lipsync, "listed_voice", listed_voice)
    monkeypatch.setattr(handler.rc3_lipsync, "speaker_gender", speaker_gender)
    monkeypatch.setattr(handler.rc3_lipsync, "choose_voice", choose_voice)
    return calls


def switches(monkeypatch, *, first: bool, cc13: bool, revoice: bool = True):
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", first)
    monkeypatch.setattr(handler.settings, "rc4_first_frame_voiced_enabled", cc13)
    monkeypatch.setattr(handler.settings, "rc3_revoice_enabled", revoice)


# --- the submit is valid in every mode combination -------------------------------------------------------------------

MATRIX = list(itertools.product([False, True], [False, True], ["none", "single", "multi"], [False, True],
                                [False, True]))


@pytest.mark.asyncio
@pytest.mark.parametrize("first,cc13,lines,key,revoice", MATRIX)
async def test_every_mode_combination_sends_a_request_the_provider_accepts(monkeypatch, first, cc13, lines, key,
                                                                          revoice):
    """First-frame mode × CC-13 × voiced or not (one or two speakers) × voice references possible (an ElevenLabs key)
    × the re-voice (the voice-after path) available or not."""
    state, ref_calls = native_env(monkeypatch, FOUND[lines], key=key)
    voices(monkeypatch)
    switches(monkeypatch, first=first, cc13=cc13, revoice=revoice)

    result = await handler.process_rc3_clip("clip-SH1")

    assert result["status"] == "completed"
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    payload = await provider_accepts(request)  # never a ValueError
    roles = [c.get("role") for c in payload["content"]]
    clip = state.runs.clips["SH1"]
    voiced = lines != "none"
    after = first and cc13 and revoice and voiced  # review M-1: CC-13 acts only where the re-voice can run
    refs = key and voiced and not after
    assert request.bind_frames is (first and not refs)
    if request.bind_frames:
        # The approved keyframe is the clip's real first frame, the only image, and no audio rides with it.
        assert roles.count("first_frame") == 1 and "reference_image" not in roles and "reference_audio" not in roles
        assert request.image_url == "https://cdn/SH1.png" and not request.reference_audio_urls
    assert bool(request.reference_audio_urls) is refs and request.send_reference_audio is refs
    if first:
        assert (clip["frameMode"], clip["frameModeReason"]) == (
            ("omni_reference", "reference_audio") if refs else ("first_frame", None))
    # No voice reference is made (no TTS paid) for a clip in first-frame mode: none could be sent.
    assert bool(ref_calls) is not request.bind_frames
    assert request.generate_audio is True  # Seedance still speaks the line, so the mouths move with it
    if not after:
        assert "voiceAfter" not in clip
        assert state.queue.created == []
        return
    mark = clip["voiceAfter"]
    assert mark["videoKey"] == clip["videoKey"] == clip["rawVideoKey"] and mark["keyframeKey"] == "k-SH1"
    if lines == "multi":
        assert (mark["status"], mark["why"], mark["speakers"]) == (core.UNAVAILABLE, "multi_speaker", ["C_A", "C_B"])
        assert state.queue.created == []
        return
    if not key:
        # Review M-1: without a key the re-voice could voice nothing, so none is queued; review M-2 / owner Q4: the
        # voice is still owed, so the clip is held from the cut with why, and its Re-voice voices it later.
        assert (mark["status"], mark["error"]["code"], mark["speaker"]) == (core.FAILED, "no_key", "C_A")
        assert core.held(clip) and core.waiting(clip, clip["videoKey"])
        assert state.queue.created == []
        return
    assert mark["status"] == core.NEEDED and mark["speaker"] == "C_A"
    assert mark["voice"] == {"voiceId": "voice-a-bible", "profile": PROFILE}
    (queued,) = state.queue.created
    assert (queued.shot_id, queued.revoice, queued.revoice_reason, queued.chain) == ("SH1", True, "first_frame", False)
    assert mark["queued"] is True and mark["jobId"] in state.enqueued


@pytest.mark.asyncio
async def test_the_off_switch_needs_first_frame_mode(monkeypatch):
    """CC-13 on without first-frame mode changes nothing: the voiced clip keeps its references, no mark."""
    state, ref_calls = native_env(monkeypatch, FOUND["single"], key=True)
    calls = voices(monkeypatch)
    switches(monkeypatch, first=False, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    assert request.bind_frames is False and request.reference_audio_urls == ["https://cdn/ref-C_A.mp3"]
    assert ref_calls and calls == [] and "voiceAfter" not in state.runs.clips["SH1"]


# --- the voice is planned before anything is paid --------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_voice_the_voice_bible_refuses_stops_the_clip_before_any_render(monkeypatch):
    state, ref_calls = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch, refuse=True)
    switches(monkeypatch, first=True, cc13=True)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed"
    assert ct.FakeSeedance.instances == [] and ref_calls == []
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "failed" and clip["error"]["code"] == rc3_voice_identity.VOICE_NOT_APPROVED


@pytest.mark.asyncio
async def test_the_plan_passes_the_runs_acknowledgements_only_with_voice_identity(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=False)
    calls = voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    state.runs.plan["voiceAcknowledged"] = {"C_A": {"version": 3}}
    monkeypatch.setattr(handler.settings, "rc3_voice_identity_enabled", True)
    await handler.process_rc3_clip("clip-SH1")
    assert calls[-1] == ("choose", "C_A", "female", "voice-a", {"acknowledged": {"C_A": {"version": 3}}})


@pytest.mark.asyncio
async def test_plan_marks_what_the_re_voice_cannot_voice(monkeypatch):
    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "el")
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", False)
    calls = voices(monkeypatch, listed=None)
    # No listed voice for the speaker: the re-voice would skip it, so nothing is promised.
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: ({"text": "t", "speaker": "C_A", "beats": []},
                                                                       None))
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, [{"speaker": "C_A"}], voice_identity=False)
    assert (mark["status"], mark["why"], mark["speakers"]) == (core.UNAVAILABLE, core.NO_VOICE, ["C_A"])
    assert calls == [("listed", "C_A")]
    # Several lines laid around the one that moves a mouth (audio V6): the re-voice lays one line, so it cannot.
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: (
        {"text": "t", "speaker": "C_A", "beats": []}, {"lines": [{"speaker": "C_A"}, {"speaker": "C_B"}],
                                                       "layers": [1]}))
    spoken = [{"speaker": "C_A"}, {"speaker": "C_B"}, {"speaker": None}]
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, spoken, voice_identity=False)
    assert (mark["status"], mark["why"], mark["speakers"]) == (core.UNAVAILABLE, core.LAYERED_LINES, ["C_A", "C_B"])
    # A line with no layers and a voice is needed, with the record CC-7 traces.
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: (
        {"text": "t", "speaker": "C_A", "beats": []}, {"lines": [{"speaker": "C_A"}], "layers": []}))
    voices(monkeypatch)
    monkeypatch.setattr(rc4_voice_after.rc4_record_voice, "trace", lambda s: {"recordKey": "R", "stateKey": s})
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, [{"speaker": "C_A"}], voice_identity=False)
    assert mark == core.needed("C_A", "voice-a-bible", PROFILE, {"recordKey": "R", "stateKey": "C_A"})


@pytest.mark.asyncio
async def test_a_silent_draft_plans_no_voice(monkeypatch):
    state, ref_calls = native_env(monkeypatch, FOUND["single"], key=True)
    calls = voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    state.runs.plan["audioMode"] = "silent_draft"
    await handler.process_rc3_clip("clip-SH1")
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    await provider_accepts(request)
    assert request.bind_frames is True and not request.reference_audio_urls
    assert calls == [] and ref_calls == [] and "voiceAfter" not in state.runs.clips["SH1"]


# --- after the render ------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_re_voice_that_cannot_be_queued_is_recorded_and_the_clip_stays_done(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    state.queue.refuse = RuntimeError("queue down")
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "completed"
    clip = state.runs.clips["SH1"]
    assert clip["status"] == "done"
    mark = clip["voiceAfter"]
    assert (mark["status"], mark["queued"], mark["queueWhy"]) == (core.NEEDED, False, core.QUEUE_FAILED)
    assert mark["queueError"] == "RuntimeError: queue down" and mark["videoKey"] == clip["videoKey"]


@pytest.mark.asyncio
async def test_a_render_waiting_for_its_voice_is_never_reused(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    monkeypatch.setattr(handler.settings, "rc3_clip_reuse_enabled", True)
    state.job.rc3_chain = True
    reads = []

    async def get_clip_reuse(project_id, digest):
        reads.append(digest)
        return {"videoKey": "reused.mp4", "source": "x"}

    state.runs.get_clip_reuse = get_clip_reuse
    await handler.process_rc3_clip("clip-SH1")
    assert reads == [] and ct.FakeSeedance.instances[0].submits  # rendered, not reused
    assert state.runs.clips["SH1"]["voiceAfter"]["status"] == core.NEEDED


@pytest.mark.asyncio
async def test_the_keyframe_sent_is_the_approved_one_and_a_newer_unapproved_redraw_stops_the_clip(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    request, _ = ct.FakeSeedance.instances[0].submits[0]
    frame = next(f for f in state.runs.frames if f["shotId"] == "SH1")
    assert request.image_url == frame["imageUrl"] and frame["approval"]["imageKey"] == frame["imageKey"]
    assert state.runs.clips["SH1"]["voiceAfter"]["keyframeKey"] == frame["approval"]["imageKey"]

    # A redraw after the approval (its image is not the approved one): nothing is rendered.
    state2, _ = native_env(monkeypatch, FOUND["single"], key=True)
    for f in state2.runs.frames:
        if f["shotId"] == "SH1":
            f.update({"imageKey": "k-SH1-redraw", "imageUrl": "https://cdn/SH1-redraw.png"})
    ct.FakeSeedance.instances = []
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and ct.FakeSeedance.instances == []
    assert state2.runs.clips["SH1"]["error"]["code"] == handler.STORYBOARD_CHANGED


@pytest.mark.asyncio
async def test_the_fact_gate_is_told_the_same_mode(monkeypatch):
    """The gate leaves effect pictures out only where the clip is in first-frame mode; it must see the planned voice
    references, as the clip's own decision does."""
    monkeypatch.setattr(handler.settings, "rc3_first_frame_mode_enabled", True)
    svc = handler.rc4_fact_gate_service
    for name, value in {"package": AsyncMock(return_value=({}, {})), "approved_places": AsyncMock(return_value={}),
                        "state_sheets_for": AsyncMock(return_value={})}.items():
        monkeypatch.setattr(svc, name, value)
    monkeypatch.setattr(svc, "shot", lambda *a, **k: {"versions": {}})
    monkeypatch.setattr(svc, "effect_candidates", lambda *a: ["EFFECT"])
    seen = []
    monkeypatch.setattr(svc, "candidates", lambda needed, sources, live, extra: seen.append(extra) or [])
    monkeypatch.setattr(svc, "pictures", lambda *a, **k: ({"versions": {}}, {}))
    monkeypatch.setattr(handler.rc4_fact_gate, "keyframe_findings", lambda *a, **k: [])
    monkeypatch.setattr(handler.rc4_fact_gate, "state_checker", lambda *a, **k: None)
    monkeypatch.setattr(handler.rc4_fact_gate, "with_findings", lambda result, findings: result)
    monkeypatch.setattr(handler, "ability_parts", AsyncMock(return_value=([], {})))
    request = {"startImage": {"imageUrl": "https://cdn/f.png"}, "references": []}
    args = (SimpleNamespace(), ("p",), "r", {}, {}, "SH1", {"references": []}, {}, {}, [], request)
    await handler._fact_gate(*args)
    await handler._fact_gate(*args, voice_refs=True)
    assert seen == [[], ["EFFECT"]]  # first frame (no effects), then the reference mode (effects are candidates)


# --- the re-voice and the cut ----------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_the_re_voice_marks_the_first_frame_render_voiced(monkeypatch):
    from tests import test_audio_v5 as v5
    from tests import test_rc3_clip_lipsync as lt

    state = lt.lip.__wrapped__(ct.env.__wrapped__(monkeypatch), monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_revoice_enabled", True)
    mark = core.queued(core.shipped(core.needed("C_A", "v", None, None), "ff.mp4", "k-SH1"), "rv-1")
    v5.revoice_env(state, monkeypatch, v5.done_clip(videoKey="ff.mp4", rawVideoKey="ff.mp4", voiceAfter=mark))

    async def check_render(params, line, ref_path, raw_path, attempt, report, result, transcribe, media, rng, align):
        shipped = raw_path.replace("raw.mp4", "shipped.mp4")
        with open(shipped, "wb") as f:
            f.write(b"VOICED")
        result.video_path, result.dialogue_timing = shipped, []
        return []

    monkeypatch.setattr(v5.lipsync_dialogue, "check_render", check_render)
    out = await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["SH1"]
    assert out["status"] == "completed" and ct.FakeSeedance.instances == []
    assert clip["voiceAfter"] == core.revoiced(mark, clip["videoKey"]) and clip["voiceAfter"]["status"] == core.DONE
    assert clip["videoKey"] != "ff.mp4" and clip["voiceAfter"]["videoKey"] == "ff.mp4"

    # A clip with no mark, or a mark for another render, is re-voiced as before.
    v5.revoice_env(state, monkeypatch, v5.done_clip())
    await handler.process_rc3_clip("clip-SH1")
    assert "voiceAfter" not in state.runs.clips["SH1"]
    other = {**mark, "videoKey": "older.mp4"}
    v5.revoice_env(state, monkeypatch, v5.done_clip(voiceAfter=other))
    await handler.process_rc3_clip("clip-SH1")
    assert state.runs.clips["SH1"]["voiceAfter"] == other


@pytest.mark.asyncio
async def test_the_cut_refuses_a_render_still_waiting_for_its_voice(monkeypatch):
    from tests import test_rc3_cut_handler as cut_tests

    env = cut_tests.env.__wrapped__(monkeypatch)
    waiting = core.shipped(core.needed("C_A", "v", None, None), "k/SH1-new.mp4", "k-SH1")
    env.runs.clips[0]["voiceAfter"] = waiting
    env.install(cut_tests.make_job([cut_tests.item("SH1"), cut_tests.item("SH2")]))
    result = await cut_handler.process_rc3_cut("cut-1234567890")
    assert result["status"] == "failed" and env.uploads == [] and env.downloads == []
    code, message = env.queue.failures[0]
    assert code == "invalid_request" and message.startswith(core.CUT_PENDING) and "SH1" in message

    # Once voiced, the voiced draw is cut in.
    env = cut_tests.env.__wrapped__(monkeypatch)
    env.runs.clips[0]["voiceAfter"] = core.revoiced(waiting, "k/SH1-voiced.mp4")
    env.install(cut_tests.make_job([cut_tests.item("SH1", "k/SH1-old.mp4")]))
    assert (await cut_handler.process_rc3_cut("cut-1234567890"))["status"] == "completed"
    # A render the re-voice cannot voice is refused until its owner listened and marked the voice checked (owner
    # 2026-12-16), then cut in.
    listen = core.shipped(core.unavailable("multi_speaker", ["A"]), "k/SH1-new.mp4", "k-SH1")
    env = cut_tests.env.__wrapped__(monkeypatch)
    assert env.runs.clips[0]["videoKey"] == "k/SH1-new.mp4"
    env.runs.clips[0]["voiceAfter"] = listen
    env.install(cut_tests.make_job([cut_tests.item("SH1", "k/SH1-new.mp4")]))
    assert (await cut_handler.process_rc3_cut("cut-1234567890"))["status"] == "failed"
    code, message = env.queue.failures[0]
    assert code == "invalid_request" and "SH1 keeps the voice made with the video and nobody has checked it" in message
    env = cut_tests.env.__wrapped__(monkeypatch)
    env.runs.clips[0]["voiceAfter"] = listen
    env.runs.clips[0][core.CHECKED] = {"videoKey": "k/SH1-new.mp4", "by": {"id": "owner-1", "name": "O"}, "at": "T"}
    env.install(cut_tests.make_job([cut_tests.item("SH1", "k/SH1-new.mp4")]))
    assert (await cut_handler.process_rc3_cut("cut-1234567890"))["status"] == "completed"


# --- the pure rules --------------------------------------------------------------------------------------------------


def test_enabled_needs_all_three_switches():
    for first, cc13, revoice in itertools.product([False, True], repeat=3):
        assert core.enabled(SimpleNamespace(rc3_first_frame_mode_enabled=first, rc4_first_frame_voiced_enabled=cc13,
                                            rc3_revoice_enabled=revoice)) is (first and cc13 and revoice)


def test_reference_audio_is_planned_as_prepare_references_would_make_it():
    one = [{"speaker": "C_A"}]
    assert core.reference_audio_planned(one, "el", voice_after=False) is True
    assert core.reference_audio_planned(one, "", voice_after=False) is False
    assert core.reference_audio_planned(one, None, voice_after=False) is False
    assert core.reference_audio_planned([{"speaker": None}], "el", voice_after=False) is False
    assert core.reference_audio_planned([], "el", voice_after=False) is False
    assert core.reference_audio_planned([{"speaker": None}, {"speaker": "C_B"}], "el", voice_after=False) is True
    assert core.reference_audio_planned(one, "el", voice_after=True) is False


def test_marks():
    needed = core.needed("C_A", "v1", None, None)
    assert needed == {"status": "needed", "via": "revoice", "reason": "first_frame", "speaker": "C_A",
                      "voice": {"voiceId": "v1"}}
    assert core.needed("C_A", "v1", {"k": 1}, {"r": 2})["voice"] == {"voiceId": "v1", "profile": {"k": 1},
                                                                    "record": {"r": 2}}
    assert core.unavailable("x", ["B", None, "A", "B"]) == {"status": "unavailable", "via": None,
                                                           "reason": "first_frame", "why": "x", "speakers": ["A", "B"]}
    shipped = core.shipped(needed, "v.mp4", "k1")
    assert shipped == {**needed, "videoKey": "v.mp4", "keyframeKey": "k1"}
    assert core.queued(shipped, "j1") == {**shipped, "queued": True, "jobId": "j1"}
    assert core.not_queued(shipped, "w") == {**shipped, "queued": False, "queueWhy": "w"}
    assert core.not_queued(shipped, "w", "e" * 400)["queueError"] == "e" * 300
    assert core.revoiced(shipped, "n.mp4") == {**shipped, "status": "done", "voicedKey": "n.mp4"}


def test_waiting_and_the_cut_refusal():
    mark = core.shipped(core.needed("C_A", "v", None, None), "a.mp4", "k")
    clip = {"voiceAfter": mark}
    assert core.waiting(clip, "a.mp4") is True
    assert core.waiting(clip, "b.mp4") is False
    assert core.waiting(clip, None) is False
    assert core.waiting({}, "a.mp4") is False and core.waiting(None, "a.mp4") is False
    assert core.waiting({"voiceAfter": core.revoiced(mark, "b.mp4")}, "a.mp4") is True   # the unvoiced draw, never
    assert core.waiting({"voiceAfter": core.revoiced(mark, "b.mp4")}, "b.mp4") is False
    assert core.waiting({"voiceAfter": {**mark, "status": core.UNAVAILABLE}}, "a.mp4") is False
    # Owner Q4 (2026-12-15): a failed re-voice holds the render.
    assert core.waiting({"voiceAfter": core.failed(mark, "c", "m")}, "a.mp4") is True
    clips = {"S1": clip, "S2": {}}
    assert core.cut_refusal([{"shot_id": "S2", "video_key": "a.mp4"}], clips) is None
    refusal = core.cut_refusal([{"shot_id": "S1", "video_key": "a.mp4"}, {"shot_id": "S3", "video_key": "a.mp4"}],
                               clips)
    assert refusal.startswith(f"{core.CUT_PENDING}: the clip of S1 ") and "S3" not in refusal


# --- found before the review: the per-draw reset, the queue order, older renders ----------------------------------


@pytest.mark.asyncio
async def test_the_per_draw_reset_does_not_clear_the_raw_render_or_the_mark(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    monkeypatch.setattr(handler.settings, "rc3_evidence_fixes_enabled", True)
    await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["SH1"]
    assert clip["rawVideoKey"] == clip["videoKey"] and clip["voiceAfter"]["videoKey"] == clip["videoKey"]


@pytest.mark.asyncio
async def test_the_queued_mark_is_written_before_the_re_voice_is_handed_to_the_worker(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    order = []

    async def enqueue(job_id):
        order.append(("enqueue", state.runs.clips["SH1"]["voiceAfter"].get("queued")))

    monkeypatch.setattr(handler, "enqueue_clip", enqueue)
    await handler.process_rc3_clip("clip-SH1")
    assert order == [("enqueue", True)]


@pytest.mark.asyncio
async def test_a_redraw_keeps_the_older_unvoiced_render_out_of_the_cut(monkeypatch):
    from tests import test_rc3_cut_handler as cut_tests

    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    first_key = state.runs.clips["SH1"]["videoKey"]
    state.job.id = "clip-SH1-redo"
    state.queue.jobs[state.job.id] = state.job
    state.runs.clips["SH1"]["status"] = "queued"
    state.runs.clips["SH1"]["jobId"] = state.job.id
    ct.FakeSeedance.instances = []
    await handler.process_rc3_clip("clip-SH1-redo")
    clip = state.runs.clips["SH1"]
    assert clip["videoKey"] != first_key
    old = next(h for h in clip["history"] if h["videoKey"] == first_key)
    assert old["voicePending"] is True
    assert core.waiting(clip, first_key) and core.waiting(clip, clip["videoKey"])
    env = cut_tests.env.__wrapped__(monkeypatch)
    env.runs.clips = [{**clip, "shotId": "SH1"}]
    env.install(cut_tests.make_job([cut_tests.item("SH1", first_key)]))
    assert (await cut_handler.process_rc3_cut("cut-1234567890"))["status"] == "failed"


def test_waiting_reads_history_flags():
    clip = {"voiceAfter": {}, "history": [{"videoKey": "a.mp4", "voicePending": True}, {"videoKey": "b.mp4"}]}
    assert core.waiting(clip, "a.mp4") is True
    assert core.waiting(clip, "b.mp4") is False
    assert core.waiting({"history": None}, "a.mp4") is False


# --- review fixes ----------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("status,why", [("quota", "quota_exceeded"), ("auth", "auth_failed")])
async def test_a_key_refused_earlier_in_the_run_promises_no_re_voice(monkeypatch, status, why):
    """Review M-1: the breaker the re-voice itself would hit; nothing is queued to fail. Review M-2 / owner Q4: the clip
    is held (not left to the cut with Seedance's voice), and the mark says why."""
    from app.services import provider_readiness

    monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "el")
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", True)
    voices(monkeypatch)
    asked = []

    async def is_refused(provider):
        asked.append(provider)
        return {"status": status}

    monkeypatch.setattr(provider_readiness, "is_refused", is_refused)
    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: (
        {"text": "t", "speaker": "C_A", "beats": []}, {"lines": [{"speaker": "C_A"}], "layers": []}))
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, [{"speaker": "C_A"}], voice_identity=False)
    assert mark == core.held_at_plan(core.needed("C_A", "voice-a-bible", PROFILE, None), why)
    assert (mark["status"], mark["error"]["code"], asked) == (core.FAILED, why, ["elevenlabs"])

    async def not_refused(provider):
        return None

    monkeypatch.setattr(provider_readiness, "is_refused", not_refused)
    mark = await rc4_voice_after.plan("p", {}, {}, {}, {}, [{"speaker": "C_A"}], voice_identity=False)
    assert mark["status"] == core.NEEDED
    # The breaker is asked only with its switch on.
    monkeypatch.setattr(handler.settings, "rc3_provider_readiness_enabled", False)
    monkeypatch.setattr(provider_readiness, "is_refused", is_refused)
    asked.clear()
    assert (await rc4_voice_after.plan("p", {}, {}, {}, {}, [{"speaker": "C_A"}],
                                       voice_identity=False))["status"] == core.NEEDED and asked == []


@pytest.mark.asyncio
async def test_a_shot_the_re_voice_cannot_voice_still_passes_the_voice_bible(monkeypatch):
    """Review M-2: several speakers keep Seedance's voice, but each is gated as the native references would gate them
    (CC-7 on, with a key); a refused voice stops the clip before the render."""
    from app.workers.handlers import rc3_native_audio as native

    monkeypatch.setattr(handler.rc3_lipsync, "find_line", lambda *a: ({"skip": "multi_speaker"}, None))
    gated = []

    async def bible(project_id, groups, acknowledged):
        gated.append((sorted(groups), acknowledged))
        if refuse:
            raise rc3_voice_identity.VoiceNotAllowedError("C_B", rc3_voice_identity.DRAFT)
        return {}

    monkeypatch.setattr(native, "_bible_voices", bible)
    spoken = [{"speaker": s, "beat_id": f"B{i}", "text": "t"} for i, s in enumerate(["C_A", "C_B", "C_C", "C_D"])]
    refuse = False
    for record, key in itertools.product([False, True], repeat=2):
        monkeypatch.setattr(handler.settings, "rc4_record_voices_enabled", record)
        monkeypatch.setattr(handler.settings, "elevenlabs_api_key", "el" if key else "")
        gated.clear()
        mark = await rc4_voice_after.plan("p", {}, {}, {}, {"voiceAcknowledged": {"C_A": 1}}, spoken,
                                          voice_identity=False)
        assert mark["status"] == core.UNAVAILABLE
        # At most three speakers, as the references would have been made.
        assert gated == ([(["C_A", "C_B", "C_C"], {"C_A": 1})] if record and key else [])
    gated.clear()
    assert await rc4_voice_after._unvoiced("p", {}, [], {"m": 1}) == {"m": 1} and gated == []  # nobody to gate
    refuse = True
    with pytest.raises(rc3_voice_identity.VoiceNotAllowedError):
        await rc4_voice_after.plan("p", {}, {}, {}, {}, spoken, voice_identity=False)

    # In the handler: the refused voice stops the clip, nothing is rendered.
    state, _ = native_env(monkeypatch, FOUND["multi"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    monkeypatch.setattr(handler.settings, "rc4_record_voices_enabled", True)
    monkeypatch.setattr(native, "_bible_voices", bible)
    result = await handler.process_rc3_clip("clip-SH1")
    assert result["status"] == "failed" and ct.FakeSeedance.instances == []
    assert state.runs.clips["SH1"]["error"]["code"] == rc3_voice_identity.VOICE_NOT_APPROVED


@pytest.mark.asyncio
async def test_a_failed_automatic_re_voice_is_marked_and_holds_the_clip(monkeypatch):
    """Review M-1, owner Q4 (2026-12-15): the mark says the re-voice failed and why, and the clip stays held from the
    cut (it would play with Seedance's voice) until a re-voice works."""
    from tests import test_audio_v5 as v5
    from tests import test_rc3_clip_lipsync as lt

    state = lt.lip.__wrapped__(ct.env.__wrapped__(monkeypatch), monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_revoice_enabled", True)
    # The re-voice job that fails below is the one the mark queued.
    mark = core.queued(core.shipped(core.needed("C_A", "v", None, None), "ff.mp4", "k-SH1"), "clip-SH1")

    async def broken(*a, **k):
        raise handler.ClipStopped("revoice_unavailable", "The line cannot be voiced (x)")

    monkeypatch.setattr(handler, "_revoice_in", broken)
    for reason, marked in (("first_frame", True), ("new voice", False)):
        v5.revoice_env(state, monkeypatch, v5.done_clip(videoKey="ff.mp4", rawVideoKey="ff.mp4", voiceAfter=mark))
        state.job.rc3_revoice_reason = reason
        out = await handler.process_rc3_clip("clip-SH1")
        clip = state.runs.clips["SH1"]
        assert out["status"] == "failed" and clip["revoice"]["status"] == "failed"
        if marked:
            assert clip["voiceAfter"] == core.failed(mark, "revoice_unavailable", "The line cannot be voiced (x)")
            assert core.waiting(clip, "ff.mp4") and core.held(clip)
        else:  # a page re-voice that fails leaves the mark waiting: the PD can try again
            assert clip["voiceAfter"] == mark and core.waiting(clip, "ff.mp4")
    # Only a mark still waiting on the stored raw render is marked failed.
    for other in ({**mark, "status": core.DONE}, {**mark, "videoKey": "older.mp4"}, {**mark, "jobId": "rv-older"}, None):
        v5.revoice_env(state, monkeypatch, v5.done_clip(videoKey="ff.mp4", rawVideoKey="ff.mp4", voiceAfter=other))
        state.job.rc3_revoice_reason = "first_frame"
        await handler.process_rc3_clip("clip-SH1")
        assert state.runs.clips["SH1"]["voiceAfter"] == other


@pytest.mark.asyncio
async def test_failed_reads_the_clip_fail_open(monkeypatch):
    class Runs:
        async def list_clips(self, *a):
            raise RuntimeError("down")

    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: Runs())
    assert await rc4_voice_after.failed(("p", "r", "d", "s"), "pl", "SH1", "c", "m", "rv-1") == {}


@pytest.mark.asyncio
async def test_a_later_draw_without_a_mark_drops_the_old_raw_render_and_mark(monkeypatch):
    """Review H-1: after a CC-13 draw, a draw made without CC-13 must not leave the old raw render for a re-voice."""
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    first_key = state.runs.clips["SH1"]["videoKey"]
    assert state.runs.clips["SH1"]["rawVideoKey"] == first_key
    switches(monkeypatch, first=True, cc13=False)
    state.job.id = "clip-SH1-redo"
    state.queue.jobs[state.job.id] = state.job
    state.runs.clips["SH1"].update({"status": "queued", "jobId": state.job.id})
    ct.FakeSeedance.instances = []
    await handler.process_rc3_clip("clip-SH1-redo")
    clip = state.runs.clips["SH1"]
    assert clip["videoKey"] != first_key and clip["rawVideoKey"] is None and clip["voiceAfter"] is None
    assert rc3_voice_identity.revoice_source(clip, True) in (None, clip["videoKey"])
    # The old unvoiced render stays out of the cut through its history entry.
    assert core.waiting(clip, first_key)
    # A draw on a clip that never had a mark writes neither field.
    state2, _ = native_env(monkeypatch, FOUND["single"], key=True)
    await handler.process_rc3_clip("clip-SH1")
    assert "voiceAfter" not in state2.runs.clips["SH1"]


@pytest.mark.asyncio
async def test_a_chained_shot_names_the_clip_it_opens_on_not_a_keyframe(monkeypatch):
    from tests import test_rc3_transitions as tt

    state = tt._chain_env(monkeypatch)
    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines", lambda *a, **k: FOUND["single"])
    monkeypatch.setattr(handler.settings, "rc4_first_frame_voiced_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_revoice_enabled", True)

    async def plan(*a, **k):
        return core.needed("C_A", "v", None, None)

    monkeypatch.setattr(rc4_voice_after, "plan", plan)
    await handler.process_rc3_clip("clip-SH2")
    clip = state.runs.clips["SH2"]
    assert clip["frameMode"] == "chain"
    mark = clip["voiceAfter"]
    assert (mark["keyframeKey"], mark["chainedFrom"], mark["videoKey"]) == (None, "SH1", clip["videoKey"])


@pytest.mark.asyncio
async def test_the_lines_must_read_the_same_twice(monkeypatch):
    """Review M-4: the mode is chosen from the first read of the script, the spoken lines from the second; if they
    differ (the first read failed) the clip stops before anything is paid, instead of shipping a voiced shot unmarked."""
    state, ref_calls = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    state.runs.direction.setdefault("direction", {})["marker"] = "the run's direction"
    seen = []
    directions = []

    def shot_lines(plan_job, direction, script):
        seen.append(script)
        directions.append(direction)
        return FOUND["single"] if len(seen) > 1 else FOUND["none"]

    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines", shot_lines)
    result = await handler.process_rc3_clip("clip-SH1")
    clip = state.runs.clips["SH1"]
    assert result["status"] == "failed" and clip["error"]["code"] == "script_changed"
    assert ct.FakeSeedance.instances == [] and ref_calls == []
    # Both reads are of the run's direction, not an empty one.
    assert len(directions) == 2 and directions[0] and directions[0] == directions[1]
    # Off first-frame mode the lines are not compared (nothing is read for the mode).
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    switches(monkeypatch, first=False, cc13=True)
    seen.clear()
    monkeypatch.setattr(handler.rc3_dialogue, "shot_lines", shot_lines)
    assert (await handler.process_rc3_clip("clip-SH1"))["status"] == "completed"


@pytest.mark.asyncio
async def test_a_mark_that_cannot_be_written_after_a_queue_failure_leaves_the_clip_done(monkeypatch):
    class Queue:
        async def create_rc3_clip_job(self, request, user_id):
            return SimpleNamespace(id="rv-9")

    async def enqueue(job_id):
        raise RuntimeError("worker down")

    writes = []

    async def update_clip(fields):
        writes.append(fields)
        if len(writes) > 1:
            raise RuntimeError("store down")

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(handler, "enqueue_clip", enqueue)
    mark = core.shipped(core.needed("C_A", "v", None, None), "a.mp4", "k")
    await rc4_voice_after.queue(SimpleNamespace(id="j", user_id="u"), ("p", "r", "d", "s"), "pl", "SH1", mark,
                                update_clip, revoice_enabled=True)
    assert writes[0] == {"voiceAfter": core.queued(mark, "rv-9")}
    # The job was made but never reached the worker: its clip no longer shows the re-voice queued.
    assert writes[1]["revoice"] is None and writes[1]["voiceAfter"]["queueWhy"] == core.QUEUE_FAILED
    # Without a job made, the clip's re-voice field is left alone.
    writes.clear()

    class Refusing:
        async def create_rc3_clip_job(self, request, user_id):
            raise RuntimeError("no")

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: Refusing())
    await rc4_voice_after.queue(SimpleNamespace(id="j", user_id="u"), ("p", "r", "d", "s"), "pl", "SH1", mark,
                                update_clip, revoice_enabled=True)
    assert "revoice" not in writes[0]
    # The page's switch off: never queued, the mark says why.
    writes.clear()
    await rc4_voice_after.queue(SimpleNamespace(id="j", user_id="u"), ("p", "r", "d", "s"), "pl", "SH1", mark,
                                update_clip, revoice_enabled=False)
    assert writes == [{"voiceAfter": core.not_queued(mark, core.REVOICE_OFF)}]


@pytest.mark.asyncio
async def test_end_to_end_a_first_frame_render_is_re_voiced_from_its_own_raw_render(monkeypatch):
    """Review info: the render CC-13 ships is what the re-voice lays the line over, and the voiced copy then ships."""
    from tests import test_audio_v5 as v5

    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    clip = dict(state.runs.clips["SH1"])
    raw = clip["videoKey"]
    assert rc3_voice_identity.revoice_source(clip, False) == raw
    (queued,) = state.queue.created
    downloads = v5.revoice_env(state, monkeypatch, clip)
    state.job.id = "clip-SH1-revoice"  # the re-voice job CC-13 queued
    state.queue.jobs[state.job.id] = state.job
    state.job.rc3_revoice_reason = queued.revoice_reason
    out = await handler.process_rc3_clip(state.job.id)
    voiced = state.runs.clips["SH1"]
    assert out["status"] == "completed", out
    assert raw in downloads and voiced["videoKey"] != raw
    assert voiced["voiceAfter"]["status"] == core.DONE and voiced["voiceAfter"]["voicedKey"] == voiced["videoKey"]
    # The unvoiced render stays out of the cut; the voiced one ships.
    assert core.waiting(voiced, raw) and not core.waiting(voiced, voiced["videoKey"])


# --- mutation follow-up: the stored values and the exact request ----------------------------------------------------


def test_the_stored_values_are_a_contract():
    """The mark is stored on the clip and read by the cut and the page: its words must not drift."""
    assert (core.NEEDED, core.UNAVAILABLE, core.DONE, core.FAILED) == ("needed", "unavailable", "done", "failed")
    assert (core.VIA_REVOICE, core.REASON_FIRST_FRAME, core.CHAINED) == ("revoice", "first_frame", "chain")
    assert (core.LAYERED_LINES, core.NO_VOICE, core.REVOICE_OFF, core.QUEUE_FAILED, core.CUT_PENDING) == (
        "layered_lines", "no_voice", "revoice_off", "queue_failed", "voice_after_pending")
    mark = {"status": core.NEEDED, "videoKey": "a.mp4"}
    assert core.failed(mark, "c", "m" * 400) == {"status": "failed", "videoKey": "a.mp4",
                                                 "error": {"code": "c", "message": "m" * 300}}
    assert core.cut_refusal([{"shot_id": "S1", "video_key": "a"}, {"shot_id": "S2", "video_key": "b"}],
                            {"S1": {"voiceAfter": {"status": "needed", "videoKey": "a"}},
                             "S2": {"voiceAfter": {"status": "needed", "videoKey": "b"}}}).startswith(
        "voice_after_pending: the clip of S1, S2 opens")


def test_no_render_named_is_never_waiting():
    # A mark that names no render (written before the render existed) holds nothing.
    assert core.waiting({"voiceAfter": {"status": core.NEEDED}}, None) is False
    assert core.waiting({"voiceAfter": {"status": core.NEEDED, "videoKey": ""}}, "") is False


@pytest.mark.asyncio
async def test_without_voice_identity_no_acknowledgement_is_passed(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=False)
    calls = voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    state.runs.plan["voiceAcknowledged"] = {"C_A": {"version": 3}}
    monkeypatch.setattr(handler.settings, "rc3_voice_identity_enabled", False)
    await handler.process_rc3_clip("clip-SH1")
    assert calls[-1] == ("choose", "C_A", "female", "voice-a", {})


@pytest.mark.asyncio
async def test_the_re_voice_is_queued_for_this_clip_exactly(monkeypatch):
    made = []

    class Queue:
        async def create_rc3_clip_job(self, request, user_id):
            made.append((request, user_id))
            return SimpleNamespace(id="rv-1")

    async def enqueue(job_id):
        made.append(job_id)

    async def update_clip(fields):
        pass

    monkeypatch.setattr(handler, "get_job_queue_service", lambda: Queue())
    monkeypatch.setattr(handler, "enqueue_clip", enqueue)
    mark = core.shipped(core.needed("C_A", "v", None, None), "a.mp4", "k")
    await rc4_voice_after.queue(SimpleNamespace(id="j", user_id="u-7"), ("P", "R", "D", "S"), "PL", "SH4", mark,
                                update_clip, revoice_enabled=True)
    (request, user), job_id = made
    assert (request.project_id, request.run_id, request.direction_id, request.storyboard_id, request.plan_id,
            request.shot_id, request.revoice, request.revoice_reason, user, job_id) == (
        "P", "R", "D", "S", "PL", "SH4", True, "first_frame", "u-7", "rv-1")


@pytest.mark.asyncio
async def test_failed_marks_only_this_shots_clip(monkeypatch):
    waiting_mark = {"status": core.NEEDED, "videoKey": "x.mp4", "jobId": "rv-1"}
    asked = []

    class Runs:
        async def list_clips(self, *a):
            asked.append(a)
            return [{"shotId": "SH0", "rawVideoKey": "y.mp4", "voiceAfter": {**waiting_mark, "videoKey": "y.mp4"}},
                    {"shotId": "SH1", "rawVideoKey": "x.mp4", "voiceAfter": waiting_mark}]

    monkeypatch.setattr(handler, "get_rc3_run_service", lambda: Runs())
    out = await rc4_voice_after.failed(("p", "r", "d", "s"), "pl", "SH1", "c", "m", "rv-1")
    assert out == {"voiceAfter": core.failed(waiting_mark, "c", "m")} and asked == [("p", "r", "d", "s", "pl")]
    assert await rc4_voice_after.failed(("p", "r", "d", "s"), "pl", "SH9", "c", "m", "rv-1") == {}
    # Review L-1: a re-voice queued for an older draw does not hold the newer draw's mark.
    assert await rc4_voice_after.failed(("p", "r", "d", "s"), "pl", "SH1", "c", "m", "rv-old") == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("lines,first,told", [("single", True, True), ("none", True, False), ("single", False, False)])
async def test_the_clip_tells_the_fact_gate_its_planned_voice_references(monkeypatch, lines, first, told):
    """The clip hands the gate the voice references it plans, so the gate decides the same mode (first-frame mode only;
    a silent shot or the mode off tells the gate nothing)."""
    native_env(monkeypatch, FOUND[lines], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=first, cc13=False)
    monkeypatch.setattr(handler.settings, "rc4_fact_gate_enabled", True)
    monkeypatch.setattr(handler.settings, "rc4_render_contract_enabled", False)
    seen = []

    async def fact_gate(*args, **kwargs):
        seen.append(kwargs)
        raise handler.ClipStopped("held", "held for the test", chain=False)

    monkeypatch.setattr(handler, "_fact_gate", fact_gate)
    await handler.process_rc3_clip("clip-SH1")
    assert len(seen) == 1 and ct.FakeSeedance.instances == []
    assert seen[0].get("voice_refs", False) is told
    assert ("voice_refs" in seen[0]) is told


# --- owner decisions 2026-12-15: hold a failed re-voice (Q4), listen to an unvoiceable shot (Q1), keep the bed (Q2) ----


def test_held_and_needs_a_listen_are_about_the_current_render_only():
    base = core.shipped(core.needed("C_A", "v", None, None), "a.mp4", "k")
    failed = {"videoKey": "a.mp4", "voiceAfter": core.failed(base, "c", "m")}
    listen = {"videoKey": "a.mp4", "voiceAfter": {**core.unavailable(core.LAYERED_LINES, ["C_A", "C_B"]),
                                                  "videoKey": "a.mp4"}}
    assert core.held(failed) is True and core.needs_listen(failed) is False
    assert core.needs_listen(listen) is True and core.held(listen) is False
    assert not core.waiting(listen, "a.mp4")  # a listen is not a hold
    for clip in ({**failed, "videoKey": "b.mp4"}, {**listen, "videoKey": "b.mp4"}, {"videoKey": "a.mp4"}, {}, None,
                 {"videoKey": None, "voiceAfter": {"status": core.FAILED, "videoKey": None}},
                 {"videoKey": "a.mp4", "voiceAfter": {"status": core.FAILED}},
                 {"videoKey": "a.mp4", "voiceAfter": {"status": core.UNAVAILABLE}}):
        assert core.held(clip) is False and core.needs_listen(clip) is False
    for status in (core.NEEDED, core.DONE):
        clip = {"videoKey": "a.mp4", "voiceAfter": {**base, "status": status}}
        assert core.held(clip) is False and core.needs_listen(clip) is False


def test_the_cut_names_the_waiting_and_the_held_shots_apart():
    def mark(status):
        return {"status": status, "videoKey": "a"}

    clips = {"S1": {"videoKey": "a", "voiceAfter": mark(core.NEEDED)},
             "S2": {"videoKey": "a", "voiceAfter": mark(core.FAILED)},
             "S3": {"videoKey": "a", "voiceAfter": mark(core.FAILED)},
             # Needs a listen and was checked by its owner (2026-12-16): cut in.
             "S4": {"videoKey": "a", "voiceAfter": mark(core.UNAVAILABLE), core.CHECKED: {"videoKey": "a"}}}
    req = [{"shot_id": s, "video_key": "a"} for s in ("S1", "S2", "S3", "S4")]
    assert core.cut_refusal(req, clips) == (
        "voice_after_pending: the clip of S1 opens on its keyframe and its line has not been voiced yet (re-voice it, or "
        "wait for the queued re-voice); the clip of S2, S3 is held: its new voice could not be added, so it would play "
        "with a voice that is not approved (re-voice it to try again, or make the clip again); the cut was not made")
    only_held = core.cut_refusal(req[1:2], clips)
    assert only_held.startswith("voice_after_pending: the clip of S2 is held") and "S1" not in only_held
    assert core.cut_refusal(req[3:], clips) is None
    # An older draw of a held clip, picked from history, is waiting (voicePending), not "held".
    clips["S5"] = {"videoKey": "new", "voiceAfter": mark(core.FAILED),
                   "history": [{"videoKey": "old", "voicePending": True}]}
    older = core.cut_refusal([{"shot_id": "S5", "video_key": "old"}], clips)
    assert "S5 opens on its keyframe" in older and "held" not in older


def test_the_bed_is_ducked_wherever_a_voice_speaks():
    new = [{"beatId": "B1", "startSec": 1.0, "endSec": 2.0}, {"beatId": "B2", "startSec": 3.0, "endSec": 3.5}]
    own = [{"beatId": "B1", "startSec": 0.8, "endSec": 1.9}]
    assert core.duck_windows(new, own, duration=5.0) == [(0.8, 2.0), (3.0, 3.5)]
    # Closer than two fades: one window (the bed is restored only in a real gap); exactly two fades apart: merged.
    gap = 2 * core.DUCK_FADE_SEC
    assert core.duck_windows([{"startSec": 1.0, "endSec": 2.0}, {"startSec": 2.0 + gap, "endSec": 3.0}]) == [(1.0, 3.0)]
    assert core.duck_windows([{"startSec": 1.0, "endSec": 2.0}, {"startSec": 2.0 + gap + 0.01, "endSec": 3.0}]) == [
        (1.0, 2.0), (2.31, 3.0)]
    # Unusable spans are ignored; no timing at all ducks the whole clip, or nothing without a length.
    bad = [{"startSec": None, "endSec": 1.0}, {"startSec": 1.0, "endSec": None}, {"startSec": 2.0, "endSec": 2.0},
           {"startSec": 3.0, "endSec": 2.5}, {}]
    assert core.duck_windows(bad, None, duration=4.0) == [(0.0, 4.0)]
    assert core.duck_windows(None, [], duration=None) == []
    assert core.duck_windows([{"startSec": 0.12345, "endSec": 1.23456}]) == [(0.123, 1.235)]


def _gain_at(expression: str, t: float) -> float:
    """The ffmpeg ``volume`` expression evaluated in Python (``clip``, ``min``, ``max`` as ffmpeg defines them)."""
    env = {"t": t, "min": min, "max": max, "clip": lambda x, lo, hi: max(lo, min(hi, x))}
    return eval(expression, {"__builtins__": {}}, env)  # noqa: S307 - our own expression, in a test


def test_the_duck_expression_ramps_down_before_each_line_and_back_after():
    expression = core.duck_expression([(1.0, 2.0), (3.0, 3.5)])
    f, g = core.DUCK_FADE_SEC, core.DUCK_GAIN
    for t, want in ((0.0, 1.0), (1.0 - f - 0.01, 1.0), (1.0 - f / 2, 1 - (1 - g) / 2), (1.0, g), (1.5, g), (2.0, g),
                    (2.0 + f / 2, 1 - (1 - g) / 2), (2.0 + f, 1.0), (2.5, 1.0), (3.2, g), (3.5 + f + 0.01, 1.0)):
        assert _gain_at(expression, t) == pytest.approx(want, abs=1e-3), t
    assert core.duck_expression([]) == "1"
    assert core.duck_expression([(1.0, 2.0)], gain=0.5, fade=0.2) == (
        "1-0.500*clip(min((t-0.800)/0.200,(2.200-t)/0.200),0,1)")


def test_the_bed_record():
    mark = {"status": core.NEEDED, "videoKey": "a.mp4"}
    assert core.bed(mark, core.BED_DUCKED, [(1.0, 2.0)]) == {
        **mark, "bed": {"kind": "ducked", "gain": core.DUCK_GAIN, "fadeSec": core.DUCK_FADE_SEC, "windows": [{"startSec": 1.0, "endSec": 2.0}]}}
    assert core.bed(mark, core.BED_NONE, error="x" * 400) == {**mark, "bed": {"kind": "none", "error": "x" * 300}}
    assert core.bed(mark, core.BED_NONE) == {**mark, "bed": {"kind": "none"}}
    assert (core.BED_DUCKED, core.BED_NONE, core.DUCK_GAIN, core.DUCK_FADE_SEC) == ("ducked", "none", 0.05, 0.15)


def test_the_bed_command_keeps_the_voice_and_lays_the_render_s_own_track_under_it():
    from app.core import dialogue_mux

    assert dialogue_mux.build_bed_args("v.mp4", "raw.mp4", "out.mp4", "EXPR") == [
        "-y", "-v", "error", "-i", "v.mp4", "-i", "raw.mp4", "-filter_complex",
        "[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo[voice];"
        "[1:a:0]aformat=sample_rates=48000:channel_layouts=stereo,volume='EXPR':eval=frame[bed];"
        "[voice][bed]amix=inputs=2:normalize=0:duration=first:dropout_transition=0,apad[a]",
        "-map", "0:v:0", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-shortest", "-movflags", "+faststart",
        "out.mp4"]
    # A mono track (the laid voice) is copied to both sides at its own level, never ffmpeg's -3 dB upmix.
    mono = dialogue_mux.build_bed_args("v.mp4", "raw.mp4", "out.mp4", "EXPR", voice_channels=1, bed_channels=2)
    assert mono[8] == (
        "[0:a:0]aformat=sample_rates=48000,pan=stereo|c0=c0|c1=c0[voice];"
        "[1:a:0]aformat=sample_rates=48000:channel_layouts=stereo,volume='EXPR':eval=frame[bed];"
        "[voice][bed]amix=inputs=2:normalize=0:duration=first:dropout_transition=0,apad[a]")
    assert dialogue_mux.build_bed_args("v.mp4", "raw.mp4", "out.mp4", "EXPR", voice_channels=2,
                                       bed_channels=1)[8].startswith(
        "[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo[voice];"
        "[1:a:0]aformat=sample_rates=48000,pan=stereo|c0=c0|c1=c0,volume=")


class BedMedia:
    def __init__(self, *, audio=True, fail=False):
        self.audio, self.fail, self.calls = audio, fail, []

    async def video_duration(self, path):
        return 5.0

    async def extract_wav(self, media_path, wav_path):
        with open(wav_path, "wb") as f:
            f.write(b"wav")

    async def audio_stream(self, path):
        self.calls.append(("probe", path))
        # The render's own track is stereo; the laid voice mono.
        return {"start_time": 0.0, "duration": 5.0, "channels": 2 if "raw" in path else 1} if self.audio else None

    async def run_ffmpeg(self, args, label):
        self.calls.append((label, args))
        if self.fail:
            raise RuntimeError("ffmpeg bed failed")
        if label == "rc3 bed":
            with open(args[-1], "wb") as f:
                f.write(b"BED")


@pytest.mark.asyncio
async def test_lay_bed(tmp_path):
    from app.core import dialogue_mux

    mark = core.shipped(core.needed("C_A", "v", None, None), "raw.mp4", "k")
    own = [{"beatId": "B1", "startSec": 0.5, "endSec": 1.2}]
    new = [{"beatId": "B1", "startSec": 0.7, "endSec": 1.6}]
    previous = {"videoKey": "raw.mp4", "rawVideoKey": "raw.mp4", "durationSec": 5.0, "dialogueTiming": own,
                "voiceAfter": mark}
    media = BedMedia()
    path, out_mark = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media,
                                                   new)
    assert path == str(tmp_path / "voiced_bed.mp4") and open(path, "rb").read() == b"BED"
    assert out_mark == core.bed(mark, core.BED_DUCKED, [(0.5, 1.6)])
    assert media.calls == [("probe", "/r/raw.mp4"), ("probe", "/r/v.mp4"), ("rc3 bed", dialogue_mux.build_bed_args(
        "/r/v.mp4", "/r/raw.mp4", path, core.duck_expression([(0.5, 1.6)]), voice_channels=1, bed_channels=2))]
    # Once re-voiced, the render's own timing is its history entry's (the current timing is the earlier new voice).
    again = {**previous, "videoKey": "voiced-1.mp4", "dialogueTiming": [{"startSec": 4.0, "endSec": 4.5}],
             "history": [{"videoKey": "older.mp4", "dialogueTiming": [{"startSec": 3.0, "endSec": 3.2}]},
                         {"videoKey": "raw.mp4", "dialogueTiming": own}]}
    _, out_mark = await rc4_voice_after.lay_bed(again, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path),
                                                BedMedia(), new)
    assert out_mark["bed"]["windows"] == [{"startSec": 0.5, "endSec": 1.6}]
    # No timing anywhere: the whole clip is ducked.
    _, out_mark = await rc4_voice_after.lay_bed({**previous, "dialogueTiming": None}, "raw.mp4", "/r/raw.mp4",
                                                "/r/v.mp4", str(tmp_path), BedMedia(), [])
    assert out_mark["bed"]["windows"] == [{"startSec": 0.0, "endSec": 5.0}]
    # A render with no soundtrack, or a mix that fails: the voiced clip ships as it is, and the mark says so.
    media = BedMedia(audio=False)
    assert await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media, new) == (
        "/r/v.mp4", core.bed(mark, core.BED_NONE, error="the render has no soundtrack"))
    assert media.calls == [("probe", "/r/raw.mp4")]
    assert await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path),
                                         BedMedia(fail=True), new) == (
        "/r/v.mp4", core.bed(mark, core.BED_NONE, error="RuntimeError: ffmpeg bed failed"))


@pytest.mark.asyncio
@pytest.mark.parametrize("cc13", [True, False])
async def test_the_re_voice_lays_the_bed_only_with_cc13_on(monkeypatch, cc13):
    """Owner Q2: the re-voice of a first-frame render keeps the render's own track under the new voice. With the switch
    off (or on another clip) the voice replaces the track, as before, and no bed command runs."""
    from tests import test_audio_v5 as v5

    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    clip = dict(state.runs.clips["SH1"])
    raw = clip["videoKey"]
    media = BedMedia()
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: media)
    v5.revoice_env(state, monkeypatch, clip)
    state.job.id = "clip-SH1-revoice"
    state.queue.jobs[state.job.id] = state.job
    state.job.rc3_revoice_reason = "first_frame"
    switches(monkeypatch, first=True, cc13=cc13)
    out = await handler.process_rc3_clip(state.job.id)
    voiced = state.runs.clips["SH1"]
    assert out["status"] == "completed", out
    beds = [args for label, args in media.calls if label == "rc3 bed"]
    assert voiced["voiceAfter"]["status"] == core.DONE and voiced["voiceAfter"]["voicedKey"] == voiced["videoKey"]
    if cc13:
        assert len(beds) == 1 and beds[0][6] == os.path.join(os.path.dirname(beds[0][4]), "raw.mp4")
        assert state.videos[voiced["videoKey"]] == b"BED"
        assert voiced["voiceAfter"]["bed"]["kind"] == core.BED_DUCKED
        assert voiced["voiceAfter"]["videoKey"] == raw
    else:
        assert beds == [] and "bed" not in voiced["voiceAfter"]
        assert state.videos[voiced["videoKey"]] != b"BED"


def test_without_the_render_s_own_timing_the_whole_clip_is_ducked():
    """Review M-1: Seedance's voice could be anywhere when its speech was not timed."""
    new = [{"startSec": 1.0, "endSec": 2.0}]
    assert core.bed_windows(new, None, 5.0) == [(0.0, 5.0)]
    assert core.bed_windows(new, [{"startSec": None, "endSec": None}], 5.0) == [(0.0, 5.0)]
    assert core.bed_windows(new, [{"startSec": 0.5, "endSec": 1.2}], 5.0) == [(0.5, 2.0)]
    assert core.bed_windows([], [{"startSec": 0.5, "endSec": 1.2}], 5.0) == [(0.5, 1.2)]
    assert core.bed_windows(new, None, None) == [] and core.bed_windows(new, None, 0.0) == []


def test_a_held_render_picked_from_history_is_named_held():
    """Review L-4: a redraw keeps the held draw in history (``voiceHeld``); the cut names it held, not waiting."""
    base = {"status": core.FAILED, "videoKey": "old"}
    clip = {"videoKey": "new", "voiceAfter": None,
            "history": [{"videoKey": "old", "voicePending": True, "voiceHeld": True}, {"videoKey": "x"}]}
    assert core.held_render(clip, "old") and not core.held_render(clip, "x") and not core.held_render(clip, None)
    assert core.held_render({"videoKey": "old", "voiceAfter": base}, "old")
    assert not core.held_render({"videoKey": "new", "voiceAfter": {**base, "videoKey": "new"}}, "old")
    assert "S1 is held" in core.cut_refusal([{"shot_id": "S1", "video_key": "old"}], {"S1": clip})
    # The draw's history entry carries it.
    held_clip = {"videoKey": "old", "voiceAfter": base}
    assert handler._draw_entry(held_clip)["voiceHeld"] is True and handler._draw_entry(held_clip)["voicePending"]
    waiting_clip = {"videoKey": "old", "voiceAfter": {**base, "status": core.NEEDED}}
    assert "voiceHeld" not in handler._draw_entry(waiting_clip) and handler._draw_entry(waiting_clip)["voicePending"]
    assert "voiceHeld" not in handler._draw_entry({"videoKey": "v"})


@pytest.mark.asyncio
async def test_lay_bed_without_the_render_s_own_timing_or_its_length(tmp_path):
    mark = {"status": core.NEEDED, "videoKey": "raw.mp4"}
    new = [{"startSec": 0.7, "endSec": 1.6}]
    previous = {"videoKey": "raw.mp4", "dialogueTiming": [], "voiceAfter": mark}

    class Probe(BedMedia):
        def __init__(self, length):
            super().__init__()
            self.length = length

        async def video_duration(self, path):
            self.calls.append(("length", path))
            return self.length

    media = Probe(4.2)
    _, out = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media, new)
    assert out["bed"]["windows"] == [{"startSec": 0.0, "endSec": 4.2}] and ("length", "/r/raw.mp4") in media.calls
    media = Probe(0.0)
    assert await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media, new) == (
        "/r/v.mp4", core.bed(mark, core.BED_NONE, error="the render's length is unknown"))
    assert not any(label == "rc3 bed" for label, *_ in media.calls)


@pytest.mark.asyncio
@pytest.mark.parametrize("synced", [True, False])
async def test_the_bed_is_ducked_where_the_new_voice_was_placed(monkeypatch, synced):
    """Owner Q2: the bed is ducked under the new voice wherever it was placed: the lip-synced timing when the render
    passed its check, else the timing of the take laid over the render."""
    from app.workers.handlers import lipsync_dialogue
    from tests import test_audio_v5 as v5

    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    clip = dict(state.runs.clips["SH1"])
    media = BedMedia()
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: media)
    v5.revoice_env(state, monkeypatch, clip)
    state.job.id = "clip-SH1-revoice"
    state.queue.jobs[state.job.id] = state.job
    state.job.rc3_revoice_reason = "first_frame"
    synced_timing = [{"beatId": "B1", "startSec": 2.2, "endSec": 2.9}]

    async def check_render(params, line, ref_path, raw_path, attempt, report, result, transcribe, media, rng, align):
        if not synced:
            return ["wrong_line"]
        shipped = raw_path.replace("raw.mp4", "shipped.mp4")
        with open(shipped, "wb") as f:
            f.write(b"NEW")
        result.video_path, result.dialogue_timing, result.timing_source = shipped, synced_timing, "stt"
        return []

    async def plain_mux(*, raw_path, out_path, tmpdir, media, take, delay_sec):
        with open(out_path, "wb") as f:
            f.write(b"PLAIN")
        return True

    laid_timing = [{"beatId": "B1", "startSec": 0.9, "endSec": 1.3}]
    monkeypatch.setattr(lipsync_dialogue, "check_render", check_render)
    monkeypatch.setattr(handler.rc3_lipsync, "plain_mux", plain_mux)
    monkeypatch.setattr(handler.rc3_lipsync, "take_timing", lambda take, beats, onset: laid_timing)

    async def placed(path, beats, onset, timer):
        return laid_timing

    monkeypatch.setattr(handler.rc3_lipsync, "placed_timing", placed)
    seen = []
    real = rc4_voice_after.lay_bed

    async def spy(previous, raw_key, raw_path, voiced_path, tmpdir, media, timing):
        seen.append(timing)
        return await real(previous, raw_key, raw_path, voiced_path, tmpdir, media, timing)

    monkeypatch.setattr(rc4_voice_after, "lay_bed", spy)
    out = await handler.process_rc3_clip(state.job.id)
    assert out["status"] == "completed", out
    assert seen == [synced_timing if synced else laid_timing]


def test_held_render_never_matches_a_missing_render():
    """A clip or history entry that names no render is never the held one."""
    nameless = {"videoKey": None, "voiceAfter": {"status": core.FAILED, "videoKey": None},
                "history": [{"voiceHeld": True}]}
    assert core.held_render(nameless, None) is False and core.held_render(nameless, "") is False


def test_held_at_plan_says_why_in_plain_words():
    mark = core.needed("C_A", "v", None, None)
    held = core.held_at_plan(mark, "no_key")
    assert held["status"] == core.FAILED and held["error"] == {
        "code": "no_key",
        "message": "The voice service could not be used for this line, so the clip is held until it is re-voiced"}


def test_duck_windows_and_the_bed_record_defaults():
    assert core.duck_windows() == [] and core.duck_windows(None, []) == []
    mark = {"status": core.DONE}
    assert core.bed(mark, core.BED_DUCKED) == {**mark, "bed": {"kind": core.BED_DUCKED, "gain": core.DUCK_GAIN,
                                                                "fadeSec": core.DUCK_FADE_SEC, "windows": []}}
    assert core.bed(mark, core.BED_NONE) == {**mark, "bed": {"kind": core.BED_NONE}}


@pytest.mark.asyncio
async def test_lay_bed_reads_the_render_s_own_timing_from_its_own_draw_and_its_stored_length(tmp_path):
    """The render's own timing is the draw that shipped it, never another history entry; the stored length is used
    without probing the file."""
    mark = {"status": core.NEEDED, "videoKey": "raw.mp4"}
    new = [{"startSec": 0.7, "endSec": 1.0}]

    class Probe(BedMedia):
        async def video_duration(self, path):
            self.calls.append(("length", path))
            return 9.0

    # Its own draw is listed before another one in history (the newest is read first).
    previous = {"videoKey": "voiced.mp4", "durationSec": 6.0, "voiceAfter": mark,
                "history": [{"videoKey": "raw.mp4", "dialogueTiming": [{"startSec": 3.0, "endSec": 3.5}]},
                            {"videoKey": "other.mp4", "dialogueTiming": [{"startSec": 5.0, "endSec": 5.5}]}]}
    media = Probe()
    _, out = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), media, new)
    assert out["bed"]["windows"] == [{"startSec": 0.7, "endSec": 1.0}, {"startSec": 3.0, "endSec": 3.5}]
    assert not any(c[0] == "length" for c in media.calls)
    # Its own draw is not in history at all: its timing is unknown, so the whole clip (stored length) is ducked.
    previous = {**previous, "history": [{"videoKey": "other.mp4", "dialogueTiming": [{"startSec": 5.0, "endSec": 5.5}]}]}
    _, out = await rc4_voice_after.lay_bed(previous, "raw.mp4", "/r/raw.mp4", "/r/v.mp4", str(tmp_path), Probe(), new)
    assert out["bed"]["windows"] == [{"startSec": 0.0, "endSec": 6.0}]


# --- owner 2026-12-16: "voice checked" — a clip that needs a listen blocks the cut until its owner marks it ------------

LISTEN = {"status": core.UNAVAILABLE, "videoKey": "v1", "why": core.LAYERED_LINES}
CHECKER = {"id": "owner-1", "name": "Owner"}


def _listen_clip(**extra):
    return {"shotId": "S3", "videoKey": "v1", "voiceAfter": dict(LISTEN), **extra}


def test_a_voice_check_is_about_the_render_it_names():
    clip = _listen_clip()
    assert core.unchecked(clip) and not core.voice_checked(clip)
    checked = {**clip, **core.check_voice(clip, "v1", CHECKER, "T")}
    assert checked[core.CHECKED] == {"videoKey": "v1", "by": CHECKER, "at": "T"}
    assert core.voice_checked(checked) and not core.unchecked(checked) and core.needs_listen(checked)
    # A new render (re-voice or redraw) is not covered by the check of the earlier one.
    assert not core.voice_checked({**checked, "videoKey": "v2"})
    assert not core.voice_checked({core.CHECKED: {"videoKey": None}}) and not core.voice_checked(None)
    # Only a render that needs a listen is ever unchecked.
    assert not core.unchecked({"videoKey": "v1", "voiceAfter": {**LISTEN, "status": core.FAILED}})
    assert core.CHECKED == "voiceChecked"


@pytest.mark.parametrize("clip, key, code, status", [
    (None, "v1", "not_found", 404),
    (_listen_clip(), "v0", "clip_changed", 409),
    (_listen_clip(), "", "clip_changed", 409),
    ({"videoKey": "v1", "voiceAfter": {**LISTEN, "status": core.DONE}}, "v1", "not_needed", 409),
    ({"videoKey": "v1", "voiceAfter": {**LISTEN, "status": core.FAILED}}, "v1", "not_needed", 409),
    ({"videoKey": "v1"}, "v1", "not_needed", 409),
    (_listen_clip(voiceChecked={"videoKey": "v1", "by": CHECKER, "at": "T0"}), "v1", "already_checked", 409),
])
def test_a_voice_check_is_refused_unless_it_is_owed_and_current(clip, key, code, status):
    with pytest.raises(core.VoiceCheckRefusedError) as refused:
        core.check_voice(clip, key, CHECKER, "T")
    assert (refused.value.code, refused.value.status) == (code, status) and refused.value.message
    assert str(refused.value) == refused.value.message


def test_voice_check_refused_error_defaults_to_conflict():
    assert core.VoiceCheckRefusedError("x", "m").status == 409


def test_the_cut_refuses_a_clip_nobody_has_listened_to_and_names_it_apart():
    clips = {
        "S1": {"videoKey": "w", "voiceAfter": {"status": core.NEEDED, "videoKey": "w"}},
        "S2": {"videoKey": "h", "voiceAfter": {"status": core.FAILED, "videoKey": "h"}},
        "S3": _listen_clip(),
    }
    requested = [{"shot_id": "S1", "video_key": "w"}, {"shot_id": "S2", "video_key": "h"},
                 {"shot_id": "S3", "video_key": "v1"}]
    message = core.cut_refusal(requested, clips)
    assert message == (
        f"{core.CUT_PENDING}: the clip of S1 opens on its keyframe and its line has not been voiced yet (re-voice it, or "
        "wait for the queued re-voice); the clip of S2 is held: its new voice could not be added, so it would play with "
        "a voice that is not approved (re-voice it to try again, or make the clip again); the clip of S3 keeps the voice "
        "made with the video and nobody has checked it yet (listen to it, then mark the voice as checked; an older draw "
        "cannot be checked, so use the clip's current one); the cut was not made")
    assert core.cut_refusal([{"shot_id": "S3", "video_key": "v1"}], {"S3": _listen_clip()}) == (
        f"{core.CUT_PENDING}: the clip of S3 keeps the voice made with the video and nobody has checked it yet (listen "
        "to it, then mark the voice as checked; an older draw cannot be checked, so use the clip's current one); the cut "
        "was not made")
    # Once its owner marked the voice checked, the clip goes into the cut.
    checked = {**_listen_clip(), **core.check_voice(_listen_clip(), "v1", CHECKER, "T")}
    assert core.cut_refusal([{"shot_id": "S3", "video_key": "v1"}], {"S3": checked}) is None


def test_an_older_draw_nobody_checked_stays_out_of_the_cut():
    clip = {"videoKey": "v2", "history": [{"videoKey": "v1", "voiceUnchecked": True}, {"videoKey": "v0"}]}
    assert core.unchecked_render(clip, "v1") and not core.unchecked_render(clip, "v0")
    assert not core.unchecked_render(clip, None) and not core.unchecked_render(None, "v1")
    assert not core.unchecked_render({"videoKey": None, "history": [{"voiceUnchecked": True}]}, None)
    assert core.unchecked_render(_listen_clip(), "v1") and not core.unchecked_render(_listen_clip(), "v0")
    assert "S3 keeps the voice" in core.cut_refusal([{"shot_id": "S3", "video_key": "v1"}], {"S3": clip})
    assert core.cut_refusal([{"shot_id": "S3", "video_key": "v0"}], {"S3": clip}) is None


def test_the_draw_entry_keeps_whether_its_voice_was_checked():
    assert handler._draw_entry(_listen_clip())["voiceUnchecked"] is True
    assert core.CHECKED not in handler._draw_entry(_listen_clip())
    record = {"videoKey": "v1", "by": CHECKER, "at": "T"}
    entry = handler._draw_entry(_listen_clip(voiceChecked=record))
    assert "voiceUnchecked" not in entry and entry[core.CHECKED] == record
    # A check of another render is not carried.
    entry = handler._draw_entry(_listen_clip(voiceChecked={**record, "videoKey": "v0"}))
    assert entry["voiceUnchecked"] is True and core.CHECKED not in entry
    assert "voiceUnchecked" not in handler._draw_entry({"videoKey": "v"})


@pytest.mark.asyncio
async def test_a_new_draw_clears_the_voice_check(monkeypatch):
    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    first = state.runs.clips["SH1"]["videoKey"]
    record = {"videoKey": first, "by": CHECKER, "at": "T"}
    state.runs.clips["SH1"].update({core.CHECKED: record, "status": "queued", "jobId": "clip-SH1-redo"})
    state.job.id = "clip-SH1-redo"
    state.queue.jobs[state.job.id] = state.job
    ct.FakeSeedance.instances = []
    await handler.process_rc3_clip("clip-SH1-redo")
    clip = state.runs.clips["SH1"]
    assert clip["videoKey"] != first and clip[core.CHECKED] is None
    assert clip["history"][-1][core.CHECKED] == record
    # A draw on a clip that was never checked writes no check field.
    state2, _ = native_env(monkeypatch, FOUND["single"], key=True)
    await handler.process_rc3_clip("clip-SH1")
    assert core.CHECKED not in state2.runs.clips["SH1"]


@pytest.mark.asyncio
@pytest.mark.parametrize("checked", [True, False])
async def test_a_re_voice_clears_the_voice_check(monkeypatch, checked):
    from tests import test_audio_v5 as v5

    state, _ = native_env(monkeypatch, FOUND["single"], key=True)
    voices(monkeypatch)
    switches(monkeypatch, first=True, cc13=True)
    await handler.process_rc3_clip("clip-SH1")
    clip = dict(state.runs.clips["SH1"])
    if checked:
        clip[core.CHECKED] = {"videoKey": clip["videoKey"], "by": CHECKER, "at": "T"}
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: BedMedia())
    v5.revoice_env(state, monkeypatch, clip)
    state.job.id = "clip-SH1-revoice"
    state.queue.jobs[state.job.id] = state.job
    state.job.rc3_revoice_reason = "first_frame"
    out = await handler.process_rc3_clip(state.job.id)
    assert out["status"] == "completed", out
    voiced = state.runs.clips["SH1"]
    if checked:
        assert voiced[core.CHECKED] is None
    else:
        assert core.CHECKED not in voiced


# --- the route: the project's owner or an admin only; who and when from the server ------------------------------------


class _CheckService:
    def __init__(self, clip):
        self.clip, self.calls = clip, []

    async def write_clip_voice_check(self, *args):
        *ids, decide = args
        fields = decide(self.clip)
        self.calls.append((tuple(ids), fields))
        return fields


def _check_request(video_key="v1"):
    from app.api.routes import rc3_approvals as route

    return route.Rc3ClipVoiceCheckRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s",
                                          plan_id="pl", shot_id="S3", video_key=video_key, approver_name="Owner")


@pytest.fixture
def project_owner(monkeypatch):
    from app.api import rc3_access

    async def get_project(project_id):
        return {"ownerId": "owner-1"}

    monkeypatch.setattr(rc3_access, "get_rc3_run_service", lambda: SimpleNamespace(get_project=get_project))


@pytest.mark.asyncio
async def test_only_the_owner_or_an_admin_marks_a_voice_checked(monkeypatch, project_owner):
    from fastapi import HTTPException

    from app.api.routes import rc3_approvals as route

    service = _CheckService(_listen_clip())
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: service)
    with pytest.raises(HTTPException) as refused:
        await route.check_rc3_clip_voice(_check_request(), SimpleNamespace(uid="someone-else", role="user"))
    assert refused.value.status_code == 403 and service.calls == []
    out = await route.check_rc3_clip_voice(_check_request(), SimpleNamespace(uid="owner-1", role="user"))
    ((ids, fields),) = service.calls
    assert ids == ("p", "r", "d", "s", "pl", "S3")
    assert fields[core.CHECKED]["by"] == {"id": "owner-1", "name": "Owner"}
    assert out == {"voiceChecked": {"videoKey": "v1", "by": {"id": "owner-1", "name": "Owner"},
                                    "at": fields[core.CHECKED]["at"].isoformat()}}
    admin = _CheckService(_listen_clip())
    monkeypatch.setattr(route, "get_rc3_run_service", lambda: admin)
    await route.check_rc3_clip_voice(_check_request(), SimpleNamespace(uid="admin-9", role="admin"))
    assert admin.calls[0][1][core.CHECKED]["by"]["id"] == "admin-9"


@pytest.mark.asyncio
@pytest.mark.parametrize("clip, key, status, code", [
    (None, "v1", 404, "not_found"),
    (_listen_clip(), "v0", 409, "clip_changed"),
    ({"videoKey": "v1"}, "v1", 409, "not_needed"),
])
async def test_a_refused_voice_check_says_why(monkeypatch, project_owner, clip, key, status, code):
    from fastapi import HTTPException

    from app.api.routes import rc3_approvals as route

    monkeypatch.setattr(route, "get_rc3_run_service", lambda: _CheckService(clip))
    with pytest.raises(HTTPException) as refused:
        await route.check_rc3_clip_voice(_check_request(key), SimpleNamespace(uid="owner-1", role="user"))
    assert refused.value.status_code == status and refused.value.detail["code"] == code
    assert refused.value.detail["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exists", [True, False])
async def test_the_voice_check_is_written_in_one_transaction_on_the_clip_as_it_is_now(monkeypatch, exists):
    from app.services import firestore as fs

    updates = []

    class Snapshot:
        def __init__(self):
            self.exists = exists

        def to_dict(self):
            return _listen_clip()

    class Txn:
        def update(self, ref, fields):
            updates.append((self, ref, fields))

    txn = Txn()

    class Ref:
        async def get(self, transaction=None):
            assert transaction is txn  # read inside the transaction
            return Snapshot()

    class Db:
        def transaction(self):
            return txn

    def transactional(fn):
        async def run(transaction):
            return await fn(transaction)
        return run

    ref = Ref()
    service = fs.Rc3RunService.__new__(fs.Rc3RunService)
    service.db = Db()
    seen = []
    monkeypatch.setattr(service, "_clip_ref", lambda *ids: seen.append(ids) or ref)
    monkeypatch.setattr(fs.firestore, "async_transactional", transactional)
    seen_clip = []

    def decide(clip):
        seen_clip.append(clip)
        return {core.CHECKED: "rec"}

    fields = await service.write_clip_voice_check("p", "r", "d", "s", "pl", "S3", decide)
    assert seen == [("p", "r", "d", "s", "pl", "S3")] and fields == {core.CHECKED: "rec"}
    assert seen_clip == [_listen_clip() if exists else None]
    assert updates == [(txn, ref, {core.CHECKED: "rec"})]


def test_the_voice_check_refusals_say_why_in_plain_words():
    """Mutation follow-up: the exact words the page shows, and the cut's list of shots."""
    cases = [
        (None, "v1", "The clip is gone"),
        (_listen_clip(), "v0", "The clip changed after you listened to it: listen to the current clip first"),
        ({"videoKey": "v1"}, "v1", "This clip does not need a listen"),
        (_listen_clip(voiceChecked={"videoKey": "v1"}), "v1", "This clip's voice was already marked checked"),
    ]
    for clip, key, message in cases:
        with pytest.raises(core.VoiceCheckRefusedError) as refused:
            core.check_voice(clip, key, CHECKER, "T")
        assert refused.value.message == message
    assert core.unchecked_render(_listen_clip(), None) is False
    two = core.cut_refusal([{"shot_id": "S3", "video_key": "v1"}, {"shot_id": "S4", "video_key": "v1"}],
                           {"S3": _listen_clip(), "S4": _listen_clip()})
    assert "the clip of S3, S4 keeps the voice made with the video" in two


def test_the_voice_check_route_is_where_the_page_posts_and_its_name_is_bounded():
    from pydantic import ValidationError

    from app.api.routes import rc3_approvals as route

    paths = {r.path for r in route.router.routes}
    assert "/rc3-approvals/clip-voice-check" in paths
    request = route.Rc3ClipVoiceCheckRequest(project_id="p", run_id="r", direction_id="d", storyboard_id="s",
                                             plan_id="pl", shot_id="S3", video_key="v1")
    assert request.approver_name == ""
    route.Rc3ClipVoiceCheckRequest(**{**request.model_dump(), "approver_name": "x" * 200})
    with pytest.raises(ValidationError):
        route.Rc3ClipVoiceCheckRequest(**{**request.model_dump(), "approver_name": "x" * 201})


def test_the_mark_of_a_laid_voice_can_be_stored():
    """2026-12-20: a list of lists is refused by Firestore, so every re-voice under a ducked track failed after it was made."""
    windows = core.bed({}, core.BED_DUCKED, [(0.5, 1.0), (2.0, 3.0)])["bed"]["windows"]
    assert windows == [{"startSec": 0.5, "endSec": 1.0}, {"startSec": 2.0, "endSec": 3.0}]
