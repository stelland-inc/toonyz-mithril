"""#1079 S3, S4, T1, T3: the optimizer's reflector proposes one edit to 02's learned-rules block.

Offline use only (``scripts/rc3_optimizer/reflect.py``), on the eval's own Gemini key. The model reads a parent block,
its failures on a batch of train cases (names and entity IDs already replaced by neutral labels), and what earlier
edits did. It returns one edit and the hypothesis the edit tests. The guards (``scripts/rc3_optimizer/guards.py``)
check every reply: this text asks for general rules with no names, but cannot enforce it.
"""

import inspect
from typing import Any

from app.prompts.base import PromptTemplate

# The default reflector until #1079 Q7 names one; the run records the model it actually called (``--reflector-model``).
MODEL_NAME = "gemini-3.1-pro-preview"

EDITS = ("add", "reword", "remove")
MAX_HYPOTHESIS = 300

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "edit": {"type": "string", "enum": list(EDITS)},
        "line_id": {"type": "string"},
        "text": {"type": "string"},
        "hypothesis": {"type": "string"},
    },
    "required": ["edit", "hypothesis"],
}

RULE_STANDARD = (
    "Each line is ONE general rule of one or two sentences, in English, that would help with any story: say \"a "
    "younger character speaking to an elder\", never a name. Do not name or quote any character, place, item, work "
    "or line from the failures, and do not use the labels that stand in for them (인물A, 장소B, 물건C). Do not mention how scripts are "
    "checked or scored (no judge, question, score, test, grade or answer). Do not contradict the writer's main "
    "instructions (length, speaker format, scene structure); a line adds to them."
)


def _block_text(lines: list[tuple[str, str]]) -> str:
    if not lines:
        return "(empty: no lines yet)"
    return "\n".join(f"[{line_id}] {text}" for line_id, text in lines)


def _failure_text(number: int, case: dict[str, Any]) -> str:
    """``case`` as ``scripts.rc3_optimizer.reflect.failures`` builds it, already neutralised."""
    out = [f"CASE {number} ({case.get('genre') or 'unknown genre'})"]
    if case.get("objective") is not None:
        out.append(f"Overall result: {case['objective']:.2f} of 1.00")
    if case.get("weakest"):
        out.append(f"Weakest area: {case['weakest']}")
    for q in case.get("answers") or []:
        out.append(f"- A reader asked \"{q['question']}\" and, from the script alone, answered \"{q['answer']}\" "
                   f"({q['grade']}): {q['reason']}")
    for moment in case.get("missed_moments") or []:
        out.append(f"- Missing moment: {moment}")
    for line in case.get("locked_lines") or []:
        what = "is missing" if line["status"] == "missing" else "is spoken by the wrong character"
        out.append(f"- A line that had to stay word for word {what}: \"{line['text']}\"")
    if case.get("ending_lost"):
        out.append("- The script stops before the story's ending.")
    if case.get("codes"):
        out.append(f"- Check codes: {', '.join(case['codes'])}")
    return "\n".join(out)


def _render_reflect(
    lines: list[tuple[str, str]],
    failures: list[dict[str, Any]],
    log: list[str],
    max_lines: int,
    max_chars: int,
) -> str:
    history = "\n".join(f"- {entry}" for entry in log) if log else "(none yet)"
    cases = "\n\n".join(_failure_text(i, case) for i, case in enumerate(failures, 1)) or "(no failures)"
    return "\n\n".join(
        [
            "An AI writer turns a chapter of a web novel into the script of a short animation. Its instructions end "
            "with a short block of extra rules. You improve that block. Below are the block, the writer's failures "
            "on a batch of chapters it was given with this block, and what earlier edits to the block did. The "
            "failures may be in Korean.",
            f"CURRENT BLOCK (line ID in brackets)\n{_block_text(lines)}",
            f"FAILURES\n{cases}",
            f"EARLIER EDITS (hypothesis, then the change in the overall result; newest first)\n{history}",
            f"LIMITS\nThe block may have at most {max_lines} lines and {max_chars} characters in all.",
            f"RULE STANDARD\n{RULE_STANDARD}",
            "Find the pattern behind several failures, not one chapter's detail, and propose ONE edit to the block: "
            "\"add\" a new line (give text), \"reword\" a line (give its line_id and the new text), or \"remove\" a "
            "line (give its line_id). Do not repeat an edit the earlier edits show did not help. Give the hypothesis "
            f"the edit tests, at most {MAX_HYPOTHESIS} characters: which failures it should fix and why. Return "
            "JSON: edit, line_id, text, hypothesis. JSON only.",
        ]
    )


ACTIVE_RC3_OPT_REFLECT_PROMPT = PromptTemplate(
    id="rc3_opt_reflect",
    version="v1",
    model=MODEL_NAME,
    _render=_render_reflect,
    _hash_extra=(
        repr(RESPONSE_SCHEMA),
        RULE_STANDARD,
        repr(MAX_HYPOTHESIS),
        inspect.getsource(_block_text),
        inspect.getsource(_failure_text),
    ),
)
