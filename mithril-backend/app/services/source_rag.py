"""RLM PoC P2-2: the RAG baseline's retrieval (arm C). The control arm: simple, and not tuned (D3).

Defaults: a chunk is consecutive paragraphs of one episode, up to ``CHUNK_CHARS`` characters, never splitting a
paragraph, no overlap; ``gemini-embedding-2``; cosine; the ``TOP_K`` best chunks for the question.

Only episodes up to the cutoff are chunked and embedded (T10). Nothing is stored, so there is no index to reset.
Chroma and its embedding function are not used: ``google-genai`` merges a list of strings into ONE embedding for this
model, so every text goes as its own ``Content``.
"""

from __future__ import annotations

import math
from typing import Any

from google import genai
from google.genai import types

EMBEDDING_MODEL = "gemini-embedding-2"
CHUNK_CHARS = 800
TOP_K = 8
_BATCH = 100  # texts per embed request
# The model takes no task_type; the task goes in the text.
_QUERY = "task: question answering | query: {}"
_DOCUMENT = "title: none | text: {}"


def chunk(source: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``[{episode, paragraphs: [{id, text}]}]`` in story order, the shape of ``source`` itself."""
    chunks: list[dict[str, Any]] = []
    for episode in source:
        size = CHUNK_CHARS  # a new episode starts a new chunk
        for paragraph in episode["paragraphs"]:
            if size + len(paragraph["text"]) > CHUNK_CHARS:
                chunks.append({"episode": episode["episode"], "paragraphs": []})
                size = 0
            chunks[-1]["paragraphs"].append(paragraph)
            size += len(paragraph["text"])
    return chunks


def _embed(client: Any, texts: list[str]) -> list[list[float]]:
    out: list[list[float]] = []
    for start in range(0, len(texts), _BATCH):
        batch = [types.Content(parts=[types.Part(text=t)]) for t in texts[start:start + _BATCH]]
        got = client.models.embed_content(model=EMBEDDING_MODEL, contents=batch).embeddings
        if len(got) != len(batch):
            raise RuntimeError(f"{len(got)} embeddings for {len(batch)} texts")
        out.extend(e.values for e in got)
    return out


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b))


def retrieve(request: dict[str, Any], *, api_key: str, client: Any = None) -> list[dict[str, Any]]:
    """The ``TOP_K`` chunks for the request's question, best first. A cutoff naming no episode raises ValueError."""
    names = [e["episode"] for e in request["source"]]
    chunks = chunk(request["source"][: names.index(request["cutoff"]["episode"]) + 1])
    client = client or genai.Client(api_key=api_key)
    # shortcut: the corpus is embedded again for every question, and the cost is not metered; cache by textDigest and
    # count it against the caps when the analyzer is built (P2-3, P2-4).
    texts = [_DOCUMENT.format("\n".join(p["text"] for p in c["paragraphs"])) for c in chunks]
    query, *vectors = _embed(client, [_QUERY.format(request["question"]["text"]), *texts])
    ranked = sorted(range(len(chunks)), key=lambda i: _cosine(query, vectors[i]), reverse=True)
    return [chunks[i] for i in ranked[:TOP_K]]
