"""RLM PoC P1-8: the analyzer switch. ``none`` changes nothing."""

import json
import subprocess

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
def test_analyzers_without_the_poc_are_refused_not_skipped(chosen, monkeypatch, tmp_path):
    monkeypatch.setattr(source_analyzer, "get_settings", lambda: Settings(rlm_analyzer_python=""))
    monkeypatch.setattr(source_analyzer, "RLM_SCRIPT", tmp_path / "missing.py")
    with pytest.raises(source_analyzer.AnalyzerNotBuilt):
        source_analyzer.run({}, chosen=chosen)


def test_rlm_runs_the_poc_analyzer_as_a_process(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen.update(cmd=cmd, **kwargs)
        return subprocess.CompletedProcess(cmd, 0, stdout='{"status": "OK", "candidates": [], "run_log": {}}')

    monkeypatch.setattr(source_analyzer, "get_settings",
                        lambda: Settings(rlm_analyzer_python="/poc/venv/python", gemini_api_key="k"))
    monkeypatch.setattr(source_analyzer.subprocess, "run", fake_run)
    request = {"cutoff": {"episode": "ep02"}, "question": {"id": "T01", "text": "윤오는 누구인가?"},
               "budget": {"max_seconds": 300}}
    assert source_analyzer.run(request, chosen="rlm")["status"] == "OK"
    assert seen["cmd"] == ["/poc/venv/python", str(source_analyzer.RLM_SCRIPT)]
    assert json.loads(seen["input"]) == request and seen["env"]["GEMINI_API_KEY"] == "k" and seen["timeout"] == 420


@pytest.mark.parametrize("error", [subprocess.TimeoutExpired("x", 1),
                                   subprocess.CalledProcessError(1, "x", stderr="boom")])
def test_a_lost_rlm_process_still_logs_a_run(error, monkeypatch, caplog):
    def fail(cmd, **kwargs):
        raise error

    monkeypatch.setattr(source_analyzer, "get_settings", lambda: Settings(rlm_analyzer_python="/poc/venv/python"))
    monkeypatch.setattr(source_analyzer.subprocess, "run", fail)
    request = {"cutoff": {"episode": "ep02"}, "question": {"id": "T01", "text": "q"},
               "budget": {"max_usd": 2.0, "max_seconds": 600, "max_model_calls": 80}}
    with caplog.at_level("INFO", logger=source_analyzer.__name__):
        output = source_analyzer.run(request, chosen="rlm")
    log = output["run_log"]
    assert (output["status"], log["analyzer"], log["chunks_retrieved"], log["sub_calls"]) == ("FAILED", "rlm", 0, 0)
    assert "no output from the RLM process" in log["fallbacks"][0]
    assert '"question": "T01"' in caplog.text and '"status": "FAILED"' in caplog.text


def test_no_quality_profile_sets_it():
    assert all("source_analyzer" not in profile for profile in PROFILES.values())


def test_runs_record_which_analyzer_they_used():
    settings = Settings(source_analyzer="rlm")
    assert "source_analyzer" in rc3_env_config.recorded_keys(settings)
