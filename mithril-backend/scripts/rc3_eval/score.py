"""Score one RC3 run against its case (#1073 K1-K7, S4, S5).

Import only after ``scripts._sandbox.prepare()`` (it loads ``app``).

The mechanical scores (K3-K7) read the run doc directly. The question scores (K1, K2) use two separate Gemini
calls: one answers from the beats alone, the other grades each answer against the key without seeing the script.
"""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Awaitable, Callable
from typing import Any

from app.config import get_settings
from app.core.rc3_fidelity import normalise
from app.core.rc3_script import entity_names
from app.prompts.rc3_eval_answer import ACTIVE_RC3_EVAL_ANSWER_PROMPT as ANSWER
from app.prompts.rc3_eval_answer import NOT_IN_SCRIPT
from app.prompts.rc3_eval_answer import RESPONSE_SCHEMA as ANSWER_SCHEMA
from app.prompts.rc3_eval_grade import ACTIVE_RC3_EVAL_GRADE_PROMPT as GRADE
from app.prompts.rc3_eval_grade import RESPONSE_SCHEMA as GRADE_SCHEMA
from app.providers.llm import get_llm_provider
from scripts.rc3_eval.case import Case
from scripts.rc3_eval.ids import ENTITY_ID

GRADE_POINTS = {"correct": 1.0, "partial": 0.5, "wrong": 0.0}
LENGTH_BAND = (0.8, 1.25)
ENDING_BEATS = 3

_PARAGRAPH_NUMBER = re.compile(r"P(\d+)$")


def _beats(script: dict[str, Any]) -> list[tuple[int, int, dict[str, Any]]]:
    """``(scene number, beat number, beat)`` in order, both numbers from 1."""
    return [
        (si, bi, beat)
        for si, scene in enumerate((script or {}).get("scenes") or [], start=1)
        for bi, beat in enumerate(scene.get("beats") or [], start=1)
    ]


def _readable(text: str, names: dict[str, str]) -> str:
    """The beat text with any entity ID written as the run's name for it, so the answerer never sees an ID."""
    return ENTITY_ID.sub(lambda m: names.get(m.group(0), m.group(0)), text or "")


def beat_lines(run: dict[str, Any]) -> list[str]:
    """One line per beat for the answerer: ``[S2-B3] dialogue · name: "text"`` (S5).

    Only the beat's kind, speaker name and text. No source refs, scene purposes or story view.
    """
    names = entity_names(run.get("storyPack") or {})
    lines = []
    for si, bi, beat in _beats(run.get("script") or {}):
        kind = beat.get("kind") or "beat"
        text = _readable(str(beat.get("text") or "").strip(), names)
        if kind == "dialogue":
            actors = beat.get("actor_refs") or []
            speaker = names.get(actors[0], "unknown speaker") if actors else "unknown speaker"
            lines.append(f'[S{si}-B{bi}] {kind} · {speaker}: "{text}"')
        else:
            lines.append(f"[S{si}-B{bi}] {kind} · {text}")
    return lines


def _paragraph_number(ref: Any) -> int | None:
    match = _PARAGRAPH_NUMBER.fullmatch(str(ref or ""))
    return int(match.group(1)) if match else None


def score_moments(case: Case, script: dict[str, Any]) -> dict[str, Any]:
    """K3: a moment is covered when a beat's ``source_refs`` shares a ref with the moment's."""
    cited = {ref for _, _, b in _beats(script) for ref in b.get("source_refs") or []}
    items = {m.id: bool(cited & set(m.source_refs)) for m in case.contract.required_moments}
    return {"score": (sum(items.values()) / len(items)) if items else None, "items": items}


def score_locked_lines(case: Case, script: dict[str, Any]) -> dict[str, Any]:
    """K4: kept when a dialogue beat holds the line's text and, if the line names a speaker, that ID speaks it.

    ``speaker_wrong`` means the text is there but spoken by someone else. Names are never compared (C5).
    """
    dialogue = [b for _, _, b in _beats(script) if b.get("kind") == "dialogue"]
    items = []
    for line in case.contract.locked_lines:
        wanted = normalise(line.text)
        status = "missing"
        for beat in dialogue:
            if wanted and wanted in normalise(beat.get("text")):
                if not line.speaker_id or line.speaker_id in (beat.get("actor_refs") or []):
                    status = "kept"
                    break
                status = "speaker_wrong"
        items.append({"text": line.text, "speaker_id": line.speaker_id, "status": status})
    kept = sum(i["status"] == "kept" for i in items)
    return {"score": (kept / len(items)) if items else None, "items": items}


def score_ending(case: Case, script: dict[str, Any]) -> dict[str, Any]:
    """K5: one of the last 3 beats of the last scene cites ``ending_ref`` or a later paragraph."""
    ending = _paragraph_number(case.answer_key.ending_ref)
    if ending is None:
        return {"score": None, "kept": None}
    scenes = (script or {}).get("scenes") or []
    tail = (scenes[-1].get("beats") or [])[-ENDING_BEATS:] if scenes else []
    numbers = [n for b in tail for r in b.get("source_refs") or [] if (n := _paragraph_number(r)) is not None]
    kept = any(n >= ending for n in numbers)
    return {"score": 1.0 if kept else 0.0, "kept": kept}


