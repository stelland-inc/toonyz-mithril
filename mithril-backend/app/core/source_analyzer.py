"""RLM PoC (P1-8): the one place that asks which source analyzer is on, so a run can never mix them up.

``source_analyzer`` is ``none`` (default), ``rag`` or ``rlm``. The analyzers share one contract
(``poc/rlm-analyzer/analyzer.schema.json``): source, cutoff, question and budget in; ``rc3_step3_facts``-shaped candidates
and a run log out. Candidates are never written as facts here: they go through ``rc3_step3_facts`` (P1-10).

``none`` runs nothing and returns ``None``, so a caller that gets ``None`` does exactly what it did before this switch.
"""

from __future__ import annotations

from typing import Any

from app.config import get_settings

NONE, RAG, RLM = "none", "rag", "rlm"
MODES = (NONE, RAG, RLM)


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
    raise AnalyzerNotBuilt(f"source_analyzer={chosen} is not built yet")
