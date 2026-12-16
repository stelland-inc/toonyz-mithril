"""#1079 C2, S3, S4, S6: what the reflector reads, and the reflect and merge calls.

The reflector reads a parent's failures on a batch of train cases, with every name and entity ID replaced by a neutral
label (``인물A``, ``장소A``, ``물건A``), numbered per case. The input builder takes train results and train cases
only: it has no held-out argument and never reads the held-out names file (G5).

The model calls go through an ``ask`` callable, so tests pass a fake; ``gemini_ask`` is the real one, on the eval's own
Gemini key (#1078 S11).
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from scripts.rc3_eval.ids import ENTITY_ID, ENTITY_ID_WORD
from scripts.rc3_optimizer.candidate import Candidate, Edit, EditError, Line, Store, apply_edit

EVAL_KEY_ENV = "RC3_EVAL_GEMINI_API_KEY"
LOG_LIMIT = 20
TEMPERATURE = 0.7  # a reflector that proposes the same edit every time isn't searching

# (template, prompt, schema) -> reply
Ask = Callable[[Any, str, dict[str, Any]], Awaitable[dict[str, Any]]]

# Glossary types and entity-ID prefixes -> the neutral label's word.
_KIND_BY_TYPE = {"CHARACTER": "인물", "LOCATION": "장소", "PLACE": "장소", "ITEM": "물건"}
_KIND_BY_PREFIX = {"C": "인물", "L": "장소", "I": "물건"}
_OTHER = "대상"


# --- failures (S4) ---------------------------------------------------------------------------------------------------


def _mean(xs: Iterable[float | None]) -> float | None:
    known = [x for x in xs if x is not None]
    return sum(known) / len(known) if known else None


def _badness(key: str, value: float | None) -> float | None:
    """How close a guardrail metric is to its worst, 0 to 1: ``1 - score`` for a score, the count or distance capped
    at 1 for the rest."""
    from scripts.rc3_eval import stats

    value = stats.metric_value(key, value)
    if value is None:
        return None
    return 1.0 - value if stats.DIRECTION[key] == "higher" else min(1.0, value)


def failures(case: Any, runs: list[dict[str, Any]], objective: Any) -> dict[str, Any] | None:
    """One case's failures over its scored runs (S4), names still in; ``None`` when no run was scored.

    Keeps answers graded partial or wrong with the judge's reason, missed moments, locked lines missing or with the
    wrong speaker, a lost ending, check and fidelity codes, the mean objective, and the guardrail closest to its worst
    (``weakest``).
    """
    from scripts.rc3_eval import agreement, report
    from scripts.rc3_eval import objective as objective_mod

    scored =[r for r in runs if r.get("status") == "scored" and r.get("scores")]
    if not scored:
        return None
    questions = {q.id: q.q for q in case.answer_key.questions}
    moments = {m.id: m.description for m in case.contract.required_moments}
    answers: dict[tuple[str, str], dict[str, str]] = {}
    missed: dict[str, str] = {}
    locked: dict[str, dict[str, str]] = {}
    codes: set[str] = set()
    ending_lost = False
    values: list[float | None] = []
    metric_rows = []
    for run in scored:
        scores = run["scores"]
        metric_rows.append(report.metrics(scores))  # raw: _badness converts length itself
        # The objective reads length as |ratio - 1|, not the raw ratio in metric_rows.
        values.append(objective_mod.value(objective, agreement.run_values(scores)) if objective else None)
        for q in scores["questions"]["questions"]:
            if q["grade"] in ("partial", "wrong"):
                answers.setdefault((q["id"], q["grade"]), {
                    "question": questions.get(q["id"], q["id"]), "answer": q["answer"], "grade": q["grade"],
                    "reason": q["reason"],
                })
        for mid, covered in (scores["moments"].get("items") or {}).items():
            if not covered:
                missed[mid] = moments.get(mid, mid)
        for line in scores["locked_lines"].get("items") or []:
            if line["status"] != "kept":
                locked.setdefault(line["text"], {"text": line["text"], "status": line["status"]})
        ending_lost |= scores["ending"].get("kept") is False
        codes.update(scores["errors"].get("codes") or [])
    weakest = None
    if objective and objective.guardrails:
        ranked = [
            (b, key) for key in objective.guardrails
            if (b := _badness(key, _mean(row.get(key) for row in metric_rows))) is not None
        ]
        weakest = max(ranked)[1] if ranked else None
    return {
        "case_id": case.case_id,
        "genre": case.genre,
        "objective": _mean(values),
        "weakest": weakest,
        "answers": list(answers.values()),
        "missed_moments": list(missed.values()),
        "locked_lines": list(locked.values()),
        "ending_lost": ending_lost,
        "codes": sorted(codes),
    }


# --- neutral labels --------------------------------------------------------------------------------------------------


def _letters(n: int) -> str:
    """0 -> A, 25 -> Z, 26 -> AA."""
    out = ""
    n += 1
    while n:
        n, rem = divmod(n - 1, 26)
        out = chr(65 + rem) + out
    return out


def case_terms(glossary: Any, entity_names: dict[str, str] | None = None) -> dict[str, str]:
    """Every name and entity ID of one case -> the key of the entity it stands for (its first variant's ID).

    All variants of a glossary entity share its key, so the entity reads as one label however it is named; a
    StoryPack display name maps to its entity ID's key.
    """
    from app.core.rc3_script import glossary_entries

    terms: dict[str, str] = {}
    entity_key: dict[tuple[str, str], str] = {}
    for row in glossary_entries(glossary):
        if not row["id"]:
            continue
        key = entity_key.setdefault((row["type"], row["name"]), row["id"])
        terms.setdefault(row["id"], key)
        if row["name"]:
            terms.setdefault(row["name"], key)
    for eid, display in (entity_names or {}).items():
        key = terms.setdefault(eid, eid)
        if display:
            terms.setdefault(display, key)
    return {t: k for t, k in terms.items() if t}


def _kinds(glossary: Any) -> dict[str, str]:
    from app.core.rc3_script import glossary_entries

    return {row["id"]: _KIND_BY_TYPE.get(row["type"].upper(), _OTHER) for row in glossary_entries(glossary)}


class Neutraliser:
    """Replaces one case's names and entity IDs with labels, the same label for the same entity every time."""

    def __init__(self, terms: dict[str, str], kinds: dict[str, str] | None = None) -> None:
        self.terms = terms
        self.kinds = kinds or {}
        self.labels: dict[str, str] = {}
        # Longest first, so "어린 나린" is replaced before "나린"; case-insensitive like ``names_in``.
        words = sorted((t for t in terms if len(t) >= 2), key=len, reverse=True)
        self._pattern = re.compile("|".join(re.escape(w) for w in words), re.IGNORECASE) if words else None
        self._lookup = {w.casefold(): terms[w] for w in words}

    def _kind(self, key: str) -> str:
        if key in self.kinds:
            return self.kinds[key]
        prefix = key.split("_", 1)[0] if ENTITY_ID.fullmatch(key) else ""
        return _KIND_BY_PREFIX.get(prefix, _OTHER)

    def label(self, key: str) -> str:
        if key not in self.labels:
            kind = self._kind(key)
            used = sum(v.startswith(kind) for v in self.labels.values())
            self.labels[key] = f"{kind}{_letters(used)}"
        return self.labels[key]

    def __call__(self, text: str) -> str:
        if self._pattern:
            text = self._pattern.sub(lambda m: self.label(self._lookup[m.group(0).casefold()]), text)
        # An ID the glossary doesn't have still names something: give it a label of its own.
        return ENTITY_ID_WORD.sub(lambda m: self.label(m.group(0)), text)


# Fields of a failures dict that hold fixed vocabulary (check and fidelity codes, a metric key), never a name.
FIXED_FIELDS = frozenset({"codes", "weakest"})


def neutralise(value: Any, names: Neutraliser) -> Any:
    """``value`` (a failures dict, list or string) with every string passed through ``names``, except the
    ``FIXED_FIELDS`` of a dict, which the reflector must read as they are (S4)."""
    if isinstance(value, str):
        return names(value)
    if isinstance(value, list):
        return [neutralise(v, names) for v in value]
    if isinstance(value, dict):
        return {k: v if k in FIXED_FIELDS else neutralise(v, names) for k, v in value.items()}
    return value


# --- the experiment log's summary ------------------------------------------------------------------------------------


def _score(candidate: Candidate | None) -> tuple[str, float] | None:
    if candidate is None:
        return None
    for stage in ("full", "batch"):
        scores = getattr(candidate, stage) or {}
        if isinstance(scores.get("objective"), (int, float)):
            return stage, float(scores["objective"])
    return None


def log_summary(candidates: list[Candidate], limit: int = LOG_LIMIT) -> list[str]:
    """Past edits' hypotheses with their score change against their (first) parent, newest first (S4).

    The change is on the furthest stage both reached (full beats batch); edits not yet scored, rejected by a guard or
    failed are left out. Train only: candidates never hold held-out scores.
    """
    by_id = {c.id: c for c in candidates}
    out: list[tuple[int, int, str]] = []
    for order, c in enumerate(candidates):
        if not c.parents or not c.hypothesis or c.status in ("rejected", "reflect_failed", "proposed"):
            continue
        mine, theirs = _score(c), _score(by_id.get(c.parents[0]))
        if not mine:
            continue
        stage = mine[0]
        if theirs is None or theirs[0] != stage:
            parent_scores = getattr(by_id.get(c.parents[0]), stage, None) or {}
            if not isinstance(parent_scores.get("objective"), (int, float)):
                # The batch stage records the parent's score on the same batch.
                ref = (getattr(c, stage) or {}).get("parent_objective")
                if not isinstance(ref, (int, float)):
                    continue
                theirs = (stage, float(ref))
            else:
                theirs = (stage, float(parent_scores["objective"]))
        kind = c.edit.kind if c.edit else "edit"
        out.append((c.generation, order, f"{kind}: {c.hypothesis} -> {mine[1] - theirs[1]:+.3f} ({stage})"))
    out.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [line for _, _, line in out[:limit]]


# --- the reflector's input (C2) --------------------------------------------------------------------------------------


def reflect_input(
    parent: Candidate, batch_runs: list[dict[str, Any]], cases: list[Any], objective: Any, log: list[str]
) -> dict[str, Any]:
    """The ``rc3_opt_reflect`` arguments for ``parent``: its failures on the batch, neutralised per case.

    ``batch_runs`` are the parent's run records on the batch, ``cases`` the train cases they ran. There is
    deliberately no held-out argument (S4, G5). Case IDs are left out (one can hold a name); a case is its genre.
    """
    from app.prompts.rc3_learned_rules import MAX_CHARS, MAX_LINES

    out = []
    for case in cases:
        runs = [r for r in batch_runs if r.get("case_id") == case.case_id]
        found = failures(case, runs, objective)
        if not found:
            continue
        entity_names: dict[str, str] = {}
        for run in runs:
            entity_names.update(run.get("entity_names") or {})
        names = Neutraliser(case_terms(case.glossary, entity_names), _kinds(case.glossary))
        found.pop("case_id")
        out.append(neutralise(found, names))
    return {"lines": list(parent.lines), "failures": out, "log": log, "max_lines": MAX_LINES, "max_chars": MAX_CHARS}


# --- the calls (S3, S6) ----------------------------------------------------------------------------------------------


def gemini_ask(model: str, spend: Callable[[float], None] | None = None) -> Ask:
    """The real ``ask``: ``model`` on the eval's own Gemini key, with the template's version in ``meta`` (T2).

    ``spend`` gets each call's cost in dollars, so reflection and conflict calls count against the run's budget (L2).
    """
    api_key = os.environ.get(EVAL_KEY_ENV)
    if not api_key:
        raise SystemExit(f"{EVAL_KEY_ENV} is not set; the optimizer only calls Gemini on the eval's own key")

    async def ask(template: Any, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        from app.providers.llm import get_llm_provider
        from scripts.rc3_eval.local import price

        reply, usage = await get_llm_provider("gemini").generate_structured(
            model, prompt, schema, api_key=api_key,
            temperature=0.0 if template.id == "rc3_opt_conflict" else TEMPERATURE,
            meta={"stage": template.id, "prompt_version": template.version},
        )
        if spend is not None and usage is not None:
            spend(price(model, {
                "inputTokens": usage.input_tokens, "outputTokens": usage.output_tokens,
                "thinkingTokens": getattr(usage, "thinking_tokens", 0),
            }))
        return reply

    return ask


def _parse_edit(reply: Any) -> tuple[Edit, str]:
    from app.prompts.rc3_opt_reflect import EDITS, MAX_HYPOTHESIS

    if not isinstance(reply, dict):
        raise EditError("reply is not an object")
    kind = reply.get("edit")
    hypothesis = str(reply.get("hypothesis") or "").strip()
    if kind not in EDITS:
        raise EditError(f"edit {kind!r} is not one of {', '.join(EDITS)}")
    if not hypothesis:
        raise EditError("no hypothesis")
    if len(hypothesis) > MAX_HYPOTHESIS:
        raise EditError(f"hypothesis is {len(hypothesis)} characters, at most {MAX_HYPOTHESIS}")
    line_id = str(reply.get("line_id") or "").strip() or None
    text = str(reply.get("text") or "").strip() or None
    return Edit(kind=kind, line_id=None if kind == "add" else line_id, text=None if kind == "remove" else text), hypothesis


def _keep(store: Store, cid: str, kind: str, payload: Any) -> None:
    path = store.raw_path(cid, kind)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


async def propose(store: Store, parent: Candidate, generation: int, inputs: dict[str, Any], ask: Ask) -> Candidate:
    """One reflection: ``parent``'s child with the edit applied, or a ``reflect_failed`` candidate after two malformed
    or unusable replies (never raised). The prompt and replies are kept under the run directory (train text)."""
    from app.prompts.rc3_opt_reflect import ACTIVE_RC3_OPT_REFLECT_PROMPT as T
    from app.prompts.rc3_opt_reflect import RESPONSE_SCHEMA

    prompt = T.render(**inputs)
    replies: list[Any] = []
    problem = ""
    for _attempt in (1, 2):
        try:
            reply = await ask(T, prompt, RESPONSE_SCHEMA)
            replies.append(reply)
            edit, hypothesis = _parse_edit(reply)
            lines = apply_edit(parent.lines, edit, store.next_line_id())
        except Exception as err:  # noqa: BLE001 - a bad reply is logged as reflect_failed, not raised
            problem = f"{type(err).__name__}: {err}"
            continue
        child = store.child([parent], generation, edit, lines, hypothesis)
        _keep(store, child.id, "reflect", {"prompt": prompt, "replies": replies})
        return child
    failed = store.child([parent], generation, None, list(parent.lines), status="reflect_failed", note=problem)
    _keep(store, failed.id, "reflect", {"prompt": prompt, "replies": replies, "problem": problem})
    return failed


def _parse_block(reply: Any, parents: list[Candidate], store: Store) -> list[Line]:
    if not isinstance(reply, dict) or not isinstance(reply.get("lines"), list) or not reply["lines"]:
        raise EditError("reply has no lines")
    known = {lid for p in parents for lid, _ in p.lines}
    lines: list[Line] = []
    next_new = store.next_line_id()
    prefix, number = next_new.rsplit("-", 1)
    fresh = int(number)
    for item in reply["lines"]:
        lid = str((item or {}).get("line_id") or "").strip()
        text = str((item or {}).get("text") or "").strip()
        if not text:
            raise EditError("a merged line has no text")
        if lid not in known or lid in {x for x, _ in lines}:
            # A line the merge wrote fresh, or a second line given the same ID: a new provisional ID.
            lid, fresh = f"{prefix}-{fresh}", fresh + 1
        lines.append((lid, text))
    return lines


async def merge(
    store: Store, a: Candidate, b: Candidate, wins_a: list[str], wins_b: list[str], generation: int, ask: Ask
) -> Candidate:
    """S6: one merged block from two front members that won different cases (given as neutral descriptions, such
    as "romance case 3"); ``reflect_failed`` after two unusable replies."""
    from app.prompts.rc3_learned_rules import MAX_CHARS, MAX_LINES
    from app.prompts.rc3_opt_merge import ACTIVE_RC3_OPT_MERGE_PROMPT as T
    from app.prompts.rc3_opt_merge import RESPONSE_SCHEMA

    prompt = T.render(
        lines_a=list(a.lines), lines_b=list(b.lines), wins_a=wins_a, wins_b=wins_b,
        max_lines=MAX_LINES, max_chars=MAX_CHARS,
    )
    replies: list[Any] = []
    problem = ""
    for _attempt in (1, 2):
        try:
            reply = await ask(T, prompt, RESPONSE_SCHEMA)
            replies.append(reply)
            lines = _parse_block(reply, [a, b], store)
        except Exception as err:  # noqa: BLE001 - logged as reflect_failed, not raised
            problem = f"{type(err).__name__}: {err}"
            continue
        hypothesis = f"merge of {a.id} and {b.id}: keeps what each did better"
        child = store.child([a, b], generation, Edit(kind="merge"), lines, hypothesis)
        _keep(store, child.id, "merge", {"prompt": prompt, "replies": replies})
        return child
    failed = store.child([a, b], generation, Edit(kind="merge"), list(a.lines), status="reflect_failed", note=problem)
    _keep(store, failed.id, "merge", {"prompt": prompt, "replies": replies, "problem": problem})
    return failed


def conflict_ask(ask: Ask, package_text: str) -> Callable[[str], Awaitable[dict[str, Any]]]:
    """The guards' conflict check (S8.4) through ``ask``: one ``rc3_opt_conflict`` call per line."""
    from app.prompts.rc3_opt_conflict import ACTIVE_RC3_OPT_CONFLICT_PROMPT as T
    from app.prompts.rc3_opt_conflict import RESPONSE_SCHEMA

    async def check(line: str) -> dict[str, Any]:
        return await ask(T, T.render(package_text=package_text, line=line), RESPONSE_SCHEMA)

    return check
