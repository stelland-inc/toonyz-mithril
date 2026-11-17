"""Gate 4 story-break judge prompt (#717 — moved verbatim from
app/workers/handlers/story_adaptation_judge.py, no wording changes).

`build_prompt` still lives in the handler (it depends on `_scene_digest`, a
private helper tied to this module's scene-shape assumptions) — only the
prompt *text* itself moves here, imported back by the handler.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"

_MAX_SOURCE_CHARS = 20000


def _render_judge_prompt(source_text: str, scene_blocks: str) -> str:
    return f"""You are auditing an automated novel-to-video story adaptation for story breakage.

Only scenes the adapter REORDERED (moved out of source order) or VISUALIZED (expanded a
brief line into multiple clips) are shown — those are the transformations that can break a
story. Judge the adaptation as a viewer would experience it, in the order presented.

Answer these three questions:
- transition_integrity: does each scene still connect to the scenes around it, or did the
  transformation leave a gap a viewer cannot bridge?
- direction_matches_mood: does the assigned directionGoal / scenePurpose match what the
  scene's own content and clips actually convey?
- cause_effect_flow: after reordering and expansion, does cause still precede effect, and
  do character motivations still follow from what the viewer has been shown?

Source text (may be truncated):
---
{source_text[:_MAX_SOURCE_CHARS]}
---

Adapted scenes under review:
{scene_blocks}

Judge only what the evidence supports. Expansion (visualize) adding new SHOTS of an existing
beat is expected and is not breakage — inventing events absent from the source is. Reordering
one hook to the front is a deliberate, correct technique of this pipeline; judge whether the
result still reads coherently, not whether the order matches the source.

Return JSON only. Give one entry in "answers" per question, each with the scene indexes that
motivated it (empty when the question passes). Top-level "verdict" is "fail" if ANY question
fails, otherwise "pass".
"""


ACTIVE_STORY_ADAPTATION_JUDGE_PROMPT = PromptTemplate(
    id="gate4_story_adaptation_break_judge",
    version="v1",
    model=MODEL_NAME,
    _render=_render_judge_prompt,
    _hash_extra=(str(_MAX_SOURCE_CHARS),),
)
