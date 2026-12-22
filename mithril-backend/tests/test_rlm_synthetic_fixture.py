"""RLM PoC task P1-6: the synthetic story's answer key matches the story as Mithril splits it.

A wrong key would quietly spoil every score of the PoC, so each ref, quote, cutoff and reveal is checked here.
"""

import json
from pathlib import Path

import pytest

from app.core.rc3_script import PARAGRAPH_SPLIT_BLANK, PARAGRAPH_SPLIT_LINE, split_paragraphs

FIXTURE = Path(__file__).parent / "fixtures" / "rlm_synthetic"
KEY = json.loads((FIXTURE / "answer_key.json").read_text(encoding="utf-8"))
TESTS = KEY["tests"]


def _episode(name: str) -> dict[str, str]:
    text = (FIXTURE / name / "source.txt").read_text(encoding="utf-8")
    return {p["id"]: p["text"] for p in split_paragraphs(text, PARAGRAPH_SPLIT_LINE)}


EPISODES = {name: _episode(name) for name in KEY["episodes"]}


def _number(ref: str) -> int:
    return int(ref.split("/")[0].removeprefix("ep"))


@pytest.mark.parametrize("name", KEY["episodes"])
def test_both_split_rules_give_the_same_paragraphs(name):
    text = (FIXTURE / name / "source.txt").read_text(encoding="utf-8")
    assert split_paragraphs(text, PARAGRAPH_SPLIT_LINE) == split_paragraphs(text, PARAGRAPH_SPLIT_BLANK)


@pytest.mark.parametrize("test", TESTS, ids=[t["id"] for t in TESTS])
def test_every_quote_is_in_the_paragraph_it_cites(test):
    for ev in test["evidence"] + test.get("reveal_evidence", []):
        episode, pid = ev["ref"].split("/")
        assert pid in EPISODES[episode], ev["ref"]
        assert ev["quote"] in EPISODES[episode][pid], ev["ref"]


@pytest.mark.parametrize("test", TESTS, ids=[t["id"] for t in TESTS])
def test_evidence_stays_within_the_cutoff(test):
    assert all(_number(ev["ref"]) <= test["cutoff"] for ev in test["evidence"])


def test_the_late_truth_is_not_told_before_its_reveal():
    t10 = next(t for t in TESTS if t["id"] == "T10")
    assert t10["cutoff"] < t10["revealed_at"]
    assert all(_number(ev["ref"]) == t10["revealed_at"] for ev in t10["reveal_evidence"])
    for name, paragraphs in EPISODES.items():
        if _number(name) < t10["revealed_at"]:
            for term in t10["reveal_terms"]:
                assert not any(term in text for text in paragraphs.values()), (name, term)


def test_the_unknown_answer_and_the_conflict_stay_open():
    by_id = {t["id"]: t for t in TESTS}
    assert by_id["T07"]["answer"] == "unknown"
    assert by_id["T09"]["answer"] == "conflict" and len(by_id["T09"]["evidence"]) == 2
