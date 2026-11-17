"""#1030 step 7: voice RC3 clips that were rendered silent (D12)."""

from types import SimpleNamespace

import pytest

from app.workers.handlers.rc3_lipsync import VoicedLine
from scripts import rc3_voice_old_clips as script

PLAN_PATH = "projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/v1"
PLAN = {"plan": {"jobs": [{"job_id": f"VJ-{s}", "shot_ids": [s]} for s in ("SH1", "SH2", "SH3", "SH4")]}}
DIRECTION = {
    "shots": [
        {"shot_id": "SH1", "primary_beat_ids": ["B1"]},
        {"shot_id": "SH2", "primary_beat_ids": ["B2", "B3"]},
        {"shot_id": "SH3", "primary_beat_ids": ["B4"]},
        {"shot_id": "SH4", "primary_beat_ids": ["B1"]},
    ]
}
SCRIPT = {
    "scenes": [
        {
            "beats": [
                {"beat_id": "B1", "kind": "dialogue", "text": "도와줘", "actor_refs": ["C_A"]},
                {"beat_id": "B2", "kind": "dialogue", "text": "누구야", "actor_refs": ["C_A"]},
                {"beat_id": "B3", "kind": "dialogue", "text": "나야", "actor_refs": ["C_B"]},
                {"beat_id": "B4", "kind": "action", "text": "달린다", "actor_refs": ["C_A"]},
            ]
        }
    ]
}


def _clip(**extra):
    return {
        "status": "done",
        "videoKey": "rc3/p1/v.mp4",
        "videoUrl": "https://cdn/v.mp4",
        "seedanceTaskId": "t1",
        "costUsd": 0.61,
        "drawnAt": "2026-11-10T00:00:00+00:00",
        "jobId": "job-1",
        **extra,
    }


def _candidates():
    clips = {
        "SH1": _clip(),
        "SH2": _clip(),
        "SH3": _clip(),  # no dialogue
        "SH4": _clip(lipsyncStatus="applied"),  # already voiced
    }
    return script.candidates(PLAN_PATH, PLAN, clips, DIRECTION, SCRIPT)


def test_candidates_are_silent_dialogue_clips_only():
    cands = _candidates()
    assert [(c.shot_id, c.found["mode"]) for c in cands] == [("SH1", "lipsync"), ("SH2", "mux")]


class FakeIo:
    def __init__(self, line_sec=1.5, clip_sec=5.0):
        self.line_sec, self.clip_sec = line_sec, clip_sec
        self.writes, self.uploads, self.muxes, self.booked = [], [], [], []

    def io(self):
        async def download(key, dest):
            open(dest, "wb").write(b"silent")

        async def upload(data, key):
            self.uploads.append(key)
            return f"https://cdn/{key}"

        async def upsert(plan_path, shot_id, fields):
            self.writes.append((plan_path, shot_id, fields))

        async def voiced_lines(project_id, found):
            return [
                VoicedLine(line["beat_id"], line["text"], line["speaker"], f"voice-{line['speaker']}")
                for line in found["lines"]
            ]

        async def measure(*, lines, on_tts, tmpdir, **_):
            await on_tts(len(lines))
            return SimpleNamespace(
                v2_paths=[f"{tmpdir}/l{i}.mp3" for i in range(len(lines))],
                v2_secs=[self.line_sec] * len(lines),
            )

        async def duration(path):
            return self.clip_sec

        async def mux(raw, paths, secs, dur, out, tmpdir, **kw):
            self.muxes.append(kw)
            open(out, "wb").write(b"voiced")

        async def on_tts(cand, chars):
            self.booked.append((cand.shot_id, chars))

        return script.Io(download, upload, upsert, voiced_lines, measure, duration, mux, on_tts)


@pytest.mark.asyncio
async def test_dry_run_writes_nothing():
    fake = FakeIo()
    report = await script.run(
        [("p1", c) for c in _candidates()], apply=False, api_key="k", io=fake.io()
    )
    assert report.voiced == ["p1 SH1", "p1 SH2"]
    assert fake.writes == [] and fake.uploads == [] and fake.booked == []


@pytest.mark.asyncio
async def test_apply_adds_one_draw_and_keeps_the_silent_one():
    fake = FakeIo()
    report = await script.run(
        [("p1", c) for c in _candidates()], apply=True, api_key="k", io=fake.io()
    )
    assert report.voiced == ["p1 SH1", "p1 SH2"] and report.needs_redraw == []
    _, shot, fields = fake.writes[1]
    assert shot == "SH2"
    assert fields["videoKey"] == "rc3/p1/v.voiced.mp4"
    assert fields["chosenVideoKey"] is None
    assert fields["costUsd"] == 0.0
    assert fields["history"] == [
        {
            "videoKey": "rc3/p1/v.mp4",
            "videoUrl": "https://cdn/v.mp4",
            "taskId": "t1",
            "costUsd": 0.61,
            "drawnAt": "2026-11-10T00:00:00+00:00",
            "lipsyncStatus": None,
            "dialogueTiming": None,
        }
    ]
    assert fields["lipsyncStatus"] == "fallback" and fields["lipsyncReason"] == "multi_speaker"
    assert fields["lipsyncVoice"] == [
        {"speaker": "C_A", "voiceId": "voice-C_A"},
        {"speaker": "C_B", "voiceId": "voice-C_B"},
    ]
    assert fake.writes[0][2]["lipsyncReason"] == script.REASON_OLD_CLIP
    assert fake.booked == [("SH1", 1), ("SH2", 2)]
    assert fake.muxes[0]["gap_s"] == 0.3


@pytest.mark.asyncio
async def test_lines_over_the_speedup_cap_are_listed_and_skipped():
    fake = FakeIo(line_sec=3.0)  # SH2: 3.0 + 0.3 + 3.0 = 6.3 s > 4.7 * 1.15
    report = await script.run(
        [("p1", c) for c in _candidates()], apply=True, api_key="k", io=fake.io()
    )
    assert report.needs_redraw == ["p1 SH2"]
    assert [w[1] for w in fake.writes] == ["SH1"]


def test_speedup_recorded_only_above_one():
    lines = [VoicedLine("B1", "x", "C_A", "v")]
    base = dict(video_key="k", video_url="u", lines=lines, reason=None, now="n")
    assert script.voiced_fields(_clip(), speedup=1.0, **base)["lipsyncSpeedup"] is None
    assert script.voiced_fields(_clip(), speedup=1.1234, **base)["lipsyncSpeedup"] == 1.123
