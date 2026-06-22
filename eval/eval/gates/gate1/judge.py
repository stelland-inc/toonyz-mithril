"""Gate 1 LLM-as-judge: RAG-on vs control A/B win-rate (issue #338).

Screens rag_on vs control whole-run model outputs pairwise with an LLM judge and
produces a rag_on-vs-control win-rate. FIVE bias controls are implemented in code:

  1. Position bias  — every pair is judged in BOTH label orders
     (A=rag_on,B=control) and (A=control,B=rag_on). A win counts only when the
     judge's underlying preference is consistent across both orders; a flip is
     recorded as a position-biased tie. ``compare_pair`` / ``position_flip``.
  2. Verbosity bias — the two answers are length-matched (the longer truncated
     toward the shorter, within a tolerance) before judging; original char/word
     lengths and deltas are recorded. ``length_match`` / ``length_stats``.
  3. Self-preference — the judge must NOT be Gemini (Mithril generates on
     Gemini). Enforced at ``OpenAIJudgeClient`` construction: a model id
     containing "gemini" raises ``ValueError``. Default judge = gpt-4o (OpenAI
     is a non-Gemini vendor, so control #3 holds).
  4. Rubric + evidence — the judge prompt embeds an explicit rubric and REQUIRES
     evidence/justification BEFORE the verdict; the structured result is
     ``{evidence, verdict}`` with verdict in {"A","B","tie"}. ``JUDGE_RUBRIC``.
  5. Calibration first — ``calibrate_judge`` scores the judge against #312 human
     gold (accuracy + Cohen's kappa). Until #312 gold exists the harness ships
     UNCALIBRATED / screening-only: the report carries ``"calibrated": false``
     plus a clear screening-only note.

The judge is injectable: any object with a ``.judge(system_prompt, user_prompt)
-> dict`` method (or matching callable) works, so tests pass a fake judge with no
network/SDK. ``OpenAIJudgeClient`` is the real implementation; it lazily
imports ``openai`` inside ``.judge`` so this module imports without the SDK.
"""
from __future__ import annotations

import json
import logging
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Protocol

from eval.gates.gate1.coverage import _join_model_output
from eval.gates.gate1.generate import load_episode_text
from eval.gates.gate1.schema import ModelRun

logger = logging.getLogger(__name__)

DEFAULT_JUDGE_MODEL = "gpt-4o"
DEFAULT_MAX_TOKENS = 2048

# Screening-only note surfaced in every report until #312 human gold calibrates
# the judge (control #5).
SCREENING_ONLY_NOTE = (
    "UNCALIBRATED / screening-only. The judge has not been calibrated against "
    "#312 human gold pairwise preferences, so the win-rate is a directional "
    "screening signal — NOT a validated quality verdict. Run calibrate_judge() "
    "against the #312 gold file and confirm acceptable accuracy + Cohen's kappa "
    "before treating these results as decision-grade."
)


# ---------------------------------------------------------------------------
# Rubric + prompt (control #4)
# ---------------------------------------------------------------------------


JUDGE_RUBRIC = """\
You are an impartial expert judge comparing two AI-generated story-adaptation \
outputs (call them Answer A and Answer B). Each output is a flattened scene \
breakdown adapting a source story into a short-form animated/video script.

Judge which answer is the better adaptation against this rubric, weighing all \
criteria together:

  1. Faithfulness — stays true to the source story's events, characters, and \
     tone; does not invent contradictory facts.
  2. Narrative coherence — scenes flow logically; cause and effect are clear.
  3. Hook / engagement — strong opening and cliffhanger beats that suit \
     short-form pacing.
  4. Adaptation craft — purposeful compression and shot/scene choices that \
     serve the medium, not mechanical copying.
  5. Specificity — concrete, vivid, and actionable scene direction rather than \
     vague filler.

Do NOT reward an answer merely for being longer or more verbose. The two \
answers have been length-matched; judge substance, not length.

You MUST write your reasoning FIRST and your verdict LAST. Cite specific \
evidence from each answer to justify the comparison before you commit to a \
verdict.

Return ONLY a single JSON object, no prose outside it, with exactly these keys:
  "evidence": a string of 2-5 sentences of justification, written BEFORE you \
decide, citing concrete details from Answer A and Answer B.
  "verdict": one of "A" (Answer A is better), "B" (Answer B is better), or \
"tie" (genuinely indistinguishable in quality).
"""


