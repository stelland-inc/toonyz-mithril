"""Tests for #944 — source-order check, order retry and Gate 4 judge selection."""

import json
from pathlib import Path

import pytest

from app.core.adaptation_order import (
    callback_scene_indexes,
    evaluate_order,
    has_time_marker,
    seam_problems,
)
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


# --- #951: events pulled from another part -------------------------------------------

NEXT_PART = "\n".join(
    f"다음 화 문장 {i}번에는 이 화에서는 볼 수 없는 전혀 다른 사건이 적혀 있다." for i in range(6)
)


def _foreign(i: int, uid: str) -> dict:
    scene = _scene(None, uid=uid)
    scene["sourceExcerpt"] = f"다음 화 문장 {i}번에는 이 화에서는 볼 수 없는 전혀 다른 사건이 적혀 있다."
    return scene


def test_scene_in_own_part_is_not_out_of_part() -> None:
    scenes = [_scene(1, uid="u0"), _scene(2, uid="u1")]
    r = evaluate_order(SOURCE, scenes, other_parts={1: NEXT_PART})
    assert r.out_of_part_scene_uids == []
    assert "outOfPart" not in r.to_dict()["scenes"][0]


def test_scene_found_in_the_next_part_is_flagged_with_its_index() -> None:
    scenes = [_scene(1, uid="u0"), _foreign(4, "u1"), _scene(2, uid="u2")]
    r = evaluate_order(SOURCE, scenes, other_parts={1: NEXT_PART})
    d = r.to_dict()
    assert d["outOfPartSceneUids"] == ["u1"]
    hit = d["scenes"][1]["outOfPart"]
    assert hit["partIndex"] == 1 and 0 < hit["sourceStartRatio"] < 1
    assert d["scenes"][1]["sourceStartRatio"] is None  # still unlocated in its own part
    assert r.worth_persisting


def test_excerpt_found_nowhere_stays_unlocated() -> None:
    scene = _scene(None, uid="u1")
    scene["sourceExcerpt"] = "어느 화에도 없는 완전히 지어낸 사건에 대한 아주 긴 문장이다."
    r = evaluate_order(SOURCE, [_scene(1, uid="u0"), scene], other_parts={1: NEXT_PART})
    assert r.out_of_part_scene_uids == []
    assert r.to_dict()["scenes"][1]["sourceStartRatio"] is None


def test_split_missing_skips_the_check() -> None:
    scenes = [_scene(1, uid="u0"), _foreign(4, "u1")]
    assert evaluate_order(SOURCE, scenes, other_parts=None).out_of_part_scene_uids == []
    assert evaluate_order(SOURCE, scenes, other_parts={}).out_of_part_scene_uids == []


def test_all_foreign_part_is_still_persisted() -> None:
    r = evaluate_order(SOURCE, [_foreign(1, "u0"), _foreign(2, "u1")], other_parts={3: NEXT_PART})
    assert not r.has_located_scene and r.worth_persisting
    assert r.out_of_part_scene_uids == ["u0", "u1"]
    assert r.to_dict()["scenes"][0]["outOfPart"]["partIndex"] == 3


def _quoting(excerpt: str, uid: str) -> dict:
    scene = _scene(None, uid=uid)
    scene["sourceExcerpt"] = excerpt
    return scene


def test_one_shared_line_in_a_paraphrase_is_not_out_of_part() -> None:
    # Exact whole-excerpt only: the sentence step would match the repeated dialogue line.
    line = '"나는 절대 너를 용서하지 않을 것이다."'
    para = _quoting(f"그는 분노에 차서 문을 박차고 나갔다. {line}", "u1")
    other = {3: f"한참 뒤 그녀가 말했다. {line} 그리고 떠났다."}
    assert evaluate_order(SOURCE, [_scene(1, uid="u0"), para], other_parts=other).out_of_part_scene_uids == []


def test_quote_found_in_two_parts_or_twice_in_one_is_not_reported() -> None:
    line = "그날 밤 그는 아무에게도 말하지 않고 성문을 빠져나갔다."
    scenes = [_scene(1, uid="u0"), _quoting(line, "u1")]
    assert evaluate_order(SOURCE, scenes, other_parts={1: f"앞 {line}", 2: f"{line} 끝"}).out_of_part_scene_uids == []
    assert evaluate_order(SOURCE, scenes, other_parts={1: f"{line} 그리고 {line}"}).out_of_part_scene_uids == []
    assert evaluate_order(SOURCE, scenes, other_parts={2: f"{line} 끝"}).to_dict()["scenes"][1]["outOfPart"]["partIndex"] == 2


def test_short_excerpt_is_never_traced_to_another_part() -> None:
    scenes = [_scene(1, uid="u0"), _quoting("그래.", "u1")]
    assert evaluate_order(SOURCE, scenes, other_parts={1: "그래. 다른 이야기."}).out_of_part_scene_uids == []


