"""E2E 2026-11-18 (the owner: "gerakan bibir dan suara tidak sinkron"): mouths and voices that do not match.

In the 사방신 ep.1 run only 2 of the 6 voiced clips were lip-synced. Clips 1-1, 1-2, 1-3 and 2-7 carried lines of
3.96, 4.30, 6.40 and 7.22 s in shots of 4, 5, 6 and 7 s, whose clips can lip-sync 2.59, 4.00, 4.07 and 4.81 s. Each take
was laid over a render whose mouths moved on their own timing, and the "silent draft" voiced every line it could.

- L-1: a voiced plan sizes each dialogue shot by the clip's own lip-sync rule (``rc3_dialogue.fits_duration``); it
  was speech + 1.2 s, so even a measured line got a shot too short to sync it.
- L-2: a line too long for its shot, spoken on screen, stops the clip before Seedance (``LINE_DOES_NOT_FIT``); an
  off-screen speaker's line is still laid.
- L-3: a silent draft prepares no line (no TTS, no lip-sync renders), measures none, and reserves one render a shot.

Offline and $0: no provider is called.
"""

import pytest

from app.core import rc3_dialogue, rc3_duration, rc3_video
from app.prompts.rc3_shot_rules import NOBODY_SPEAKS
from app.services import provider_readiness as pr
from app.workers.handlers import rc3_clip_generation as handler
from app.workers.handlers import rc3_video_request_generation as request_handler
from app.workers.handlers.rc3_lipsync import Skipped
from tests.test_rc3_clip_handler import FakeSeedance, env  # noqa: F401  (fixture)
from tests.test_rc3_clip_lipsync import PREPARED, lip, off_screen  # noqa: F401  (fixture)
from tests.test_rc3_duration import say, script, shot
from tests.test_rc3_video_request_handler import _process, generation_reply
from tests.test_rc3_video_request_handler import env as request_env  # noqa: F401  (fixture)

STRETCH = 1.35  # the sandbox's lipsync_stretch_max


# --- L-1: a voiced plan gives each line a shot that can lip-sync it -----------------------------------------------------


def _need(seconds: float, stretch: float | None) -> int:
    direction = {"shots": [shot("SH1", beats=["B1"])]}
    return rc3_duration.needs(direction, script([say("B1", 10)]), {"SH1": {"lineSec": seconds}},
                              stretch_max=stretch)[0]["needSec"]


@pytest.mark.parametrize("seconds,before,after", [
    (3.96, 6, 6),  # 1-1: 6 s carries 4.07 s
    (4.30, 6, 7),  # 1-2: 6 s carries only 4.07 s
    (6.40, 8, 10),  # 1-3
    (7.22, 9, 11),  # 2-7
    (4.00, 6, 6),
    (1.00, 4, 4),  # the shortest render
])
def test_the_run_s_lines_get_a_shot_their_clip_can_lip_sync(seconds, before, after):
    assert _need(seconds, None) == before  # speech + 1.2 s, as before
    assert _need(seconds, STRETCH) == after
    assert rc3_dialogue.fits_duration(seconds, after, STRETCH)
    # the shortest such shot, never shorter than speech + 1.2 s (the 5 s clip carries 4.0 s, but a 3.96 s line keeps 6)
    assert after == before or not rc3_dialogue.fits_duration(seconds, after - 1, STRETCH)


def test_a_line_no_clip_can_lip_sync_is_reported_too_long():
    direction = {"shots": [shot("SH1", beats=["B1"])]}
    found = rc3_duration.needs(direction, script([say("B1", 10)]), {"SH1": {"lineSec": 11.0}}, stretch_max=STRETCH)
    assert found[0]["needSec"] > rc3_duration.RENDER_MAX
    assert rc3_duration.solve(found, 60)["lineTooLong"] == ["SH1"]


def test_an_estimated_line_is_sized_by_the_same_rule():
    direction = {"shots": [shot("SH1", beats=["B1"]), shot("SH2")]}
    found = rc3_duration.needs(direction, script([say("B1", 22)]), stretch_max=STRETCH)  # about 4 s, estimated
    line = found[0]
    assert line["speechSource"] == "estimate"
    assert rc3_dialogue.fits_duration(line["speechSec"], line["needSec"], STRETCH)
    assert found[1]["needSec"] == rc3_duration.RENDER_MIN  # an action shot is unchanged


