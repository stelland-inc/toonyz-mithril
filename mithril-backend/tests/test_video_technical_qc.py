"""Tests for WP6 — video technical QC on the CPU worker (#869).

Pure parsing/verdict logic in `app.core.video_technical_qc` is exercised directly; the
handler is tested with the subprocesses and I/O monkeypatched, same style as
`test_webnovel_trailer_judge.py`.
"""

from types import SimpleNamespace

import anyio

from app.core import video_technical_qc as qc
from app.workers.handlers import video_technical_qc as handler


def _probe(**overrides) -> qc.VideoProbe:
    defaults = dict(
        duration_seconds=8.0,
        width=1920,
        height=1080,
        fps=24.0,
        codec="h264",
        pix_fmt="yuv420p",
        nb_frames=192,
        has_video_stream=True,
        has_audio_stream=False,
    )
    defaults.update(overrides)
    return qc.VideoProbe(**defaults)


FFPROBE_JSON = {
    "format": {"duration": "8.033", "format_name": "mov,mp4"},
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "h264",
            "width": 1920,
            "height": 1080,
            "avg_frame_rate": "24000/1001",
            "r_frame_rate": "24/1",
            "pix_fmt": "yuv420p",
            "nb_frames": "192",
        },
        {"codec_type": "audio", "codec_name": "aac"},
    ],
}


# ---------------------------------------------------------------------------
# parsing
# ---------------------------------------------------------------------------


def test_parse_fps_rational():
    assert qc.parse_fps("30000/1001") == 30000 / 1001


def test_parse_fps_unknown_is_none():
    # `0/0` is ffprobe's "I don't know", and must not become 0.0.
    assert qc.parse_fps("0/0") is None
    assert qc.parse_fps(None) is None


def test_parse_ffprobe_reads_streams_and_format():
    probe = qc.parse_ffprobe(FFPROBE_JSON)
    assert probe.has_video_stream and probe.has_audio_stream
    assert (probe.width, probe.height) == (1920, 1080)
    assert probe.duration_seconds == 8.033
    assert probe.fps == 24000 / 1001
    assert probe.nb_frames == 192


def test_parse_ffprobe_audio_only():
    probe = qc.parse_ffprobe({"streams": [{"codec_type": "audio"}], "format": {}})
    assert probe.has_video_stream is False
    assert probe.width is None and probe.fps is None


def test_parse_ffprobe_unreadable_duration_is_none_not_zero():
    data = {"format": {"duration": "N/A"}, "streams": [{"codec_type": "video", "width": 10, "height": 10}]}
    assert qc.parse_ffprobe(data).duration_seconds is None


def test_parse_ffprobe_falls_back_to_stream_duration():
    data = {
        "format": {},
        "streams": [{"codec_type": "video", "width": 10, "height": 10, "duration": "5.0"}],
    }
    assert qc.parse_ffprobe(data).duration_seconds == 5.0


def test_parse_blackdetect():
    stderr = (
        "[Parsed_blackdetect_0 @ 0x1] black_start:0 black_end:0.5 black_duration:0.5\n"
        "frame= 192 fps=0.0\n"
        "[Parsed_blackdetect_0 @ 0x1] black_start:7.2 black_end:8.0 black_duration:0.8\n"
    )
    intervals = qc.parse_blackdetect(stderr)
    assert [i.duration for i in intervals] == [0.5, 0.8]
    assert intervals[1].start == 7.2


def test_parse_blackdetect_empty():
    assert qc.parse_blackdetect("frame= 192 fps=0.0") == []


def test_black_ratio_needs_a_denominator():
    intervals = [qc.BlackInterval(start=0, end=1, duration=1.0)]
    assert qc.black_ratio(intervals, 8.0) == 0.125
    assert qc.black_ratio(intervals, None) is None


def test_parse_decode_errors_caps_lines():
    stderr = "\n".join(f"error {i}" for i in range(50))
    assert len(qc.parse_decode_errors(stderr)) == 10


