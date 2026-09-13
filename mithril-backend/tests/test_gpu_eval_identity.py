"""Tests for the "identity" evaluator registered in gpu_eval_generation.py (#871, WP4).

Covers dispatch/pairing/verdict logic only — `local_embeddings.embed_faces_from_url` is
monkeypatched, since no local model is wired until #875 lands (see test_local_embeddings.py
for that module's own fail-open contract).
"""

import anyio

from app.workers.handlers.gpu_eval_generation import (
    EVALUATOR_QUEUE,
    EVALUATORS,
    resolve_queue_residency,
)

SAME = [1.0, 0.0]
OTHER = [0.0, 1.0]


def _shot(clip_uid: str, characters: list[str], scene_uid: str = "scene-1") -> dict:
    return {"clip_uid": clip_uid, "scene_uid": scene_uid, "characters": characters}


def _patch_embeddings(monkeypatch, by_url: dict[str, dict[str, list[float] | None]]):
    """Stand in for the per-character seam: url -> {casefolded name: embedding}."""

    async def _embed_faces(url, characters):
        resolved = by_url[url]
        return {name.casefold(): resolved.get(name.casefold()) for name in characters}

    monkeypatch.setattr(
        "app.services.local_embeddings.embed_faces_from_url", _embed_faces
    )


def test_identity_is_registered_at_light_residency() -> None:
    assert "identity" in EVALUATORS
    assert resolve_queue_residency("identity") == "light"
    assert EVALUATOR_QUEUE["identity"] == "light"


def test_no_frames_at_all_is_not_applicable() -> None:
    payload = {
        "shots": [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])],
        "frames": {},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "not_applicable"


def test_no_shared_characters_is_not_applicable(monkeypatch) -> None:
    _patch_embeddings(
        monkeypatch,
        {
            "https://cdn.example/1.png": {"elena": SAME},
            "https://cdn.example/2.png": {"marcus": SAME},
        },
    )
    payload = {
        "shots": [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Marcus"])],
        "frames": {"clip-1": "https://cdn.example/1.png", "clip-2": "https://cdn.example/2.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "not_applicable"


def test_matching_faces_across_shots_pass(monkeypatch) -> None:
    _patch_embeddings(
        monkeypatch,
        {
            "https://cdn.example/1.png": {"elena": SAME},
            "https://cdn.example/2.png": {"elena": SAME},
        },
    )
    payload = {
        "shots": [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])],
        "frames": {"clip-1": "https://cdn.example/1.png", "clip-2": "https://cdn.example/2.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "pass"
    assert result["details"]["pairs"][0]["character"] == "Elena"


def test_a_dissimilar_face_across_shots_fails(monkeypatch) -> None:
    _patch_embeddings(
        monkeypatch,
        {
            "https://cdn.example/1.png": {"elena": SAME},
            "https://cdn.example/2.png": {"elena": OTHER},
        },
    )
    payload = {
        "shots": [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])],
        "frames": {"clip-1": "https://cdn.example/1.png", "clip-2": "https://cdn.example/2.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "fail"
    assert "below threshold" in result["reason"]


def test_one_broken_character_does_not_count_as_two(monkeypatch) -> None:
    """The count in the reason string is what #870 divides by, so it must be one entry
    per character actually compared — not one per name in a shared frame."""
    _patch_embeddings(
        monkeypatch,
        {
            "https://cdn.example/1.png": {"elena": SAME, "marcus": SAME},
            "https://cdn.example/2.png": {"elena": SAME, "marcus": OTHER},
        },
    )
    payload = {
        "shots": [
            _shot("clip-1", ["Elena", "Marcus"]),
            _shot("clip-2", ["Elena", "Marcus"]),
        ],
        "frames": {"clip-1": "https://cdn.example/1.png", "clip-2": "https://cdn.example/2.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "fail"
    assert "1 of 2 character-pair(s) below threshold" in result["reason"]
    assert {pair["character"]: pair["score"] for pair in result["details"]["pairs"]} == {
        "Elena": 1.0,
        "Marcus": 0.0,
    }


def test_a_scene_cut_between_the_shots_is_not_applicable(monkeypatch) -> None:
    _patch_embeddings(
        monkeypatch,
        {
            "https://cdn.example/1.png": {"elena": SAME},
            "https://cdn.example/2.png": {"elena": OTHER},
        },
    )
    payload = {
        "shots": [
            _shot("clip-1", ["Elena"], scene_uid="scene-1"),
            _shot("clip-2", ["Elena"], scene_uid="scene-2"),
        ],
        "frames": {"clip-1": "https://cdn.example/1.png", "clip-2": "https://cdn.example/2.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "not_applicable"


def test_a_clip_missing_from_the_frames_map_resolves_to_no_embedding(monkeypatch) -> None:
    calls = []

    async def _embed_faces(url, characters):
        calls.append(url)
        return {name.casefold(): SAME for name in characters}

    monkeypatch.setattr(
        "app.services.local_embeddings.embed_faces_from_url", _embed_faces
    )
    payload = {
        "shots": [_shot("clip-1", ["Elena"]), _shot("clip-2", ["Elena"])],
        "frames": {"clip-1": "https://cdn.example/1.png"},
    }

    result = anyio.run(EVALUATORS["identity"], payload)

    assert result["verdict"] == "not_applicable"
    assert calls == ["https://cdn.example/1.png"]
