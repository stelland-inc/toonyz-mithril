"""RLM PoC P1-9: the RLM analyzer's own rules, without a model call. Run in the PoC venv: pytest poc/rlm-analyzer."""

import asyncio
import copy
import hashlib
import json
from types import SimpleNamespace

import pytest

import rlm_analyzer as A

BUDGET = {"max_usd": 1.0, "max_seconds": 300, "max_model_calls": 2}
LOG = {"analyzer": "rlm", "model": A.MODEL, "prompt_version": A.PROMPT_VERSION, "tokens_in": 0, "tokens_out": 0,
       "usd": 0, "seconds": 0, "model_calls": 0, "chunks_retrieved": 0, "sub_calls": 0, "fallbacks": []}
SOURCE = {"episode": "ep01", "paragraph": "P0001", "quote": "words"}


def request(cutoff="ep02"):
    return {"source": [{"episode": f"ep0{n}", "paragraphs": [{"id": "P0001", "text": f"text {n}"}]} for n in (1, 2, 3)],
            "cutoff": {"episode": cutoff}, "question": {"id": "T01", "text": "q"}, "budget": dict(BUDGET)}


def usage(i, o, t=0):
    return SimpleNamespace(prompt_token_count=i, candidates_token_count=o, thoughts_token_count=t)


def test_episodes_after_the_cutoff_are_never_given():
    assert [e["episode"] for e in A.visible_source(request("ep02"))] == ["ep01", "ep02"]


@pytest.mark.parametrize("break_it", [
    lambda r: r["cutoff"].update(episode="ep09"),                                   # cutoff not in source
    lambda r: r["source"][0]["paragraphs"].append({"id": "P0001", "text": "x"}),    # paragraph id repeats
    lambda r: r["source"].append(copy.deepcopy(r["source"][0])),                    # episode repeats
    lambda r: r["budget"].pop("max_usd"),                                           # breaks the schema
])
def test_a_request_that_breaks_the_contract_is_refused(break_it):
    r = request()
    break_it(r)
    with pytest.raises(ValueError):
        A.visible_source(r)


def test_the_call_cap_stops_the_call_after_the_last_allowed():
    m = A.Meter(BUDGET, A.MODEL)
    m.before_call(), m.before_call()
    with pytest.raises(A.Stopped):
        m.before_call()
    assert (m.calls, m.stopped_by) == (2, "max_model_calls")


def test_thinking_is_billed_as_output_and_the_usd_cap_stops_the_next_call():
    m = A.Meter({**BUDGET, "max_usd": 0.01}, A.MODEL)
    m.before_call()
    m.after_call(usage(1000, 100, 900))  # 1000 in at $1.50/M + 1000 out at $7.50/M = $0.009
    assert (m.tokens_in, m.tokens_out, round(m.usd, 6), m.stopped_by) == (1000, 1000, 0.009, None)
    m.after_call(usage(1000, 0))
    assert m.stopped_by == "max_usd"
    with pytest.raises(A.Stopped):
        m.before_call()


def test_the_seconds_cap_stops_the_next_call():
    m = A.Meter(BUDGET, A.MODEL)
    m.started -= 301
    with pytest.raises(A.Stopped):
        m.before_call()
    assert m.stopped_by == "max_seconds"


def test_gemini_calls_go_through_the_meter_and_the_patch_is_undone():
    from rlm.clients.gemini import GeminiClient

    before = GeminiClient.completion
    m = A.Meter(BUDGET, A.MODEL)
    m.stopped_by = "max_usd"
    with A.metered(m):
        assert GeminiClient.completion is not before
        with pytest.raises(A.Stopped):  # refused before any request is sent
            GeminiClient(api_key="unused").completion("hi")
    assert GeminiClient.completion is before


def test_an_empty_reply_is_asked_again_and_every_try_counts(monkeypatch):
    from rlm.clients.gemini import GeminiClient

    replies = iter([None, "answer", None])

    async def areply(self, prompt):
        return next(replies)

    monkeypatch.setattr(GeminiClient, "completion", lambda self, prompt: next(replies))
    monkeypatch.setattr(GeminiClient, "acompletion", areply)
    m = A.Meter({**BUDGET, "max_model_calls": 3}, A.MODEL)
    with A.metered(m):
        client = GeminiClient(api_key="unused")
        assert client.completion("hi") == "answer" and m.calls == 2
        with pytest.raises(A.Stopped):  # empty again, and the cap ends the retries
            asyncio.run(client.acompletion("hi"))
    assert m.stopped_by == "max_model_calls"


@pytest.mark.parametrize("text", ['[{"subject": "a", "field": "b", "origin": "unknown"}]',
                                  'Here:\n```json\n[{"subject": "a", "field": "b", "origin": "unknown"}]\n```',
                                  '{"candidates": [{"subject": "a", "field": "b", "origin": "unknown"}]}'])
def test_the_final_answer_is_read_bare_fenced_or_wrapped(text):
    assert A.parse_candidates(text) == [{"subject": "a", "field": "b", "origin": "unknown"}]


def test_a_good_answer_is_ok_and_matches_the_schema():
    c = {"subject": "a", "field": "b", "origin": "source", "text": {"ko": "x"}, "evidence": SOURCE}
    out = A.finish([c], copy.deepcopy(LOG), "OK", ["ep01"])
    assert out["status"] == "OK" and out["candidates"] == [c]


def test_evidence_past_the_cutoff_fails_the_run():
    c = {"subject": "a", "field": "b", "origin": "source", "text": {"ko": "x"}, "evidence": {**SOURCE, "episode": "ep03"}}
    out = A.finish([c], copy.deepcopy(LOG), "OK", ["ep01", "ep02"])
    assert out["status"] == "FAILED" and out["candidates"] == [] and "past the cutoff" in out["run_log"]["fallbacks"][0]


def test_output_that_breaks_the_schema_fails_the_run():
    out = A.finish([{"subject": "a", "field": "b", "origin": "source"}], copy.deepcopy(LOG), "OK", ["ep01"])
    assert out["status"] == "FAILED" and out["candidates"] == [] and out["run_log"]["fallbacks"]


def test_a_stopped_run_keeps_no_candidates():
    c = {"subject": "a", "field": "b", "origin": "unknown"}
    out = A.finish([c], {**copy.deepcopy(LOG), "stopped_by": "max_usd"}, "STOPPED", ["ep01"])
    assert out == {"status": "STOPPED", "candidates": [], "run_log": {**LOG, "stopped_by": "max_usd"}}


def test_the_fixture_request_matches_the_contract():
    r = A.fixture_request("T10")
    assert r["cutoff"] == {"episode": "ep06"} and len(r["source"]) == 8
    assert [e["episode"] for e in A.visible_source(r)][-1] == "ep06"
    json.dumps(r)


def test_the_prompt_builds():
    text = A.PROMPT.format(question_id="T01", question="윤오는 누구인가?")
    assert "윤오는 누구인가?" in text and '[{"episode": id' in text


def test_the_prompt_is_the_frozen_one():
    """P0-3: a changed prompt gets a new version, and its runs are not compared with v1's."""
    assert (A.PROMPT_VERSION, hashlib.sha256(A.PROMPT.encode()).hexdigest()) == (
        "rlm-analyzer.v1", "d89e32ae57de684e75d3da1e968ccf70bf4cadf9479cd88ba130f6144d71dd9b")