def _plan_needs(monkeypatch, audio_mode):
    seen = {}
    real = rc3_duration.needs

    def spy(*args, **kwargs):
        seen.update(kwargs)
        return real(*args, **kwargs)

    monkeypatch.setattr(request_handler.rc3_duration, "needs", spy)
    monkeypatch.setattr(request_handler.settings, "rc3_duration_planner_enabled", True)
    monkeypatch.setattr(request_handler.settings, "lipsync_stretch_max", STRETCH)
    return seen


@pytest.mark.asyncio
@pytest.mark.parametrize("audio_mode,expected", [(None, STRETCH), ("voiced", STRETCH), (pr.SILENT_DRAFT, None)])
async def test_the_plan_sizes_by_the_lip_sync_rule_unless_it_is_a_silent_draft(request_env, monkeypatch,  # noqa: F811
                                                                               audio_mode, expected):
    seen = _plan_needs(monkeypatch, audio_mode)
    if audio_mode:
        request_env.runs.doc["audioMode"] = audio_mode
    await _process(request_env, [generation_reply()])
    assert seen["stretch_max"] == expected


# --- L-2: a line too long for its shot, spoken on screen, is not rendered ----------------------------------------------


def _too_long(**kwargs):
    return Skipped(rc3_dialogue.LINE_TOO_LONG, "긴 대사", "voice-1", take=PREPARED.line, speaker="C_A", **kwargs)


def test_who_is_on_screen(monkeypatch):
    frames = {"SH1": ["C_B"], "SH2": ["C_A"], "SH3": None}
    monkeypatch.setattr(handler.rc3_scene_graph, "in_frame_of", lambda direction_doc, shot_id: frames[shot_id])
    on = handler._speaker_on_screen
    assert on({}, {"shot_ids": ["SH1"]}, "C_A") is False
    assert on({}, {"shot_ids": ["SH1", "SH2"]}, "C_A") is True  # seen in one of the job's shots
    assert on({}, {"shot_ids": ["SH3"]}, "C_A") is True  # no graph: cannot tell
    assert on({}, {"shot_ids": ["SH1"]}, None) is True
    assert on({}, {"shot_ids": []}, "C_A") is True


# --- L-3: a silent draft voices nothing --------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_a_silent_draft_prepares_no_line_and_closes_every_mouth(lip, monkeypatch):  # noqa: F811
    monkeypatch.setattr(handler.settings, "rc3_mouth_rules_enabled", True)
    lip.runs.plan["audioMode"] = pr.SILENT_DRAFT
    await handler.process_rc3_clip("clip-SH1")  # prepare would return a lip-syncable line

    assert lip.fakes.prepare_calls == []
    request, _ = FakeSeedance.instances[0].submits[0]
    assert request.generate_audio is False and request.reference_audio_url is None
    assert NOBODY_SPEAKS in request.prompt
    clip = lip.runs.clips["SH1"]
    assert clip["status"] == "done" and clip["dialogueAudio"] == "none"
    assert lip.fakes.mux_calls == []
    assert not any(r["provider_id"].startswith("elevenlabs") for r in lip.credits.rows)


def test_a_silent_draft_reserves_one_render_a_shot():
    duration = {"shots": [{"shotId": "D1", "kind": "dialogue"}, {"shotId": "A1", "kind": "action"}]}
    voiced = rc3_video.lipsync_renders({"duration": duration}, 3)
    assert (voiced("D1"), voiced("A1")) == (3, 1)
    silent = rc3_video.lipsync_renders({"duration": duration, "audioMode": pr.SILENT_DRAFT}, 3)
    assert (silent("D1"), silent("A1"), silent("unknown")) == (1, 1, 1)
    assert rc3_video.lipsync_renders({}, 3)("unknown") == 3  # nothing known and voiced: never under-count


@pytest.mark.asyncio
@pytest.mark.parametrize("audio_mode,measured", [(pr.SILENT_DRAFT, False), (None, True)])
async def test_a_silent_draft_measures_no_line(request_env, monkeypatch, audio_mode, measured):  # noqa: F811
    calls = []

    async def measure_lines(**kwargs):
        calls.append(kwargs)
        return {}

    monkeypatch.setattr(request_handler.rc3_lipsync, "measure_lines", measure_lines)
    monkeypatch.setattr(request_handler.settings, "rc3_speech_timing_enabled", True)
    monkeypatch.setattr(request_handler.settings, "rc3_voice_identity_enabled", False)
    if audio_mode:
        request_env.runs.doc["audioMode"] = audio_mode
    await _process(request_env, [generation_reply()])
    assert bool(calls) is measured
