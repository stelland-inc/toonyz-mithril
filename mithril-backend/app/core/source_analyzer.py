"""RLM PoC (P1-8): the one place that asks which source analyzer is on, so a run can never mix them up.

``source_analyzer`` is ``none`` (default), ``rag`` or ``rlm``. The analyzers share one contract
(``poc/rlm-analyzer/analyzer.schema.json``): source, cutoff, question and budget in; ``rc3_step3_facts``-shaped candidates
and a run log out. Candidates are never written as facts here: they go through ``rc3_step3_facts`` (P1-10).

``none`` runs nothing and returns ``None``, so a caller that gets ``None`` does exactly what it did before this switch.
``rlm`` runs the PoC analyzer (``poc/rlm-analyzer/rlm_analyzer.py``) as its own process in the PoC venv: request JSON
on stdin, output JSON on stdout. Where that file or ``rlm_analyzer_python`` is missing (production), it is refused.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from app.config import get_settings

NONE, RAG, RLM = "none", "rag", "rlm"
MODES = (NONE, RAG, RLM)
RLM_SCRIPT = Path(__file__).resolve().parents[3] / "poc" / "rlm-analyzer" / "rlm_analyzer.py"
# Container start and teardown on top of the request's own seconds cap, which the analyzer enforces.
RLM_SETUP_SECONDS = 120


class AnalyzerNotBuilt(NotImplementedError):
    """The chosen analyzer has no implementation yet (rlm: P1-9, rag: P2-3)."""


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
        return _run_rlm(request)
    raise AnalyzerNotBuilt(f"source_analyzer={chosen} is not built yet")


def _run_rlm(request: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    if not settings.rlm_analyzer_python or not RLM_SCRIPT.exists():
        raise AnalyzerNotBuilt("source_analyzer=rlm needs the PoC: rlm_analyzer_python and poc/rlm-analyzer")
    env = dict(os.environ)
    if settings.gemini_api_key:
        env["GEMINI_API_KEY"] = settings.gemini_api_key
    seconds = (request.get("budget") or {}).get("max_seconds") or 0
    done = subprocess.run([settings.rlm_analyzer_python, str(RLM_SCRIPT)], input=json.dumps(request, ensure_ascii=False),
                          capture_output=True, text=True, env=env, check=True, timeout=seconds + RLM_SETUP_SECONDS)
    return json.loads(done.stdout)
