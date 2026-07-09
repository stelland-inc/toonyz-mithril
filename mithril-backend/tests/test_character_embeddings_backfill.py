from unittest.mock import AsyncMock

import pytest

from app.workers.handlers import character_labeling as cl


class _FakeDocRef:
    def __init__(self) -> None:
        self.update = AsyncMock()


class _FakeCollection:
    def __init__(self) -> None:
        self.docs: dict[str, _FakeDocRef] = {}

    def document(self, doc_id: str) -> _FakeDocRef:
        return self.docs.setdefault(doc_id, _FakeDocRef())


@pytest.mark.asyncio
async def test_backfill_computes_and_persists_missing_embedding(monkeypatch) -> None:
    embedding = [0.1, 0.2, 0.3]
    mock_embed = AsyncMock(return_value=embedding)
    monkeypatch.setattr(cl, "embed_character_image_from_url", mock_embed)

    collection = _FakeCollection()
    characters = [
        {"__doc_id": "C_A", "referenceImagePath": "https://cdn/a.png"},
        {"__doc_id": "C_B", "referenceImagePath": None},
        {"__doc_id": "C_C", "referenceImagePath": "https://cdn/c.png", "faceEmbedding": [0.9]},
    ]

    await cl._backfill_face_embeddings(collection, characters, "api-key")

    assert characters[0]["faceEmbedding"] == embedding
    collection.document("C_A").update.assert_awaited_once_with({"faceEmbedding": embedding})
    assert "faceEmbedding" not in characters[1]
    assert "C_B" not in collection.docs
    assert characters[2]["faceEmbedding"] == [0.9]
    assert "C_C" not in collection.docs
    mock_embed.assert_awaited_once_with("https://cdn/a.png", "api-key")


@pytest.mark.asyncio
async def test_backfill_noop_without_api_key(monkeypatch) -> None:
    mock_embed = AsyncMock()
    monkeypatch.setattr(cl, "embed_character_image_from_url", mock_embed)

    collection = _FakeCollection()
    characters = [{"__doc_id": "C_A", "referenceImagePath": "https://cdn/a.png"}]

    await cl._backfill_face_embeddings(collection, characters, "")

    mock_embed.assert_not_awaited()
    assert "faceEmbedding" not in characters[0]


@pytest.mark.asyncio
async def test_backfill_swallows_embedding_failure(monkeypatch) -> None:
    mock_embed = AsyncMock(return_value=None)
    monkeypatch.setattr(cl, "embed_character_image_from_url", mock_embed)

    collection = _FakeCollection()
    characters = [{"__doc_id": "C_A", "referenceImagePath": "https://cdn/a.png"}]

    await cl._backfill_face_embeddings(collection, characters, "api-key")

    assert "faceEmbedding" not in characters[0]
    assert "C_A" not in collection.docs
