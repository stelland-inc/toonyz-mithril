"""RLM PoC P2-2, P2-3: the RAG baseline (arm C), its retrieval and its analyzer. The control arm: simple, and not tuned (D3).

Defaults: a chunk is consecutive paragraphs of one episode, up to ``CHUNK_CHARS`` characters, never splitting a
paragraph, no overlap; ``gemini-embedding-2``; cosine; the ``TOP_K`` best chunks for the question.

Only episodes up to the cutoff are chunked and embedded (T10). Nothing is stored, so there is no index to reset.
Chroma and its embedding function are not used: ``google-genai`` merges a list of strings into ONE embedding for this
model, so every text goes as its own ``Content``.

The analyzer is one model call over the retrieved chunks. Its prompt, model, caps meter, output parsing and checks are
the RLM analyzer's own (``poc/rlm-analyzer/rlm_analyzer.py``, loaded from there), so arms C and D cannot drift apart;
without that file (production) it is refused. Embedding calls, tokens and USD count against the same caps.
"""

from __future__ import annotations

import importlib.util
import json
import math
import time
from types import ModuleType
from typing import Any

from google import genai
from google.genai import types

from app.core import source_analyzer

EMBEDDING_MODEL = "gemini-embedding-2"
CHUNK_CHARS = 800
TOP_K = 8
_BATCH = 100  # texts per embed request
# USD per 1M input tokens. From third-party price lists, not checked against Google's page; not in TOKEN_PRICING.
EMBEDDING_USD_PER_M = 0.20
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


def _shared() -> ModuleType:
    if not source_analyzer.RLM_SCRIPT.exists():
        raise source_analyzer.AnalyzerNotBuilt("source_analyzer=rag needs the PoC: poc/rlm-analyzer")
    spec = importlib.util.spec_from_file_location("rlm_analyzer", source_analyzer.RLM_SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _embed(client: Any, texts: list[str], meter: Any = None) -> list[list[float]]:
    out: list[list[float]] = []
    for start in range(0, len(texts), _BATCH):
        batch = [types.Content(parts=[types.Part(text=t)]) for t in texts[start:start + _BATCH]]
        if meter:
            meter.before_call()
        response = client.models.embed_content(model=EMBEDDING_MODEL, contents=batch)
        if meter:
            usage = response.usage_metadata
            meter.embed_tokens += (usage.prompt_token_count or 0) if usage else 0
            meter.after_call(None)  # checks the USD cap with the new tokens
        got = response.embeddings
        if len(got) != len(batch):
            raise RuntimeError(f"{len(got)} embeddings for {len(batch)} texts")
        out.extend(e.values for e in got)
    return out


def _cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b))


def retrieve(request: dict[str, Any], *, api_key: str, client: Any = None, meter: Any = None) -> list[dict[str, Any]]:
    """The ``TOP_K`` chunks for the request's question, best first. A cutoff naming no episode raises ValueError."""
    names = [e["episode"] for e in request["source"]]
    chunks = chunk(request["source"][: names.index(request["cutoff"]["episode"]) + 1])
    client = client or genai.Client(api_key=api_key)
    # shortcut: the corpus is embedded again for every question (and counted against its caps); cache by textDigest if
    # that cost ever distorts the comparison with D.
    texts = [_DOCUMENT.format("\n".join(p["text"] for p in c["paragraphs"])) for c in chunks]
    query, *vectors = _embed(client, [_QUERY.format(request["question"]["text"]), *texts], meter)
    ranked = sorted(range(len(chunks)), key=lambda i: _cosine(query, vectors[i]), reverse=True)
    return [chunks[i] for i in ranked[:TOP_K]]


def _in_story_order(chunks: list[dict[str, Any]], source: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The retrieved chunks as ``source``, the shape the prompt describes."""
    kept = {(c["episode"], p["id"]) for c in chunks for p in c["paragraphs"]}
    out = [{"episode": e["episode"], "paragraphs": [p for p in e["paragraphs"] if (e["episode"], p["id"]) in kept]}
           for e in source]
    return [e for e in out if e["paragraphs"]]


def analyze(request: dict[str, Any], *, api_key: str, client: Any = None) -> dict[str, Any]:
    """Run the RAG analyzer on one request (``analyzer.schema.json`` ``input``); returns its ``output``."""
    shared = _shared()
    source = shared.visible_source(request)  # validates the request and cuts at the cutoff
    if not api_key and client is None:
        raise RuntimeError("GEMINI_API_KEY is not set")

    class Meter(shared.Meter):
        embed_tokens = 0

        @property
        def usd(self) -> float:
            return super().usd + self.embed_tokens * EMBEDDING_USD_PER_M / 1_000_000

    budget, question = request["budget"], request["question"]
    meter = Meter(budget, shared.MODEL)
    client = client or genai.Client(
        api_key=api_key, http_options=types.HttpOptions(timeout=int(budget["max_seconds"] * 1000)))
    status, fallbacks, response, chunks = "OK", [], "", []
    try:
        chunks = retrieve(request, api_key=api_key, client=client, meter=meter)
        meter.before_call()
        context = json.dumps(_in_story_order(chunks, source), ensure_ascii=False)
        prompt = shared.PROMPT.format(question_id=question["id"], question=question["text"])
        answer = client.models.generate_content(model=shared.MODEL, contents=f"{prompt}\n\nContext:\n{context}")
        meter.after_call(answer.usage_metadata)
        response = answer.text or ""
    except shared.Stopped:
        pass  # meter.stopped_by says which cap
    except Exception as exc:  # anything else: the run failed, with the reason in the log
        status = "FAILED"
        fallbacks.append(f"error: {type(exc).__name__}: {exc}"[:300])

    seconds = time.monotonic() - meter.started
    stopped_by = meter.stopped_by or ("max_seconds" if seconds >= budget["max_seconds"] else None)
    log = {"analyzer": "rag", "model": shared.MODEL, "prompt_version": shared.PROMPT_VERSION,
           "tokens_in": meter.tokens_in + meter.embed_tokens, "tokens_out": meter.tokens_out,
           "usd": round(meter.usd, 6), "seconds": round(seconds, 2), "model_calls": meter.calls,
           "chunks_retrieved": len(chunks), "fallbacks": fallbacks}
    if stopped_by:
        status = "STOPPED"
        log["stopped_by"] = stopped_by
        fallbacks.append(f"stopped by {stopped_by}: no candidates, the pipeline goes on as if the analyzer were off")
    candidates: list[dict[str, Any]] = []
    if status == "OK":
        try:
            candidates = shared.parse_candidates(response)
        except ValueError as exc:
            status = "FAILED"
            fallbacks.append(f"unreadable final answer: {exc}"[:300])
    return shared.finish(candidates, log, status, [e["episode"] for e in source])
