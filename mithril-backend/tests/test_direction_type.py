import pytest

from app.services.datasets.direction_type import (
    DIRECTION_TYPES,
    GENRE_IDS,
    GENRE_TO_DIRECTION_TYPE,
    get_direction_rules,
    normalize_genre_id,
    resolve_direction_type,
)


def test_four_types_and_seventeen_genres():
    assert set(DIRECTION_TYPES) == {"emotional", "action", "psychological", "default"}
    assert len(GENRE_IDS) == 17


def test_genre_belongs_to_exactly_one_type():
    total = sum(len(t["genres"]) for t in DIRECTION_TYPES.values())
    assert total == len(GENRE_TO_DIRECTION_TYPE)


@pytest.mark.parametrize(
    "genre,expected",
    [
        ("romance", "emotional"),
        ("romance_fantasy", "emotional"),
        ("modern_romance", "emotional"),
        ("drama", "emotional"),
        ("action", "action"),
        ("battle_fantasy", "action"),
        ("thriller", "psychological"),
        ("mystery", "psychological"),
        ("horror", "default"),
        ("comedy", "default"),
        ("wuxia", "default"),
        ("isekai", "default"),
        ("bl", "default"),
        ("gl", "default"),
        ("school", "default"),
    ],
)
def test_resolve(genre, expected):
    assert resolve_direction_type(genre) == expected


@pytest.mark.parametrize("genre", [None, "", "  ", "fantasy", "western", "자유입력"])
def test_unmapped_or_missing_resolves_default(genre):
    assert resolve_direction_type(genre) == "default"


def test_legacy_spellings_normalize():
    assert normalize_genre_id("Sci-Fi") == "sci_fi"
    assert resolve_direction_type("Slice of Life") == "default"
    assert resolve_direction_type("Thriller") == "psychological"


def test_every_type_bans_shake_and_flicker():
    for name, t in DIRECTION_TYPES.items():
        rules = " ".join(t["avoid_rules"])
        assert "handheld shake" in rules, name
        assert "flicker" in rules or "깜빡" in rules, name


def test_default_no_longer_allows_shake_when_source_needs_it():
    text = " ".join(get_direction_rules("comedy")["visual_storytelling_rules"])
    assert "원작 상황에 필요할 때만" not in text


def test_global_context_no_longer_infers_genre():
    from app.prompts.story_adaptation import GLOBAL_CONTEXT_SCHEMA, _build_global_context_prompt

    assert "genre" not in GLOBAL_CONTEXT_SCHEMA["properties"]
    assert "genre" not in GLOBAL_CONTEXT_SCHEMA["required"]
    assert "genre:" not in _build_global_context_prompt("본문")


def test_global_context_genre_is_the_work_genre():
    import asyncio
    from types import SimpleNamespace

    from app.workers.handlers.story_adaptation_generation import _generate_global_context

    job = SimpleNamespace(genre_hint="battle_fantasy")
    ctx = asyncio.run(_generate_global_context("j", job, "k", ""))
    assert ctx["genre"] == "battle_fantasy"
