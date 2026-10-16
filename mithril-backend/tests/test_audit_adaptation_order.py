"""Tests for the pure half of the Story Adaptation order audit.

The Firestore fetch is read-only plumbing borrowed from the coverage audit. What decides
the numbers — placing scenes, the in-order run, backward jumps, cue vs. marker — is pinned
here on synthetic sources.
"""

from __future__ import annotations

from scripts.audit_adaptation_order import (
    MARKER_RE,
    SOURCE_CUE_RE,
    count_inversions,
    evaluate_order,
    longest_ordered_run,
)

# Ten distinct, unique sentences; each is long enough for the exact matcher.
SENTENCES = [
    f"문장 번호 {i}번은 다른 어떤 문장과도 겹치지 않는 고유한 내용을 담고 있다." for i in range(10)
]
FILLER = "그리고 시간이 조용히 흘러갔다. " * 4


def _source(sentences: list[str] = SENTENCES) -> str:
    return "\n".join(s + " " + FILLER for s in sentences)


def _scene(i: int | None, action: str = "keep", **extra) -> dict:
    return {
        "sourceExcerpt": SENTENCES[i] if i is not None else None,
        "adaptationAction": action,
        "hookType": extra.pop("hookType", ""),
        "clips": extra.pop("clips", [{"action": "He walks in."}]),
        **extra,
    }


def test_longest_ordered_run_and_inversions():
    assert longest_ordered_run([1, 2, 3, 4], 0) == [0, 1, 2, 3]
    assert len(longest_ordered_run([1, 5, 2, 3, 4], 0)) == 4
    assert count_inversions([1, 5, 2, 3, 4], 0) == 3
    # Within tolerance a step back is not an inversion.
    assert count_inversions([10, 8], 5) == 0
    assert longest_ordered_run([], 0) == []


def test_hook_from_ending_with_rest_in_order_is_clean():
    scenes = [_scene(9, "reorder", hookType="opening_hook")] + [_scene(i) for i in range(1, 9)]
    order = evaluate_order(_source(), scenes)
    assert order.hook_located and order.hook_moved
    assert order.hook_ratio > 0.8
    assert order.displaced == []
    assert order.inversions == 0
    assert order.backward_jumps == []
    assert order.measurable


def test_rest_not_returning_to_order_is_displaced():
    # Hook from the end, then 6 and 7 played before 2..5: cause after effect.
    seq = [9, 6, 7, 2, 3, 4, 5]
    scenes = [_scene(seq[0], "reorder")] + [_scene(i) for i in seq[1:]]
    order = evaluate_order(_source(), scenes)
    assert order.hook_moved
    assert sorted(order.displaced) == [1, 2]  # scene indexes of 6 and 7
    assert order.inversions == 8
    assert [(f, t) for f, t, _ in order.backward_jumps] == [(2, 3)]
    # Neither displaced scene was labelled reorder.
    actions = {p.index: p.action for p in order.scenes}
    assert all(actions[i] == "keep" for i in order.displaced)


def test_unlocated_scenes_are_skipped_not_counted():
    scenes = [_scene(9), _scene(1), _scene(None), _scene(2), _scene(3)]
    order = evaluate_order(_source(), scenes)
    assert order.rest_located == 3
    assert order.displaced == []
    assert order.scenes[2].start is None


def test_too_few_located_is_not_measurable():
    order = evaluate_order(_source(), [_scene(9), _scene(1), _scene(None)])
    assert not order.measurable


def test_past_cue_without_marker_is_reported():
    sentences = list(SENTENCES)
    sentences[4] = "삼 년 전 그날 밤, 그는 처음으로 검을 잡았고 손바닥에서 피가 흘렀다."
    source = _source(sentences)
    scenes = [
        _scene(9),
        _scene(1),
        {"sourceExcerpt": sentences[4], "adaptationAction": "keep",
         "conversionReason": "과거 회상 장면", "clips": [{"action": "A boy grips a sword."}]},
        _scene(5),
    ]
    order = evaluate_order(source, scenes, cue_window=0)
    assert len(order.temporal) == 1
    case = order.temporal[0]
    assert case.scene_index == 2
    assert not case.viewer_marked
    assert case.planner_marked  # marker only in conversionReason never reaches the screen


def test_viewer_marker_counts():
    sentences = list(SENTENCES)
    sentences[4] = "그는 꿈속에서 다시 그 골목을 걸었고 끝없이 이어지는 담장을 보았다."
    scenes = [
        _scene(9),
        {"sourceExcerpt": sentences[4], "adaptationAction": "keep",
         "clips": [{"action": "Dream sequence, desaturated: he walks the alley."}]},
        _scene(5),
        _scene(6),
    ]
    order = evaluate_order(_source(sentences), scenes, cue_window=0)
    assert [c.viewer_marked for c in order.temporal] == [True]


