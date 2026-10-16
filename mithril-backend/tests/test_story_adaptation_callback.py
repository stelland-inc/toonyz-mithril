"""Clip callbacks (#926): structured bookend intent, resolved to uids."""

from app.core.clip_callbacks import parse_callback, resolve_clip_callbacks
from app.core.clip_uids import backfill_scene_and_clip_uids
from app.prompts.story_adaptation import (
    STORY_ADAPTATION_SCHEMA,
    _build_animation_prompt,
    _build_trailer_prompt,
)
from app.workers.handlers import story_adaptation_generation as handler


def raw_clip(index, callback=None, shots=None, action="a"):
    clip = {"clip_index": index, "action": action, "emotional_beat": "b"}
    if callback is not None:
        clip["callback"] = callback
    if shots is not None:
        clip["shots"] = shots
    return clip


def raw_result(*scenes):
    return {"adapted_scenes": [{"scene_title": f"S{i}", "clips": clips} for i, clips in enumerate(scenes)]}


def cb(scene, clip, kind="repeat", change="now triumphant"):
    return {"scene_index": scene, "clip_index": clip, "kind": kind, "change": change}


def build(raw):
    result = handler._to_camel_case_result(raw)
    scenes = backfill_scene_and_clip_uids(result["adaptedScenes"])
    resolve_clip_callbacks(scenes)
    return scenes


def two_shots(first="A", second="B"):
    return [
        {"subject": first, "content": "x"},
        {"subject": second, "content": "y"},
    ]


def test_valid_backwards_callback_resolves_to_target_uid():
    scenes = build(raw_result([raw_clip(0), raw_clip(1)], [raw_clip(0, cb(0, 1))]))

    resolved = scenes[1]["clips"][0]["callback"]
    assert resolved["targetClipUid"] == scenes[0]["clips"][1]["clipUid"]
    assert resolved["targetSceneUid"] == scenes[0]["sceneUid"]
    assert resolved["kind"] == "repeat"
    assert resolved["change"] == "now triumphant"


def test_persisted_callback_carries_uids_not_positions():
    # A clip's own clipIndex is renumbered globally 1..N, so a stored per-scene position
    # would disagree with it (scene 0 position 1 is clipIndex 2) and go stale on edits.
    scenes = build(raw_result([raw_clip(0), raw_clip(1)], [raw_clip(0, cb(0, 1, change=""))]))

    resolved = scenes[1]["clips"][0]["callback"]
    assert scenes[0]["clips"][1]["clipIndex"] == 2
    assert set(resolved) == {"kind", "targetClipUid", "targetSceneUid"}


def test_forward_self_and_out_of_range_callbacks_are_dropped():
    scenes = build(
        raw_result(
            [raw_clip(0, cb(1, 0)), raw_clip(1, cb(0, 1)), raw_clip(2, cb(0, 0))],
            [raw_clip(0, cb(5, 0)), raw_clip(1, cb(0, 9))],
        )
    )

    clips = [c for s in scenes for c in s["clips"]]
    assert clips[0]["clipUid"]
    assert [c for c in clips if "callback" in c] == [clips[2]]  # only the valid 0,0 -> backwards


def test_malformed_callback_is_ignored():
    for bad in ("x", {"scene_index": "a", "clip_index": 0, "kind": "repeat"}, cb(0, 0, kind="loop")):
        assert parse_callback(bad) is None


def test_shot_expanded_target_and_source_use_first_expanded_clip(monkeypatch):
    monkeypatch.setattr(handler.settings, "clip_splitting_enabled", True)
    scenes = build(
        raw_result(
            [raw_clip(0, shots=two_shots()), raw_clip(1)],
            [raw_clip(0, cb(0, 0), shots=two_shots()), raw_clip(1, cb(0, 1))],
        )
    )

    assert [len(s["clips"]) for s in scenes] == [3, 3]
    first_target = scenes[0]["clips"][0]
    plain_target = scenes[0]["clips"][2]
    # Only the first expanded clip of the source carries the callback.
    assert scenes[1]["clips"][0]["callback"]["targetClipUid"] == first_target["clipUid"]
    assert "callback" not in scenes[1]["clips"][1]
    # A later model clip is addressed past the expansion.
    assert scenes[1]["clips"][2]["callback"]["targetClipUid"] == plain_target["clipUid"]


def test_no_callback_leaves_key_absent():
    scenes = build(raw_result([raw_clip(0), raw_clip(1)]))

    assert all("callback" not in c for c in scenes[0]["clips"])


def test_resolve_tolerates_malformed_input():
    assert resolve_clip_callbacks(None) is None
    assert resolve_clip_callbacks(["x", {"clips": "y"}]) == ["x", {"clips": "y"}]


def test_schema_declares_optional_callback():
    item = STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]["items"]["properties"]["clips"]["items"]
    assert "callback" in item["properties"]
    assert "callback" not in item["required"]


def test_prompts_carry_the_action_boundary_in_both_builders():
    for builder in (_build_animation_prompt, _build_trailer_prompt):
        text = builder("원문", "", 60, None)
        assert "action에는 이 클립에서 화면에 보이는 것만" in text
        assert "callback (선택)" in text
        for kind in ("repeat", "echo", "mirror"):
            assert f"kind={kind}:" in text
        assert "callback이 아닙니다" in text
        assert '"첫 장면"' in text
