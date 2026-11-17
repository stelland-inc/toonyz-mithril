"""Audio V7 (intent rc3-voices-have-no-body-or-room): vocal cues, room and pan."""

import pytest

from app.core import rc3_sound_plan, rc3_vocal_plan, video_cut
from app.workers.handlers import rc3_cut_generation as cut_handler
from app.workers.handlers import rc3_lipsync, rc3_sound
from tests import test_rc3_cut_handler as cut_tests

GRAPH = {
    "scene": {
        "geography": {"zones": [{"zone_id": "Z1", "description": "a long stone hall"},
                                {"zone_id": "Z2", "description": "the street outside"}]},
        "entry": {"characters": [
            {"entity_id": "C_A", "name": "A", "present": True, "zone": "Z1", "condition": ""},
            {"entity_id": "C_B", "name": "B", "present": True, "zone": "Z1", "condition": "out of breath"},
            {"entity_id": "C_C", "name": "C", "present": True, "zone": "Z2", "condition": ""},
        ], "props": [], "openings": []},
        "shots": [
            {
                "shot_id": "SH1",
                "in_frame": [{"entity_id": "C_A", "screen": "left"}, {"entity_id": "C_B", "screen": "right"}],
                "events": [{"verb": "fall", "actor": "C_A"}, {"verb": "push", "actor": "C_B", "target": "C_A"}],
                "performances": [
                    {"entity_id": "C_B", "role": "witness", "nuance": "fear.startle", "intensity": 4, "reacts_to": "SH1#0"},
                    {"entity_id": "C_C", "role": "witness", "nuance": "laugh.genuine", "intensity": 2,
                     "reacts_to": "SH1#0"},
                ],
            },
            {
                "shot_id": "SH2",
                "in_frame": [{"entity_id": "C_B", "screen": "center"}, {"entity_id": "C_C", "screen": "right"}],
                "events": [{"verb": "injure", "actor": "C_C", "target": "C_C"}],
                "performances": [{"entity_id": "C_C", "role": "speaker", "nuance": "cry.pain", "intensity": 4}],
            },
        ],
    }
}
DIRECTION = {"shots": [{"shot_id": "SH1", "scene_id": "S01"}, {"shot_id": "SH2", "scene_id": "S01"}]}
DOC = {"direction": DIRECTION, "sceneGraphs": {"S01": {"graph": GRAPH}}, "sceneGraphDigest": "d", "directionDigest": "d"}


def test_vocal_cues_come_from_events_reactions_and_conditions():
    cues = rc3_vocal_plan.vocal_cues(GRAPH)
    assert [(c["shot_id"], c["entity_id"], c["kind"], c["event"], c["delay"], c["pan"]) for c in cues] == [
        ("SH1", "C_A", "pain", "SH1#0", 0.0, -0.35),   # the fall; the push on C_A is the same shot
        ("SH1", "C_B", "gasp", "SH1#0", 0.15, 0.35),   # a witness startled by the fall
        ("SH2", "C_C", "pain", "SH2#0", 0.0, 0.35),    # hurt
        ("SH2", "C_B", "breath", None, 0.4, 0.0),      # still out of breath, not speaking
    ]
    # C_C's laugh is too faint (intensity 2); C_B breathes in SH1 too, but already gasped there.


def test_interjections_follow_the_characters_language():
    assert rc3_vocal_plan.interjection("gasp", "ko") == "[gasps] 헉!"
    assert rc3_vocal_plan.interjection("pain", "en") == "[in pain] Agh…!"
    assert rc3_vocal_plan.interjection("sob", "ja") == "[sobbing] 흑… 흐윽…"  # no Japanese yet: Korean


def test_the_room_and_side_come_from_the_speakers_zone_and_frame():
    assert rc3_vocal_plan.space(DOC, "SH1", "C_A") == {"reverb": "large", "pan": -0.35}
    assert rc3_vocal_plan.space(DOC, "SH2", "C_C") == {"reverb": None, "pan": 0.35}  # outdoors: dry
    assert rc3_vocal_plan.space(DOC, "SH1", None) == {"reverb": "large", "pan": 0.0}
    assert rc3_vocal_plan.space({**DOC, "sceneGraphDigest": "old"}, "SH1", "C_A") == {"reverb": None, "pan": 0.0}
    assert [rc3_vocal_plan.zone_preset(z) for z in ("a hallway", "the great hall", "a warehouse", "a car")] == [
        "room", "large", "large", "small"
    ]


def test_segments_lay_cues_at_their_timed_events_and_leave_untimed_ones_out():
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, DOC["sceneGraphs"])
    laid = rc3_sound_plan.segments(plan, ["SH1", "SH2"], [5.0, 4.0], {"SH1#0": 2.0}, [0.5, 0.0], [1.0, 1.0])
    assert [(v["entity_id"], v["kind"], v["start"]) for v in laid["vocal"]] == [
        ("C_A", "pain", 1.5),     # 2.0 s in the clip, trimmed by 0.5
        ("C_B", "gasp", 1.65),    # 0.15 s after it
        ("C_B", "breath", 5.4),   # 0.4 s into SH2 (no event)
    ]  # SH2's injury was not timed: left out


