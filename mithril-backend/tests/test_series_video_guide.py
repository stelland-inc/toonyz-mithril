"""Series Video Guide pure logic (#702, spec Part A) — core module tests."""

from app.core.series_video_guide import (
    build_glossary_summary,
    lint_banned_terms,
    normalize_guide_output,
    sample_episode_slices,
)
from app.prompts.series_video_guide import (
    MAX_GUIDE_MOTIFS,
    MAX_GUIDE_PROHIBITIONS,
    _build_series_guide_constraints_line,
)


# ---------------------------------------------------------------------------
# build_glossary_summary
# ---------------------------------------------------------------------------


def test_build_glossary_summary_keys_by_variant_id_not_name():
    glossary = [
        {
            "name": "Leon",
            "type": "CHARACTER",
            "role": "main",
            "variants": [
                {"id": "LEON_PRESENT", "description": "Grizzled hitman"},
                {"id": "LEON_YOUNG", "description": "Naive apprentice"},
            ],
        },
    ]
    summary = build_glossary_summary(glossary)
    assert "LEON_PRESENT: Leon (CHARACTER/main) — Grizzled hitman" in summary
    assert "LEON_YOUNG: Leon (CHARACTER/main) — Naive apprentice" in summary


def test_build_glossary_summary_handles_empty_and_malformed_input():
    assert build_glossary_summary([]) == ""
    assert build_glossary_summary(None) == ""
    # Malformed entries/variants are skipped, not raised.
    assert build_glossary_summary([{"name": "X"}, "not-a-dict", {"variants": [{"id": "", "description": "d"}]}]) == ""


# ---------------------------------------------------------------------------
# sample_episode_slices
# ---------------------------------------------------------------------------


def test_sample_episode_slices_one_slice_per_part_not_head_truncated():
    parts = [
        {"text": "A" * 2000},
        {"text": "B" * 2000},
        {"text": "C" * 2000},
    ]
    result = sample_episode_slices(parts, max_chars_per_part=800)
    # All three episodes must be represented, not just the head of episode 1.
    assert "A" * 800 in result
    assert "B" * 800 in result
    assert "C" * 800 in result
    # Truncated per-part, not the whole story.
    assert "A" * 801 not in result


def test_sample_episode_slices_accepts_pydantic_like_objects():
    class _FakePart:
        def __init__(self, text: str) -> None:
            self.text = text

    parts = [_FakePart("hello world")]
    result = sample_episode_slices(parts, max_chars_per_part=5)
    assert "hello" in result


def test_sample_episode_slices_skips_empty_parts():
    parts = [{"text": ""}, {"text": "  "}, {"text": "real content"}]
    result = sample_episode_slices(parts)
    assert "real content" in result
    assert result.count("---") == 2  # only one slice header emitted


def test_sample_episode_slices_empty_input():
    assert sample_episode_slices([]) == ""


def test_sample_episode_slices_appends_cliffhanger_when_present():
    parts = [
        {"text": "quiet opening prose", "cliffhangerSentence": "그가 방아쇠를 당겼다."},
        {"text": "classic path part, no episode split"},
    ]
    result = sample_episode_slices(parts)
    # The planner-chosen emotional peak is the register a head slice misses.
    assert "그가 방아쇠를 당겼다." in result
    # Absent cliffhanger emits no empty annotation line.
    assert result.count("[감정 정점 / 클리프행어]") == 1


def test_sample_episode_slices_reads_cliffhanger_off_pydantic_like_objects():
    class _FakePart:
        text = "prose"
        cliffhangerSentence = "peak line"

    assert "peak line" in sample_episode_slices([_FakePart()])
    assert sample_episode_slices(None) == ""


# ---------------------------------------------------------------------------
# lint_banned_terms
# ---------------------------------------------------------------------------


def test_lint_banned_terms_flags_vague_adjectives():
    text = "A breathtaking and majestic reveal, truly epic in scale."
    violations = lint_banned_terms(text)
    assert "breathtaking" in violations
    assert "majestic" in violations
    assert "epic" in violations


def test_lint_banned_terms_clean_technique_language_passes():
    text = (
        "Long, restrained holds during emotional confrontations, broken by "
        "sudden handheld urgency at moments of violence or betrayal."
    )
    assert lint_banned_terms(text) == []


def test_lint_banned_terms_stillness_exception_carve_out():
    # "static shot" alone is banned...
    assert "static shot" in lint_banned_terms("A static shot of the room.")
    # ...but the deliberate stillness idiom is exempted.
    exempted_text = "The camera holds fixed while a micro-tremor crosses her hand."
    assert "static shot" not in lint_banned_terms(exempted_text + " static shot")


