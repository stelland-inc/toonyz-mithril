"""Audit P3.1: emotional voice delivery (one take everywhere, perf2 compiler, vocal states, PD lines)."""

import copy
import os

import pytest

from app.core import rc3_profiles
from app.core import rc3_vocal_state as vocal
from app.core import rc3_voice_performance as perf
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncResult
from scripts import rc3_listening_test as listening
from tests.test_rc3_clip_handler import env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, lip  # noqa: F401
from tests.test_rc3_staging import staging_reply
from tests.test_rc3_transitions import doc_for

ANGRY = {"nuance": "anger.open", "intensity": 3}

# --- the compiler (perf2) ------------------------------------------------------------------


def test_intensity_grades_the_emotion_tag_only_in_perf2():
    def spoken(intensity, perf2=True):
        return perf.compile_line("Get out.", {**ANGRY, "intensity": intensity}, voice_id="v", model="m", perf2=perf2).spoken

    assert spoken(2) == "[slightly angry] Get out."
    assert spoken(3) == "[angry] Get out."
    assert spoken(5) == "[very angry] Get out."
    assert spoken(5, perf2=False) == "[angry] Get out."
    assert perf.graded("crying", 5) == "crying" and perf.graded("holding back tears", 5) == "holding back tears"


def test_the_pds_direction_steers_the_line_and_two_tags_at_most():
    performance = {**ANGRY, "line": {"loudness": "loud", "conceal": "fear.dread", "pace": "slow"}}
    full = perf.compile_line(
        "Get out.", performance, voice_id="v", model="m", condition="injured and out of breath", perf2=True,
        direction={"tag": "voice shaking", "loudness": "whisper", "pace": "fast"},
    )
    assert full.segments[0]["tags"] == ["voice shaking", "whispers"]
    assert full.voice_settings == {"speed": 1.1}
    assert full.key.startswith("perf2:") and full.sources["direction"]["tag"] == "voice shaking"
    # Without the direction: emotion, loudness, then the conditions; the leak is dropped at two.
    plain = perf.compile_line("Get out.", performance, voice_id="v", model="m", perf2=True)
    assert plain.segments[0]["tags"] == ["angry", "loudly"]
    old = perf.compile_line("Get out.", performance, voice_id="v", model="m")
    assert old.key.startswith("perf1:") and len(old.segments[0]["tags"]) == 3


def test_a_pd_tag_alone_or_a_vocal_state_alone_still_compiles():
    tagged = perf.compile_line("Hi.", None, voice_id="v", model="m", perf2=True, direction={"tag": "tired"})
    assert tagged.spoken == "[tired] Hi."
    hoarse = perf.compile_line("Hi.", None, voice_id="v", model="m", perf2=True, vocal=[{"kind": "hoarse", "source": "x"}])
    assert hoarse.spoken == "[hoarse] Hi." and hoarse.sources["vocal"][0]["kind"] == "hoarse"
    assert perf.compile_line("Hi.", None, voice_id="v", model="m") is None


# --- voice-only states ---------------------------------------------------------------------


def scene(shots_extra):
    graph = staging_reply("SC1", ("SH1", "SH2", "SH3"))
    for shot in graph["scene"]["shots"]:
        shot.update(copy.deepcopy(shots_extra.get(shot["shot_id"], {})))
    return doc_for(graph)


def test_states_come_from_earlier_shots_of_the_scene_for_the_speaker_only():
    doc = scene({
        "SH1": {"performances": [{"entity_id": "P1", "nuance": "cry.grief", "intensity": 4,
                                  "line": {"loudness": "shout"}},
                                 {"entity_id": "P2", "nuance": "cry.grief", "intensity": 5}],
                "events": [{"verb": "fall", "actor": "P1", "target": None}]},
        "SH3": {"events": [{"verb": "push", "actor": "P2", "target": "P1"}]},
    })
    assert vocal.vocal_states(doc, "SH1", "P1") == []
    assert {s["kind"] for s in vocal.vocal_states(doc, "SH2", "P1")} == {"hoarse", "sniffling", "out of breath"}
    assert vocal.vocal_states(doc, "SH2", "P2") == [{"kind": "sniffling", "source": "performance:SH1:cry"}]
    assert vocal.vocal_states(doc, "SH2", "P3") == [] and vocal.vocal_states(None, "SH2", "P1") == []


def test_a_light_cry_leaves_no_state():
    doc = scene({"SH1": {"performances": [{"entity_id": "P1", "nuance": "cry.silent", "intensity": 2}]}})
    assert vocal.vocal_states(doc, "SH2", "P1") == []


# --- the PD's line direction and the take --------------------------------------------------


def test_the_line_direction_is_the_jobs_tag_then_each_beats_own():
    plan = {"dialogueDelivery": {"J1": "tired"}, "lineDirection": {"B2": {"loudness": "shout", "tag": ""}}}
    assert rc3_lipsync.line_direction(plan, {"job_id": "J1"}, [{"id": "B2"}]) == {"tag": "tired", "loudness": "shout"}
    assert rc3_lipsync.line_direction({}, {"job_id": "J1"}, [{"id": "B2"}]) is None


