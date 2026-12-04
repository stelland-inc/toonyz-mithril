"""#1071: the instruction for redrawing a character or item sheet as an edit of its current picture.

The wording starts from the state-sheet edits in ``app/core/rc3_state_refs.py`` (``_EDIT``), made to take the
text before and after the change. The picture itself travels as ``edit_image``.
"""

from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_PRO_MODEL

# Longest before/after text sent. Above a full sheet prompt (layout text plus description), so a change near
# the end of edited instructions is not cut off; Gemini 400s on very long image prompts.
RC3_SHEET_EDIT_MAX_TEXT_CHARS = 4000

_SUBJECTS = {
    "character": ("character", "person: face, hair, eye colour, body, proportions"),
    "item": ("object", "object: shape, proportions"),
}


def _render_sheet_edit(kind: str, before: str, after: str, style: str = "", correction: str = "") -> str:
    noun, keep = _SUBJECTS[kind]
    limit = RC3_SHEET_EDIT_MAX_TEXT_CHARS
    parts = [
        f'Edit this {noun} design sheet. It was drawn from: "{before.strip()[:limit]}". '
        f'It should now show: "{after.strip()[:limit]}". Change only what differs between the two. '
        f"Keep the same {keep}, poses, panel layout, colours of everything not mentioned, "
        "and exactly the same art style, line work and colouring."
    ]
    if style.strip():
        parts.append(f"Style: {style.strip().rstrip('.')}.")
    if correction.strip():
        parts.append(
            f"The previous attempt drifted: {correction.strip().rstrip('.')}. Do not repeat this drift."
        )
    parts.append("No text or lettering.")
    return " ".join(parts)


ACTIVE_RC3_SHEET_EDIT_PROMPT = PromptTemplate(
    id="rc3_sheet_edit",
    version="v1",
    model=MODEL_NAME,
    _render=_render_sheet_edit,
    _hash_extra=(repr(_SUBJECTS), str(RC3_SHEET_EDIT_MAX_TEXT_CHARS)),
)
