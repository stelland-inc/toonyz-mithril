"""RLM PoC P2-11: what makes the three-arm smoke test fail."""

from unittest.mock import patch

# Importing the script sets process env for its own run; keep that out of the other tests.
with patch.dict("os.environ"):
    from scripts.rlm_poc_smoke import problems

_DONE = {"start_digest": "d", "run_status": "ready", "analyzer_status": "OK", "source_facts": 1}


def test_passes_only_when_every_arm_finishes_from_the_same_data():
    arms = {"C0": {"start_digest": "d", "run_status": "ready"}, "C": dict(_DONE), "D": dict(_DONE)}
    assert problems(arms) == []
    assert problems({**arms, "D": {**_DONE, "analyzer_status": "STOPPED"}}) == ["D: analyzer STOPPED"]
    assert problems({**arms, "C": {**_DONE, "source_facts": 0}}) == ["C: no analyzer facts reached the script"]
    assert problems({**arms, "C": {**_DONE, "run_status": "blocked"}}) == ["C: script blocked"]
    assert problems({**arms, "C": {**_DONE, "start_digest": "e"}}) == ["the arms did not start from the same data"]
    assert problems({"C0": arms["C0"], "C": {"error": "boom"}}) == ["D: did not run", "C: boom"]  # a failed arm has no digest
