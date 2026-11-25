"""Head-crop repair pass for character identity sheets.

buildCharacterIdentitySheetPrompt already asks the first (one-shot) generation for neck-down
turnaround panels. This is the repair for when it disobeys — a second image-to-image pass over
the finished sheet that reframes the body panels and leaves the face panels alone.

Measured on C_TAESUB_CHILD.png with gemini-3-pro-image-preview
(mithril-backend/scripts/probe_sheet_headcrop_edit.py):

    v1 (deletion phrasing, 19 panels enumerated)   4/11 panels headless
    v2 (this text)                                11/11 panels headless

v1 failed because "crop out the head completely" reads as a paint operation on the head: seven
panels came back with a bald flesh-coloured mannequin skull. v2 changes three things — end-state
phrasing instead of deletion phrasing, the bald-head artifact forbidden by name, and the
compositional move ("shift each figure down") stated outright — and drops the panel enumeration
for spatial grouping.

Known defect, which is why _stage_head_crop guards on it: v2 also removed the SILHOUETTE panel's
head, which the prompt explicitly excludes. v1 kept it. Do not treat this pass as trustworthy
without the silhouette check in app/core/head_crop_guard.py.
"""

from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_PRO_MODEL  # image-model audit IM-1/IM-2


def _render_head_crop_prompt() -> str:
    """The edit instruction. Takes no arguments — it is character-independent by design."""
    return (
        "Reframe the figures in this character sheet so their heads fall outside the frame.\n\n"
        "Apply to the four leftmost figures in the top row (FRONT, LEFT SIDE, RIGHT SIDE, BACK) and "
        "every figure in the bottom row (WALKING, RUNNING, SITTING, JUMPING, and the three lighting "
        "panels). Not the black silhouette.\n\n"
        "In each of those panels the highest visible part of the body is the neck and the collar, "
        "and above the neckline there is only background. Do not draw a bald head, a blank face, or "
        "a featureless skull — there is no head shape at all, as if the panel were cropped just "
        "below the chin. Shift each figure down inside its panel so the neckline sits near the top "
        "of the figure area.\n\n"
        "Keep every pose, outfit, color and body proportion exactly as it is. Leave the silhouette, "
        "the face panels, the labels and the background unchanged."
    )


ACTIVE_PROP_HEAD_CROP_PROMPT = PromptTemplate(
    id="prop_head_crop",
    version="v1",
    model=MODEL_NAME,
    _render=_render_head_crop_prompt,
)
