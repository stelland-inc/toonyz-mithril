"""Tests for #944 — source-order check, order retry and Gate 4 judge selection."""

import json
from pathlib import Path

import pytest

from app.core.adaptation_order import callback_scene_indexes, evaluate_order, has_time_marker
from app.prompts.story_adaptation import build_order_feedback
from app.workers.handlers.story_adaptation_generation import (
    _order_retry_enabled,
    _run_generation_attempts,
)
from app.workers.handlers.story_adaptation_judge import select_risky_scenes

SENTENCES = [
    f"문장 번호 {i}번은 다른 어떤 문장과도 겹치지 않는 고유한 내용을 담고 있다." for i in range(10)
]
FILLER = "그리고 시간이 조용히 흘러갔다. " * 4
SOURCE = "\n".join(s + " " + FILLER for s in SENTENCES)


def _scene(i: int | None, action: str = "keep", uid: str | None = None) -> dict:
    scene = {
        "sceneTitle": f"scene {i}",
        "sourceExcerpt": SENTENCES[i] if i is not None else None,
        "adaptationAction": action,
        "clips": [{"action": "He walks in."}],
    }
    if uid:
        scene["sceneUid"] = uid
    return scene


def test_hook_then_source_order_is_clean() -> None:
    scenes = [_scene(9)] + [_scene(i) for i in range(1, 9)]
    r = evaluate_order(SOURCE, scenes)
    assert r.measurable and r.displaced_indexes == [] and r.inversions == 0


def test_displaced_scene_is_flagged_by_uid_and_not_the_hook() -> None:
    scenes = [_scene(9, uid="u0"), _scene(1, uid="u1"), _scene(6, uid="u2"), _scene(2, uid="u3"), _scene(3, uid="u4")]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_indexes == [2]
    assert r.displaced_scene_uids == ["u2"]
    assert r.backward_jumps[0]["fromSceneUid"] == "u2" and r.backward_jumps[0]["toSceneUid"] == "u3"
    assert [s["sceneUid"] for s in r.to_dict()["scenes"]] == ["u0", "u1", "u2", "u3", "u4"]


def test_unlocated_scenes_are_listed_with_null_ratio_and_never_counted() -> None:
    scenes = [_scene(9), _scene(1), _scene(None), _scene(2), _scene(3)]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_indexes == []
    assert r.to_dict()["scenes"][2]["sourceStartRatio"] is None


def test_too_few_located_scenes_is_not_measurable() -> None:
    r = evaluate_order(SOURCE, [_scene(9), _scene(1), _scene(None)])
    assert not r.measurable and r.displaced_indexes == []


def test_feedback_names_displaced_scenes_and_empty_when_none() -> None:
    assert build_order_feedback([]) == ""
    text = build_order_feedback([{"index": 2, "title": "The call", "preview": "문장 번호 6번"}])
    assert "[재각색 피드백]" in text and "3번째 씬" in text and "The call" in text


@pytest.mark.parametrize(
    ("flag", "mode", "expected"),
    [(True, "animation", True), (True, None, True), (True, "trailer", False), (False, "animation", False)],
)
def test_order_retry_is_animation_only(flag, mode, expected) -> None:
    assert _order_retry_enabled(flag, mode) is expected


class _Generator:
    def __init__(self, *results: dict):
        self._results = list(results)
        self.prompts: list[str] = []

    async def __call__(self, prompt: str) -> dict:
        self.prompts.append(prompt)
        return self._results[min(len(self.prompts), len(self._results)) - 1]


async def _never_cancelled() -> bool:
    return False


async def _run(gen, *, order_retry: bool):
    return await _run_generation_attempts(
        generate=gen, base_prompt="BASE", source_text=SOURCE, job_id="job-1", share_threshold=0.0,
        gate_max_attempts=1, coverage_retry=False, is_cancelled=_never_cancelled, order_retry=order_retry,
    )


