"""Panel editor image-transformation prompts (#717 — moved verbatim from
app/workers/handlers/panel_generation.py, no wording changes).
"""

from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_PRO_MODEL  # image-model audit IM-1/IM-2


def _render_panel_prompt(target_aspect_ratio: str, refinement_mode: str) -> str:
    """
    Build the prompt for panel transformation.

    Args:
        target_aspect_ratio: Target aspect ratio (e.g., "16:9", "1:1")
        refinement_mode: "default", "zoom", or "expand"

    Returns:
        The complete prompt string
    """
    prompt = f"""
Transform this comic panel into a pure, text-free, high-quality illustration that completely fills a {target_aspect_ratio} canvas.

CRITICAL INSTRUCTIONS (ZERO TOLERANCE FOR CHANGES):
1. **IDENTITY PRESERVATION:** The characters MUST look exactly as they do in the original. Do not change their facial features, hair style, clothing details, or expression even by one pixel if possible.
2. **CLEANUP:** Remove ALL speech bubbles, text boxes, sound effects, and panel borders. Inpaint gaps seamlessly using the surrounding texture.
"""

    if refinement_mode == "zoom":
        prompt += """
3. **ZOOM FILL STRATEGY:**
   - The output MUST contain NO empty space.
   - **ZOOM IN** on the focal point until the image touches all four edges.
   - CROP the background if necessary, but keep the character's face and key actions visible.
"""
    elif refinement_mode == "expand":
        prompt += """
3. **EXPAND FILL STRATEGY:**
   - The output MUST contain NO empty space.
   - **EXPAND** the scene by IN-PAINTING new background content to fill the empty areas.
   - Do NOT crop the original central content or characters.
"""
    else:
        # Default behavior
        prompt += """
3. **FILL STRATEGY:** If the original panel has negative space, ZOOM to fill the canvas.
4. **FRAMING:** Maintain existing crops (e.g., if a head is cut off, keep it cut off).
"""

    prompt += """
STRICT NEGATIVE CONSTRAINTS (YOU MUST NOT DO THESE):
- **NEVER CHANGE CHARACTER DETAILS:** Do not "fix", "improve", or "style" the character. The face, eyes, and design must be an exact replica of the source.
- **NEVER LEAVE TEXT:** All text bubbles must be removed.
- **NEVER LEAVE BORDERS:** The image must extend to the very edge of the canvas.
- **NO LETTERBOXING:** Do not leave white/black bars.
"""

    return prompt


def _render_background_prompt(target_aspect_ratio: str) -> str:
    """
    Build the prompt for background-plate extraction.

    Produces a clean environment plate with all characters and foreground
    subjects removed and the occluded background reconstructed.

    Args:
        target_aspect_ratio: Target aspect ratio (e.g., "16:9", "1:1")

    Returns:
        The complete prompt string
    """
    return f"""
Transform this comic panel into a pure, text-free background plate that completely fills a {target_aspect_ratio} canvas.

CRITICAL INSTRUCTIONS (ZERO TOLERANCE):
1. **REMOVE ALL SUBJECTS:** Remove ALL characters, people, animals, and foreground subjects. The output must contain ONLY the environment/background.
2. **RECONSTRUCT THE ENVIRONMENT:** Reconstruct the complete background scene. Inpaint every region that was occluded by the removed subjects, seamlessly extending the surrounding textures, structures, lighting, and perspective so the scene looks whole and natural.
3. **CLEANUP:** Remove ALL speech bubbles, text boxes, sound effects, and panel borders. Inpaint gaps seamlessly using the surrounding texture.
4. **FILL STRATEGY:** The output MUST contain NO empty space. Fill the {target_aspect_ratio} canvas edge-to-edge, extending the environment as needed.

STRICT NEGATIVE CONSTRAINTS (YOU MUST NOT DO THESE):
- **NEVER LEAVE SUBJECTS:** No characters, silhouettes, or ghosting of removed figures may remain.
- **NEVER LEAVE TEXT:** All text bubbles must be removed.
- **NEVER LEAVE BORDERS:** The image must extend to the very edge of the canvas.
- **NO LETTERBOXING:** Do not leave white/black bars.
"""


ACTIVE_PANEL_TRANSFORM_PROMPT = PromptTemplate(
    id="panel_transform",
    version="v1",
    model=MODEL_NAME,
    _render=_render_panel_prompt,
)

ACTIVE_PANEL_BACKGROUND_PROMPT = PromptTemplate(
    id="panel_background",
    version="v1",
    model=MODEL_NAME,
    _render=_render_background_prompt,
)