def test_parse_decode_errors_clean():
    assert qc.parse_decode_errors("") == []
    assert qc.parse_decode_errors("   \n  ") == []


# ---------------------------------------------------------------------------
# evaluate
# ---------------------------------------------------------------------------


def test_evaluate_clean_clip_passes():
    result = qc.evaluate(
        _probe(),
        decode_errors=[],
        black_intervals=[],
        expected_duration_seconds=8.0,
        expected_aspect_ratio="16:9",
    )
    assert result.verdict == "pass"
    assert result.problems == []
    assert {"decode", "black_frames", "duration", "resolution", "fps"} <= set(result.checks_run)


def test_evaluate_no_video_stream_fails_once():
    result = qc.evaluate(_probe(has_video_stream=False), decode_errors=[], black_intervals=[])
    assert result.verdict == "fail"
    assert result.problems == ["no video stream in container"]


def test_evaluate_decode_errors_fail():
    result = qc.evaluate(
        _probe(), decode_errors=["moov atom not found"], black_intervals=[],
        expected_duration_seconds=8.0,
    )
    assert result.verdict == "fail"
    assert "moov atom not found" in result.problems[0]


def test_evaluate_mostly_black_fails():
    black = [qc.BlackInterval(start=0, end=6, duration=6.0)]
    result = qc.evaluate(_probe(), decode_errors=[], black_intervals=black)
    assert result.verdict == "fail"
    assert "black" in result.problems[0]


def test_evaluate_short_fade_to_black_passes():
    black = [qc.BlackInterval(start=7.5, end=8.0, duration=0.5)]
    result = qc.evaluate(
        _probe(), decode_errors=[], black_intervals=black, expected_duration_seconds=8.0
    )
    assert result.verdict == "pass"


def test_evaluate_duration_drift_fails():
    result = qc.evaluate(
        _probe(duration_seconds=5.0), decode_errors=[], black_intervals=[],
        expected_duration_seconds=8.0,
    )
    assert result.verdict == "fail"
    assert "drifts" in result.problems[0]


def test_evaluate_duration_within_tolerance_passes():
    result = qc.evaluate(
        _probe(duration_seconds=8.9), decode_errors=[], black_intervals=[],
        expected_duration_seconds=8.0,
    )
    assert result.verdict == "pass"


def test_evaluate_skips_duration_when_no_intent_recorded():
    result = qc.evaluate(_probe(), decode_errors=[], black_intervals=[])
    assert result.verdict == "pass"
    assert "duration" not in result.checks_run


def test_evaluate_wrong_orientation_fails():
    result = qc.evaluate(
        _probe(width=1080, height=1920), decode_errors=[], black_intervals=[],
        expected_aspect_ratio="16:9",
    )
    assert result.verdict == "fail"
    assert "aspect ratio" in result.problems[0]


def test_evaluate_encoder_padding_within_tolerance():
    # 1920x1088 is the mod-16 padded form of 1080p — not an orientation fault.
    result = qc.evaluate(
        _probe(height=1088), decode_errors=[], black_intervals=[], expected_aspect_ratio="16:9"
    )
    assert result.verdict == "pass"


def test_evaluate_low_resolution_fails():
    result = qc.evaluate(_probe(width=426, height=240), decode_errors=[], black_intervals=[])
    assert result.verdict == "fail"
    assert "below 480p" in result.problems[0]


def test_evaluate_low_fps_fails():
    result = qc.evaluate(_probe(fps=4.0), decode_errors=[], black_intervals=[])
    assert result.verdict == "fail"
    assert "frame rate" in result.problems[0]


def test_evaluate_crashed_passes_are_not_a_clean_clip():
    """A pass that did not run is `None`, and must not read as "ran and found nothing"."""
    result = qc.evaluate(
        _probe(), decode_errors=None, black_intervals=None, expected_duration_seconds=8.0
    )
    assert result.verdict == "pass"  # resolution/fps/duration still ran
    assert "decode" not in result.checks_run
    assert "black_frames" not in result.checks_run


