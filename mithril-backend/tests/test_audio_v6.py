"""Audio V6 (intent rc3-shots-with-two-speakers-ship-silent): the dialogue record and laid lines."""

import pytest

from app.core import dialogue_mux, rc3_dialogue, rc3_dialogue_record, rc3_script
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_lipsync
from app.workers.handlers import rc3_video_request_generation as plan_handler
from app.workers.handlers.lipsync_dialogue import LineAudio, LipsyncResult
from app.workers.handlers.rc3_lipsync import Prepared, Skipped
from tests import test_rc3_cut_handler as cut_tests
from tests import test_rc3_video_request_handler as plan_tests
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401
from tests.test_rc3_clip_lipsync import PREPARED, lip  # noqa: F401


def beat(beat_id, speaker, text, delivery="spoken", kind="dialogue"):
    return {"beat_id": beat_id, "kind": kind, "actor_refs": [speaker] if speaker else [], "text": text,
            "delivery": delivery}


def script(*beats):
    return {"scenes": [{"scene_id": "S01", "beats": list(beats)}]}


DIRECTION = {"shots": [{"shot_id": "SH1", "primary_beat_ids": ["B1", "B2", "B3", "B4"]}]}
JOB = {"job_id": "J1", "shot_ids": ["SH1"]}


def lines_of(*beats, in_frame=None):
    return rc3_dialogue.job_lines(JOB, DIRECTION, script(*beats), {"SH1": in_frame} if in_frame is not None else None)


# --- one mouth per shot ------------------------------------------------------------------------


def test_the_first_on_screen_speaker_is_lip_synced_and_the_rest_are_laid_in_order():
    found = lines_of(beat("B1", "C_A", "Run!"), beat("B2", "C_A", "Now!"), beat("B3", "C_B", "Where?"),
                     beat("B4", "C_A", "There."), in_frame=["C_A"])
    assert found["mode"] == "lipsync" and found["main"] == [0, 1] and found["layers"] == [2, 3]
    assert rc3_dialogue.main_line(found) == {
        "text": "Run! Now!", "speaker": "C_A", "beats": [{"id": "B1", "text": "Run!"}, {"id": "B2", "text": "Now!"}]
    }
    assert [line["onScreen"] for line in found["lines"]] == [True, True, False, True]


def test_a_job_whose_first_line_cannot_move_a_mouth_lays_every_line():
    offscreen_first = lines_of(beat("B1", "C_B", "Hey!"), beat("B2", "C_A", "What?"), in_frame=["C_A"])
    assert offscreen_first["mode"] == "layers" and offscreen_first["layers"] == [0, 1]
    assert rc3_dialogue.main_line(offscreen_first) == {"skip": rc3_dialogue.LAYERED}
    narration = lines_of(beat("B1", "C_N", "That winter, everything changed.", delivery="voiceover"))
    assert narration["mode"] == "layers"
    unknown = lines_of(beat("B1", "?", "Who is there?"), beat("B2", "C_A", "Me."))
    assert unknown["mode"] == "layers" and unknown["layers"] == [1] and unknown["lines"][0]["voiceable"] is False
    assert lines_of(beat("B1", "C_A", "...", kind="action"))["mode"] == "none"
    # Without a scene graph the speaker counts as on screen, as before V6.
    assert lines_of(beat("B1", "C_B", "Hey!"))["mode"] == "lipsync"


def test_interruptions_and_pauses_are_kept():
    found = lines_of(beat("B1", "C_A", "I was going to tell you—"), beat("B2", "C_B", "Don't."),
                     beat("B3", "C_A", "Well... fine..."), beat("B4", "C_A", "OK."))
    assert [line["interrupts"] for line in found["lines"]] == [None, "B1", None, None]
    assert found["lines"][2]["text"] == "Well… fine…" and found["lines"][2]["pauses"] == 2
    assert rc3_dialogue.spoken_text("...Well... fine...", keep_pauses=False) == "Well. fine."
    assert rc3_dialogue.cut_off("그러니까…") and rc3_dialogue.cut_off('"Wait-"') and not rc3_dialogue.cut_off("Done.")


# --- the episode record ------------------------------------------------------------------------


