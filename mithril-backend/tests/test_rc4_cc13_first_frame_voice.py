"""CC-13 (owner decision D-CC-3): the approved keyframe is every clip's real first frame, voiced clips included, and the
approved voice comes afterwards through the re-voice.

Every submit below goes through the **real** Seedance payload builder with a fake HTTP client, so a request the
provider would refuse (first-frame mode with reference audio) fails here. No provider call; $0.
"""

from __future__ import annotations

import itertools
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
    after = first and cc13 and voiced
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
    assert mark["status"] == core.NEEDED and mark["speaker"] == "C_A"
    assert mark["voice"] == {"voiceId": "voice-a-bible", "profile": PROFILE}
    if revoice:
        (queued,) = state.queue.created
        assert (queued.shot_id, queued.revoice, queued.revoice_reason, queued.chain) == ("SH1", True, "first_frame",
                                                                                        False)
        assert mark["queued"] is True and mark["jobId"] in state.enqueued
    else:
        assert state.queue.created == [] and (mark["queued"], mark["queueWhy"]) == (False, core.REVOICE_OFF)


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

    # Once voiced, the voiced draw is cut in; a render the re-voice cannot voice ships with its mark.
    for mark in (core.revoiced(waiting, "k/SH1-voiced.mp4"), core.shipped(core.unavailable("multi_speaker", ["A"]),
                                                                          "k/SH1-new.mp4", "k-SH1")):
        env = cut_tests.env.__wrapped__(monkeypatch)
        env.runs.clips[0]["voiceAfter"] = mark
        key = "k/SH1-new.mp4" if mark["status"] == core.UNAVAILABLE else "k/SH1-old.mp4"
        env.install(cut_tests.make_job([cut_tests.item("SH1", key)]))
        assert (await cut_handler.process_rc3_cut("cut-1234567890"))["status"] == "completed"


# --- the pure rules --------------------------------------------------------------------------------------------------


def test_enabled_needs_both_switches():
    for first, cc13 in itertools.product([False, True], repeat=2):
        assert core.enabled(SimpleNamespace(rc3_first_frame_mode_enabled=first,
                                            rc4_first_frame_voiced_enabled=cc13)) is (first and cc13)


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
    (old,) = [h for h in clip["history"] if h["videoKey"] == first_key]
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