def test_evaluate_unreadable_container_fails():
    result = qc.evaluate(qc.VideoProbe(has_video_stream=True), decode_errors=None, black_intervals=None)
    assert result.verdict == "fail"
    assert len(result.problems) == 3  # no duration, no resolution, no frame rate


# ---------------------------------------------------------------------------
# handler
# ---------------------------------------------------------------------------


def _job(**overrides):
    defaults = dict(
        id="job-1",
        project_id="proj-1",
        video_url="https://cdn/clip.mp4",
        aspect_ratio="16:9",
        duration=8,
        origin_part_index=None,
        origin_scene_index=None,
        origin_clip_index=None,
        origin_clip_uid=None,
        origin_variant=None,
    )
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _patch_job(monkeypatch, job, clips=None):
    """Two fakes, deliberately: `get_job` is JobQueueService and `get_all_clips` is
    StoryboardService, and each fake exposes ONLY its own method.

    A single fake answering both is what let the wrong accessor ship green -- production
    called `get_job_queue_service().get_all_clips(...)`, raised AttributeError into a
    broad except, and silently degraded every verdict to expected_duration_source
    "requested". Keeping them apart means that mistake fails the test instead.
    """

    class FakeJobService:
        async def get_job(self, job_id):
            return job

    class FakeStoryboardService:
        async def get_all_clips(self, project_id, part_index=None):
            return clips or []

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeJobService()
    )
    monkeypatch.setattr(
        "app.services.firestore.get_storyboard_service", lambda: FakeStoryboardService()
    )


def _patch_media(monkeypatch, probe=None, decode_errors=None, black=None, uploads=None):
    async def fake_download(url, dest):
        return None

    monkeypatch.setattr(handler, "_download_video", fake_download)
    monkeypatch.setattr(handler, "_run_ffprobe", lambda path: probe or _probe())
    monkeypatch.setattr(handler, "_run_decode_pass", lambda path: decode_errors or [])
    monkeypatch.setattr(handler, "_run_blackdetect_pass", lambda path: black or [])
    monkeypatch.setattr(handler, "_extract_frames", lambda path, ts: [b"jpeg"] * len(ts))

    async def fake_upload(project_id, job_id, frames, timestamps):
        if uploads is not None:
            uploads.append((project_id, job_id, len(frames)))
        return [
            {"index": i, "timestamp": round(t, 3), "url": f"https://cdn/f{i}.jpg"}
            for i, t in enumerate(timestamps)
        ]

    monkeypatch.setattr(handler, "_upload_frames", fake_upload)


def test_frame_timestamps_are_ordered_and_inside_the_clip():
    ts = handler._frame_timestamps(8.0, 5)
    assert len(ts) == 5
    assert ts == sorted(ts)
    assert 0 < ts[0] and ts[-1] < 8.0


def test_frame_timestamps_degenerate_inputs():
    assert handler._frame_timestamps(0.0, 5) == []
    assert handler._frame_timestamps(8.0, 0) == []
    assert handler._frame_timestamps(8.0, 1) == [4.0]


def test_qc_fn_clean_clip(monkeypatch):
    job = _job()
    _patch_job(monkeypatch, job)
    uploads: list = []
    _patch_media(monkeypatch, uploads=uploads)

    result = anyio.run(handler._qc_fn, "job-1")

    assert result["verdict"] == "pass"
    assert result["model"] == "ffprobe+ffmpeg"
    assert result["details"]["expected_duration_source"] == "requested"
    assert len(result["details"]["frames"]) == 8
    assert uploads == [("proj-1", "job-1", 8)]


def test_qc_fn_reports_decode_errors(monkeypatch):
    _patch_job(monkeypatch, _job())
    _patch_media(monkeypatch, decode_errors=["Invalid NAL unit size"])

    result = anyio.run(handler._qc_fn, "job-1")

    assert result["verdict"] == "fail"
    assert "Invalid NAL unit size" in result["reason"]
    assert result["details"]["decode_error_count"] == 1


