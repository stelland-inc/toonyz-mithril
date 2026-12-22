"""RLM PoC P2-2: chunks keep the corpus's paragraph IDs, and nothing past the cutoff is embedded (T10)."""

from types import SimpleNamespace

from app.services import source_corpus, source_rag


class Client:
    """Stand-in for Gemini: a text's vector says whether it holds the word asked about."""

    def __init__(self):
        self.seen, self.models = [], self

    def embed_content(self, *, model, contents):
        texts = [c.parts[0].text for c in contents]
        self.seen += texts
        assert len(texts) <= 100
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, float("열쇠" in t)]) for t in texts])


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
