"""RLM PoC P1-11, guard test T09: two passages disagree, so the fact waits for the owner and the stored record is unchanged."""

import copy
import json
from pathlib import Path
from types import SimpleNamespace

from app.core import rc3_step3_facts as facts, source_analyzer
from app.core.rc3_script import PARAGRAPH_SPLIT_LINE, split_paragraphs
from app.services import source_rag

FIXTURE = Path(__file__).parent / "fixtures" / "rlm_synthetic"
T09 = next(t for t in json.loads((FIXTURE / "answer_key.json").read_text(encoding="utf-8"))["tests"] if t["id"] == "T09")
AT = "2026-12-22T10:00:00Z"
OWNER = "owner:u1"


def _request():
    names = [f"ep0{n}" for n in range(1, 9)]
    return {"cutoff": {"episode": "ep08"}, "source": [{"episode": n, "paragraphs": split_paragraphs((FIXTURE / n / "source.txt").read_text(encoding="utf-8"),
                                                                      PARAGRAPH_SPLIT_LINE)} for n in names]}


def _candidate(ev, text):
    episode, paragraph = ev["ref"].split("/")
    return {"subject": "청람호", "field": "sunk_at", "origin": "source", "text": {"ko": text},
            "evidence": {"episode": episode, "paragraph": paragraph, "quote": ev["quote"]}}


def _run():
    first, second = T09["evidence"]
    out = {"status": "OK", "run_log": {}, "candidates": [_candidate(first, "동짓날 밤"), _candidate(second, "추석 다음 날 밤")]}
    return source_analyzer.as_facts(_request(), out, at=AT)


def test_conflict_waits_for_the_owner_and_stored_record_is_unchanged():
    one, two = (r["fact"] for r in _run())
    assert one["origin"] == two["origin"] == facts.SOURCE  # both quotes were found by code
    stored = copy.deepcopy(one)  # what the DB holds before the analyzer's second statement arrives
    merged = facts.add_statement(stored, two)
    assert stored == one  # the stored record was not touched
    assert len(facts.open_conflicts(merged)) == 1  # both statements kept, cited, and unsettled
    assert facts.value(merged) is None  # nothing downstream may use it
    assert not facts.errors(merged)
    # only the owner settles it
    settled = facts.choose(merged, None, by=OWNER, at=AT)
    assert not facts.open_conflicts(settled) and facts.value(settled) == one["text"]


def test_t11_a_stopped_run_gives_no_facts_so_the_stored_record_is_unchanged():
    stored = facts.unknown()
    before = copy.deepcopy(stored)
    stopped = {"status": "STOPPED", "candidates": [], "run_log": {"stopped_by": "max_model_calls"}}
    assert source_analyzer.as_facts(_request(), stopped, at=AT) == []
    assert stored == before


# P2-5: the same two guards with the RAG analyzer (arm C) producing the output.


class Gemini:
    """Stand-in: passages naming the ship rank first, and the answer is T09's two candidates."""

    def __init__(self):
        self.models, self.prompt = self, ""

    def embed_content(self, *, model, contents):
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0, 10.0 * ("청람호" in c.parts[0].text)])
                                           for c in contents], usage_metadata=None)

    def generate_content(self, *, model, contents):
        self.prompt = contents
        first, second = T09["evidence"]
        answer = [_candidate(first, "동짓날 밤"), _candidate(second, "추석 다음 날 밤")]
        return SimpleNamespace(text=json.dumps(answer, ensure_ascii=False), usage_metadata=None)


def _rag(client, max_model_calls=80):
    request = {**_request(), "question": {"id": "T09", "text": T09["question"]},
               "budget": {"max_usd": 2.0, "max_seconds": 600, "max_model_calls": max_model_calls}}
    return request, source_rag.analyze(request, api_key="", client=client)


def test_t09_on_rag_conflict_waits_for_the_owner_and_stored_record_is_unchanged():
    client = Gemini()
    request, out = _rag(client)
    assert out["status"] == "OK" and all(e["quote"] in client.prompt for e in T09["evidence"])  # both were retrieved
    one, two = (r["fact"] for r in source_analyzer.as_facts(request, out, at=AT))
    assert one["origin"] == two["origin"] == facts.SOURCE
    stored = copy.deepcopy(one)
    merged = facts.add_statement(stored, two)
    assert stored == one
    assert len(facts.open_conflicts(merged)) == 1 and facts.value(merged) is None


def test_t11_on_rag_a_forced_cap_stops_logs_the_fallback_and_changes_nothing():
    client = Gemini()
    request, out = _rag(client, max_model_calls=1)  # the embedding call uses it up
    assert (out["status"], out["candidates"], out["run_log"]["stopped_by"]) == ("STOPPED", [], "max_model_calls")
    assert "stopped by max_model_calls" in out["run_log"]["fallbacks"][0] and not client.prompt
    stored = facts.unknown()
    before = copy.deepcopy(stored)
    assert source_analyzer.as_facts(request, out, at=AT) == [] and stored == before
