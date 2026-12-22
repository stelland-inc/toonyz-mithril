"""RLM PoC P2-2, P2-3: chunks keep the corpus's paragraph IDs, nothing past the cutoff is read (T10), caps stop it."""

import json
from types import SimpleNamespace

import pytest

from app.core import source_analyzer
from app.services import source_corpus, source_rag


class Client:
    """Stand-in for Gemini: a text's vector says whether it holds the word asked about."""

    def __init__(self):
        self.seen, self.models = [], self

    def embed_content(self, *, model, contents):
        texts = [c.parts[0].text for c in contents]
        self.seen += texts
        assert len(texts) <= 100
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, float("열쇠" in t)]) for t in texts],
                               usage_metadata=SimpleNamespace(prompt_token_count=1000))


def test_chunks_cover_every_paragraph_once_within_one_episode():
    long = "가" * (source_rag.CHUNK_CHARS + 1)
    source = source_corpus.build([("ep01", f"{'나' * 500}\n{'다' * 500}\n{long}\n라"), ("ep02", "마")])["source"]
    chunks = source_rag.chunk(source)
    assert [(c["episode"], [p["id"] for p in c["paragraphs"]]) for c in chunks] == [
        ("ep01", ["P0001"]), ("ep01", ["P0002"]), ("ep01", ["P0003"]), ("ep01", ["P0004"]), ("ep02", ["P0001"])]


def test_the_best_chunks_come_first_and_nothing_past_the_cutoff_is_read():
    episodes = [(f"ep{n:02d}", "가" * source_rag.CHUNK_CHARS) for n in range(1, 121)]
    episodes[6] = ("ep07", "열쇠")
    episodes[-1] = ("ep120", "열쇠의 주인")
    request = {"source": source_corpus.build(episodes)["source"], "cutoff": {"episode": "ep110"},
               "question": {"id": "T10", "text": "열쇠는?"}}
    client = Client()
    got = source_rag.retrieve(request, api_key="", client=client)
    assert len(got) == source_rag.TOP_K
    assert got[0] == {"episode": "ep07", "paragraphs": [{"id": "P0001", "text": "열쇠"}]}
    assert len(client.seen) == 111  # the question and 110 chunks, over two requests
    assert not any("주인" in text for text in client.seen)


class Answering(Client):
    """Also answers, with a fact quoted from ``episode``."""

    def __init__(self, episode):
        super().__init__()
        self.episode, self.prompts = episode, []

    def generate_content(self, *, model, contents):
        self.prompts.append(contents)
        fact = [{"subject": "열쇠", "field": "place", "origin": "source", "text": {"ko": "열쇠"},
                 "evidence": {"episode": self.episode, "paragraph": "P0001", "quote": "열쇠"}}]
        usage = SimpleNamespace(prompt_token_count=100, candidates_token_count=10, thoughts_token_count=5)
        return SimpleNamespace(text=json.dumps(fact, ensure_ascii=False), usage_metadata=usage)


def _request(**budget):
    source = source_corpus.build([("ep01", "열쇠"), ("ep02", "바다"), ("ep03", "열쇠의 주인")])["source"]
    return {"source": source, "cutoff": {"episode": "ep02"}, "question": {"id": "T10", "text": "열쇠는?"},
            "budget": {"max_usd": 2.0, "max_seconds": 600, "max_model_calls": 80, **budget}}


def test_the_analyzer_sends_the_shared_prompt_and_logs_every_call():
    client, request = Answering("ep01"), _request()
    output = source_rag.analyze(request, api_key="", client=client)
    facts = source_analyzer.as_facts(request, output, at="2026-12-22T00:00:00+00:00")
    assert output["status"] == "OK" and facts[0]["fact"]["origin"] == "source"
    log = output["run_log"]
    assert (log["analyzer"], log["model_calls"], log["chunks_retrieved"], log["sub_calls"]) == ("rag", 2, 2, 0)
    assert (log["tokens_in"], log["tokens_out"]) == (1100, 15)
    assert log["usd"] == pytest.approx((100 * 1.50 + 15 * 7.50 + 1000 * 0.20) / 1_000_000, abs=1e-6)
    assert client.prompts[0].startswith(source_rag._shared().PROMPT.format(question_id="T10", question="열쇠는?"))
    assert "주인" not in client.prompts[0]


def test_evidence_past_the_cutoff_fails_the_run():
    output = source_rag.analyze(_request(), api_key="", client=Answering("ep03"))
    assert (output["status"], output["candidates"]) == ("FAILED", [])


@pytest.mark.parametrize("budget, cap", [({"max_model_calls": 1}, "max_model_calls"), ({"max_usd": 0.0001}, "max_usd")])
def test_a_cap_stops_before_the_answer(budget, cap):
    client = Answering("ep01")
    output = source_rag.analyze(_request(**budget), api_key="", client=client)
    assert (output["status"], output["candidates"], output["run_log"]["stopped_by"]) == ("STOPPED", [], cap)
    assert not client.prompts
