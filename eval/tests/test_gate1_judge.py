"""Tests for the Gate 1 LLM-as-judge module (issue #338).

Every test uses a FAKE judge — no network, no openai SDK. The module must
import without openai installed, and OpenAIJudgeClient must construct
(model validation) without it; only .judge() needs the SDK.

Fixtures are organised per bias control:
  #1 position  — compare_pair cross-swap (always-A → tie+flip; content-pref → win)
  #2 verbosity — length_match truncates the longer; length_stats records deltas
  #3 self-pref — OpenAIJudgeClient(gemini) raises ValueError; non-gemini ok
  #4 rubric    — prompt embeds rubric + evidence-before-verdict; bad result → tie
  #5 calibrate — calibrate_judge accuracy + Cohen's kappa (kappa verified by hand)
  integration  — run_judge_gate1 writes a report; no-runs → exit 0; bad JSON → exit 1
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest

from eval.gates.gate1.judge import (
    JUDGE_RUBRIC,
    OpenAIJudgeClient,
    build_judge_prompt,
    calibrate_judge,
    compare_pair,
    length_match,
    length_stats,
    run_judge_gate1,
    _cohen_kappa,
    _parse_judge_text,
)
from eval.gates.gate1.schema import ModelRun, ModelScene


# ---------------------------------------------------------------------------
# Fake judges (no network / no SDK)
# ---------------------------------------------------------------------------


class AlwaysAJudge:
    """Always picks label 'A' regardless of content — pure position bias."""

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        return {"evidence": "I always pick A.", "verdict": "a"}


class ContentPreferenceJudge:
    """Prefers whichever labelled answer contains a marker substring.

    Lets a test assert a consistent underlying preference survives the swap.
    """

    def __init__(self, marker: str) -> None:
        self.marker = marker

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        # The user prompt labels answers "=== ANSWER A ===" / "=== ANSWER B ===".
        a_start = user_prompt.index("=== ANSWER A ===")
        b_start = user_prompt.index("=== ANSWER B ===")
        answer_a = user_prompt[a_start:b_start]
        answer_b = user_prompt[b_start:]
        if self.marker in answer_a:
            return {"evidence": f"A has {self.marker}.", "verdict": "a"}
        if self.marker in answer_b:
            return {"evidence": f"B has {self.marker}.", "verdict": "b"}
        return {"evidence": "neither", "verdict": "tie"}


class RecordingJudge:
    """Captures the prompts it is called with; returns a fixed verdict."""

    def __init__(self, verdict: str = "tie") -> None:
        self.verdict = verdict
        self.calls: list[tuple[str, str]] = []

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        self.calls.append((system_prompt, user_prompt))
        return {"evidence": "ok", "verdict": self.verdict}


class ScriptedJudge:
    """Returns winners keyed by which system's marker is in label A.

    Used for calibration: maps the rag_on marker presence in A to a chosen
    underlying preference so we can produce a known judge-vs-human label set.
    """

    def __init__(self, prefer_when_rag_marker: str) -> None:
        # underlying system this judge prefers: "rag_on" | "control" | "tie"
        self.pref = prefer_when_rag_marker

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        a_start = user_prompt.index("=== ANSWER A ===")
        b_start = user_prompt.index("=== ANSWER B ===")
        answer_a = user_prompt[a_start:b_start]
        # rag_on text always contains "RAGON"; control contains "CTRL".
        a_is_rag = "RAGON" in answer_a
        if self.pref == "tie":
            return {"evidence": "tie", "verdict": "tie"}
        want_rag = self.pref == "rag_on"
        # Pick label A iff A is the system we prefer.
        pick_a = (a_is_rag and want_rag) or (not a_is_rag and not want_rag)
        return {"evidence": "scripted", "verdict": "a" if pick_a else "b"}


# ---------------------------------------------------------------------------
# Run-dir / episode helpers (mirror test_gate1_bertscore conventions)
# ---------------------------------------------------------------------------


def _make_scene(index: int, text: str) -> ModelScene:
    return ModelScene(
        sceneIndex=index,
        sceneTitle=f"Scene {index}",
        hookType="H01",
        adaptationAction=None,
        flattened_text=text,
        clipCount=2,
    )


def _make_run(
    *,
    project_id: str,
    run_id: str,
    config: str,
    text: str,
) -> ModelRun:
    return ModelRun(
        run_id=run_id,
        config=config,  # type: ignore[arg-type]
        model="gemini-2.5-pro",
        git_sha="abc12345",
        project_id=project_id,
        genre="fantasy",
        rag_skipped=config == "control",
        captured_at=datetime.now(tz=timezone.utc),
        scenes=[_make_scene(0, text)],
    )


def _write_run_dir(
    runs_dir: Path,
    run_id: str,
    config: str,
    runs: dict[str, str],
) -> None:
    """Create runs_dir/run_id/ with a manifest + one ModelRun per project."""
    d = runs_dir / run_id
    d.mkdir(parents=True)
    (d / "manifest.json").write_text(
        json.dumps({"run_id": run_id, "config": config}), encoding="utf-8"
    )
    for project_id, text in runs.items():
        run = _make_run(project_id=project_id, run_id=run_id, config=config, text=text)
        (d / f"{project_id}.json").write_text(
            run.model_dump_json(indent=2), encoding="utf-8"
        )


# ===========================================================================
# Control #3 — judge must NOT be Gemini (self-preference)
# ===========================================================================


def test_control3_gemini_model_rejected() -> None:
    with pytest.raises(ValueError, match="[Gg]emini"):
        OpenAIJudgeClient(model="gemini-2.5-pro")
    with pytest.raises(ValueError):
        OpenAIJudgeClient(model="GEMINI-3-PRO-IMAGE")  # case-insensitive


def test_control3_non_gemini_constructs_without_sdk() -> None:
    # Construction must NOT require the openai package — only .judge() does.
    client = OpenAIJudgeClient(model="gpt-4o")
    assert client.model == "gpt-4o"
    assert client.max_tokens == 2048


# ===========================================================================
# Control #1 — position bias (cross-swap)
# ===========================================================================


def test_control1_always_a_judge_is_position_biased_tie() -> None:
    result = compare_pair("rag answer", "control answer", AlwaysAJudge())

    assert result["winner"] == "tie"
    assert result["position_flip"] is True
    assert result["consistent"] is False
    # Always-A means order1 verdict "a" -> rag_on, order2 verdict "a" -> control.
    assert result["order1_verdict"] == "a"
    assert result["order2_verdict"] == "a"
    assert result["order1_pref"] == "rag_on"
    assert result["order2_pref"] == "control"


def test_control1_consistent_content_preference_is_a_real_win() -> None:
    # Judge consistently prefers the rag_on content regardless of label.
    # Keep the two texts similar length so length-matching (control #2) does not
    # truncate the marker out of the longer answer.
    rag_on_text = "This SPECIALBEAT adaptation has a strong hook beat here."
    control_text = "This generic adaptation has a weakish hook beat here too."
    judge = ContentPreferenceJudge(marker="SPECIALBEAT")

    result = compare_pair(rag_on_text, control_text, judge)

    assert result["winner"] == "rag_on"
    assert result["position_flip"] is False
    assert result["consistent"] is True
    # order1: A=rag_on → judge picks "a"; order2: A=control,B=rag_on → picks "b".
    assert result["order1_verdict"] == "a"
    assert result["order2_verdict"] == "b"


def test_control1_both_orders_tie_is_consistent_tie() -> None:
    result = compare_pair("a", "b", RecordingJudge(verdict="tie"))
    assert result["winner"] == "tie"
    assert result["consistent"] is True
    assert result["position_flip"] is False


# ===========================================================================
# Control #2 — verbosity (length matching)
# ===========================================================================


def test_control2_length_match_truncates_longer() -> None:
    short = "Short answer."
    long = "Word " * 200  # ~1000 chars, far beyond tolerance

    out_a, out_b = length_match(long, short, tolerance=0.15)

    # The long one (A) is truncated; the short one (B) is unchanged.
    assert len(out_a) < len(long)
    assert out_b == short
    # Truncated to ~ shorter * (1 + tolerance).
    assert len(out_a) <= int(len(short) * 1.15)


def test_control2_length_match_within_tolerance_unchanged() -> None:
    a = "x" * 100
    b = "y" * 110  # 10% longer, within 15% tolerance

    out_a, out_b = length_match(a, b, tolerance=0.15)

    assert out_a == a
    assert out_b == b


def test_control2_length_stats_records_originals_and_deltas() -> None:
    stats = length_stats("one two three", "one")
    assert stats["a_chars"] == len("one two three")
    assert stats["b_chars"] == len("one")
    assert stats["char_delta"] == len("one two three") - len("one")
    assert stats["a_words"] == 3
    assert stats["b_words"] == 1
    assert stats["word_delta"] == 2


def test_control2_compare_pair_records_length_stats() -> None:
    long_rag = "RAG " * 100
    short_control = "Control."
    result = compare_pair(long_rag, short_control, RecordingJudge("tie"))
    stats = result["length_stats"]
    assert stats["a_chars"] == len(long_rag)
    assert stats["b_chars"] == len(short_control)
    assert "matched_rag_chars" in stats
    # rag_on was the longer side → it got truncated for judging.
    assert stats["matched_rag_chars"] < stats["a_chars"]


# ===========================================================================
# Control #4 — rubric + evidence-before-verdict
# ===========================================================================


def test_control4_prompt_contains_rubric_and_evidence_instruction() -> None:
    system, user = build_judge_prompt("Answer one.", "Answer two.", source_text="The source.")

    assert system == JUDGE_RUBRIC
    # Rubric demands reasoning BEFORE the verdict.
    assert "reasoning FIRST" in system
    assert "verdict LAST" in system
    assert "evidence" in system.lower()
    # User prompt embeds both labelled answers + source context.
    assert "=== ANSWER A ===" in user
    assert "=== ANSWER B ===" in user
    assert "Answer one." in user
    assert "Answer two." in user
    assert "The source." in user
    assert "BEFORE your verdict" in user


def test_control4_compare_pair_passes_rubric_to_judge() -> None:
    judge = RecordingJudge("a")
    compare_pair("rag", "control", judge)
    # Two calls (both orders); each got the rubric as the system prompt.
    assert len(judge.calls) == 2
    for system, _user in judge.calls:
        assert system == JUDGE_RUBRIC


def test_control4_missing_verdict_handled_gracefully() -> None:
    # Judge returns a dict with no usable verdict → treated as tie, no crash.
    class NoVerdictJudge:
        def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
            return {"evidence": "I forgot to decide."}

    result = compare_pair("rag", "control", NoVerdictJudge())
    assert result["winner"] == "tie"
    assert result["order1_verdict"] == "tie"


def test_control4_parse_judge_text_tolerates_fences_and_garbage() -> None:
    # Code-fenced JSON.
    fenced = '```json\n{"evidence": "because", "verdict": "B"}\n```'
    parsed = _parse_judge_text(fenced)
    assert parsed["verdict"] == "b"
    assert parsed["evidence"] == "because"

    # Garbage → tie with parse_error flag, never raises.
    junk = _parse_judge_text("not json at all")
    assert junk["verdict"] == "tie"
    assert junk["parse_error"] is True

    # Out-of-range verdict → tie.
    bad = _parse_judge_text('{"evidence": "x", "verdict": "MAYBE"}')
    assert bad["verdict"] == "tie"
    assert bad["parse_error"] is True


# ===========================================================================
# Control #5 — calibration on #312 human gold
# ===========================================================================


def test_control5_cohen_kappa_by_hand() -> None:
    # 4 pairs. human=[rag_on, control, tie, rag_on], judge=[rag_on, control, rag_on, rag_on]
    # p_o = 3/4 = 0.75 (pairs 0,1,3 agree).
    # marginals human: rag_on .5, control .25, tie .25
    #           judge: rag_on .75, control .25, tie 0
    # p_e = .5*.75 + .25*.25 + .25*0 = .4375
    # kappa = (.75-.4375)/(1-.4375) = .3125/.5625 = 0.5555...
    human = ["rag_on", "control", "tie", "rag_on"]
    judge = ["rag_on", "control", "rag_on", "rag_on"]
    kappa = _cohen_kappa(human, judge)
    assert kappa == pytest.approx(0.5555555, abs=1e-5)


def test_control5_cohen_kappa_perfect_and_empty() -> None:
    assert _cohen_kappa(["rag_on", "control"], ["rag_on", "control"]) == pytest.approx(1.0)
    assert _cohen_kappa([], []) is None


def test_control5_calibrate_judge_accuracy_and_kappa(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()

    # Two projects; rag_on text carries "RAGON", control carries "CTRL".
    _write_run_dir(
        runs_dir,
        "rag_on_abc12345_20260618_143022",
        "rag_on",
        {"IP_001": "RAGON adaptation alpha.", "IP_002": "RAGON adaptation beta."},
    )
    _write_run_dir(
        runs_dir,
        "control_abc12345_20260618_143022",
        "control",
        {"IP_001": "CTRL adaptation alpha.", "IP_002": "CTRL adaptation beta."},
    )

    # Human gold: both pairs won by rag_on.
    gold = [
        {"project_id": "IP_001", "human_winner": "rag_on"},
        {"project_id": "IP_002", "human_winner": "rag_on"},
    ]
    gold_path = tmp_path / "human_gold.json"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")

    # Scripted judge consistently prefers rag_on → matches both human labels.
    judge = ScriptedJudge(prefer_when_rag_marker="rag_on")

    result = calibrate_judge(
        gold_path,
        runs_dir,
        episodes_dir,
        judge=judge,
    )

    assert result["n_pairs"] == 2
    assert result["accuracy"] == pytest.approx(1.0)
    assert result["cohen_kappa"] == pytest.approx(1.0)
    assert result["calibrated"] is True
    assert all(p["judge_winner"] == "rag_on" for p in result["per_pair"])


def test_control5_calibrate_judge_skips_missing_projects(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    _write_run_dir(runs_dir, "rag_on_x", "rag_on", {"IP_001": "RAGON a."})
    _write_run_dir(runs_dir, "control_x", "control", {"IP_001": "CTRL a."})

    gold = [
        {"project_id": "IP_001", "human_winner": "rag_on"},
        {"project_id": "IP_999", "human_winner": "control"},  # not in runs
    ]
    gold_path = tmp_path / "g.json"
    gold_path.write_text(json.dumps(gold), encoding="utf-8")

    result = calibrate_judge(
        gold_path, runs_dir, episodes_dir, judge=ScriptedJudge("rag_on")
    )
    assert result["n_pairs"] == 1
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["project_id"] == "IP_999"


# ===========================================================================
# Integration — run_judge_gate1
# ===========================================================================


def test_integration_writes_report_with_winrate(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    _write_run_dir(
        runs_dir,
        "rag_on_abc12345_20260618_143022",
        "rag_on",
        {
            "IP_001": "SPECIALBEAT alpha adaptation with a clear hook.",
            "IP_002": "SPECIALBEAT beta adaptation with a clear hook.",
        },
    )
    _write_run_dir(
        runs_dir,
        "control_abc12345_20260618_143022",
        "control",
        {
            "IP_001": "Generic alpha adaptation with a duller hook.",
            "IP_002": "Generic beta adaptation with a duller hook.",
        },
    )

    judge = ContentPreferenceJudge(marker="SPECIALBEAT")

    run_judge_gate1(runs_dir, episodes_dir, results_dir, judge=judge)

    report_files = list(results_dir.glob("gate1-judge-*.json"))
    assert len(report_files) == 1
    report = json.loads(report_files[0].read_text(encoding="utf-8"))

    assert report["gate"] == "gate1"
    assert report["metric"] == "judge"
    assert report["calibrated"] is False
    assert "screening" in report["interpretation"].lower()
    assert report["bias_controls"]["calibration"]["calibrated"] is False
    # rag_on text carries SPECIALBEAT → both pairs win for rag_on.
    summary = report["summary"]
    assert summary["total_pairs"] == 2
    assert summary["rag_on_wins"] == 2
    assert summary["control_wins"] == 0
    assert summary["win_rate"] == pytest.approx(1.0)
    assert summary["position_flips"] == 0
    # All five bias controls documented.
    for key in (
        "position_bias",
        "verbosity_bias",
        "judge_not_gemini",
        "rubric_evidence",
        "calibration",
    ):
        assert key in report["bias_controls"]


def test_integration_position_flips_counted(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    _write_run_dir(runs_dir, "rag_on_x", "rag_on", {"IP_001": "rag text."})
    _write_run_dir(runs_dir, "control_x", "control", {"IP_001": "control text."})

    run_judge_gate1(runs_dir, episodes_dir, results_dir, judge=AlwaysAJudge())

    report = json.loads(
        list(results_dir.glob("gate1-judge-*.json"))[0].read_text(encoding="utf-8")
    )
    assert report["summary"]["position_flips"] == 1
    assert report["summary"]["ties"] == 1
    assert report["summary"]["win_rate"] is None  # no decisive pairs


def test_integration_no_runs_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    runs_dir.mkdir()
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    with pytest.raises(SystemExit) as exc_info:
        run_judge_gate1(runs_dir, episodes_dir, results_dir, judge=AlwaysAJudge())
    assert exc_info.value.code == 0


def test_integration_missing_one_config_exits_0(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"
    # Only a rag_on dir, no control dir.
    _write_run_dir(runs_dir, "rag_on_x", "rag_on", {"IP_001": "rag text."})

    with pytest.raises(SystemExit) as exc_info:
        run_judge_gate1(runs_dir, episodes_dir, results_dir, judge=AlwaysAJudge())
    assert exc_info.value.code == 0


def test_integration_malformed_run_json_exits_1(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    _write_run_dir(runs_dir, "rag_on_x", "rag_on", {"IP_001": "RAGON text."})
    # control dir with a bad JSON file.
    control_dir = runs_dir / "control_x"
    control_dir.mkdir(parents=True)
    (control_dir / "manifest.json").write_text(
        json.dumps({"config": "control"}), encoding="utf-8"
    )
    (control_dir / "IP_001.json").write_text("not valid json {{{", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        run_judge_gate1(runs_dir, episodes_dir, results_dir, judge=AlwaysAJudge())
    assert exc_info.value.code == 1

    report = json.loads(
        list(results_dir.glob("gate1-judge-*.json"))[0].read_text(encoding="utf-8")
    )
    assert report["summary"]["parse_errors"] == 1
    assert len(report["errors"]) == 1


def test_integration_manifest_excluded_from_matching(tmp_path: Path) -> None:
    runs_dir = tmp_path / "runs"
    episodes_dir = tmp_path / "episodes"
    episodes_dir.mkdir()
    results_dir = tmp_path / "results"

    _write_run_dir(
        runs_dir, "rag_on_x", "rag_on", {"IP_001": "SPECIALBEAT adaptation one."}
    )
    _write_run_dir(
        runs_dir, "control_x", "control", {"IP_001": "Generic dull adaptation A."}
    )

    run_judge_gate1(
        runs_dir, episodes_dir, results_dir, judge=ContentPreferenceJudge("SPECIALBEAT")
    )

    report = json.loads(
        list(results_dir.glob("gate1-judge-*.json"))[0].read_text(encoding="utf-8")
    )
    # manifest.json must NOT be treated as a project → exactly one pair.
    assert report["summary"]["total_pairs"] == 1
    assert report["summary"]["parse_errors"] == 0