def test_the_mix_and_the_render_carry_room_and_pan():
    layer = video_cut.SoundLayer("v.mp3", 1.0, 1.0, 0.9, fade=0.02, pan=-0.35)
    args = video_cut.sound_mix_args("cut.mp4", [layer], "out.mp4")
    assert "volume=0.900,stereotools=balance_out=-0.350,adelay=1000" in args[args.index("-filter_complex") + 1]
    assert video_cut.space_filter("room", 0.35) == ",aecho=0.8:0.85:18|32:0.12|0.08,stereotools=balance_out=0.350"
    assert video_cut.space_filter(None, 0.0) == "" and video_cut.pan_filter(3) == ",stereotools=balance_out=1.000"
    clip = video_cut.CutClip(path="c.mp4", source_duration=3.0, has_audio=True, reverb="large", pan=-0.35)
    render = video_cut.build_cut_render([clip], "o.mp4", video_cut.normalize_options(None), font_path="/f.ttf",
                                        captions_enabled=False, work_dir="/tmp")
    graph = " ".join(" ".join(s.args) for s in render.segments)
    # The room comes before the length pin, so the clip keeps its exact length.
    assert graph.index("aecho=0.8:0.7:70|140") < graph.index("apad,atrim=duration=3")


@pytest.mark.asyncio
async def test_a_vocal_is_voiced_in_the_characters_voice_and_cached(monkeypatch):
    calls, cache = [], {}

    async def gender(*a):
        return "female"

    async def choose(project_id, speaker, g, hashed):
        return "v-bible", {"primaryLanguage": "en"}

    async def synth(text, voice_id, api_key, model_id=None, **kw):
        calls.append((text, voice_id, model_id))
        return b"mp3"

    async def get(project_id, key):
        return cache.get(key)

    async def put(project_id, key, audio):
        cache[key] = audio

    for name, fake in (("speaker_gender", gender), ("choose_voice", choose), ("synthesize_dialogue", synth)):
        monkeypatch.setattr(rc3_lipsync, name, fake)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "get_tts_v3_cache", get)
    monkeypatch.setattr(rc3_lipsync.dialogue_mux, "put_tts_v3_cache", put)
    booked = []

    async def on_tts(n):
        booked.append(n)

    assert await rc3_lipsync.voice_vocal("p1", "C_A", "gasp", on_tts=on_tts) == b"mp3"
    assert await rc3_lipsync.voice_vocal("p1", "C_A", "gasp", on_tts=on_tts) == b"mp3"
    assert calls == [("[gasps] Ah!", "v-bible", "eleven_v3")] and booked == [len("[gasps] Ah!")]


@pytest.mark.asyncio
async def test_lay_vocals_reports_what_it_could_not_voice(monkeypatch, tmp_path):
    async def voice(project_id, entity, kind, on_tts=None):
        if entity == "C_B":
            raise ValueError("no voice for C_B")
        return b"mp3"

    monkeypatch.setattr(rc3_lipsync, "voice_vocal", voice)
    plan = rc3_sound_plan.plan_from_graphs(DIRECTION, DOC["sceneGraphs"])
    layers, report = await rc3_sound.lay_vocals(
        job=None, project_id="p1", plan=plan, shot_ids=["SH1", "SH2"], durations=[5.0, 4.0], tmpdir=str(tmp_path),
        event_times={"SH1#0": 2.0, "SH2#0": 1.0},
    )
    assert [(layer.start, layer.pan, layer.volume) for layer in layers] == [(2.0, -0.35, rc3_sound.VOCAL_VOLUME), (6.0, 0.35, rc3_sound.VOCAL_VOLUME)]
    assert report["cues"] == 4 and [e["entityId"] for e in report["errors"]] == ["C_B", "C_B"]
    assert [x["kind"] for x in report["laid"]] == ["pain", "pain"]


@pytest.mark.asyncio
async def test_the_cut_places_dialogue_in_its_room_and_lays_the_vocals_with_the_gate(monkeypatch):
    cut_env = cut_tests.env.__wrapped__(monkeypatch)
    settings = cut_handler.get_settings()
    renders, mixes = [], []

    async def get_direction(*args):
        return DOC

    def build(clips, *a, **k):
        renders.append([(c.reverb, c.pan) for c in clips])
        return real_build(clips, *a, **k)

    async def lay_vocals(**kwargs):
        return [video_cut.SoundLayer("v.mp3", 1.0, 1.0, 0.9)], {"cues": 1, "laid": [{"kind": "pain"}], "errors": []}

    async def run_ffmpeg(args, total, progress):
        if "-filter_complex" in args and "stereotools" not in " ".join(args) and "amix" in " ".join(args):
            mixes.append(args)
        with open(args[-1], "wb") as f:
            f.write(b"x")

    real_build = video_cut.build_cut_render
    cut_env.runs.get_direction = get_direction
    cut_env.runs.clips[0]["lipsyncVoice"] = {"speaker": "C_A"}
    monkeypatch.setattr(cut_handler.video_cut, "build_cut_render", build)
    monkeypatch.setattr(cut_handler.rc3_sound, "lay_vocals", lay_vocals)
    monkeypatch.setattr(cut_handler, "_run_ffmpeg", run_ffmpeg)
    cut_env.install(cut_tests.make_job([cut_tests.item("SH1")]))
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert renders[-1] == [(None, 0.0)] and "vocalLayer" not in cut_env.runs.cut()

    monkeypatch.setattr(settings, "rc3_vocal_layer_enabled", True)
    monkeypatch.setattr(settings, "rc3_scene_graph_enabled", True)
    cut_env.runs.cut_writes.clear()
    await cut_handler.process_rc3_cut("cut-1234567890")
    assert renders[-1] == [("large", -0.35)]
    vocal = cut_env.runs.cut()["vocalLayer"]
    assert vocal["cues"] == 1 and vocal["mixed"] is True and vocal["error"] is None
