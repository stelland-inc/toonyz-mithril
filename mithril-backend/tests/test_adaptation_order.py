"""Tests for #943/#950 — one-clip hook + payoff check, hook callback, and the prompt rules behind them."""

from app.core.adaptation_order import evaluate_hook
from app.core.clip_duration import apply_clip_durations
from app.prompts.story_adaptation import ACTIVE_STORY_ADAPTATION_PROMPT
from app.workers.handlers.story_adaptation_generation import _check_hook

SENTENCES = [
    f"문장 번호 {i}번은 다른 어떤 문장과도 겹치지 않는 고유한 내용을 담고 있다." for i in range(10)
]
FILLER = "그리고 시간이 조용히 흘러갔다. " * 4
SOURCE = "\n".join(s + " " + FILLER for s in SENTENCES)


def _scene(i: int | None, clips: int = 2) -> dict:
    return {
        "sourceExcerpt": SENTENCES[i] if i is not None else None,
        "clips": [{"action": "He walks in."} for _ in range(clips)],
    }


def test_one_clip_hook_reaching_the_ending_again_is_clean() -> None:
    scenes = [_scene(9, clips=1)] + [_scene(i) for i in range(0, 10, 2)] + [_scene(9)]
    r = evaluate_hook(SOURCE, scenes)
    assert r.hook_moved and r.hook_clip_count == 1 and r.one_clip is True
    assert r.hook_payoff is True


def test_multi_clip_hook_is_counted() -> None:
    scenes = [_scene(9, clips=4)] + [_scene(i) for i in range(10)]
    r = evaluate_hook(SOURCE, scenes)
    assert r.hook_clip_count == 4 and r.one_clip is False


def test_hook_never_paid_off_when_story_stops_short() -> None:
    scenes = [_scene(9, clips=1), _scene(0), _scene(2), _scene(4)]
    r = evaluate_hook(SOURCE, scenes)
    assert r.hook_moved and r.hook_payoff is False


def test_unmoved_hook_is_not_measured() -> None:
    r = evaluate_hook(SOURCE, [_scene(i) for i in range(0, 10, 2)])
    assert not r.hook_moved and r.hook_clip_count is None and r.hook_payoff is None


def test_unlocated_scenes_are_skipped_not_counted_as_a_miss() -> None:
    assert evaluate_hook(SOURCE, [_scene(None), _scene(0), _scene(5)]).hook_moved is False
    only_hook = evaluate_hook(SOURCE, [_scene(9, 1), _scene(None), _scene(None)])
    assert only_hook.hook_moved is False and only_hook.hook_payoff is None
    assert evaluate_hook("", [_scene(9, 1), _scene(0)]).hook_moved is False


def test_check_hook_persists_camel_case_and_never_raises() -> None:
    d = _check_hook("j", SOURCE, [_scene(9, 1), _scene(0), _scene(9)])
    assert d == {
        "hookMoved": True, "hookClipCount": 1, "hookRatio": d["hookRatio"], "hookPayoff": True,
        "hookCallback": False, "openingHookCount": 0, "openingHookFirst": None, "openingHookMisplaced": 0,
    }
    assert _check_hook("j", SOURCE, []) == {
        "hookMoved": False, "hookClipCount": None, "hookRatio": None, "hookPayoff": None,
        "hookCallback": None, "openingHookCount": 0, "openingHookFirst": None, "openingHookMisplaced": 0,
    }


def _payoff(callback: dict | None) -> dict:
    clip: dict = {"action": "He opens the box."}
    if callback is not None:
        clip["callback"] = callback
    return {"sourceExcerpt": SENTENCES[9], "clips": [clip]}


def _hook_callback(callback: dict | None) -> bool | None:
    return evaluate_hook(SOURCE, [_scene(9, clips=1), _scene(0), _payoff(callback)]).hook_callback


def test_hook_callback_with_change_is_clean() -> None:
    cb = {"scenePosition": 0, "clipPosition": 0, "kind": "echo", "change": "The box is now empty."}
    assert _hook_callback(cb) is True


def test_hook_callback_without_change_is_flagged() -> None:
    assert _hook_callback({"scenePosition": 0, "clipPosition": 0, "kind": "repeat", "change": None}) is False
    assert _hook_callback({"scenePosition": 0, "clipPosition": 0, "kind": "repeat", "change": "  "}) is False


def test_no_callback_to_the_hook_is_flagged() -> None:
    assert _hook_callback(None) is False
    # a callback to a scene other than the hook does not count
    assert _hook_callback({"scenePosition": 1, "clipPosition": 0, "kind": "echo", "change": "x"}) is False


def test_hook_callback_to_a_missing_clip_is_flagged() -> None:
    # resolve_clip_callbacks drops it, so the saved scenes would have no callback (#950).
    assert _hook_callback({"scenePosition": 0, "clipPosition": 3, "kind": "echo", "change": "x"}) is False
    assert _hook_callback({"scenePosition": False, "clipPosition": 0, "kind": "echo", "change": "x"}) is False


def test_hook_callback_reads_the_resolved_target_uid() -> None:
    scenes = [_scene(9, clips=1), _scene(0), _payoff({"kind": "mirror", "change": "x", "targetSceneUid": "h"})]
    scenes[0]["sceneUid"] = "h"
    assert evaluate_hook(SOURCE, scenes).hook_callback is True


