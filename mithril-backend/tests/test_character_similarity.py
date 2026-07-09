from app.core.character_similarity import score


def test_face_term_scores_cosine_when_both_sides_have_embeddings() -> None:
    """Scorer math for the IMAGE pipeline (#532): when both the extracted crop and
    the master carry a face embedding, a back-view / renamed re-appearance resolves
    on appearance alone. NOTE: this is a unit test of score()'s cosine math with a
    synthetic extracted-side embedding — the current text pipeline does NOT produce
    one (see test_text_pipeline_extracted_character_has_no_face_term). Do not read a
    pass here as "CR-2 works end-to-end in text-to-video".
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


def test_text_pipeline_extracted_character_has_no_face_term() -> None:
    """Honest production behavior for the TEXT path: the extracted character is parsed
    from prose (real extraction schema — name/role/appearance/traits/clothing, no
    image), so even when the master has a cached faceEmbedding the face term stays
    inert and its weight-35 redistributes to the text features. This is the exact
    scenario that runs today; face-based matching is deferred to #532.
    """
    extracted = {  # mirrors _normalize_extracted_character output in character_labeling.py
        "name": "낯선인물",
        "role": "protagonist",
        "appearance": "tall young man with a scar",
        "traits": "black hair",
        "clothing": "dark coat",
    }
    master = {
        "id": "C_MINJUN",
        "name": "민준",
        "role": "protagonist",
        "faceEmbedding": [1.0, 0.0, 0.0, 0.0],  # cached on master, but nothing to compare against
        "fixedAttributes": [
            {"category": "appearance", "value": "tall young man with a scar"},
        ],
    }

    result = score(extracted, master)

    assert "face" not in result["breakdown"]
    # weight-35 redistributed → the remaining active features are scaled up past their raw weights
    assert result["breakdown"]["body"]["weight"] > 20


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
