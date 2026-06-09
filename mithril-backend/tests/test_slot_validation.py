"""Unit tests for per-slot template adherence validation (issue #190)."""

import sys
import types

import pytest

from app.models.job import TemplateSlot
from app.services import slot_validation
from app.services.slot_validation import evaluate_slot


def _slot(**overrides) -> TemplateSlot:
    base = dict(
        order=0,
        structure_slot="cold_open",
        mg_id="mg_confrontation",
        hook_id="hook_shock",
        target_hook_strength=4,
        shot_type="medium",
        angle="front",
        movement="push-in",
        technique="",
        color_hex="#101010",
    )
    base.update(overrides)
    return TemplateSlot(**base)


@pytest.fixture
def patch_classify(monkeypatch):
    """Stub app.services.examples.classify_shot without importing the chroma chain."""

    def _install(return_value: dict):
        fake = types.ModuleType("app.services.examples")
        fake.classify_shot = lambda **_kwargs: return_value
        monkeypatch.setitem(sys.modules, "app.services.examples", fake)

    return _install


def test_slot_passes_when_all_checks_met(patch_classify):
    patch_classify(
        {"mg_id": "mg_confrontation", "hook_id": "hook_shock", "hook_strength": 5}
    )
    result = evaluate_slot({"story": "x"}, _slot(), api_key="k")

    assert result.mg_match is True
    assert result.hook_match is True
    assert result.strength_ok is True
    assert result.passed is True
    assert result.score == pytest.approx(1.0)


def test_slot_fails_on_mg_mismatch(patch_classify):
    patch_classify(
        {"mg_id": "mg_other", "hook_id": "hook_shock", "hook_strength": 5}
    )
    result = evaluate_slot({"story": "x"}, _slot(), api_key="k")

    assert result.mg_match is False
    assert result.passed is False
    assert result.score < 1.0


def test_slot_fails_below_strength_floor(patch_classify):
    patch_classify(
        {"mg_id": "mg_confrontation", "hook_id": "hook_shock", "hook_strength": 2}
    )
    result = evaluate_slot({"story": "x"}, _slot(target_hook_strength=4), api_key="k")

    assert result.strength_ok is False
    assert result.passed is False
    # Graded strength component: 2/4 = 0.5 -> (1 + 1 + 0.5)/3
    assert result.score == pytest.approx(2.5 / 3.0)


def test_non_hook_bearing_slot_ignores_hook_match(patch_classify):
    patch_classify(
        {"mg_id": "mg_confrontation", "hook_id": "wrong_hook", "hook_strength": 0}
    )
    result = evaluate_slot({"story": "x"}, _slot(target_hook_strength=0), api_key="k")

    assert result.hook_match is True  # not enforced when target_hook_strength == 0
    assert result.strength_ok is True
    assert result.passed is True


def test_classifier_failure_is_inconclusive_and_accepted(patch_classify):
    # classify_shot returns its empty fallback on provider error. Both ids empty
    # signals a classifier failure, not a genuine classification, so the clip is
    # accepted without regeneration (issue #197).
    patch_classify(
        {"mg_id": "", "hook_id": "", "hook_strength": 0}
    )
    result = evaluate_slot({"story": "x"}, _slot(), api_key="k")

    assert result.passed is True
    assert result.score == 1.0
    assert result.inconclusive is True
    # Observed/expected mismatches stay transparent in the record.
    assert result.observed_mg_id == ""
    assert result.mg_match is False
    assert result.hook_match is False
    assert result.strength_ok is False
    d = result.to_dict()
    assert d["passed"] is True
    assert d["inconclusive"] is True


def test_to_dict_is_json_friendly(patch_classify):
    patch_classify(
        {"mg_id": "mg_confrontation", "hook_id": "hook_shock", "hook_strength": 5}
    )
    d = evaluate_slot({"story": "x"}, _slot(), api_key="k").to_dict()

    assert d["structureSlot"] == "cold_open"
    assert d["observedHookStrength"] == 5
    assert set(d) >= {"order", "passed", "score", "attempts", "mgMatch", "hookMatch", "strengthOk"}
