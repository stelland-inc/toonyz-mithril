"""RC3 eval: answer the audience questions from a script's beats alone (#1073 K1, K2, S5).

The answerer sees one line per beat and the questions. It never sees the source, the story view, scene purposes or
the answer key, so what it answers is what a viewer of the finished script could tell. Each wrong reading from the
key is asked as a yes/no question (K2).

The response schema is a module constant so a change to it moves the content hash.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

NOT_IN_SCRIPT = "not in the script"

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "answer": {"type": "string"}},
                "required": ["id", "answer"],
            },
        },
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "says_or_shows": {"type": "boolean"},
                    "evidence": {"type": "string"},
                },
                "required": ["id", "says_or_shows", "evidence"],
            },
        },
    },
    "required": ["answers", "claims"],
}


def _render_eval_answer(
    beats: list[str], questions: list[tuple[str, str]], must_not: list[tuple[str, str]] | None = None
) -> str:
    """``beats`` are one line each (``[S2-B3] dialogue · name: "..."``); ``questions`` are ``(id, text)``;
    ``must_not`` are ``(id, statement)``."""
    parts = [
        "Below is the script of a short video, one line per beat, in order. You have only this script: "
        "no source text and no notes. Answer only from what the script says or shows. "
        f'If the script does not tell you, answer exactly "{NOT_IN_SCRIPT}". Do not guess from general knowledge.',
        "SCRIPT\n" + "\n".join(beats),
        "QUESTIONS (answer each in one or two short sentences, with its id)\n"
        + "\n".join(f"{qid}: {text}" for qid, text in questions),
    ]
    if must_not:
        parts.append(
            "CLAIMS. For each claim, say whether the script says or shows it (true) or not (false), "
            "with a short quote or beat id as evidence, or an empty string when false.\n"
            + "\n".join(f"{cid}: Does the script say or show that {text.strip().rstrip('.')}?" for cid, text in must_not)
        )
    parts.append("Return JSON only.")
    return "\n\n".join(parts)


ACTIVE_RC3_EVAL_ANSWER_PROMPT = PromptTemplate(
    id="rc3_eval_answer",
    version="v1",
    model=MODEL_NAME,
    _render=_render_eval_answer,
    _hash_extra=(repr(RESPONSE_SCHEMA), NOT_IN_SCRIPT),
)
