from app.workers.handlers.character_labeling import (
    MATCH_CONFIRMATION_THRESHOLD,
    MATCH_SUGGESTION_THRESHOLD,
    _resolve_identity,
)


def test_alias_only_reference_resolves_existing_master() -> None:
    masters = [
        {
            "id": "C_ELISA_OBERN",
            "name": "엘리사 오베른",
            "aliases": ["폐하", "엘리사"],
        },
        {
            "id": "C_LEON",
            "name": "레온",
            "aliases": [],
        },
    ]

    result = _resolve_identity({"name": "폐하", "role": "protagonist"}, masters)

    assert result["matched_character"]["id"] == "C_ELISA_OBERN"
    assert result["confidence_score"] == 0.98
    assert result["needs_confirmation"] is False
    assert result["reason"] == "exact_alias_match"
    assert result["status"] in {"changed", "unchanged"}


def test_similar_names_surface_as_ambiguous() -> None:
    masters = [
        {"id": "C_ELISA_AUREL", "name": "Elisa Aurel", "aliases": []},
        {"id": "C_ELISA_OBERN", "name": "Elisa Obern", "aliases": []},
    ]

    result = _resolve_identity({"name": "Elisa", "role": "supporting"}, masters)

    assert result["status"] == "ambiguous"
    assert result["needs_confirmation"] is True
    assert result["matched_character"] is None
    assert {candidate["character_id"] for candidate in result["candidates"]} == {
        "C_ELISA_AUREL",
        "C_ELISA_OBERN",
    }


def test_outfit_change_with_new_name_resolves_on_appearance() -> None:
    masters = [
        {
            "id": "C_MINJUN",
            "name": "민준",
            "aliases": [],
            "role": "protagonist",
            "fixedAttributes": [
                {
                    "category": "appearance",
                    "value": "Tall young man, sharp jawline, scar above left eyebrow, silver eyes",
                },
                {"category": "visual_traits", "value": "short spiky black hair, undercut sides"},
            ],
        },
        {
            "id": "C_LEON",
            "name": "레온",
            "aliases": [],
            "role": "supporting",
            "fixedAttributes": [
                {"category": "appearance", "value": "Short stocky older man, round face, kind eyes"},
                {"category": "visual_traits", "value": "long grey beard, bald head"},
            ],
        },
    ]

    extracted = {
        "name": "민준_전투복",
        "role": "protagonist",
        "appearance": "Tall young man, sharp jawline, scar above left eyebrow, silver eyes",
        "traits": "short spiky black hair, undercut sides",
        "clothing": "black tactical combat suit with shoulder plating",
    }

    result = _resolve_identity(extracted, masters)

    assert result["matched_character"]["id"] == "C_MINJUN"
    assert result["confidence_score"] >= MATCH_CONFIRMATION_THRESHOLD
    assert result["reason"] == "appearance_match"
    assert result["needs_confirmation"] is False


def test_lookalikes_with_different_appearance_stay_below_reuse_band() -> None:
    masters = [
        {
            "id": "C_ARIN",
            "name": "아린",
            "aliases": [],
            "role": "supporting",
            "fixedAttributes": [
                {
                    "category": "appearance",
                    "value": "Petite young woman, freckled cheeks, bright green eyes",
                },
                {"category": "visual_traits", "value": "long straight platinum hair, blunt bangs"},
            ],
        }
    ]

    extracted = {
        "name": "다른소녀",
        "role": "minor",
        "appearance": "Tall broad-shouldered man, weathered face, dark brown eyes",
        "traits": "shaved head, thick beard",
        "clothing": "torn leather armor",
    }

    result = _resolve_identity(extracted, masters)

    assert result["status"] == "new"
    assert result["matched_character"] is None
    assert result["confidence_score"] < MATCH_SUGGESTION_THRESHOLD
