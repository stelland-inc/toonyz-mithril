"""Tests for the pure source-coverage check (#907, epic #906)."""

import pytest

from app.core import story_adaptation_coverage as coverage
from app.core.story_adaptation_coverage import evaluate_source_coverage
from app.prompts.story_adaptation import build_gap_feedback

N_EPISODES = 10


@pytest.fixture(autouse=True)
def _mechanics_thresholds(monkeypatch):
    """The detection tests use a 10-episode source where a missing episode is ~10% of it, so
    they pin the pre-#908 thresholds. The calibrated defaults are covered at the bottom."""
    monkeypatch.setattr(coverage, "HEAD_MAX_RATIO", 0.15)
    monkeypatch.setattr(coverage, "TAIL_MAX_RATIO", 0.15)
    monkeypatch.setattr(coverage, "INTERNAL_GAP_MAX_RATIO", 0.25)


def _ko_episode(n: int) -> str:
    return (
        f"{n}화 시작. 주인공은 {n}번째 아침에 낯선 편지를 받았다. "
        f"편지에는 {n}번 항구에서 만나자는 말만 적혀 있었다. "
        f"그는 {n}시간 동안 고민하다가 결국 길을 나섰다. "
        f"항구에는 {n}척의 배가 정박해 있었고 안개가 짙게 깔려 있었다. "
        f"{n}화 끝, 그는 돌아오지 않았다."
    )


def _ko_source() -> str:
    return "\n\n".join(_ko_episode(n) for n in range(1, N_EPISODES + 1))


def _en_episode(n: int) -> str:
    return (
        f"Chapter {n} begins here. On morning number {n} the courier delivered a strange letter. "
        f"The letter only asked to meet at pier number {n} before the tide came in. "
        f"He hesitated for {n} long hours and then finally walked out the door. "
        f"The harbor held {n} ships anchored under a thick and silent fog. "
        f"Chapter {n} ends, and he never returned."
    )


def _en_source() -> str:
    return "\n\n".join(_en_episode(n) for n in range(1, N_EPISODES + 1))


def _scene(excerpt: str) -> dict:
    return {"sourceExcerpt": excerpt}


def _ko_excerpt(n: int) -> str:
    return (
        f"주인공은 {n}번째 아침에 낯선 편지를 받았다. "
        f"편지에는 {n}번 항구에서 만나자는 말만 적혀 있었다."
    )


def _ko_last_sentence(n: int) -> str:
    return f"{n}화 끝, 그는 돌아오지 않았다."


def test_episodes_one_to_eight_covered_gives_partial_tail_gap():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 9)]
    scenes[-1] = _scene(_ko_last_sentence(8))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert len(report.gaps) == 1
    gap = report.gaps[0]
    assert gap.end_char == len(source)
    assert 0.18 <= gap.end_ratio - gap.start_ratio <= 0.22
    assert gap.preview.startswith("9화")
    assert report.located_scene_count == 8
    assert report.unlocated_scene_count == 0
    assert 0.78 <= report.covered_ratio <= 0.82


def test_full_coverage_with_reordered_opening_hook():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, N_EPISODES + 1)]
    scenes[-1] = _scene(_ko_last_sentence(N_EPISODES))
    # Opening hook lifted from the middle of the story and placed first.
    scenes.insert(0, scenes.pop(5))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "full"
    assert report.gaps == []
    assert report.covered_ratio == 1.0


