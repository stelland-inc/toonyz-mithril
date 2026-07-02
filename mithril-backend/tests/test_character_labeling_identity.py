from app.workers.handlers.character_labeling import _resolve_identity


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
