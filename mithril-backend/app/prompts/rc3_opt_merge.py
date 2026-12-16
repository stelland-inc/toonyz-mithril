"""#1079 S3, S6, T1: merge two learned-rules blocks that each did better on different train cases.

Offline use only (``scripts/rc3_optimizer/reflect.py``), on the eval's own Gemini key. The cases each parent won are
given by genre and number only (a case ID can hold a name). The reply is checked by the same guards as a reflection.
"""

from app.prompts.base import PromptTemplate
from app.prompts.rc3_opt_reflect import MODEL_NAME, RULE_STANDARD

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"line_id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["line_id", "text"],
            },
        },
    },
    "required": ["lines"],
}


def _render_merge(
    lines_a: list[tuple[str, str]],
    lines_b: list[tuple[str, str]],
    wins_a: list[str],
    wins_b: list[str],
    max_lines: int,
    max_chars: int,
) -> str:
    def block(lines: list[tuple[str, str]]) -> str:
        return "\n".join(f"[{line_id}] {text}" for line_id, text in lines) or "(empty)"

    def won(cases: list[str]) -> str:
        return ", ".join(cases) or "none"

    return "\n\n".join(
        [
            "An AI writer turns a chapter of a web novel into the script of a short animation. Its instructions end "
            "with a short block of extra rules. Two versions of that block each worked better than the other on "
            "different chapters. Merge them into one block that keeps what made each one better.",
            f"BLOCK A (line ID in brackets)\n{block(lines_a)}\nBetter on: {won(wins_a)}",
            f"BLOCK B (line ID in brackets)\n{block(lines_b)}\nBetter on: {won(wins_b)}",
            f"LIMITS\nAt most {max_lines} lines and {max_chars} characters in all.",
            f"RULE STANDARD\n{RULE_STANDARD}",
            "Keep each line's ID when you keep the line or only shorten it. When two lines say the same thing, keep "
            "one, with its ID. Give a line you write from two lines the ID of the one it is closest to. Order the "
            "lines most important first. Return JSON: lines, a list of {line_id, text}. JSON only.",
        ]
    )


ACTIVE_RC3_OPT_MERGE_PROMPT = PromptTemplate(
    id="rc3_opt_merge",
    version="v1",
    model=MODEL_NAME,
    _render=_render_merge,
    _hash_extra=(repr(RESPONSE_SCHEMA), RULE_STANDARD),
)
