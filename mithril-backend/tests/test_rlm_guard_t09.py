"""RLM PoC P1-11, guard test T09: two passages disagree, so the fact waits for the owner and the stored record is unchanged."""

import copy
import json
from pathlib import Path

from app.core import rc3_step3_facts as facts, source_analyzer
from app.core.rc3_script import PARAGRAPH_SPLIT_LINE, split_paragraphs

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
