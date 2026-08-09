"""Storyboard editor generate/remix prompts (#717 — moved verbatim from
app/workers/handlers/storyboard_editor_generation.py, no wording changes).
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-2.5-flash-image"


def _render_generate_prompt(final_prompt: str) -> str:
    return f"""
You are an expert anime production artist.
GOAL: Generate a clean, high-quality anime screenshot (GENGA style).

MANDATORY CLEANUP RULES:
1. **DELETE ALL TEXT**: Strictly remove any and all speech bubbles, narration boxes, on-screen text, and typography.
2. **DELETE SFX**: Remove all sound effect text (onomatopoeia).
3. **DELETE BORDERS**: Remove all manga panel borders and frame lines.
4. **COLOR CONSISTENCY**: Use the provided "Asset Reference" images for exact hair, skin, and outfit colors.
5. **COMPOSITION**: If a manga panel is provided, maintain the EXACT pose and camera angle, but convert the art style into a polished anime frame.

Output ONLY the clean visual frame.
Current Scene: {final_prompt}
"""


def _render_remix_prompt(remix_prompt: str, original_context: str) -> str:
    return f"""
Modify the provided anime screenshot.
Instruction: {remix_prompt}
Context: {original_context}
STRICTLY maintain character colors from Asset References and overall style.
REMOVE all text, bubbles, and borders.
"""


ACTIVE_STORYBOARD_EDITOR_GENERATE_PROMPT = PromptTemplate(
    id="storyboard_editor_generate",
    version="v1",
    model=MODEL_NAME,
    _render=_render_generate_prompt,
)

ACTIVE_STORYBOARD_EDITOR_REMIX_PROMPT = PromptTemplate(
    id="storyboard_editor_remix",
    version="v1",
    model=MODEL_NAME,
    _render=_render_remix_prompt,
)