GRAPH = {
    "scene": {
        "entry": {"characters": [], "props": [], "openings": []},
        "shots": [{
            "shot_id": "SH1",
            "in_frame": [{"entity_id": "C_A"}, {"entity_id": "C_B"}],
            "performances": [
                {"entity_id": "C_A", "role": "speaker", "nuance": "fear.panic", "intensity": 4,
                 "line": {"addressee": "C_B", "conceal": None, "pace": "fast", "loudness": "loud"}},
                {"entity_id": "C_B", "role": "listener", "nuance": "surprise.shock", "end_nuance": "surprise.shock",
                 "intensity": 4, "reacts_to": None},
            ],
        }],
    }
}
DOC = {"direction": DIRECTION, "sceneGraphs": {"S01": {"graph": GRAPH}}, "sceneGraphDigest": "d", "directionDigest": "d"}


def test_the_record_says_who_speaks_to_whom_and_flags_a_silent_mouth_on_screen():
    record = rc3_dialogue_record.build([JOB], DOC, script(beat("B1", "C_A", "Run!"), beat("B2", "C_B", "Where?"),
                                                         beat("B3", "?", "Who?")))
    a, b, unknown = record["lines"]
    assert (a["role"], a["addressee"], a["listeners"], a["language"], a["order"]) == ("lipsync", "C_B", ["C_B"], "en", 0)
    assert a["reactions"] == [{"entityId": "C_B", "nuance": "surprise.shock", "intensity": 4, "reactsTo": None}]
    assert b["role"] == "offscreen" and b["issues"] == ["SECOND_SPEAKER_ON_SCREEN"]
    assert unknown["role"] == "unvoiced" and unknown["issues"] == ["UNKNOWN_SPEAKER"]
    assert record["issues"] == 2 and a["clipShotId"] == "SH1" and a["jobId"] == "J1"


def test_attribution_compares_the_record_with_what_each_clip_voiced():
    record = {"lines": [
        {"lineId": "B1", "clipShotId": "SH1", "role": "lipsync", "speaker": "C_A"},
        {"lineId": "B2", "clipShotId": "SH1", "role": "offscreen", "speaker": "C_B"},
        {"lineId": "B3", "clipShotId": "SH1", "role": "offscreen", "speaker": "C_A"},
        {"lineId": "B4", "clipShotId": "SH1", "role": "offscreen", "speaker": "C_B"},
        {"lineId": "B5", "clipShotId": "SH2", "role": "lipsync", "speaker": "C_A"},
    ]}
    clips = [
        {"shotId": "SH1", "status": "done", "lipsyncVoice": {"speaker": "C_A", "voiceId": "v", "profile": {"key": "k"}},
         "dialogueLayers": {"placed": [{"lineId": "B2", "speaker": "C_B", "profile": None}],
                            "overflow": [{"lineId": "B4", "reason": "does_not_fit"}]}},
        {"shotId": "SH2", "status": "done", "lipsyncVoice": {"speaker": "C_B", "voiceId": "v"}},
    ]
    issues = rc3_dialogue_record.attribution(record, clips, bible=True)
    assert [(i["lineId"], i["code"]) for i in issues] == [
        ("B2", "NO_BIBLE_VOICE"), ("B3", "LINE_NOT_VOICED"), ("B5", "VOICE_SPEAKER_MISMATCH")
    ]
    assert [i["lineId"] for i in rc3_dialogue_record.attribution(record, clips, bible=False)] == ["B3", "B5"]


# --- laying lines ------------------------------------------------------------------------------


def test_laid_lines_follow_each_other_and_stop_at_the_first_that_does_not_fit():
    lines = [{"lineId": "B2"}, {"lineId": "B3", "interrupts": "B2"}, {"lineId": "B4"}, {"lineId": "B5"}]
    starts, reasons = rc3_lipsync.layer_plan(lines, [1.0, 0.5, 2.5, 0.2], anchor=1.2, first_gap=0.3, clip_sec=5.0,
                                             pause=0.3, overlap=0.15)
    assert starts == [1.5, 2.35, None, None] and reasons == ["", "", "does_not_fit", "does_not_fit"]
    layered, _ = rc3_lipsync.layer_plan([{"lineId": "B1"}], [1.0], anchor=0.3, first_gap=0.0, clip_sec=5.0,
                                        pause=0.3, overlap=0.15)
    assert layered == [0.3]


