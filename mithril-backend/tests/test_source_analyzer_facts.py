"""RLM PoC P1-10: analyzer output reaches facts only through ``source_analyzer.as_facts``."""

import re
from pathlib import Path

import pytest

from app.core import rc3_step3_facts as facts, source_analyzer

AT = "2026-12-22T10:00:00Z"
REQ = {"cutoff": {"episode": "ep01"},
       "source": [{"episode": "ep01", "paragraphs": [{"id": "P0001", "text": "그는 서울에서 태어났다."}]},
                  {"episode": "ep02", "paragraphs": [{"id": "P0001", "text": "그는 사실 왕자였다."}]}]}


def _out(*cands):
    return {"status": "OK", "candidates": list(cands), "run_log": {}}


def _src(quote, paragraph="P0001", episode="ep01"):
    return {"subject": "X", "field": "birthplace", "origin": "source", "text": {"ko": "서울"},
            "evidence": {"episode": episode, "paragraph": paragraph, "quote": quote}}


def test_found_quote_is_a_source_fact():
    [r] = source_analyzer.as_facts(REQ, _out(_src("서울에서 태어났다")), at=AT)
    assert r["fact"]["origin"] == facts.SOURCE and not facts.errors(r["fact"])


def test_missing_quote_becomes_suggested_unverified():
    [r] = source_analyzer.as_facts(REQ, _out(_src("부산에서 태어났다")), at=AT)
    assert r["fact"]["origin"] == facts.SUGGESTED and r["fact"]["unverified"]["code"] == facts.QUOTE_NOT_FOUND
    assert facts.value(r["fact"]) is None  # a suggestion counts for nothing


def test_quote_past_the_cutoff_is_not_found():
    # T10: ep02 holds the words, but the cutoff is ep01, so it cannot be a source fact
    [r] = source_analyzer.as_facts(REQ, _out(_src("사실 왕자였다", episode="ep02")), at=AT)
    assert r["fact"]["origin"] == facts.SUGGESTED and r["fact"]["unverified"]["code"] == facts.QUOTE_NOT_FOUND


def test_cutoff_outside_the_source_is_refused():
    with pytest.raises(ValueError):
        source_analyzer.as_facts({**REQ, "cutoff": {"episode": "ep99"}}, _out(), at=AT)


def test_unknown_and_suggested_and_stopped():
    sug = {"subject": "X", "field": "age", "origin": "suggested", "text": {"ko": "30"}}
    unk = {"subject": "X", "field": "job", "origin": "unknown"}
    got = source_analyzer.as_facts(REQ, _out(sug, unk), at=AT)
    assert [g["fact"]["origin"] for g in got] == ["suggested", "unknown"]
    assert source_analyzer.as_facts(REQ, {"status": "STOPPED", "candidates": [], "run_log": {}}, at=AT) == []


def test_nothing_else_runs_the_analyzer():
    # a caller of run() must turn its output into facts with as_facts; today there is none, so no path writes facts directly
    app = Path(source_analyzer.__file__).parents[1]
    calls = re.compile(r"source_analyzer\.run\b|source_analyzer import[^\n]*\brun\b")
    users = [str(p.relative_to(app)) for p in app.rglob("*.py")
             if p.name != "source_analyzer.py" and calls.search(p.read_text(encoding="utf-8"))]
    assert users == []