def test_excerpt_with_changed_whitespace_and_punctuation_still_locates():
    source = _ko_source()
    scenes = [
        _scene("“주인공은   3번째\n아침에 낯선 편지를 받았다” 편지에는 3번 항구에서 만나자는 말만 적혀 있었다"),
        _scene(_ko_excerpt(8)),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.located_scene_count == 2
    assert report.unlocated_scene_count == 0


def test_sentence_fallback_when_only_one_sentence_matches():
    source = _ko_source()
    scenes = [
        _scene(f"{_ko_excerpt(2)} 하지만 원작에는 없는 문장이 끝에 붙어 있다."),
        _scene(_ko_excerpt(5)),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.located_scene_count == 2


_UNIQUE_PASSAGE = (
    "Mara buried the brass key beneath the third olive tree behind the ruined chapel, "
    "then walked back to the village without once looking over her shoulder."
)


def test_fuzzy_fallback_tolerates_small_edits():
    # The templated chapters are near-duplicates of each other, so the fuzzy case uses a
    # passage that occurs once.
    source = _en_source() + "\n\n" + _UNIQUE_PASSAGE
    scenes = [
        _scene(
            "Mara hid the brass key beneath the third olive tree behind the ruined chapel, "
            "then walked back to the village without ever looking over her shoulder."
        ),
        _scene("On morning number 4 the courier delivered a strange letter."),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.located_scene_count == 2


def test_fuzzy_edit_of_templated_chapter_is_ambiguous():
    # Chapters differ only by their number, so an edited quote fits several of them
    # nearly equally: it must not be placed.
    source = _en_source()
    scenes = [
        _scene("On morning number 4 the courier handed over a strange letter to him."),
        _scene("On morning number 7 the courier delivered a strange letter."),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.unlocated_scene_count == 1


def test_paraphrased_excerpts_are_unverified_not_partial():
    source = _ko_source()
    scenes = [
        _scene("한 남자가 수상한 초대장을 받고 바닷가로 향하는 이야기"),
        _scene("안개 속에서 그의 행방이 묘연해진다"),
        _scene("결국 아무도 그를 다시 보지 못했다"),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "unverified"
    assert report.located_scene_count == 0
    assert report.unlocated_scene_count == 3
    assert build_gap_feedback(report) == ""


def test_single_located_scene_is_unverified():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(1)), _scene("전혀 다른 의역 문장입니다 정말로")]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "unverified"


def test_mostly_unlocated_scenes_are_unverified_even_with_apparent_gap():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(1)), _scene(_ko_excerpt(2))] + [
        _scene(f"의역된 설명 {i}번째 장면 요약입니다") for i in range(4)
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "unverified"
    assert report.unlocated_scene_count == 4


def test_empty_inputs_do_not_raise():
    assert evaluate_source_coverage("", []).status == "unverified"
    assert evaluate_source_coverage("본문이 있다", []).status == "unverified"
    assert evaluate_source_coverage("", [_scene("무언가")]).status == "unverified"
    assert evaluate_source_coverage("   \n", [_scene("무언가")]).status == "unverified"
    assert evaluate_source_coverage(None, None).status == "unverified"  # type: ignore[arg-type]


def test_malformed_scenes_do_not_raise():
    source = _ko_source()
    scenes = [{}, {"sourceExcerpt": None}, {"sourceExcerpt": 42}, "x", None]  # type: ignore[list-item]

    report = evaluate_source_coverage(source, scenes)  # type: ignore[arg-type]

    assert report.status == "unverified"


def test_english_source_partial_head_gap():
    source = _en_source()
    scenes = [
        _scene(f"On morning number {n} the courier delivered a strange letter. "
               f"The letter only asked to meet at pier number {n} before the tide came in.")
        for n in range(4, N_EPISODES + 1)
    ]
    scenes[-1] = _scene(f"Chapter {N_EPISODES} ends, and he never returned.")

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert len(report.gaps) == 1
    gap = report.gaps[0]
    assert gap.start_char == 0
    assert gap.preview.startswith("Chapter 1 begins")


def test_internal_gap_detected():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in (1, 2, 3, 9, 10)]
    scenes[-1] = _scene(_ko_last_sentence(10))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert len(report.gaps) == 1
    assert 0 < report.gaps[0].start_char < report.gaps[0].end_char < len(source)


def test_small_internal_gap_not_flagged():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in (1, 2, 4, 5, 6, 7, 8, 9, 10)]
    scenes[-1] = _scene(_ko_last_sentence(10))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "full"


def test_snake_case_raw_scenes_accepted():
    source = _ko_source()
    scenes = [{"source_excerpt": _ko_excerpt(n)} for n in range(1, N_EPISODES + 1)]
    scenes[-1] = {"source_excerpt": _ko_last_sentence(N_EPISODES)}

    assert evaluate_source_coverage(source, scenes).status == "full"


def test_report_to_dict_shape():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 9)]
    scenes[-1] = _scene(_ko_last_sentence(8))

    data = evaluate_source_coverage(source, scenes).to_dict()

    assert set(data) == {"status", "coveredRatio", "gaps", "unlocatedSceneCount", "locatedSceneCount"}
    assert set(data["gaps"][0]) == {"startRatio", "endRatio", "startChar", "endChar", "preview"}


def test_stitched_excerpt_from_distant_sentences_does_not_mask_gap():
    # Episodes 3-9 have no scene. One scene stitches an ep1 sentence to an ep10 sentence;
    # it must cover those two points only, not everything between them.
    source = _ko_source()
    scenes = [
        _scene(_ko_excerpt(1)),
        _scene(_ko_excerpt(2)),
        _scene(
            "주인공은 1번째 아침에 낯선 편지를 받았다. "
            "항구에는 10척의 배가 정박해 있었고 안개가 짙게 깔려 있었다."
        ),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert report.located_scene_count == 3
    assert len(report.gaps) == 1
    gap = report.gaps[0]
    assert gap.preview.startswith("2번 항구") or gap.preview.startswith("그는 2시간")
    assert gap.end_ratio > 0.85


def _with_refrain(source: str, after_episodes: tuple[int, ...], refrain: str) -> str:
    for n in after_episodes:
        source = source.replace(_ko_last_sentence(n), f"{_ko_last_sentence(n)} {refrain}")
    return source


def test_repeated_quote_is_not_placed_at_first_occurrence():
    # Eps 1-8 covered; the final scene quotes a refrain that appears in ep2 AND ep10.
    # Placing it at ep2 would invent a 27% tail gap — it must be left unplaced instead.
    refrain = "그날 밤 바다는 끝내 아무런 대답도 하지 않았다."
    source = _with_refrain(_ko_source(), (2, 10), refrain)
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 9)] + [_scene(refrain)]

    report = evaluate_source_coverage(source, scenes)

    assert report.unlocated_scene_count == 1
    assert report.located_scene_count == 8
    # The tail gap that remains is the real one (from the end of the ep8 scene; eps 9-10
    # have no placeable scene), not one starting back at ep2.
    assert len(report.gaps) == 1
    assert report.gaps[0].start_ratio > 0.7
    assert report.gaps[0].preview.startswith("그는 8시간")