# --- #951: loading the other parts in the handler ------------------------------------


class _Job:
    def __init__(self, part_index: int | None) -> None:
        self.project_id, self.part_index = "p1", part_index


def _splits(monkeypatch: pytest.MonkeyPatch, doc: dict | None, s3: object = None) -> list[str]:
    downloaded: list[str] = []

    class _Service:
        async def get_story_splits(self, project_id: str) -> dict | None:
            return doc

    async def _download(key: str, **_: object) -> object:
        downloaded.append(key)
        if isinstance(s3, Exception):
            raise s3
        return s3

    monkeypatch.setattr("app.services.firestore.get_story_splits_service", lambda: _Service())
    monkeypatch.setattr("app.services.s3.download_json_object", _download)
    return downloaded


@pytest.mark.asyncio
async def test_load_other_parts_leaves_out_the_own_part(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers.handlers.story_adaptation_generation import _load_other_parts

    _splits(monkeypatch, {"parts": [{"text": "a"}, {"text": "b"}, {"text": "c"}]})
    assert await _load_other_parts("j", _Job(1)) == {0: "a", 2: "c"}
    assert await _load_other_parts("j", _Job(None)) == {1: "b", 2: "c"}  # unset = part 0


@pytest.mark.asyncio
async def test_load_other_parts_falls_back_to_the_s3_result(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers.handlers.story_adaptation_generation import _load_other_parts

    downloaded = _splits(monkeypatch, {"resultKey": "splits/p1.json"}, [{"text": "a"}, {"text": "b"}])
    assert await _load_other_parts("j", _Job(0)) == {1: "b"}
    assert downloaded == ["splits/p1.json"]


@pytest.mark.asyncio
async def test_load_other_parts_fails_open(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers.handlers.story_adaptation_generation import _load_other_parts

    _splits(monkeypatch, None)
    assert await _load_other_parts("j", _Job(0)) is None
    _splits(monkeypatch, {"resultKey": "k"}, RuntimeError("s3 down"))
    assert await _load_other_parts("j", _Job(0)) is None


@pytest.mark.asyncio
async def test_split_is_not_loaded_when_every_scene_is_in_its_own_part(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.workers.handlers import story_adaptation_generation as handler

    calls: list[str] = []

    async def _load(job_id: str, job: object) -> dict[int, str]:
        calls.append(job_id)
        return {1: NEXT_PART}

    monkeypatch.setattr(handler, "_load_other_parts", _load)
    located = [_scene(1, uid="u0"), _scene(2, uid="u1")]
    report = evaluate_order(SOURCE, located)
    await handler._add_out_of_part("j", _Job(0), located, report)
    assert calls == []

    mixed = [_scene(1, uid="u0"), _foreign(4, "u1"), _scene(2, uid="u2")]
    report = evaluate_order(SOURCE, mixed)
    await handler._add_out_of_part("j", _Job(0), mixed, report)
    assert calls == ["j"] and report.out_of_part_scene_uids == ["u1"]


def _cov(*gaps: tuple[float, float], status: str = "partial") -> dict:
    return {"status": status if gaps else "full", "gaps": [{"startRatio": a, "endRatio": b} for a, b in gaps]}


def test_seam_clean() -> None:
    assert seam_problems({0: {"coverage": _cov()}, 1: {"coverage": _cov()}}) == []


def test_seam_tail_gap_of_n() -> None:
    [s] = seam_problems({0: {"coverage": _cov((0.8, 1.0))}, 1: {"coverage": _cov()}})
    assert (s["from"], s["to"]) == (0, 1)
    assert s["skipped_tail"] == pytest.approx(0.2) and s["skipped_head"] == 0 and s["overlap"] == 0


def test_seam_head_gap_of_next() -> None:
    [s] = seam_problems({0: {"coverage": _cov()}, 1: {"coverage": _cov((0.0, 0.3))}})
    assert s["skipped_head"] == pytest.approx(0.3)


def test_seam_ignores_middle_gap() -> None:
    assert seam_problems({0: {"coverage": _cov((0.4, 0.6))}, 1: {"coverage": _cov()}}) == []


def test_seam_overlap_counts_adjacent_quotes_only() -> None:
    parts = {0: {"coverage": _cov(), "out_of_part": [1]}, 1: {"coverage": _cov(), "out_of_part": [0, 3]}}
    [s] = seam_problems(parts)
    assert s["overlap"] == 2


def test_seam_needs_consecutive_parts_and_marks_unverified() -> None:
    assert seam_problems({0: {"coverage": _cov((0.8, 1.0))}, 2: {"coverage": _cov()}}) == []
    [s] = seam_problems({0: {"coverage": None, "out_of_part": [1]}, 1: {"coverage": _cov()}})
    assert s["unverified"] is True and s["overlap"] == 1
