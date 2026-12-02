"""RC3 eval: grade one answer against the key (#1073 K1, S5).

The grader sees the question, the key answer and the given answer. It never sees the script.

The response schema is a module constant so a change to it moves the content hash.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

GRADES = ("correct", "partial", "wrong")

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "grade": {"type": "string", "enum": list(GRADES)},
        "reason": {"type": "string"},
    },
    "required": ["grade", "reason"],
}


def _render_eval_grade(question: str, key: str, answer: str) -> str:
    return (
        "You grade a viewer's answer about a short video against the correct answer.\n\n"
        f"QUESTION\n{question}\n\nCORRECT ANSWER\n{key}\n\nVIEWER'S ANSWER\n{answer}\n\n"
        "Grade the viewer's answer:\n"
        "- correct: it says what the correct answer says, in any wording.\n"
        "- partial: it has part of the correct answer, or the right idea without a needed detail, and says nothing "
        "false.\n"
        "- wrong: it contradicts the correct answer, misses it, or says it does not know.\n"
        "Give one short reason. Return JSON only."
    )


ACTIVE_RC3_EVAL_GRADE_PROMPT = PromptTemplate(
    id="rc3_eval_grade",
    version="v1",
    model=MODEL_NAME,
    _render=_render_eval_grade,
    _hash_extra=(repr(RESPONSE_SCHEMA), repr(GRADES)),
)