BROKEN = {"adaptedScenes": [_scene(9), _scene(1), _scene(6), _scene(2), _scene(3)]}
FIXED = {"adaptedScenes": [_scene(9), _scene(1), _scene(2), _scene(3), _scene(6)]}


@pytest.mark.asyncio
async def test_displaced_scenes_regenerate_once_with_feedback_and_keep_the_fixed_attempt() -> None:
    gen = _Generator(BROKEN, FIXED)
    result, _ = await _run(gen, order_retry=True)
    assert len(gen.prompts) == 2 and result is FIXED
    assert gen.prompts[1].startswith("BASE") and "3번째 씬" in gen.prompts[1]


@pytest.mark.asyncio
async def test_retry_flag_off_makes_one_call() -> None:
    gen = _Generator(BROKEN, FIXED)
    result, _ = await _run(gen, order_retry=False)
    assert len(gen.prompts) == 1 and result is BROKEN


@pytest.mark.asyncio
async def test_still_broken_after_retry_keeps_the_less_displaced_attempt() -> None:
    worse = {"adaptedScenes": [_scene(9), _scene(5), _scene(1), _scene(4), _scene(0), _scene(2)]}
    gen = _Generator(worse, BROKEN)
    result, _ = await _run(gen, order_retry=True)
    assert len(gen.prompts) == 2 and result is BROKEN


@pytest.mark.asyncio
async def test_unplaceable_retry_does_not_beat_a_measured_attempt() -> None:
    # Paraphrased excerpts: nothing after the hook is placed, so zero displaced means unmeasured.
    unplaced = {"adaptedScenes": [_scene(9), _scene(None), _scene(None), _scene(None)]}
    gen = _Generator(BROKEN, unplaced)
    result, _ = await _run(gen, order_retry=True)
    assert len(gen.prompts) == 2 and result is BROKEN


def test_judge_selects_displaced_scenes_even_when_labelled_keep() -> None:
    scenes = [_scene(0, "keep"), _scene(1, "compress"), _scene(2, "reorder")]
    assert [i for i, _ in select_risky_scenes(scenes, 100)] == [2]
    assert [i for i, _ in select_risky_scenes(scenes, 100, {1})] == [1, 2]


def _marked(scene: dict, frame: str = "flashback", label: str = "") -> dict:
    return {**scene, "timeFrame": frame, "timeLabel": label}


def test_marked_flashback_placed_early_is_not_displaced() -> None:
    scenes = [_scene(9, uid="u0"), _scene(1, uid="u1"), _marked(_scene(7, uid="u2")), _scene(2, uid="u3"), _scene(3, uid="u4")]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_indexes == [] and r.displaced_scene_uids == []
    assert r.marked_scene_uids == ["u2"]
    assert r.to_dict()["markedSceneUids"] == ["u2"]
    assert r.to_dict()["scenes"][2]["sourceStartRatio"] is not None  # position still persisted


def test_same_scene_unmarked_is_displaced() -> None:
    scenes = [_scene(9, uid="u0"), _scene(1, uid="u1"), _scene(7, uid="u2"), _scene(2, uid="u3"), _scene(3, uid="u4")]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_scene_uids == ["u2"] and r.marked_scene_uids == []


def test_marked_scene_does_not_break_the_run_for_its_neighbours() -> None:
    scenes = [_scene(9), _scene(1), _marked(_scene(8), "dream"), _scene(2, uid="u3"), _scene(3)]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_indexes == [] and r.inversions == 0 and r.backward_jumps == []


def test_marked_scenes_do_not_count_toward_measurable() -> None:
    r = evaluate_order(SOURCE, [_scene(9), _scene(1), _marked(_scene(2)), _marked(_scene(3))])
    assert not r.measurable


def test_time_marker_definition() -> None:
    assert has_time_marker({"timeFrame": "earlier"})
    assert has_time_marker({"timeFrame": "present", "timeLabel": "5 months ago"})
    assert not has_time_marker({"timeFrame": "present"})
    assert not has_time_marker({"timeFrame": None, "timeLabel": "  "})
    assert not has_time_marker({})


