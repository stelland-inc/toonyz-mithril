"""RLM PoC (P1-8): the one place that asks which source analyzer is on, so a run can never mix them up.

``source_analyzer`` is ``none`` (default), ``rag`` or ``rlm``. The analyzers share one contract
(``poc/rlm-analyzer/analyzer.schema.json``): source, cutoff, question and budget in; ``rc3_step3_facts``-shaped candidates
and a run log out. Candidates are never written as facts here: they go through ``rc3_step3_facts`` (P1-10).

``none`` runs nothing and returns ``None``, so a caller that gets ``None`` does exactly what it did before this switch.
``rag`` runs in this process (``app/services/source_rag.py``). ``rlm`` runs the PoC analyzer (``poc/rlm-analyzer/rlm_analyzer.py``) as its own process in the PoC venv: request JSON
on stdin, output JSON on stdout. Where that file or ``rlm_analyzer_python`` is missing (production), it is refused.
"""

from __future__ import annotations

import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.core import rc3_step3_facts as facts

logger = logging.getLogger(__name__)

NONE, RAG, RLM = "none", "rag", "rlm"
MODES = (NONE, RAG, RLM)
RLM_SCRIPT = Path(__file__).resolve().parents[3] / "poc" / "rlm-analyzer" / "rlm_analyzer.py"
# Container start and teardown on top of the request's own seconds cap, which the analyzer enforces.
RLM_SETUP_SECONDS = 120


class AnalyzerNotBuilt(NotImplementedError):
    """The chosen analyzer cannot run here (its PoC files or settings are missing)."""


def mode() -> str:
    return get_settings().source_analyzer


def run(request: dict[str, Any], *, chosen: str | None = None) -> dict[str, Any] | None:
    """Run the chosen analyzer on one request (the schema's ``input``). ``None`` when the switch is ``none``."""
    chosen = mode() if chosen is None else chosen
    if chosen == NONE:
        return None
    if chosen not in MODES:
        raise ValueError(f"unknown source analyzer {chosen!r}; use one of {MODES}")
    if chosen == RLM:
        output = _run_rlm(request)
    else:
        from app.services import source_rag

        output = source_rag.analyze(request, api_key=get_settings().gemini_api_key or os.environ.get("GEMINI_API_KEY", ""))
    # P2-4: one line per run, the same for both analyzers.
    logger.info("source_analyzer run %s", json.dumps(
        {"question": request["question"]["id"], "cutoff": request["cutoff"]["episode"], "status": output["status"],
         **output["run_log"]}, ensure_ascii=False))
    return output


def _run_rlm(request: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.rlm_analyzer_python or not RLM_SCRIPT.exists():
        raise AnalyzerNotBuilt("source_analyzer=rlm needs the PoC: rlm_analyzer_python and poc/rlm-analyzer")
    env = dict(os.environ)
    if settings.gemini_api_key:
        env["GEMINI_API_KEY"] = settings.gemini_api_key
    seconds = (request.get("budget") or {}).get("max_seconds") or 0
    started = time.monotonic()
    try:
        done = subprocess.run([settings.rlm_analyzer_python, str(RLM_SCRIPT)],
                              input=json.dumps(request, ensure_ascii=False), capture_output=True, text=True, env=env,
                              check=True, timeout=seconds + RLM_SETUP_SECONDS)
        return json.loads(done.stdout)
    except subprocess.CalledProcessError as exc:
        reason = f"exit {exc.returncode}: {(exc.stderr or '').strip()[-200:]}"
    except (subprocess.TimeoutExpired, json.JSONDecodeError) as exc:
        reason = type(exc).__name__
    return _lost_run(request, started, reason)


def _lost_run(request: dict[str, Any], started: float, reason: str) -> dict[str, Any]:
    """FAILED, with the usual run log, for an RLM process that gave no output."""
    from app.services import source_rag

    shared = source_rag._shared()
    meter = shared.Meter(request["budget"], shared.MODEL)
    meter.started = started
    log = shared.run_log(meter, RLM, shared.MODEL, [f"no output from the RLM process, tokens and USD unknown: {reason}"])
    return shared.finish([], log, "FAILED", [])


def as_facts(request: dict[str, Any], output: dict[str, Any], *, at: str, by: str = "model:source_analyzer") -> list[dict[str, Any]]:
    """P1-10: the only way analyzer output becomes facts. ``[{subject, field, fact}]``; the caller places them.

    Quotes are checked by code (``facts.source``): one it cannot find becomes ``suggested`` with ``unverified``. A STOPPED
    or FAILED run has no candidates, so it gives ``[]``. Nothing is written anywhere here. Only episodes up to the cutoff
    are looked at, so a quote from a later one is not found (T10, whatever the analyzer did); a cutoff that names no
    episode of the source raises ValueError.
    """
    names = [e["episode"] for e in request["source"]]
    seen = request["source"][: names.index(request["cutoff"]["episode"]) + 1]
    episodes = {e["episode"]: e["paragraphs"] for e in seen}
    out = []
    for c in output["candidates"]:
        if c["origin"] == facts.UNKNOWN:
            fact = facts.unknown()
        elif c["origin"] == facts.SUGGESTED:
            fact = facts.suggested(c["text"], by=by, at=at)
        else:  # source (the schema allows no other origin here)
            ev = c["evidence"]
            fact = facts.source(c["text"], quote=ev["quote"], paragraph=ev["paragraph"], episode=ev["episode"],
                                paragraphs=episodes.get(ev["episode"], []), by=by, at=at)
        out.append({"subject": c["subject"], "field": c["field"], "fact": fact})
    return out
