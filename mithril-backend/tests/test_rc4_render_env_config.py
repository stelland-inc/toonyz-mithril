"""Stream C, review M-4 (integrator's decision, 2026-11-29): the four wave-0 switches are in the per-draw configuration
record, so a frame's or clip's ``runConfig`` (R0.1 / D8 / D11) tells a draw made with C-01..C-04 on from one made with
them off. Only the record changes; the requests do not (``test_rc4_render_off_baseline``). Offline, $0."""

from __future__ import annotations

from app.config import Settings
from app.core import rc3_env_config as env

STREAM_C = ("rc4_hidden_face_rules_enabled", "rc4_rc3_reference_roles_enabled", "rc4_clip_keyframe_refs_enabled",
            "rc4_request_record_enabled", "rc4_video_request_keyframes_enabled", "rc4_approved_room_text_enabled",
            "rc4_render_pins_enabled", "rc4_approved_look_text_enabled", "rc4_sheet_from_record_enabled")


def test_the_four_switches_are_recorded():
    assert set(STREAM_C) <= set(env.EXTRA_KEYS)
    assert set(STREAM_C) <= set(env.recorded_keys(Settings()))
    # #1078 S3: the script step's source-check rules are recorded too, so a local eval run can read them off a run.
    others = {"rc4_adaptation_rules_enabled"}
    assert not [k for k in env.recorded_keys(Settings()) if k.startswith("rc4_") and k not in {*STREAM_C, *others}]


def test_a_draw_with_one_switch_on_differs_from_its_stage_record_by_that_switch():
    off = Settings()
    stage = env.record(off, bible={"reviewEnabled": False, "viewsEnabled": False})
    same = env.run_record(stage, off, bible={"reviewEnabled": False, "viewsEnabled": False})
    assert same["sameAsStage"] is True and same["diff"] == {}
    for name in STREAM_C:
        on = Settings(**{name: True})
        run = env.run_record(stage, on, bible={"reviewEnabled": False, "viewsEnabled": False})
        assert run["sameAsStage"] is False and name in str(run["diff"]), name
        assert run["digest"] != same["digest"]