def score_length(case: Case, script: dict[str, Any]) -> dict[str, Any]:
    """K6: total estimated seconds over the brief's target, flagged outside 0.8-1.25."""
    total = sum(float(s.get("estimated_duration_sec") or 0) for s in (script or {}).get("scenes") or [])
    target = float(case.full_brief().get("target_duration_sec") or 0)
    ratio = total / target if target else None
    flagged = ratio is not None and not (LENGTH_BAND[0] <= ratio <= LENGTH_BAND[1])
    return {"seconds": total, "target": target, "ratio": ratio, "flagged": flagged}


def score_errors(run: dict[str, Any]) -> dict[str, Any]:
    """K7: the codes in ``checkErrors`` and ``fidelity``, and whether the contract applied.

    ``contract`` is ``applied``, ``skipped:<reason>`` or ``none``. A skip means the contract never reached 02 (S3).
    """
    fidelity = run.get("fidelity") or {}
    # checkErrors already holds the contract's codes when it applied; the set counts each code once.
    codes = sorted({*(run.get("checkErrors") or []), *(fidelity.get("codes") or [])})
    if fidelity.get("skipped"):
        contract = f"skipped:{fidelity['skipped']}"
    elif fidelity:
        contract = "applied"
    else:
        contract = "none"
    return {"codes": codes, "total": len(codes), "contract": contract}


EVAL_KEY_ENV = "RC3_EVAL_GEMINI_API_KEY"

# (model, prompt, schema, stage, version) -> reply
Gemini = Callable[[str, str, dict[str, Any], str, str], Awaitable[dict[str, Any]]]


def judge_api_key() -> str:
    """#1078 L3: the eval's own key when set, so judge calls don't spend the sandbox's quota; else the backend's."""
    return os.environ.get(EVAL_KEY_ENV) or get_settings().gemini_api_key or ""


async def judge_call(
    model: str, prompt: str, schema: dict[str, Any], stage: str, version: str, api_key: str | None = None
) -> tuple[dict[str, Any], Any]:
    """One judge call: ``(reply, usage)``."""
    return await get_llm_provider("gemini").generate_structured(
        model,
        prompt,
        schema,
        api_key=api_key if api_key is not None else judge_api_key(),
        temperature=0.0,
        meta={"stage": stage, "prompt_version": version},
    )


async def _gemini(model: str, prompt: str, schema: dict[str, Any], stage: str, version: str) -> dict[str, Any]:
    reply, _usage = await judge_call(model, prompt, schema, stage, version)
    return reply


async def score_questions(
    case: Case, run: dict[str, Any], judge_model: str, gemini: Gemini | None = None
) -> dict[str, Any]:
    """K1 and K2: one answer call from the beats alone, then one grade call per answered question (S5)."""
    gemini = gemini or _gemini
    key = case.answer_key
    questions = [(q.id, q.q) for q in key.questions]
    must_not = [(f"X{i}", text) for i, text in enumerate(key.must_not, start=1)]
    reply = await gemini(
        judge_model,
        ANSWER.render(beats=beat_lines(run), questions=questions, must_not=must_not),
        ANSWER_SCHEMA,
        "rc3_eval_answer",
        ANSWER.version,
    )
    answers = {a.get("id"): str(a.get("answer") or "").strip() for a in reply.get("answers") or []}

    async def grade(q: Any) -> dict[str, Any]:
        answer = answers.get(q.id, "")
        if not answer or normalise(answer) == normalise(NOT_IN_SCRIPT):
            return {"id": q.id, "answer": answer or NOT_IN_SCRIPT, "grade": "wrong", "reason": "no answer given"}
        graded = await gemini(
            judge_model, GRADE.render(question=q.q, key=q.a, answer=answer), GRADE_SCHEMA, "rc3_eval_grade",
            GRADE.version,
        )
        label = graded.get("grade") if graded.get("grade") in GRADE_POINTS else "wrong"
        return {"id": q.id, "answer": answer, "grade": label, "reason": str(graded.get("reason") or "")}

    graded = await asyncio.gather(*(grade(q) for q in key.questions))
    claims = {c.get("id"): c for c in reply.get("claims") or []}
    violations = [
        {"statement": text, "evidence": str((claims.get(cid) or {}).get("evidence") or "")}
        for cid, text in must_not
        if (claims.get(cid) or {}).get("says_or_shows") is True
    ]
    # A claim the answerer left out (or answered without a yes/no) is neither a pass nor a violation; list it.
    unanswered = [
        text for cid, text in must_not if not isinstance((claims.get(cid) or {}).get("says_or_shows"), bool)
    ]
    return {
        "score": sum(GRADE_POINTS[g["grade"]] for g in graded) / len(graded),
        "questions": graded,
        "must_not_checked": len(must_not) - len(unanswered),
        "must_not_violations": violations,
        "must_not_unanswered": unanswered,
    }


async def score_run(
    case: Case, run: dict[str, Any], judge_model: str, gemini: Gemini | None = None
) -> dict[str, Any]:
    """Every score for one ready run, with the judges' reasons, the judge model and the contract status."""
    script = run.get("script") or {}
    return {
        "judge_model": judge_model,
        "questions": await score_questions(case, run, judge_model, gemini),
        "moments": score_moments(case, script),
        "locked_lines": score_locked_lines(case, script),
        "ending": score_ending(case, script),
        "length": score_length(case, script),
        "errors": score_errors(run),
    }