def test_the_take_record_and_its_timing():
    take = LineAudio(audio=b"v3-audio", words=[{"text": "Go", "start": 0.1, "end": 0.5}])
    record = rc3_lipsync.take_record(take, {"key": "perf2:abc"})
    assert record == {"source": "take", "model": "eleven_v3", "digest": rc3_lipsync.take_digest(b"v3-audio"),
                      "deliveryKey": "perf2:abc"}
    assert rc3_lipsync.take_record(None, None)["source"] == "flat"
    assert rc3_lipsync.take_timing(take, [{"id": "B2", "text": "Go"}], 0.3) == [
        {"beatId": "B2", "startSec": pytest.approx(0.4), "endSec": pytest.approx(0.8)}
    ]


@pytest.mark.asyncio
async def test_plain_mux_lays_the_take_without_a_new_synthesis(tmp_path, monkeypatch):
    laid, synthesized = [], []

    async def mux(raw, line, out, label, delay):
        with open(line, "rb") as f:
            laid.append(f.read())

    async def v2_line(*args, **kwargs):
        synthesized.append(args)

    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "mux_cached_audio", mux)
    monkeypatch.setattr(rc3_lipsync, "v2_line", v2_line)
    take = LineAudio(audio=b"the-v3-take", words=[])
    ok = await rc3_lipsync.plain_mux(raw_path="raw.mp4", out_path="out.mp4", tmpdir=str(tmp_path), media=None,
                                     take=take)
    assert ok and laid == [b"the-v3-take"] and synthesized == []
    assert rc3_lipsync.plain_line_path(str(tmp_path)) == os.path.join(str(tmp_path), "plain_take.mp3")


@pytest.mark.asyncio
async def test_seedance_gets_the_take_as_its_reference(tmp_path, monkeypatch):
    uploads = {}

    class Media:
        async def video_duration(self, path):
            return 2.4

    async def upload(data, key, content_type):
        uploads[key] = data

    monkeypatch.setattr(rc3_lipsync, "upload_video", upload)
    monkeypatch.setattr(rc3_lipsync, "get_video_url", lambda key: f"https://cdn/{key}")
    take = LineAudio(audio=b"the-v3-take", words=[])
    url = await rc3_lipsync.take_reference_url("p1", take, str(tmp_path), Media())
    key = f"projects/p1/audio-embed/take-ref/{rc3_lipsync.take_digest(b'the-v3-take')}.mp3"
    assert url == f"https://cdn/{key}" and uploads == {key: b"the-v3-take"}


@pytest.mark.asyncio
async def test_a_fallback_ships_the_v3_take_and_records_it(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_voice_delivery_enabled", True)

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    mux = lip.fakes.mux_calls[-1]
    assert mux["take"].audio == b"v3"
    clip = lip.runs.clips["SH1"]
    assert clip["lipsyncTake"]["source"] == "take" and clip["lipsyncTake"]["digest"] == rc3_lipsync.take_digest(b"v3")
    assert clip["dialogueTiming"] == [{"beatId": "B2", "startSec": 0.0, "endSec": 1.0}]  # the take's own words


@pytest.mark.asyncio
@pytest.mark.rc4_audio
async def test_without_the_switch_the_fallback_still_lays_the_v3_take(lip):  # noqa: F811
    """Owner decision R1: there is no v2 read in any mode; without the switch only the take record is not written."""

    async def script(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    lip.fakes.script = script
    await handler.process_rc3_clip("clip-SH1")
    assert lip.fakes.mux_calls[-1]["take"] is PREPARED.line and "lipsyncTake" not in lip.runs.clips["SH1"]


# --- the listening test and the profile ----------------------------------------------------


def test_the_listening_sheet_and_its_score():
    clips = [
        {"shotId": "SH2", "order": 2, "dialogueAudio": "voice", "lipsyncTake": {"source": "flat"},
         "lipsyncDelivery": None, "videoUrl": "u2"},
        {"shotId": "SH1", "order": 1, "dialogueAudio": "voice", "lipsyncTake": {"source": "take"},
         "lipsyncDelivery": {"spoken": "[angry] Go.", "segments": [{"text": "Go."}]},
         "dialogueTiming": [{"beatId": "B2"}], "lipsyncVoice": {"speaker": "C_A"}, "videoUrl": "u1"},
        {"shotId": "SH3", "dialogueAudio": "none"},
    ]
    rows = listening.rows_from(clips)
    assert [(r["shot_id"], r["take"], r["spoken"]) for r in rows] == [("SH1", "take", "[angry] Go."), ("SH2", "flat", "")]
    rows[0]["pd_match"], rows[1]["pd_match"] = "yes", "no"
    assert listening.score(rows) == {"lines": 2, "labelled": 2, "matched": 1, "share": 0.5, "passes": False,
                                     "flatReads": 1}


def test_rc3_v4_turns_on_voice_delivery_with_the_performance_gates():
    v4 = rc3_profiles.PROFILES["rc3.v4"]
    for name in ("rc3_voice_delivery_enabled", "rc3_voice_performance_enabled", "rc3_performance_enabled"):
        assert v4[name] is True
