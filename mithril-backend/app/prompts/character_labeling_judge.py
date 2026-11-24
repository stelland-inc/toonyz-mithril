"""Gate 3 character-labeling role judge prompt (#717 — moved verbatim from
app/workers/handlers/character_labeling_judge.py, no wording changes).

Caught while wiring the #717 guard test: this call used `call_gemini(...)`
(not `.generate_structured`), which the guard's initial AST pattern didn't
match, so it slipped past the issue's original grep-derived handler list too.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"


def _render_judge_prompt(episode_text: str, character_lines: str) -> str:
    return f"""You are auditing a character role classification for a creative-writing pipeline.

Each character below was assigned a role (protagonist, antagonist, supporting, or minor)
by an automated extraction step. Judge ONLY whether the role reflects the character's
EFFECT ON PLOT (drives decisions, causes consequences, central to conflict/resolution),
NOT how often they appear or how much dialogue they have. A character who appears in
every scene but never affects outcomes is still "minor"; a character who appears once
but triggers the story's turning point is not "minor".

Episode text:
---
{episode_text[:20000]}
---

Extracted characters and assigned roles:
{character_lines}

Return JSON only. "verdict" is "fail" if any character's role misrepresents their plot
effect; otherwise "pass". List every misclassification in "misclassified" with the role
you would suggest instead. Empty list when verdict is "pass".
"""


ACTIVE_CHARACTER_LABELING_JUDGE_PROMPT = PromptTemplate(
    id="gate3_character_labeling_role_judge",
    version="v1",
    model=MODEL_NAME,
    _render=_render_judge_prompt,
)