def test_cue_regex_is_strict_and_marker_regex_lenient():
    assert SOURCE_CUE_RE.search("3년 전 그 사건")
    assert SOURCE_CUE_RE.search("몇 년 전")
    assert SOURCE_CUE_RE.search("어린 시절의 기억")
    assert SOURCE_CUE_RE.search("A flashback to the war")
    assert not SOURCE_CUE_RE.search("그때 문이 열렸다")
    assert not SOURCE_CUE_RE.search("어제 그는 떠났다")
    assert MARKER_RE.search("memories surface")
    assert MARKER_RE.search("흑백 화면")
    assert not MARKER_RE.search("He opens the door.")


def test_empty_input_does_not_raise():
    order = evaluate_order("", [])
    assert not order.measurable
    assert evaluate_order("text", [{"sourceExcerpt": None}]).displaced == []


def test_moved_hook_without_rewind_marker():
    scenes = [_scene(9), _scene(1), _scene(2), _scene(3)]
    order = evaluate_order(_source(), scenes)
    assert order.hook_moved
    assert order.rewind_marked is False
    assert order.hook_reached is False  # the story never gets back to the hook's moment


def test_moved_hook_with_rewind_marker_and_payoff():
    scenes = [
        _scene(9),
        _scene(1, clips=[{"action": "Title card: THREE DAYS EARLIER. He opens the shop."}]),
        _scene(5),
        _scene(9),
    ]
    order = evaluate_order(_source(), scenes)
    assert order.rewind_marked is True
    assert order.hook_reached is True


def test_hook_not_moved_leaves_rewind_fields_unset():
    order = evaluate_order(_source(), [_scene(0), _scene(1), _scene(2)])
    assert not order.hook_moved
    assert order.rewind_marked is None and order.hook_reached is None


def test_rewind_marker_ignores_spatial_before_and_glossary_ids():
    from scripts.audit_adaptation_order import REWIND_MARKER_RE

    assert REWIND_MARKER_RE.search("THREE DAYS EARLIER")
    assert REWIND_MARKER_RE.search("사흘 전이 아니라 3일 전")
    assert REWIND_MARKER_RE.search("그 전날 밤")
    assert not REWIND_MARKER_RE.search("She stands before the cracked door.")
    assert not REWIND_MARKER_RE.search("a spark flares before it vanishes")
    scenes = [
        _scene(9),
        _scene(1, clips=[{"action": "C_SEOLYONGHO_ADULT_BEFORE stands before the gate."}]),
        _scene(2),
    ]
    assert evaluate_order(_source(), scenes).rewind_marked is False


def test_time_frame_fields_count_as_viewer_facing_markers() -> None:
    from scripts.audit_adaptation_order import has_time_marker

    assert has_time_marker({"timeFrame": "earlier"})
    assert has_time_marker({"timeFrame": "present", "timeLabel": "5개월 전"})
    assert not has_time_marker({"timeFrame": "present"})
    assert not has_time_marker({"timeFrame": None, "timeLabel": "  "})
    assert not has_time_marker({})


def test_prompt_version_filter_matches_the_job_stamp() -> None:
    from scripts.audit_adaptation_order import matches_prompt_version, prompt_stamp

    assert prompt_stamp("v15") == prompt_stamp("15") == "story_adaptation@v15"
    stamp = prompt_stamp("v15")
    assert matches_prompt_version({"promptStamps": ["story_adaptation_reasoning@v1", stamp]}, stamp)
    # The reasoning stamp alone, an older version, or a pre-#716 job never match.
    assert not matches_prompt_version({"promptStamps": ["story_adaptation_reasoning@v15"]}, stamp)
    assert not matches_prompt_version({"promptStamps": ["story_adaptation@v14"]}, stamp)
    assert not matches_prompt_version({}, stamp)


def test_audit_counts_opening_hook_labels() -> None:
    """#948: label-only, counted even when no scene can be placed."""
    scenes = [_scene(9, hookType="opening_hook"), _scene(1), _scene(2, hookType="opening_hook")]
    o = evaluate_order(_source(), scenes)
    assert o.opening_hooks == 2 and o.opening_hooks_misplaced == 1
    o = evaluate_order("", [_scene(None, hookType="opening_hook"), _scene(None)])
    assert o.opening_hooks == 1 and o.opening_hooks_misplaced == 0


def test_audit_reports_raw_and_live_displacement() -> None:
    """#947/#949: raw keeps every located scene; live leaves marked scenes out like the handler."""
    flash = _scene(7, timeFrame="flashback", sceneUid="s2")
    callback = {**_scene(8, sceneUid="s3"), "clips": [{"action": "x", "callback": {"targetSceneUid": "s1"}}]}
    bookend = {**_scene(6, sceneUid="s4"), "clips": [{"action": "x", "callback": {"targetSceneUid": "s0"}}]}
    scenes = [_scene(9, sceneUid="s0"), _scene(1, sceneUid="s1"), flash, callback, bookend, _scene(2), _scene(3), _scene(4)]
    o = evaluate_order(_source(), scenes)
    assert o.displaced == [2, 3, 4]
    assert o.marked == [2, 3]  # the bookend back to the hook is not a marker (#949 option B)
    assert o.displaced_live == [4]