def test_the_mix_delays_each_line_over_the_clips_own_audio():
    args = dialogue_mux.build_layer_args("v.mp4", True, [("a.mp3", 0.3), ("b.mp3", 1.6)], "o.mp4", 5.0)
    graph = args[args.index("-filter_complex") + 1]
    assert graph == ("[1:a]adelay=300:all=1[l1];[2:a]adelay=1600:all=1[l2];"
                     "[0:a][l1][l2]amix=inputs=3:normalize=0:dropout_transition=0,apad[mix]")
    assert args[args.index("-t") + 1] == "5.000" and args[-1] == "o.mp4"
    silent = dialogue_mux.build_layer_args("v.mp4", False, [("a.mp3", 0.3)], "o.mp4", 5.0)
    assert silent[silent.index("-filter_complex") + 1].endswith("[l1]amix=inputs=1:normalize=0:dropout_transition=0,apad[mix]")


@pytest.mark.asyncio
async def test_prepare_keeps_the_other_lines_or_lays_them_all(monkeypatch):
    settings = rc3_lipsync.get_settings()
    monkeypatch.setattr(settings, "rc3_dialogue_director_enabled", True)
    monkeypatch.setattr(settings, "elevenlabs_api_key", "k")
    monkeypatch.setattr(rc3_lipsync.rc3_dialogue, "fits_duration", lambda *a: True)

    async def gender(*a):
        return None

    async def choose(project_id, speaker, g, hashed):
        return f"v-{speaker}", None

    async def v3_line(*a, **_):
        from types import SimpleNamespace

        return SimpleNamespace(words=[{"end": 1.0}])

    async def reference_url(*a, **_):
        return "https://ref"

    for name, fake in (("speaker_gender", gender), ("choose_voice", choose), ("v3_line", v3_line),
                       ("reference_url", reference_url)):
        monkeypatch.setattr(rc3_lipsync, name, fake)
    kwargs = dict(project_id="p1", plan_doc={}, plan_job=JOB, duration_sec=5, tmpdir="/tmp", media=None)
    two = script(beat("B1", "C_A", "Run!"), beat("B2", "C_B", "Where?"))
    prepared = await rc3_lipsync.prepare(direction_doc={"direction": DIRECTION}, script=two, **kwargs)
    assert isinstance(prepared, Prepared) and prepared.text == "Run!" and [e["lineId"] for e in prepared.extras] == ["B2"]
    narration = script(beat("B1", "C_N", "That winter...", delivery="voiceover"), beat("B2", "C_A", "Hm."))
    layered = await rc3_lipsync.prepare(direction_doc={"direction": DIRECTION}, script=narration, **kwargs)
    assert isinstance(layered, Skipped) and layered.reason == "layered" and [x["lineId"] for x in layered.layers] == ["B1", "B2"]
    monkeypatch.setattr(settings, "rc3_dialogue_director_enabled", False)
    assert (await rc3_lipsync.prepare(direction_doc={"direction": DIRECTION}, script=two, **kwargs)).reason == "multi_speaker"


# --- the clip handler --------------------------------------------------------------------------


