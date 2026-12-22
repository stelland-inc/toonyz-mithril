"""RLM PoC P1-8: the analyzer switch. ``none`` changes nothing."""

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.core import rc3_env_config, source_analyzer
from app.core.rc3_profiles import PROFILES


def test_default_is_none():
    assert Settings().source_analyzer == "none"


@pytest.mark.parametrize("value", ["none", "rag", "rlm"])
def test_each_mode_is_accepted(value):
    assert Settings(source_analyzer=value).source_analyzer == value


def test_unknown_mode_is_refused_at_startup():
    with pytest.raises(ValidationError):
        Settings(source_analyzer="graph")


def test_none_runs_nothing_and_returns_none(monkeypatch):
    monkeypatch.setattr(source_analyzer, "mode", lambda: "none")
    assert source_analyzer.run({"anything": 1}) is None


@pytest.mark.parametrize("chosen", ["rag", "rlm"])
def test_unbuilt_analyzers_are_refused_not_skipped(chosen):
    with pytest.raises(source_analyzer.AnalyzerNotBuilt):
        source_analyzer.run({}, chosen=chosen)


def test_no_quality_profile_sets_it():
    assert all("source_analyzer" not in profile for profile in PROFILES.values())


def test_runs_record_which_analyzer_they_used():
    settings = Settings(source_analyzer="rlm")
    assert "source_analyzer" in rc3_env_config.recorded_keys(settings)
