"""RLM PoC (P1-8): the one place that asks which source analyzer is on, so a run can never mix them up.

``source_analyzer`` is ``none`` (default), ``rag`` or ``rlm``. The analyzers share one contract
(``poc/rlm-analyzer/analyzer.schema.json``): source, cutoff, question and budget in; ``rc3_step3_facts``-shaped candidates
and a run log out. Candidates are never written as facts here: they go through ``rc3_step3_facts`` (P1-10).

``none`` runs nothing and returns ``None``, so a caller that gets ``None`` does exactly what it did before this switch.
``rag`` runs in this process (``app/services/source_rag.py``). ``rlm`` runs the PoC analyzer (``poc/rlm-analyzer/rlm_analyzer.py``) as its own process in the PoC venv: request JSON
on stdin, output JSON on stdout. Where that file or ``rlm_analyzer_python`` is missing (production), it is refused.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import time
from datetime import UTC, datetime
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
# P2-12: the one question a script run asks, the same for both analyzers; ``{n}`` is the episode being written.
SCRIPT_QUESTION = ("{n}화 각본을 쓰는 작가가 이전 화들에서 알아야 할 것은 무엇인가? 인물의 정체와 별명, 인물 관계의 현재 상태, "
                   "세계의 규칙, 아직 풀리지 않은 복선, 누가 무엇을 알고 있는지를 답하라.")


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


def _in_conflict(found: list[dict[str, Any]]) -> set[tuple[str, str]]:
    """The ``(subject, field)`` pairs whose story facts say different things, by ``facts.add_statement``'s own rule.

    shortcut: texts are compared as words, so two compatible facts under one field are held back too, and a conflict
    under differently named subjects or fields is missed; compare meaning if real runs show either.
    """
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for f in found:
        key = _key(f)
        merged[key] = facts.add_statement(merged[key], f["fact"]) if key in merged else f["fact"]
    return {key for key, fact in merged.items() if facts.open_conflicts(fact)}


def _key(found: dict[str, Any]) -> tuple[str, str]:
    return facts.plain(found["subject"]), facts.plain(found["field"])


async def for_script(project_id: str, text: str, part_index: int | None) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """P2-12: ``(facts for 01 and 02, the run doc record)`` of one script run; ``([], None)`` with the switch off.

    ``text`` is the episode being written, part ``part_index`` of the project; no later part is read.

    Only facts whose quote code found (``source``) are sent, without owner approval (decided 2026-12-22). Facts
    that conflict are all held back (T09, decided 2026-12-23) and kept in the record as ``heldBack``. Paragraph IDs are
    left out: they restart per episode, so 02 would read them as the current text's. Any failure leaves the script as
    if the switch were off, and the record says so (P4-5 marks such a run invalid).
    """
    chosen = mode()
    if chosen == NONE:
        return [], None
    try:
        from app.services import source_corpus, source_rag

        corpus = await source_corpus.load_series(project_id, text, part_index)
        names = [e["episode"] for e in corpus["source"]]
        request = {"source": corpus["source"], "cutoff": {"episode": names[-1]},
                   "question": {"id": "SCRIPT", "text": SCRIPT_QUESTION.format(n=len(names))},
                   "budget": dict(source_rag._shared().BUDGET)}
        # shortcut: the analyzer's USD is in the record only, not on the credits ledger; book it if it leaves the PoC.
        output = await asyncio.to_thread(run, request, chosen=chosen)
        found = [f for f in as_facts(request, output, at=datetime.now(UTC).isoformat())
                 if f["fact"]["origin"] == facts.SOURCE]
        conflicts = _in_conflict(found)
        sent, held = [], []
        for f in found:
            (held if _key(f) in conflicts else sent).append(
                {"episode": names.index(f["fact"]["evidence"]["episode"]) + 1, "subject": f["subject"],
                 "field": f["field"], "text": f["fact"]["text"]})
        return sent, {"analyzer": chosen, "status": output["status"], "facts": sent, "heldBack": held, "runLog": output["run_log"],
                      "textDigests": corpus["textDigests"]}
    except Exception as exc:
        logger.warning("source_analyzer for the script of %s failed", project_id, exc_info=True)
        return [], {"analyzer": chosen, "status": "FAILED", "facts": [], "error": f"{type(exc).__name__}: {exc}"[:300]}