def build_judge_prompt(
    answer_a: str,
    answer_b: str,
    *,
    source_text: str = "",
) -> tuple[str, str]:
    """Return ``(system_prompt, user_prompt)`` for one judge call.

    The system prompt is the rubric (control #4). The user prompt embeds the two
    (already length-matched) answers labelled A and B, plus optional source
    context. The instruction to provide evidence before the verdict lives in the
    rubric and is restated in the user prompt.
    """
    parts: list[str] = []
    if source_text.strip():
        parts.append(
            "SOURCE STORY (context only — both answers adapt this):\n"
            f"{source_text.strip()}\n"
        )
    parts.append(f"=== ANSWER A ===\n{answer_a}\n")
    parts.append(f"=== ANSWER B ===\n{answer_b}\n")
    parts.append(
        "Compare Answer A and Answer B using the rubric. Write your evidence "
        "BEFORE your verdict. Return ONLY the JSON object {\"evidence\": ..., "
        "\"verdict\": \"A\"|\"B\"|\"tie\"}."
    )
    return JUDGE_RUBRIC, "\n".join(parts)


# ---------------------------------------------------------------------------
# Verbosity control (control #2)
# ---------------------------------------------------------------------------


def length_stats(text_a: str, text_b: str) -> dict[str, Any]:
    """Return original char/word counts and deltas for the two raw answers."""
    a_chars, b_chars = len(text_a), len(text_b)
    a_words, b_words = len(text_a.split()), len(text_b.split())
    return {
        "a_chars": a_chars,
        "b_chars": b_chars,
        "char_delta": a_chars - b_chars,
        "a_words": a_words,
        "b_words": b_words,
        "word_delta": a_words - b_words,
    }


def length_match(
    text_a: str,
    text_b: str,
    *,
    tolerance: float = 0.15,
) -> tuple[str, str]:
    """Length-match two answers by truncating the longer toward the shorter.

    Verbosity-bias control (#2): judges tend to prefer longer answers. If the
    longer answer exceeds the shorter by more than ``tolerance`` (fraction of the
    shorter's char length), truncate the longer to ``shorter * (1 + tolerance)``
    characters (on a word boundary where possible). If the two are already within
    tolerance, both are returned unchanged.

    Returns ``(text_a_out, text_b_out)`` in the original A/B order.
    """
    a_len, b_len = len(text_a), len(text_b)
    if a_len == 0 or b_len == 0:
        return text_a, text_b

    shorter_len = min(a_len, b_len)
    longer_len = max(a_len, b_len)
    allowed = int(shorter_len * (1.0 + tolerance))

    if longer_len <= allowed:
        return text_a, text_b

    def _truncate(text: str) -> str:
        cut = text[:allowed]
        # Prefer a word boundary so we don't end mid-token; keep at least 80%.
        space = cut.rfind(" ")
        if space >= int(allowed * 0.8):
            cut = cut[:space]
        return cut.rstrip()

    if a_len > b_len:
        return _truncate(text_a), text_b
    return text_a, _truncate(text_b)


# ---------------------------------------------------------------------------
# Judge seam (injectable)
# ---------------------------------------------------------------------------