def test_repeated_sentence_skipped_but_unique_sentence_still_places_scene():
    refrain = "그날 밤 바다는 끝내 아무런 대답도 하지 않았다."
    source = _with_refrain(_ko_source(), (2, 10), refrain)
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 10)] + [
        _scene(f"항구에는 10척의 배가 정박해 있었고 안개가 짙게 깔려 있었다. 지어낸 문장. {refrain}")
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "full"
    assert report.unlocated_scene_count == 0


def test_repeated_passage_is_not_fuzzy_matched():
    refrain = "The sea gave no answer that night, and the lighthouse stayed dark until dawn."
    source = _en_source().replace(
        "Chapter 2 ends, and he never returned.",
        f"Chapter 2 ends, and he never returned. {refrain}",
    ) + f"\n\n{refrain}"
    # Near-copy of the refrain (small edits) so only the fuzzy step can match it.
    near = "The sea gave no answer that night and the lighthouse remained dark until dawn."
    scenes = [_scene(near), _scene("On morning number 1 the courier delivered a strange letter.")]

    report = evaluate_source_coverage(source, scenes)

    assert report.unlocated_scene_count == 1


def test_decomposed_hangul_source_still_locates():
    import unicodedata

    source = unicodedata.normalize("NFD", _ko_source())
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, N_EPISODES + 1)]
    scenes[-1] = _scene(_ko_last_sentence(N_EPISODES))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "full"
    assert report.located_scene_count == N_EPISODES


def test_full_width_digits_in_excerpt_match_exactly():
    source = _ko_source()
    scenes = [
        _scene("주인공은 ３번째 아침에 낯선 편지를 받았다. 편지에는 ３번 항구에서 만나자는 말만 적혀 있었다."),
        _scene(_ko_excerpt(8)),
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.located_scene_count == 2


def test_unverified_report_carries_no_gaps_or_ratio():
    # Two located scenes in ep1-2 (a 'gap' would exist) but four unlocated: unverified.
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(1)), _scene(_ko_excerpt(2))] + [
        _scene(f"의역된 설명 {i}번째 장면 요약입니다") for i in range(4)
    ]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "unverified"
    assert report.gaps == []
    assert report.covered_ratio == 0.0
    assert report.located_scene_count == 2
    assert report.to_dict()["gaps"] == []


def test_gap_feedback_names_gap_preview_for_partial_only():
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 9)]
    scenes[-1] = _scene(_ko_last_sentence(8))
    report = evaluate_source_coverage(source, scenes)

    feedback = build_gap_feedback(report)

    assert report.gaps[0].preview in feedback
    assert "[재각색 피드백]" in feedback

    full = evaluate_source_coverage(source, [_scene(_ko_excerpt(n)) for n in range(1, 11)])
    assert build_gap_feedback(full) == ""


def test_calibrated_defaults_ignore_internal_gaps(monkeypatch):
    """#908: a 3-6 scene adaptation of a long source always has wide internal gaps."""
    monkeypatch.undo()
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in (1, 2, 3, 9, 10)]
    scenes[-1] = _scene(_ko_last_sentence(10))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "full"
    assert report.gaps == []


def test_calibrated_defaults_flag_dropped_tail(monkeypatch):
    """#908: the #906 case (episodes 6-10 left out, ~50% tail) is still flagged."""
    monkeypatch.undo()
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 6)]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert len(report.gaps) == 1
    assert report.gaps[0].end_char == len(source)


def test_calibrated_defaults_flag_episodes_nine_and_ten_dropped(monkeypatch):
    """#908: the original #906 report (~20% tail) must stay flagged: tail limit is 0.15."""
    monkeypatch.undo()
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, 9)]

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert report.gaps[0].end_char == len(source)
    assert report.gaps[0].start_ratio > 0.7


def test_calibrated_defaults_flag_dropped_opening_episodes(monkeypatch):
    """#908: episodes 1-2 left out (~20% head) is a real drop, not front matter."""
    monkeypatch.undo()
    source = _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(3, 11)]
    scenes[-1] = _scene(_ko_last_sentence(10))

    report = evaluate_source_coverage(source, scenes)

    assert report.status == "partial"
    assert len(report.gaps) == 1
    assert report.gaps[0].start_char == 0
    assert report.gaps[0].preview.startswith("1화")


def test_calibrated_defaults_tolerate_short_title_head(monkeypatch):
    """#908: a title/header line before the first scene is far under the head limit."""
    monkeypatch.undo()
    source = "### FILE: novel_001.epub ###\nTitle: 테스트 소설\n\n" + _ko_source()
    scenes = [_scene(_ko_excerpt(n)) for n in range(1, N_EPISODES + 1)]
    scenes[-1] = _scene(_ko_last_sentence(N_EPISODES))

    assert evaluate_source_coverage(source, scenes).status == "full"
