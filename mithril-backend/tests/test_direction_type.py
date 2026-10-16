import asyncio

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
    from types import SimpleNamespace

    from app.workers.handlers.story_adaptation_generation import _generate_global_context

    job = SimpleNamespace(genre_hint="battle_fantasy")
    ctx = asyncio.run(_generate_global_context("j", job, "k", ""))
    assert ctx["genre"] == "battle_fantasy"


# --- #920 step 6: pre-v1.1 template ids and RAG genre labels keep resolving -------------


@pytest.mark.parametrize(
    "genre,expected",
    [
        ("romance_fantasy", ["romance_fantasy", "romance fantasy"]),
        ("battle_fantasy", ["battle_fantasy", "fantasy"]),
        ("wuxia", ["wuxia", "martial arts"]),
        ("sci_fi", ["sci_fi", "sci-fi"]),
        ("slice_of_life", ["slice_of_life", "slice of life", "slice-of-life"]),
        ("romance", ["romance"]),
        ("Sci-Fi", ["sci-fi", "sci_fi"]),
        ("Slice of Life", ["slice of life", "slice_of_life", "slice-of-life"]),
        ("Epic Fantasy", ["epic fantasy"]),
        ("", []),
        (None, []),
    ],
)
def test_genre_lookup_keys(genre, expected):
    from app.services.datasets.direction_type import genre_lookup_keys

    assert genre_lookup_keys(genre) == expected


def test_every_alias_key_is_a_known_genre():
    from app.services.datasets.direction_type import LEGACY_GENRE_ALIASES

    assert set(LEGACY_GENRE_ALIASES) <= set(GENRE_IDS)


def test_rag_filter_matches_legacy_labels():
    from unittest.mock import patch

    from app.services.examples import _base_query

    empty = {"documents": [[]], "metadatas": [[]]}
    with (
        patch("app.services.examples.get_collection"),
        patch("app.services.examples.query", return_value=empty) as mock_query,
    ):
        _base_query("romance_fantasy", "text", "key", 3)
        _base_query("Thriller", "text", "key", 3, hook_type_en="cliffhanger")
    assert mock_query.call_args_list[0].kwargs["where"] == {
        "genre": {"$in": ["romance_fantasy", "romance fantasy"]}
    }
    assert mock_query.call_args_list[1].kwargs["where"] == {
        "$and": [{"genre": "thriller"}, {"hook_type_en": "cliffhanger"}]
    }


def test_production_template_falls_back_to_legacy_doc_id():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from app.services.firestore import JobQueueService

    template = {"genre": "sci-fi", "version": 1, "slots": []}
    docs = {"sci-fi": SimpleNamespace(exists=True, to_dict=lambda: template)}
    requested: list[str] = []

    def document(key):
        requested.append(key)
        ref = MagicMock()
        ref.get = AsyncMock(return_value=docs.get(key, SimpleNamespace(exists=False)))
        return ref

    service = JobQueueService.__new__(JobQueueService)
    service.db = MagicMock()
    service.db.collection.return_value.document.side_effect = document

    result = asyncio.run(service.get_production_template("sci_fi"))
    assert result is not None
    assert requested == ["sci_fi", "sci-fi"]


# --- #920 step 4: jobs carry the work's genre from pipeline settings ---------------------


def _service_with_pipeline(settings: dict | None, *, fail: bool = False):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, MagicMock

    from app.services.firestore import JobQueueService

    snap = SimpleNamespace(exists=settings is not None, to_dict=lambda: settings)
    pipeline_ref = MagicMock()
    pipeline_ref.get = AsyncMock(side_effect=RuntimeError("down") if fail else None, return_value=snap)
    service = JobQueueService.__new__(JobQueueService)
    service.db = MagicMock()
    service.db.collection.return_value.document.return_value.collection.return_value.document.return_value = pipeline_ref
    return service


@pytest.mark.parametrize(
    "settings,fail,fallback,expected",
    [
        ({"genreHint": "battle_fantasy"}, False, "romance", "battle_fantasy"),
        ({"genreHint": "Fantasy"}, False, "romance", "Fantasy"),
        ({"genreHint": ""}, False, "romance", "romance"),
        ({}, False, None, None),
        (None, False, "drama", "drama"),
        ({"genreHint": "action"}, True, "drama", "drama"),
    ],
)
def test_get_work_genre(settings, fail, fallback, expected):
    service = _service_with_pipeline(settings, fail=fail)
    assert asyncio.run(service.get_work_genre("p1", fallback)) == expected


# --- #921: per-scene resolution -------------------------------------------------------------
from app.services.datasets.direction_type import resolve_scene_direction_type  # noqa: E402
from app.services.datasets.scene_tags import HOOK_TYPE_LEAN, SCENE_PURPOSE_LEAN  # noqa: E402
from app.workers.handlers.story_adaptation_generation import _stamp_direction_types  # noqa: E402


def test_lean_comes_from_file_a_column():
    assert SCENE_PURPOSE_LEAN == {"awakening": "action", "battle": "action", "romance_tension": "emotional"}
    assert HOOK_TYPE_LEAN == {}


@pytest.mark.parametrize(
    "genre,purpose,expected",
    [
        # common tag keeps the work's type, in every type
        ("romance", "discovery", ("emotional", False)),
        ("action", "betrayal", ("action", False)),
        ("thriller", "danger", ("psychological", False)),
        ("comedy", "comedic_payoff", ("default", False)),
        # leaning tag inside its own type
        ("battle_fantasy", "battle", ("action", False)),
        ("romance", "romance_tension", ("emotional", False)),
        # leaning tag outside its own type -> borrowed
        ("romance_fantasy", "battle", ("action", True)),
        ("romance_fantasy", "awakening", ("action", True)),
        ("thriller", "romance_tension", ("emotional", True)),
        ("comedy", "battle", ("action", True)),
        # no purpose / unmapped or missing genre
        ("drama", None, ("emotional", False)),
        ("western", "grief", ("default", False)),
        (None, None, ("default", False)),
        (None, "battle", ("action", True)),
    ],
)
def test_resolve_scene_direction_type(genre, purpose, expected):
    assert resolve_scene_direction_type(genre, purpose, "escalation") == expected


def test_epic_sample_romance_fantasy_work():
    scenes = [
        {"scenePurpose": "discovery", "hookType": "reveal"},
        {"scenePurpose": "battle", "hookType": "climax"},
        {"scenePurpose": "romance_tension", "hookType": "escalation"},
    ]
    _stamp_direction_types(scenes, "romance_fantasy")
    assert [(s["directionType"], s["directionTypeBorrowed"]) for s in scenes] == [
        ("emotional", False),
        ("action", True),
        ("emotional", False),
    ]