def test_hook_callback_is_not_measured_without_a_moved_hook() -> None:
    scenes = [_scene(0), _scene(2), _payoff({"scenePosition": 0, "clipPosition": 0, "kind": "echo", "change": "x"})]
    assert evaluate_hook(SOURCE, scenes).hook_callback is None


def _typed(hook_types: list[str | None]) -> list[dict]:
    return [{"hookType": h, "clips": []} for h in hook_types]


def test_opening_hook_count_flags_a_second_hook() -> None:
    r = evaluate_hook("", _typed(["opening_hook", "escalation", "opening_hook"]))
    assert r.opening_hook_count == 2 and r.single_opening_hook is False
    assert r.opening_hook_first is True and r.opening_hook_misplaced == 1
    assert r.to_dict()["openingHookCount"] == 2 and r.to_dict()["openingHookMisplaced"] == 1


def test_single_opening_hook_first_is_clean() -> None:
    r = evaluate_hook(SOURCE, _typed(["opening_hook", "escalation", None]))
    assert r.opening_hook_count == 1 and r.opening_hook_first is True
    assert r.single_opening_hook and r.opening_hook_misplaced == 0


def test_opening_hook_not_first_is_recorded() -> None:
    r = evaluate_hook(SOURCE, _typed(["escalation", "opening_hook"]))
    assert r.opening_hook_count == 1 and r.single_opening_hook is True
    assert r.opening_hook_first is False and r.opening_hook_misplaced == 1


def test_no_opening_hook_is_not_a_violation() -> None:
    r = evaluate_hook(SOURCE, _typed(["escalation", None]))
    assert r.opening_hook_count == 0 and r.opening_hook_first is None and r.single_opening_hook


def test_animation_prompt_asks_for_one_clip_hook_then_source_order() -> None:
    text = ACTIVE_STORY_ADAPTATION_PROMPT.render(
        source_text="원문", genre_hint="", target_duration="30s",
        custom_instruction="", adaptation_mode="animation",
    )
    assert "클립 1개로 맨 앞에" in text and "원작 처음으로 돌아가서 순서대로" in text
    assert "전치되는 것은 가장 강력한 훅 하나뿐" not in text
    # #943: the clip-writing section must not contradict the one-clip hook.
    assert "각 씬은 반드시 2~8개의 클립을" not in text
    assert "오프닝 훅 씬은 예외로 정확히 1개" in text


def test_animation_prompt_asks_for_a_hook_callback_that_adds_meaning() -> None:
    text = ACTIVE_STORY_ADAPTATION_PROMPT.render(
        source_text="원문", genre_hint="", target_duration="30s",
        custom_instruction="", adaptation_mode="animation",
    )
    assert "scene_index 0, clip_index 0" in text and "훅에서는 몰랐던 정보나 의미를 더해" in text
    trailer = ACTIVE_STORY_ADAPTATION_PROMPT.render(
        source_text="원문", genre_hint="", target_duration="30s",
        custom_instruction="", adaptation_mode="trailer",
    )
    assert "scene_index 0, clip_index 0" not in trailer


def test_trailer_prompt_keeps_impact_ordering() -> None:
    text = ACTIVE_STORY_ADAPTATION_PROMPT.render(
        source_text="원문", genre_hint="", target_duration="30s",
        custom_instruction="", adaptation_mode="trailer",
    )
    assert "시간 순서 무시, 임팩트 최우선" in text and "클립 단 1개" not in text


def _hook_scene(clips: list[dict]) -> dict:
    return {"hookType": "opening_hook", "sceneTier": "core", "clips": clips}


def test_one_clip_hook_is_pinned_at_five_seconds() -> None:
    scenes = [
        _hook_scene([{"estimatedDurationSeconds": 10}]),
        {"sceneTier": "standard", "clips": [{"estimatedDurationSeconds": 5}]},
    ]
    info = apply_clip_durations(scenes, target_duration="60")  # undershoot: steps others up
    assert scenes[0]["clips"][0]["estimatedDurationSeconds"] == 5
    assert scenes[1]["clips"][0]["estimatedDurationSeconds"] == 10
    assert info["pinnedDurationSeconds"] == 5


def test_multi_clip_or_multi_shot_hook_keeps_its_duration() -> None:
    multi = [_hook_scene([{"estimatedDurationSeconds": 5}, {"estimatedDurationSeconds": 5}])]
    apply_clip_durations(multi, target_duration=None)
    assert [c["estimatedDurationSeconds"] for c in multi[0]["clips"]] == [8, 8]
    shots = [_hook_scene([{"estimatedDurationSeconds": 5, "shotCount": 2}])]
    apply_clip_durations(shots, target_duration=None)
    assert shots[0]["clips"][0]["estimatedDurationSeconds"] == 12


def test_check_hook_skips_trailer_mode() -> None:
    scenes = _typed(["opening_hook", "opening_hook"])
    assert _check_hook("j", SOURCE, scenes, "trailer") is None
    assert _check_hook("j", SOURCE, scenes, "animation")["openingHookCount"] == 2
    assert _check_hook("j", SOURCE, scenes, None)["openingHookCount"] == 2  # unset = animation