def test_unmeasurable_report_still_has_located_scene() -> None:
    # Persisted on positions, not on `measurable`, so a marker removed later can re-flag.
    r = evaluate_order(SOURCE, [_scene(9, uid="u0"), _scene(5, uid="u1"), _marked(_scene(1, uid="u2"))])
    assert not r.measurable and r.has_located_scene
    assert r.to_dict()["markedSceneUids"] == ["u2"]
    assert not evaluate_order(SOURCE, [_scene(None), _scene(None)]).has_located_scene


PARITY = json.loads((Path(__file__).parent / "fixtures" / "adaptation_order_parity.json").read_text("utf-8"))


@pytest.mark.parametrize("case", PARITY["cases"], ids=lambda c: c["name"])
def test_order_parity_fixture(case: dict) -> None:
    """Same fixture as the frontend `sourceOrder.parity.test.ts` (#947)."""
    scenes = [
        {
            **_scene(s["at"], uid=s["uid"]),
            "timeFrame": s.get("timeFrame"),
            "timeLabel": s.get("timeLabel"),
            **({"clips": [{"action": "x", "callback": {"targetSceneUid": s["callbackTo"]}}]} if s.get("callbackTo") else {}),
        }
        for s in case["scenes"]
    ]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_scene_uids == case["displaced"]
    assert r.marked_scene_uids == case["marked"]


def _cb(scene: dict, **callback: object) -> dict:
    return {**scene, "clips": [{"action": "x", "callback": callback}]}


def test_callback_scene_definition() -> None:
    scenes = [
        {"sceneUid": "a", "clips": []},
        {"sceneUid": "b", "clips": [{"action": "x"}]},
        _cb({"sceneUid": "c"}, targetSceneUid="b"),  # back to scene 2: counts
        _cb({"sceneUid": "d"}, targetSceneUid="e"),  # forward
        _cb({"sceneUid": "e"}, targetSceneUid="e"),  # itself
        {"sceneUid": "f", "clips": [{"action": "x"}, {"action": "y", "callback": {"targetSceneUid": "b"}}]},
    ]
    assert callback_scene_indexes(scenes) == {2, 5}


def test_bookend_back_to_the_hook_is_not_a_callback_marker() -> None:
    # Option B (#949): a bookend lands where the story reaches the hook again, so it stays checked.
    scenes = [{"sceneUid": "a", "clips": []}, {"sceneUid": "b", "clips": []}, _cb({"sceneUid": "c"}, targetSceneUid="a")]
    assert callback_scene_indexes(scenes) == set()


def test_raw_callback_position_counts_before_uids_resolve() -> None:
    # The order retry evaluates before resolve_clip_callbacks: callbacks still carry positions.
    hook, target = {"clips": [{"action": "h"}]}, {"clips": [{"action": "t"}]}
    assert callback_scene_indexes([hook, target, _cb({}, scenePosition=1, clipPosition=0)]) == {2}
    assert callback_scene_indexes([hook, target, _cb({}, scenePosition=0, clipPosition=0)]) == set()  # hook
    assert callback_scene_indexes([hook, target, _cb({}, scenePosition=1, clipPosition=5)]) == set()  # no such clip
    assert callback_scene_indexes([hook, target, _cb({}, scenePosition=9, clipPosition=0)]) == set()  # out of range
    assert callback_scene_indexes([hook, target, _cb({}, scenePosition=True, clipPosition=0)]) == set()  # not an int


def test_callback_scene_is_not_displaced_in_the_live_check() -> None:
    scenes = [_scene(9, uid="u0"), _scene(1, uid="u1"), _cb(_scene(7, uid="u2"), targetSceneUid="u1"), _scene(2), _scene(3)]
    r = evaluate_order(SOURCE, scenes)
    assert r.displaced_scene_uids == [] and r.marked_scene_uids == ["u2"]
