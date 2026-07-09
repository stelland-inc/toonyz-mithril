from app.core.character_similarity import score


def test_face_embedding_resolves_renamed_back_view_character() -> None:
    """CR-2 acceptance: a back-view / renamed re-appearance resolves via the
    embedding term even when name and text fields carry no usable signal.
    """
    face_embedding = [1.0, 0.0, 0.0, 0.0]

    extracted = {
        "name": "낯선인물",
        "role": "protagonist",
        "appearance": "",
        "traits": "",
        "clothing": "",
        "face_embedding": face_embedding,
    }
    master = {
        "id": "C_MINJUN",
        "name": "민준",
        "aliases": [],
        "role": "protagonist",
        "faceEmbedding": face_embedding,
    }

    result = score(extracted, master)

    assert result["score"] >= 0.90
    assert result["breakdown"]["face"]["score"] == 1.0


def test_distinct_faces_score_low_even_with_similar_text() -> None:
    extracted = {
        "name": "A",
        "appearance": "tall man",
        "traits": "",
        "clothing": "",
        "face_embedding": [1.0, 0.0, 0.0, 0.0],
    }
    master = {
        "name": "A",
        "appearance": "tall man",
        "faceEmbedding": [0.0, 1.0, 0.0, 0.0],
    }

    result = score(extracted, master)

    assert result["breakdown"]["face"]["score"] == 0.0
    assert result["score"] < 0.9


def test_missing_face_embedding_redistributes_weight() -> None:
    master = {
        "name": "민준",
        "fixedAttributes": [
            {"category": "appearance", "value": "tall young man with a scar"},
        ],
    }
    extracted = {
        "name": "someone else",
        "appearance": "tall young man with a scar",
        "traits": "",
        "clothing": "",
    }

    result = score(extracted, master)

    assert "face" not in result["breakdown"]
    assert result["breakdown"]["body"]["weight"] > 20


def test_no_signal_returns_zero() -> None:
    result = score({"name": "x"}, {"name": "y"})
    assert result == {"score": 0.0, "breakdown": {}}
