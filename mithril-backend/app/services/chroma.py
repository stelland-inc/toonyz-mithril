"""Chroma vector DB service with Gemini embeddings."""

import logging
from typing import Any

import chromadb
from chromadb import Collection
from chromadb.api.types import Documents, Embeddings
from chromadb.utils.embedding_functions import EmbeddingFunction
from google import genai

from app.config import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_client: chromadb.ClientAPI | None = None


class GeminiEmbeddingFunction(EmbeddingFunction):
    """Chroma-compatible embedding function backed by Gemini gemini-embedding-2."""

    def __init__(self, api_key: str) -> None:
        self._client = genai.Client(api_key=api_key)

    def __call__(self, input: Documents) -> Embeddings:
        result = self._client.models.embed_content(
            model="gemini-embedding-2",
            contents=input,
        )
        return [e.values for e in result.embeddings]


def get_client() -> chromadb.ClientAPI:
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=settings.chroma_persist_path)
        logger.info("Chroma client initialized at %s", settings.chroma_persist_path)
    return _client


def get_collection(name: str, api_key: str | None = None) -> Collection:
    """Get or create a named collection. Pass api_key to enable Gemini embeddings."""
    ef = GeminiEmbeddingFunction(api_key or settings.gemini_api_key) if (api_key or settings.gemini_api_key) else None
    return get_client().get_or_create_collection(
        name=name,
        embedding_function=ef,
        metadata={"hnsw:space": "cosine"},
    )


def upsert(collection: Collection, ids: list[str], documents: list[str], metadatas: list[dict[str, Any]]) -> None:
    """Upsert documents into a collection."""
    collection.upsert(ids=ids, documents=documents, metadatas=metadatas)


def query(collection: Collection, text: str, n_results: int = 5, where: dict | None = None) -> dict[str, Any]:
    """Query a collection by semantic similarity."""
    kwargs: dict[str, Any] = {"query_texts": [text], "n_results": n_results}
    if where:
        kwargs["where"] = where
    return collection.query(**kwargs)