def test_qc_fn_uses_shot_spec_duration_when_the_render_is_joinable(monkeypatch):
    job = _job(origin_clip_uid="clip-uid-1", origin_part_index=0, origin_variant="b")
    clips = [{"clipUid": "clip-uid-1", "length": "12초", "__scene_index": 0, "__clip_index": 3}]
    _patch_job(monkeypatch, job, clips=clips)
    _patch_media(monkeypatch, probe=_probe(duration_seconds=8.0))

    result = anyio.run(handler._qc_fn, "job-1")

    # Requested duration (8s) would have passed; the storyboard clip asked for 12s.
    assert result["details"]["expected_duration_source"] == "shot_spec"
    assert result["details"]["expected_duration_seconds"] == 12.0
    assert result["verdict"] == "fail"
    assert "drifts" in result["reason"]


def test_qc_fn_falls_back_when_the_clip_cannot_be_joined(monkeypatch):
    job = _job(origin_clip_uid="missing-uid", origin_part_index=0)
    _patch_job(monkeypatch, job, clips=[{"clipUid": "other", "length": "12초"}])
    _patch_media(monkeypatch)

    result = anyio.run(handler._qc_fn, "job-1")

    assert result["details"]["expected_duration_source"] == "requested"
    assert result["verdict"] == "pass"


def test_qc_fn_survives_a_firestore_join_failure(monkeypatch):
    job = _job(origin_clip_uid="clip-uid-1")

    class FakeJobService:
        async def get_job(self, job_id):
            return job

    class ExplodingStoryboardService:
        async def get_all_clips(self, project_id, part_index=None):
            raise RuntimeError("firestore down")

    monkeypatch.setattr(
        "app.services.firestore.get_job_queue_service", lambda: FakeJobService()
    )
    monkeypatch.setattr(
        "app.services.firestore.get_storyboard_service",
        lambda: ExplodingStoryboardService(),
    )
    _patch_media(monkeypatch)

    result = anyio.run(handler._qc_fn, "job-1")

    assert result["verdict"] == "pass"
    assert result["details"]["expected_duration_source"] == "requested"


def test_qc_fn_errors_without_a_video(monkeypatch):
    _patch_job(monkeypatch, _job(video_url=None))
    result = anyio.run(handler._qc_fn, "job-1")
    assert result["verdict"] == "error"


def test_qc_fn_errors_when_the_probe_fails(monkeypatch):
    _patch_job(monkeypatch, _job())
    _patch_media(monkeypatch)

    def boom(path):
        raise RuntimeError("ffprobe failed: invalid data")

    monkeypatch.setattr(handler, "_run_ffprobe", boom)

    result = anyio.run(handler._qc_fn, "job-1")
    assert result["verdict"] == "error"
    assert "probe failed" in result["reason"]


def test_qc_fn_tolerates_a_crashed_decode_pass(monkeypatch):
    _patch_job(monkeypatch, _job())
    _patch_media(monkeypatch)

    def boom(path):
        raise RuntimeError("ffmpeg missing")

    monkeypatch.setattr(handler, "_run_decode_pass", boom)

    result = anyio.run(handler._qc_fn, "job-1")

    assert result["verdict"] == "pass"
    # The distinction that matters: the pass did not run, so it is not reported clean.
    assert result["details"]["decode_error_count"] is None
    assert "decode" not in result["details"]["checks_run"]


def test_gate_is_off_by_default(monkeypatch):
    """Default OFF is the shipped state — nothing runs until someone flips it."""
    calls: list = []
    monkeypatch.setattr(handler, "_qc_fn", lambda job_id: calls.append(job_id))

    from app.config import get_settings

    get_settings.cache_clear()
    settings = get_settings()
    assert settings.video_technical_qc_enabled is False

    anyio.run(handler.run_video_technical_qc, "job-1")
    assert calls == []
