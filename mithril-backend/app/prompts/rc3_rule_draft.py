"""#1072 O4: draft one general rule from a category's recurring PD corrections (spec S2, S8, v1).

Offline use only (``scripts/rc3_corrections/draft.py``). The model sees up to ``MAX_CASES`` corrections and must
name no character, place or work. A person reads every draft before it can go into ``rules.yaml`` (S11). The response
schema is a module constant so a change to it moves the content hash.
"""

from typing import Any

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

MAX_CASES = 12

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "rule": {"type": "string"},
        "exceptions": {"type": "string"},
        "confidence": {"type": "number"},
    },
    "required": ["rule", "exceptions", "confidence"],
}


def _beat_line(speaker: str | None, text: str | None) -> str:
    return f"[{speaker}] {text}" if speaker else f"{text}"


def _render_rule_draft(category: str, meaning: str, cases: list[dict[str, Any]]) -> str:
    """``cases`` hold ``before`` / ``after`` (``{speaker, text}``) and ``paragraphs`` (cited ID -> text)."""
    blocks = []
    for i, case in enumerate(cases[:MAX_CASES], 1):
        before, after = case.get("before") or {}, case.get("after") or {}
        lines = [
            f"CASE {i}",
            f"Model's beat: {_beat_line(before.get('speaker'), before.get('text'))}",
            f"Producer's beat: {_beat_line(after.get('speaker'), after.get('text'))}",
        ]
        lines += [f"Source {k}: {v}" for k, v in (case.get("paragraphs") or {}).items()]
        blocks.append("\n".join(lines))
    return "\n\n".join(
        [
            "Producers keep correcting the same kind of mistake in an AI-written script for a short animation. "
            "Below are real corrections from different projects, all of the same category. Write ONE general rule "
            "that would stop the model making this mistake in any story. The text may be in Korean.",
            f"CATEGORY\n{category}: {meaning}",
            "\n\n".join(blocks),
            "The rule must be one or two sentences, written in English, and must not name or quote any character, "
            "place, work or line from the cases above: say \"a younger character speaking to an elder\", not the "
            "names. Give exceptions where the rule should not apply (an empty string if none). Give confidence "
            "(0 to 1) that the cases really share one pattern. Return JSON: rule, exceptions, confidence. JSON only.",
        ]
    )


ACTIVE_RC3_RULE_DRAFT_PROMPT = PromptTemplate(
    id="rc3_rule_draft",
    version="v1",
    model=MODEL_NAME,
    _render=_render_rule_draft,
    _hash_extra=(repr(RESPONSE_SCHEMA), repr(MAX_CASES)),
)
