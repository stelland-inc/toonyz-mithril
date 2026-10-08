"""WP5's verdict rule: what a set of per-field comparisons means for one clip.

The cases that matter here are all about what must NOT count as a violation. #870 has not
measured this evaluator's false-positive rate, so every way of inflating the disagreement
count is a way of poisoning that measurement before it starts.
"""

from __future__ import annotations

from app.core.intent_verdict import build_verdict
from app.core.shot_intent import FieldComparison


def _cmp(field, expected=None, predicted=None, **kw):
    return FieldComparison(field, expected, predicted, kw.pop("raw", ""), **kw)


def test_all_fields_agreeing_is_a_pass():
    verdict = build_verdict([
        _cmp("shot_type", "close_up", "close_up", agreed=True),
        _cmp("camera_movement", "dolly", "dolly", agreed=True),
    ])
    assert verdict.verdict == "pass"
    assert verdict.scored == 2


def test_one_disagreement_flags_and_names_both_sides():
    verdict = build_verdict([
        _cmp("shot_type", "close_up", "close_up", agreed=True),
        _cmp("camera_movement", "dolly", "pan"),
    ])
    assert verdict.verdict == "needs_human_review"
    assert "camera_movement" in verdict.reason
    assert "dolly" in verdict.reason and "pan" in verdict.reason
    assert len(verdict.disagreements) == 1


def test_the_evaluator_can_never_fail_a_clip():
    """#870 gives no evaluator blocking authority before its FP rate is measured. `fail`
    is absent from the vocabulary on purpose — not behind a flag, so granting blocking
    authority has to be a deliberate edit with a number attached."""
    verdict = build_verdict([
        _cmp("shot_type", "close_up", "extreme_wide"),
        _cmp("camera_movement", "dolly", "static"),
        _cmp("character_count", 2, 5),
    ])
    assert verdict.verdict == "needs_human_review"
    assert verdict.verdict != "fail"


def test_a_disagreement_is_a_verdict_the_review_queue_and_rollup_select():
    """#892: the verdict must be one `judge_rollup` counts as flagged, or PD never sees it
    and #870's false-positive rate is uncomputable. A private "warn" was exactly that."""
    from app.core.judge_rollup import _FLAGGED

    verdict = build_verdict([_cmp("camera_movement", "dolly", "pan")])
    assert verdict.verdict in _FLAGGED


def test_a_near_miss_is_not_a_disagreement():
    """Shot size is a continuum quantised into 7 buckets. Treating an adjacent bucket as a
    violation would fire on nearly every clip."""
    verdict = build_verdict([
        _cmp("shot_type", "medium", "medium_wide", near_miss=True),
        _cmp("camera_movement", "pan", "pan", agreed=True),
    ])
    assert verdict.verdict == "pass"
    assert len(verdict.near_misses) == 1
    assert "near miss" in verdict.reason


def test_an_unparseable_answer_is_not_a_disagreement():
    """A model that cannot answer with a legal value has a prompt/model problem. Counting
    it as a bad render would make a misbehaving model look like a broken pipeline."""
    verdict = build_verdict([
        _cmp("shot_type", "close_up", None, unparseable=True, raw="hard to say"),
        _cmp("camera_movement", "pan", "pan", agreed=True),
    ])
    assert verdict.verdict == "pass"
    assert verdict.scored == 1
    assert len(verdict.unparseable) == 1


def test_an_unlabelled_field_is_not_scored():
    verdict = build_verdict([
        _cmp("shot_type", "close_up", "close_up", agreed=True),
        _cmp("camera_movement", unlabelled=True),
    ])
    assert verdict.verdict == "pass"
    assert verdict.scored == 1
    assert verdict.unlabelled == ["camera_movement"]


def test_nothing_scorable_is_not_applicable_never_pass():
    """Absence of signal must never read as "checked and fine" — the same rule the
    identity evaluator follows."""
    verdict = build_verdict([
        _cmp("shot_type", unlabelled=True),
        _cmp("camera_movement", unlabelled=True),
        _cmp("character_count", 2, None, unparseable=True),
    ])
    assert verdict.verdict == "not_applicable"
    assert verdict.scored == 0


def test_empty_comparisons_are_not_applicable():
    assert build_verdict([]).verdict == "not_applicable"


def test_to_dict_matches_the_verdict_doc_shape():
    """`gpu_eval_generation` mirrors this into `eval_scores` in the shape
    `judge_qa.run_judge_gate` writes, so `judge_rollup` needs no second code path."""
    doc = build_verdict([
        _cmp("shot_type", "close_up", "wide", raw="a wide shot"),
        _cmp("camera_movement", unlabelled=True),
    ]).to_dict(model="Qwen/Qwen2.5-VL-32B-Instruct")

    assert set(doc) == {"verdict", "reason", "model", "details"}
    assert doc["verdict"] == "needs_human_review"
    assert doc["model"] == "Qwen/Qwen2.5-VL-32B-Instruct"
    assert doc["details"]["disagreements"][0]["field"] == "shot_type"
    assert doc["details"]["unlabelled_fields"] == ["camera_movement"]


def test_raw_answers_are_truncated_in_the_verdict_doc():
    """A model that ignores `max_new_tokens` must not write an unbounded string into
    Firestore."""
    doc = build_verdict([
        _cmp("shot_type", "close_up", "wide", raw="x" * 5000),
    ]).to_dict(model=None)
    assert len(doc["details"]["disagreements"][0]["raw"]) == 200


def test_a_two_stage_disagreement_names_the_whole_span():
    """#893: the reason and details show opening -> closing, so a reviewer sees the span the
    answer was scored against rather than just the opening framing."""
    c = _cmp("shot_type", "extreme_close_up", "extreme_wide")
    c.expected_closing = "medium"
    verdict = build_verdict([c])
    assert "extreme_close_up → medium" in verdict.reason
    doc = verdict.to_dict(model="m")
    assert doc["details"]["disagreements"][0]["expected_closing"] == "medium"