def test_lint_banned_terms_empty_text():
    assert lint_banned_terms("") == []
    assert lint_banned_terms(None) == []


# ---------------------------------------------------------------------------
# normalize_guide_output
# ---------------------------------------------------------------------------


def test_normalize_guide_output_converts_character_notes_array_to_dict():
    raw = {
        "series_title": "The Regression",
        "genre": "revenge melodrama",
        "directing_philosophy": "Long static holds.",
        "world_tone": "Cold and gilded.",
        "recurring_visual_motifs": ["crowns tied to loss"],
        "character_directing_notes": [
            {"character_id": "LEON_PRESENT", "note": "Always framed off-center"},
            {"character_id": "MIRA_PRESENT", "note": "Handheld only in danger"},
        ],
        "prohibitions": ["no unmotivated slow motion"],
    }
    result = normalize_guide_output(raw, fallback_genre="general")

    assert result["seriesTitle"] == "The Regression"
    assert result["genre"] == "revenge melodrama"
    assert result["directingPhilosophy"] == "Long static holds."
    assert result["worldTone"] == "Cold and gilded."
    assert result["recurringVisualMotifs"] == ["crowns tied to loss"]
    assert result["characterDirectingNotes"] == {
        "LEON_PRESENT": "Always framed off-center",
        "MIRA_PRESENT": "Handheld only in danger",
    }
    assert result["prohibitions"] == ["no unmotivated slow motion"]


def test_normalize_guide_output_falls_back_to_genre_hint_when_missing():
    result = normalize_guide_output({}, fallback_genre="sci-fi")
    assert result["genre"] == "sci-fi"
    assert result["characterDirectingNotes"] == {}
    assert result["recurringVisualMotifs"] == []
    assert result["prohibitions"] == []


def test_normalize_guide_output_does_not_raise_on_banned_terms(caplog):
    raw = {
        "genre": "drama",
        "directing_philosophy": "A breathtaking, epic sequence.",
        "world_tone": "Majestic and stunning.",
    }
    # Must not raise — banned-term hits are logged, not fatal (observability only).
    result = normalize_guide_output(raw, fallback_genre="general")
    assert result["directingPhilosophy"] == "A breathtaking, epic sequence."


# ---------------------------------------------------------------------------
# _build_series_guide_constraints_line (consumption, A.6)
# ---------------------------------------------------------------------------


def test_constraints_line_fails_open_on_absent_or_empty_guide():
    # Fail-open is the whole contract: a series with no guide must produce a
    # byte-identical adaptation prompt to today's.
    assert _build_series_guide_constraints_line(None) == ""
    assert _build_series_guide_constraints_line({}) == ""
    assert _build_series_guide_constraints_line(
        {"seriesId": "s1", "version": 3, "directingPhilosophy": "", "prohibitions": []}
    ) == ""


def test_constraints_line_renders_all_populated_fields():
    guide = {
        "directingPhilosophy": "긴 홀드 후 핸드헬드로 전환한다.",
        "worldTone": "금박을 두른 차가운 제국.",
        "recurringVisualMotifs": ["왕관은 상실과 연결된다"],
        "characterDirectingNotes": {"LEON_PRESENT": "항상 프레임 좌측 하단"},
        "prohibitions": ["동기 없는 슬로우모션 금지"],
    }
    line = _build_series_guide_constraints_line(guide)
    assert line.startswith("\n[시리즈 연출 가이드")
    assert "긴 홀드 후 핸드헬드로 전환한다." in line
    assert "금박을 두른 차가운 제국." in line
    assert "왕관은 상실과 연결된다" in line
    assert "LEON_PRESENT: 항상 프레임 좌측 하단" in line
    assert "동기 없는 슬로우모션 금지" in line


def test_constraints_line_truncates_unbounded_lists():
    guide = {
        "recurringVisualMotifs": [f"motif{i}" for i in range(30)],
        "prohibitions": [f"ban{i}" for i in range(30)],
    }
    line = _build_series_guide_constraints_line(guide)
    # Injected into every per-scene prompt, so it must not grow without bound.
    assert f"motif{MAX_GUIDE_MOTIFS - 1}" in line
    assert f"motif{MAX_GUIDE_MOTIFS}" not in line
    assert f"ban{MAX_GUIDE_PROHIBITIONS - 1}" in line
    assert f"ban{MAX_GUIDE_PROHIBITIONS}" not in line


def test_constraints_line_omits_missing_sections():
    line = _build_series_guide_constraints_line({"worldTone": "차가운 제국."})
    assert "차가운 제국." in line
    assert "연출 철학" not in line
    assert "금지 사항" not in line
