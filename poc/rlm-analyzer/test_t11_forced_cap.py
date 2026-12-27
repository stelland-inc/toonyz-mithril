"""RLM PoC P1-12, guard test T11: a forced cap gives STOPPED, no candidates, and the fallback in the log.

Offline: ``rlm`` is replaced by a stand-in whose root model makes two Gemini calls, with the call cap forced to 1. The
stand-in swallows the refused call and still answers with a valid candidate, so the run must drop it.
"""

import json
import sys
import types

import pytest

import rlm_analyzer as A

CANDIDATE = {"subject": "X", "field": "alias", "origin": "unknown"}
CAP = {"max_usd": 1.0, "max_seconds": 300, "max_model_calls": 1}


@pytest.fixture
def fake_rlm(monkeypatch):
    class GeminiClient:
        def __init__(self, api_key=None):
            pass

        def completion(self, *a, **k):
            return "an answer that must not become candidates"

        async def acompletion(self, *a, **k):
            return ""

        def _track_cost(self, response, model):
            pass

    class RLM:
        def __init__(self, **k):
            pass

        def completion(self, source, root_prompt):
            client = GeminiClient()
            client.completion("one")
            try:
                client.completion("two")  # past the cap: the meter refuses it
            except Exception:
                pass  # as RLM's REPL does with a failed sub-call: it goes on and answers anyway
            return types.SimpleNamespace(response=json.dumps([CANDIDATE]))

    class Logger:
        def __init__(self, **k):
            pass

    def module(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        monkeypatch.setitem(sys.modules, name, m)

    class Boom(Exception):
        pass

    module("rlm", RLM=RLM)
    module("rlm.logger", RLMLogger=Logger)
    module("rlm.clients")
    module("rlm.clients.gemini", GeminiClient=GeminiClient)
    module("rlm.utils")
    module("rlm.utils.exceptions", BudgetExceededError=Boom, TimeoutExceededError=Boom, TokenLimitExceededError=Boom)
    monkeypatch.setenv("GEMINI_API_KEY", "unused")


def test_forced_call_cap_gives_stopped_with_no_candidates_and_a_logged_fallback(fake_rlm):
    request = A.fixture_request("T01")
    request["budget"] = dict(CAP)
    out = A.analyze(request)
    assert out["status"] == "STOPPED" and out["candidates"] == []
    log = out["run_log"]
    assert log["stopped_by"] == "max_model_calls" and log["model_calls"] == 1
    assert log["fallbacks"] and "stopped by max_model_calls" in log["fallbacks"][0]
    assert not list(A.OUTPUT_VALIDATOR.iter_errors(out))