def wire_layers(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_dialogue_director_enabled", True)
    voiced, ffmpeg = [], []

    async def voice_layer(project_id, line, direction_doc, plan_job, *, on_tts=None, on_stt=None):
        voiced.append(line["lineId"])
        return {"audio": b"mp3", "words": [{"text": line["text"], "start": 0.0, "end": 1.0}],
                "voiceId": f"v-{line['speaker']}", "profile": {"key": f"name:{line['speaker']}"}, "language": None}

    class Media:
        async def run_ffmpeg(self, args, label):
            ffmpeg.append(args)
            with open(args[-1], "wb") as f:
                f.write(b"LAYERED")

    monkeypatch.setattr(handler.rc3_lipsync, "voice_layer", voice_layer)
    monkeypatch.setattr(handler, "FfmpegMedia", lambda: Media())
    return voiced, ffmpeg


@pytest.mark.asyncio
async def test_the_other_lines_are_laid_after_the_lip_synced_one(lip, monkeypatch):  # noqa: F811
    from tests.test_rc3_clip_lipsync import _applied

    voiced, ffmpeg = wire_layers(lip, monkeypatch)
    extras = [{"lineId": "B3", "speaker": "C_B", "text": "Where?", "shotId": "SH1", "interrupts": None, "delivery": "spoken"},
              {"lineId": "B4", "speaker": "C_A", "text": "Long line", "shotId": "SH1", "interrupts": None, "delivery": "spoken"}]
    lip.fakes.prepare_result = Prepared(**{**PREPARED.__dict__, "extras": extras})

    async def script_(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return _applied(outcome.video_path)  # the synced line ends at 1.4 s

    lip.fakes.script = script_
    monkeypatch.setattr(handler.settings, "rc3_layer_pause_sec", 0.3)
    # An 8 s clip fits B3 at 1.7-2.7 and B4 at 3.0-4.0.
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    layers = clip["dialogueLayers"]
    assert voiced == ["B3", "B4"] and layers["mode"] == "after_lipsync" and layers["overflow"] == []
    assert [(p["lineId"], p["startSec"], p["endSec"], p["voiceId"]) for p in layers["placed"]] == [
        ("B3", 1.7, 2.7, "v-C_B"), ("B4", 3.0, 4.0, "v-C_A")
    ]
    assert clip["dialogueTiming"] == [
        {"beatId": "B2", "startSec": 0.5, "endSec": 1.4},
        {"beatId": "B3", "startSec": 1.7, "endSec": 2.7},
        {"beatId": "B4", "startSec": 3.0, "endSec": 4.0},
    ]
    graph = ffmpeg[0][ffmpeg[0].index("-filter_complex") + 1]
    assert "adelay=1700" in graph and "adelay=3000" in graph and graph.count("[0:a]") == 1
    assert lip.videos[clip["videoKey"]] == b"LAYERED"


@pytest.mark.asyncio
async def test_a_layered_job_renders_with_closed_mouths_and_lays_every_line(lip, monkeypatch):  # noqa: F811
    voiced, ffmpeg = wire_layers(lip, monkeypatch)
    monkeypatch.setattr(handler.settings, "rc3_mouth_rules_enabled", True)
    monkeypatch.setattr(handler.settings, "rc3_closed_mouth_lead_sec", 0.3)
    layers = [{"lineId": "B1", "speaker": "C_N", "text": "That winter", "shotId": "SH1", "interrupts": None,
               "delivery": "voiceover"}]
    lip.fakes.prepare_result = Skipped("layered", layers=layers)
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    request, _ = FakeSeedance.instances[-1].submits[-1]
    assert request.prompt.endswith(handler.NOBODY_SPEAKS)
    assert clip["dialogueLayers"]["mode"] == "closed_mouth" and clip["dialogueLayers"]["placed"][0]["startSec"] == 0.3
    assert clip["dialogueAudio"] == "voice" and clip["dialogueTiming"] == [{"beatId": "B1", "startSec": 0.3, "endSec": 1.3}]
    graph = ffmpeg[0][ffmpeg[0].index("-filter_complex") + 1]
    assert "[0:a]" not in graph  # the render is silent


@pytest.mark.asyncio
async def test_without_an_anchor_or_on_an_error_the_clip_ships_as_it_was(lip, monkeypatch):  # noqa: F811
    voiced, _ = wire_layers(lip, monkeypatch)
    extras = [{"lineId": "B3", "speaker": "C_B", "text": "Where?", "shotId": "SH1", "interrupts": None}]
    # Owner decision R1: a fallback lays the take and is timed from its words, so a take with no word times is what
    # leaves the extra line without an anchor.
    untimed = LineAudio(audio=PREPARED.line.audio, words=[])
    lip.fakes.prepare_result = Prepared(**{**PREPARED.__dict__, "line": untimed, "extras": extras})

    async def no_timing(render_fn, before_regen, params):
        outcome = await render_fn(1)
        return LipsyncResult(status="fallback", video_path=outcome.video_path, raw_video_path=outcome.video_path,
                             reason="wrong_line", renders=1)

    lip.fakes.script = no_timing
    await handler.process_rc3_clip("clip-SH1")
    layers = lip.runs.clips["SH1"]["dialogueLayers"]
    assert voiced == [] and layers["overflow"] == [{"lineId": "B3", "speaker": "C_B", "reason": "no_anchor"}]

    async def broken(*a, **k):
        raise RuntimeError("tts down")

    monkeypatch.setattr(handler.rc3_lipsync, "voice_layer", broken)
    lip.fakes.prepare_result = Skipped("layered", layers=extras)
    await handler.process_rc3_clip("clip-SH1")
    clip = lip.runs.clips["SH1"]
    assert clip["dialogueLayers"]["error"] == "tts down" and clip["status"] == "done"


# --- the plan, the cut, voice-over ------------------------------------------------------------


@pytest.fixture
def plan_env(monkeypatch):
    return plan_tests.env.__wrapped__(monkeypatch)


@pytest.mark.asyncio
async def test_the_plan_carries_the_record_only_with_the_gate(plan_env, monkeypatch):
    await plan_tests._process(plan_env, [plan_tests.generation_reply()])
    assert "dialogueRecord" not in plan_env.runs.doc
    monkeypatch.setattr(plan_handler.settings, "rc3_dialogue_director_enabled", True)
    await plan_tests._process(plan_env, [plan_tests.generation_reply()])
    record = plan_env.runs.doc["dialogueRecord"]
    assert set(record) == {"lines", "issues"}


def test_voice_over_is_accepted_only_with_its_gate(monkeypatch):
    from app.config import get_settings

    settings = get_settings()
    seen = []

    def check(*args, allow_voiceover=False, **kwargs):
        seen.append(allow_voiceover)
        return []

    monkeypatch.setattr(rc3_script.contracts, "check_script", check)
    asked = {"allow_voiceover": True}
    rc3_script.run_check_script({"scenes": []}, [], {}, asked)
    monkeypatch.setattr(settings, "rc3_voiceover_enabled", True)
    rc3_script.run_check_script({"scenes": []}, [], {}, asked)
    rc3_script.run_check_script({"scenes": []}, [], {}, {"allow_voiceover": False})  # optional per run
    rc3_script.run_check_script({"scenes": []}, [], {})
    assert seen == [False, True, False, False]
    assert rc3_script.locate_check_errors(
        {"scenes": [{"scene_id": "S1", "beats": [beat("B1", "C_N", "x", delivery="voiceover")]}]}, allow_voiceover=True
    ) == {}



@pytest.mark.asyncio
async def test_the_cut_lists_what_its_clips_voiced_against_the_record(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    settings = cut_handler.get_settings()
    cut_env.runs.plan["dialogueRecord"] = {"lines": [
        {"lineId": "B9", "clipShotId": "SH1", "role": "offscreen", "speaker": "C_B"},
    ]}
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert "dialogueCheck" not in cut_env.runs.cut()
    monkeypatch.setattr(settings, "rc3_dialogue_director_enabled", True)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    check = cut_env.runs.cut()["dialogueCheck"]
    assert check["lines"] == 1 and [i["code"] for i in check["issues"]] == ["LINE_NOT_VOICED"]


@pytest.mark.asyncio
async def test_narration_is_a_per_run_choice_and_off_without_the_feature(monkeypatch):
    import json

    from app.workers.handlers import rc3_script_generation as script_handler
    from tests import test_rc3_script_handler as script_tests

    def sent_brief(state):
        return json.loads(state.provider.calls[0]["prompt"])["brief"]

    state = script_tests.env.__wrapped__(monkeypatch)
    state.job.rc3_brief = {**script_tests.BRIEF, "allow_voiceover": True}
    await script_tests._run(state, [script_tests.story_reply(), script_tests.script_reply()])
    assert sent_brief(state)["allow_voiceover"] is False  # the feature is off: never sent as allowed

    monkeypatch.setattr(script_handler.settings, "rc3_voiceover_enabled", True)
    state = script_tests.env.__wrapped__(monkeypatch)
    state.job.rc3_brief = {**script_tests.BRIEF, "allow_voiceover": True}
    await script_tests._run(state, [script_tests.story_reply(), script_tests.script_reply()])
    assert sent_brief(state)["allow_voiceover"] is True
    assert rc3_script.voiceover_allowed({"allow_voiceover": False}) is False
    assert rc3_script.voiceover_allowed(None) is False