class JudgeClient(Protocol):
    """Minimal judge interface — anything with this method can be a judge."""

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Return a parsed ``{"evidence": str, "verdict": "A"|"B"|"tie"}`` dict."""
        ...


def _validate_judge_model(model: str) -> None:
    """Raise ValueError if *model* is a Gemini model (self-preference control #3).

    Kept independent of the openai SDK so it is unit-testable without the
    package installed.
    """
    if "gemini" in model.lower():
        raise ValueError(
            f"Judge model {model!r} is a Gemini model. Mithril generates on "
            "Gemini, so a Gemini judge would self-prefer. Use a non-Gemini "
            f"judge (default: {DEFAULT_JUDGE_MODEL})."
        )


def _parse_judge_text(text: str) -> dict[str, Any]:
    """Parse a judge text block into ``{"evidence", "verdict"}``.

    Tolerant of markdown code fences. A missing/invalid verdict is coerced to a
    "tie" with the raw text preserved as evidence rather than crashing
    (control #4: graceful handling of malformed judge output).
    """
    cleaned = text.strip()
    if cleaned.startswith("```"):
        # Strip ```json ... ``` or ``` ... ``` fences.
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()

    try:
        obj = json.loads(cleaned)
    except (json.JSONDecodeError, ValueError):
        return {"evidence": text.strip(), "verdict": "tie", "parse_error": True}

    if not isinstance(obj, dict):
        return {"evidence": text.strip(), "verdict": "tie", "parse_error": True}

    verdict = str(obj.get("verdict", "")).strip().lower()
    if verdict not in {"a", "b", "tie"}:
        return {
            "evidence": str(obj.get("evidence", text.strip())),
            "verdict": "tie",
            "parse_error": True,
        }

    return {
        "evidence": str(obj.get("evidence", "")),
        "verdict": "a" if verdict == "a" else "b" if verdict == "b" else "tie",
    }


class OpenAIJudgeClient:
    """LLM judge backed by the OpenAI Python SDK (default gpt-4o).

    Construction validates the model name (control #3) WITHOUT importing the
    openai SDK, so a misconfigured Gemini judge fails fast and the validation is
    unit-testable in environments where openai is not installed. The SDK is
    imported lazily inside ``judge`` (mirrors ``translation._call_gemini``).
    """

    def __init__(
        self,
        model: str = DEFAULT_JUDGE_MODEL,
        api_key: str | None = None,
        *,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = 0.0,
    ) -> None:
        _validate_judge_model(model)  # control #3 — independent of the SDK
        self.model = model
        self._api_key = api_key
        self.max_tokens = max_tokens
        self.temperature = temperature

    def judge(self, system_prompt: str, user_prompt: str) -> dict[str, Any]:
        """Call the OpenAI model and return a parsed ``{"evidence", "verdict"}`` dict."""
        try:
            from openai import OpenAI  # type: ignore[import-not-found]
        except ImportError as e:
            raise ImportError(
                "openai is required for the LLM judge. "
                "Install it: pip install openai"
            ) from e

        api_key = self._api_key or os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise ValueError(
                "OpenAI API key required. Pass api_key or set "
                "OPENAI_API_KEY env var."
            )

        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=self.model,
            max_tokens=self.max_tokens,
            temperature=self.temperature,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        )

        text = response.choices[0].message.content or ""
        return _parse_judge_text(text)


def _call_judge(
    judge: JudgeClient | Any,
    system_prompt: str,
    user_prompt: str,
) -> dict[str, Any]:
    """Invoke a judge that exposes ``.judge`` or is itself callable."""
    if hasattr(judge, "judge"):
        return judge.judge(system_prompt, user_prompt)
    return judge(system_prompt, user_prompt)  # plain callable seam


# ---------------------------------------------------------------------------
# Pairwise comparison with position cross-swap (control #1)
# ---------------------------------------------------------------------------


def compare_pair(
    rag_on_text: str,
    control_text: str,
    judge: JudgeClient | Any,
    *,
    source_text: str = "",
    tolerance: float = 0.15,
) -> dict[str, Any]:
    """Compare rag_on vs control with position cross-swap + length matching.

    Position-bias control (#1): the judge runs in BOTH label orders —
      order 1: A=rag_on, B=control
      order 2: A=control, B=rag_on
    Each verdict is mapped back to the underlying system. The pair counts as a
    win only when both orders agree on the same underlying system; a
    disagreement (the judge prefers "A" in both orders, i.e. an inconsistent
    underlying preference) is a position-biased tie.

    Returns a dict with winner ("rag_on"|"control"|"tie"), consistent,
    position_flip, both order verdicts, length_stats, and evidence list.
    """
    stats = length_stats(rag_on_text, control_text)

    # Verbosity control (#2): length-match before judging.
    matched_rag, matched_control = length_match(
        rag_on_text, control_text, tolerance=tolerance
    )
    stats["matched_rag_chars"] = len(matched_rag)
    stats["matched_control_chars"] = len(matched_control)

    # Order 1: A = rag_on, B = control
    sys1, usr1 = build_judge_prompt(matched_rag, matched_control, source_text=source_text)
    res1 = _call_judge(judge, sys1, usr1)
    verdict1 = res1.get("verdict", "tie")

    # Order 2: A = control, B = rag_on
    sys2, usr2 = build_judge_prompt(matched_control, matched_rag, source_text=source_text)
    res2 = _call_judge(judge, sys2, usr2)
    verdict2 = res2.get("verdict", "tie")

    # Map each order's label verdict to the underlying system.
    # order 1: "a" -> rag_on, "b" -> control
    pref1 = {"a": "rag_on", "b": "control", "tie": "tie"}[verdict1]
    # order 2: "a" -> control, "b" -> rag_on
    pref2 = {"a": "control", "b": "rag_on", "tie": "tie"}[verdict2]

    consistent = pref1 == pref2
    # A position flip = the judge picked the same LABEL (A or B) in both orders,
    # i.e. it preferred opposite underlying systems. That is the classic
    # position-bias signature.
    position_flip = (
        verdict1 in {"a", "b"}
        and verdict2 in {"a", "b"}
        and pref1 != pref2
    )

    if consistent:
        winner = pref1  # rag_on / control / tie (both orders said tie)
    else:
        winner = "tie"  # inconsistent → position-biased tie

    return {
        "winner": winner,
        "consistent": consistent,
        "position_flip": position_flip,
        "order1_verdict": verdict1,
        "order2_verdict": verdict2,
        "order1_pref": pref1,
        "order2_pref": pref2,
        "length_stats": stats,
        "evidence": [
            {"order": 1, "labels": "A=rag_on,B=control", "evidence": res1.get("evidence", "")},
            {"order": 2, "labels": "A=control,B=rag_on", "evidence": res2.get("evidence", "")},
        ],
    }


# ---------------------------------------------------------------------------
# Run-dir discovery
# ---------------------------------------------------------------------------


def _read_manifest_config(run_dir: Path) -> str | None:
    """Return the ``config`` field from a run dir's manifest.json, or None."""
    manifest_path = run_dir / "manifest.json"
    if not manifest_path.exists():
        return None
    try:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return None
    config = raw.get("config")
    return str(config) if config in ("rag_on", "control") else None


def _load_runs_by_project(run_dir: Path, errors: list[dict[str, str]]) -> dict[str, ModelRun]:
    """Load all ModelRun files in a run dir, keyed by project_id (manifest excluded)."""
    out: dict[str, ModelRun] = {}
    for fpath in sorted(run_dir.glob("*.json")):
        if fpath.name == "manifest.json":
            continue
        try:
            raw = json.loads(fpath.read_text(encoding="utf-8"))
            run = ModelRun.model_validate(raw)
        except Exception as exc:
            errors.append({"file": str(fpath), "error": str(exc)})
            continue
        out[run.project_id] = run
    return out


# ---------------------------------------------------------------------------
# Dataset runner
# ---------------------------------------------------------------------------


def run_judge_gate1(
    runs_dir: str | Path,
    episodes_dir: str | Path,
    results_dir: str | Path,
    *,
    judge: JudgeClient | Any | None = None,
    model: str = DEFAULT_JUDGE_MODEL,
    tolerance: float = 0.15,
    run_id_filter: str | None = None,
) -> None:
    """LLM-as-judge A/B screening of rag_on vs control whole-run outputs.

    Discovers the rag_on run dir and the control run dir (by each manifest's
    ``config``), matches ModelRun files by project_id across the two, builds
    whole-run text for each, and runs ``compare_pair`` (position cross-swap +
    length match). Aggregates a rag_on-vs-control win-rate and writes
    ``gate1-judge-<ts>.json``.

    When ``judge`` is None an ``OpenAIJudgeClient(model)`` is constructed
    lazily (so a Gemini model fails fast via control #3).
    """
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)
    results_dir = Path(results_dir)
    results_dir.mkdir(parents=True, exist_ok=True)

    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.exists() else []
    if run_id_filter:
        run_dirs = [d for d in run_dirs if d.name == run_id_filter]

    if not run_dirs:
        print(f"[eval][gate1-judge] No run directories found in {runs_dir.resolve()}")
        sys.exit(0)

    # --- discover the rag_on and control run dirs ---
    rag_on_dir: Path | None = None
    control_dir: Path | None = None
    for d in run_dirs:
        config = _read_manifest_config(d)
        if config == "rag_on" and rag_on_dir is None:
            rag_on_dir = d
        elif config == "control" and control_dir is None:
            control_dir = d

    if rag_on_dir is None or control_dir is None:
        print(
            "[eval][gate1-judge] Need one rag_on run dir and one control run dir "
            f"(found rag_on={rag_on_dir is not None}, control={control_dir is not None}). "
            "Run gate1-generate for both configs first."
        )
        sys.exit(0)

    errors: list[dict[str, str]] = []
    rag_on_runs = _load_runs_by_project(rag_on_dir, errors)
    control_runs = _load_runs_by_project(control_dir, errors)

    shared_projects = sorted(set(rag_on_runs) & set(control_runs))

    if judge is None:
        # Lazy construct — control #3 validates the model name here.
        judge = OpenAIJudgeClient(model=model)
    judge_model = getattr(judge, "model", model)

    pair_results: list[dict[str, Any]] = []
    rag_on_wins = 0
    control_wins = 0
    ties = 0
    position_flips = 0

    for project_id in shared_projects:
        rag_on_text = _join_model_output(rag_on_runs[project_id])
        control_text = _join_model_output(control_runs[project_id])
        source_text, _ = load_episode_text(project_id, episodes_dir)

        logger.info("Judging rag_on vs control for project %s …", project_id)
        result = compare_pair(
            rag_on_text,
            control_text,
            judge,
            source_text=source_text,
            tolerance=tolerance,
        )
        result["project_id"] = project_id
        result["genre"] = rag_on_runs[project_id].genre
        pair_results.append(result)

        if result["position_flip"]:
            position_flips += 1
        winner = result["winner"]
        if winner == "rag_on":
            rag_on_wins += 1
        elif winner == "control":
            control_wins += 1
        else:
            ties += 1

    decisive = rag_on_wins + control_wins
    win_rate = (rag_on_wins / decisive) if decisive else None

    ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%S")
    report: dict[str, Any] = {
        "run_at": datetime.now(tz=timezone.utc).isoformat(),
        "runs_dir": str(runs_dir.resolve()),
        "gate": "gate1",
        "metric": "judge",
        "method": (
            "LLM-as-judge pairwise A/B (rag_on vs control whole-run text), "
            "position cross-swap + verbosity length-match"
        ),
        "judge_model": judge_model,
        "calibrated": False,
        "interpretation": SCREENING_ONLY_NOTE,
        "bias_controls": {
            "position_bias": (
                "Each pair judged in BOTH label orders (A=rag_on,B=control) and "
                "(A=control,B=rag_on); a win counts only when the judge's "
                "underlying preference is consistent across orders, otherwise a "
                "tie (position-biased). position_flips tracked."
            ),
            "verbosity_bias": (
                "Answers length-matched before judging (longer truncated toward "
                f"shorter within tolerance={tolerance}); original char/word "
                "lengths + deltas recorded per pair in length_stats."
            ),
            "judge_not_gemini": (
                f"Judge model is {judge_model} (NOT Gemini). Mithril generates on "
                "Gemini; a Gemini judge is rejected at construction time."
            ),
            "rubric_evidence": (
                "Judge prompt embeds an explicit rubric and requires evidence "
                "BEFORE the verdict; structured result is {evidence, verdict}."
            ),
            "calibration": {
                "calibrated": False,
                "note": SCREENING_ONLY_NOTE,
            },
        },
        "summary": {
            "total_pairs": len(pair_results),
            "rag_on_wins": rag_on_wins,
            "control_wins": control_wins,
            "ties": ties,
            "position_flips": position_flips,
            "win_rate": win_rate,
            "parse_errors": len(errors),
            "rag_on_run_id": rag_on_dir.name,
            "control_run_id": control_dir.name,
        },
        "runs": pair_results,
        "errors": errors,
    }

    out_path = results_dir / f"gate1-judge-{ts}.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(
        f"[eval][gate1-judge] Judged {len(pair_results)} pair(s): "
        f"rag_on={rag_on_wins}  control={control_wins}  ties={ties}  "
        f"flips={position_flips}  ({len(errors)} parse error(s))."
    )
    if win_rate is not None:
        print(f"[eval][gate1-judge] rag_on win-rate = {win_rate:.3f} (decisive pairs only).")
    print("[eval][gate1-judge] NOTE: " + SCREENING_ONLY_NOTE)
    if errors:
        print(f"[eval][gate1-judge] {len(errors)} file(s) failed to parse:")
        for e in errors:
            print(f"  {e['file']}: {e['error']}")
    print(f"[eval][gate1-judge] Report written to {out_path}")

    if errors:
        sys.exit(1)


# ---------------------------------------------------------------------------
# Calibration on #312 human gold (control #5)
# ---------------------------------------------------------------------------


def _cohen_kappa(labels_a: list[str], labels_b: list[str]) -> float | None:
    """Cohen's kappa for two parallel label lists (pure stdlib).

    Returns None if there are no items. Returns 1.0 when both raters agree on
    everything (including the degenerate single-category case).
    """
    n = len(labels_a)
    if n == 0:
        return None

    categories = sorted(set(labels_a) | set(labels_b))
    # Observed agreement.
    agree = sum(1 for x, y in zip(labels_a, labels_b) if x == y)
    p_o = agree / n

    # Expected agreement by chance.
    p_e = 0.0
    for c in categories:
        pa = labels_a.count(c) / n
        pb = labels_b.count(c) / n
        p_e += pa * pb

    if math.isclose(p_e, 1.0):
        # Both raters used a single category → perfect-by-construction agreement.
        return 1.0 if math.isclose(p_o, 1.0) else 0.0

    return (p_o - p_e) / (1.0 - p_e)


def calibrate_judge(
    human_gold_path: str | Path,
    runs_dir: str | Path,
    episodes_dir: str | Path,
    *,
    judge: JudgeClient | Any | None = None,
    model: str = DEFAULT_JUDGE_MODEL,
    tolerance: float = 0.15,
) -> dict[str, Any]:
    """Calibrate the judge against #312 human-gold pairwise preferences (control #5).

    The human-gold file is a JSON list of
    ``{"project_id": str, "human_winner": "rag_on"|"control"|"tie"}``.
    For each entry the judge runs ``compare_pair`` on the same rag_on/control run
    pair and the judge winner is compared to the human winner. Returns an
    agreement dict with accuracy + Cohen's kappa.
    """
    human_gold_path = Path(human_gold_path)
    runs_dir = Path(runs_dir)
    episodes_dir = Path(episodes_dir)

    gold_raw = json.loads(human_gold_path.read_text(encoding="utf-8"))
    if isinstance(gold_raw, dict) and "pairs" in gold_raw:
        gold_raw = gold_raw["pairs"]

    # Discover rag_on/control run dirs once.
    run_dirs = sorted(d for d in runs_dir.iterdir() if d.is_dir()) if runs_dir.exists() else []
    rag_on_dir: Path | None = None
    control_dir: Path | None = None
    for d in run_dirs:
        config = _read_manifest_config(d)
        if config == "rag_on" and rag_on_dir is None:
            rag_on_dir = d
        elif config == "control" and control_dir is None:
            control_dir = d

    errors: list[dict[str, str]] = []
    rag_on_runs = _load_runs_by_project(rag_on_dir, errors) if rag_on_dir else {}
    control_runs = _load_runs_by_project(control_dir, errors) if control_dir else {}

    if judge is None:
        judge = OpenAIJudgeClient(model=model)
    judge_model = getattr(judge, "model", model)

    human_labels: list[str] = []
    judge_labels: list[str] = []
    per_pair: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    for entry in gold_raw:
        project_id = entry["project_id"]
        human_winner = str(entry["human_winner"]).strip().lower()

        if project_id not in rag_on_runs or project_id not in control_runs:
            skipped.append(
                {"project_id": project_id, "reason": "missing rag_on or control run"}
            )
            continue

        rag_on_text = _join_model_output(rag_on_runs[project_id])
        control_text = _join_model_output(control_runs[project_id])
        source_text, _ = load_episode_text(project_id, episodes_dir)

        result = compare_pair(
            rag_on_text,
            control_text,
            judge,
            source_text=source_text,
            tolerance=tolerance,
        )
        judge_winner = result["winner"]

        human_labels.append(human_winner)
        judge_labels.append(judge_winner)
        per_pair.append(
            {
                "project_id": project_id,
                "human_winner": human_winner,
                "judge_winner": judge_winner,
                "agree": human_winner == judge_winner,
                "position_flip": result["position_flip"],
            }
        )

    n = len(human_labels)
    accuracy = (
        sum(1 for h, j in zip(human_labels, judge_labels) if h == j) / n if n else None
    )
    kappa = _cohen_kappa(human_labels, judge_labels)

    return {
        "judge_model": judge_model,
        "n_pairs": n,
        "accuracy": accuracy,
        "cohen_kappa": kappa,
        "per_pair": per_pair,
        "skipped": skipped,
        "errors": errors,
        "human_gold_path": str(human_gold_path),
        # Calibration was RUN here; this dict is the evidence the screening-only
        # gate (calibrated:false in run_judge_gate1) can be lifted once accuracy
        # + kappa clear the project's bar.
        "calibrated": n > 0,
    }
