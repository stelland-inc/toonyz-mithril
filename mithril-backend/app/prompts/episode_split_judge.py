"""Gate 2 episode-ending curiosity judge prompt (#717 — moved verbatim from
app/workers/handlers/episode_split_judge.py, no wording changes).

Caught while wiring the #717 guard test: this call used `call_gemini(...)`
(not `.generate_structured`), which the guard's initial AST pattern didn't
match, so it slipped past the issue's original grep-derived handler list too.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"


def _render_judge_prompt(lines: str) -> str:
    return f"""You are auditing episode endings for a serialized web novel.

Each line below is the FINAL sentence of one episode, chosen by an automated
splitter. Judge only one thing: does that ending create curiosity — does a
reader finishing there want to open the next episode immediately?

A strong ending does at least one of: reverses an expectation, puts someone in
danger, reveals or withholds something decisive, cuts an emotional beat short,
or opens a new conflict. A weak ending resolves everything, trails off on
description or scene-setting, or stops at an arbitrary point in a conversation.

Episode endings:
{lines}

Score each ending's curiosity 1-10. Return JSON only. "verdict" is "fail" if any
ending scores 4 or lower; otherwise "pass". List every ending scoring 6 or lower
in "weak_endings" with a one-line reason, even when the verdict is "pass".
Empty list when every ending scores above 6.
"""


ACTIVE_EPISODE_SPLIT_JUDGE_PROMPT = PromptTemplate(
    id="gate2_episode_curiosity_judge",
    version="v1",
    model=MODEL_NAME,
    _render=_render_judge_prompt,
)
