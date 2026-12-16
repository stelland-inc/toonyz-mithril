"""#1079 S3, S8.4, T1: does one candidate line contradict an instruction in 02's fixed text?

Offline use only (``scripts/rc3_optimizer/guards.py``), on the eval's own Gemini key. The block is appended after
02's package text, so a line that contradicts it leaves the writer to follow one of the two unpredictably. A flagged
line throws its candidate away, and the instruction it names is logged so a false flag can be seen.
"""

from app.prompts.base import PromptTemplate
from app.prompts.rc3_opt_reflect import MODEL_NAME

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "contradicts": {"type": "boolean"},
        "instruction": {"type": "string"},
    },
    "required": ["contradicts"],
}


def _render_conflict(package_text: str, line: str) -> str:
    return "\n\n".join(
        [
            "Below are the instructions an AI writer follows, then one extra rule that would be added at their end. "
            "Say whether the extra rule contradicts any instruction: asks for something an instruction forbids, "
            "forbids something an instruction asks for, or sets a different value for the same thing (a length, a "
            "count, a format, a field). A rule that only adds detail, or narrows a choice the instructions leave "
            "open, does not contradict them.",
            f"INSTRUCTIONS\n<<<\n{package_text}\n>>>",
            f"EXTRA RULE\n{line}",
            "Return JSON: contradicts (true or false) and, when true, instruction: the instruction it contradicts, "
            "quoted briefly. JSON only.",
        ]
    )


ACTIVE_RC3_OPT_CONFLICT_PROMPT = PromptTemplate(
    id="rc3_opt_conflict",
    version="v1",
    model=MODEL_NAME,
    _render=_render_conflict,
    _hash_extra=(repr(RESPONSE_SCHEMA),),
)
