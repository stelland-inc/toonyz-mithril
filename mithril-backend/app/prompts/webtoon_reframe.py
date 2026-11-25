"""Webtoon reframe cleanup prompt (#717 — moved verbatim from
app/workers/handlers/webtoon_reframe_generation.py, no wording changes).
"""

from app.core.image_models import GEMINI_IMAGE_FLASH_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_FLASH_MODEL  # image-model audit IM-1/IM-2


def _render_cleanup_prompt(reserved_regions: list[dict], is_nsfw: bool = False) -> str:
    """
    Build the Gemini prompt for step 1: remove all text/bubbles/borders.

    The reserved_regions (bubble bboxes) are named explicitly so the model
    understands which areas to clean (the bubble shapes themselves must be
    removed and their area filled with matching background).
    """
    regions_hint = ""
    if reserved_regions:
        region_strs = [
            f"({r.get('x', 0)}, {r.get('y', 0)}, w={r.get('w', 0)}, h={r.get('h', 0)})"
            for r in reserved_regions
        ]
        regions_hint = (
            "\n\nSPEECH BUBBLE LOCATIONS (x, y, w, h in panel pixels): "
            + "; ".join(region_strs)
            + "\nPay particular attention to removing the bubble shapes at these locations and "
            "filling them with the background art that logically exists behind them."
        )

    nsfw_note = (
        "\n\nIMPORTANT: This panel may contain adult/mature content. "
        "Do NOT modify, blur, or censor any artwork. Only remove text elements as instructed above."
    ) if is_nsfw else ""

    return f"""You are a manga/comic art processor. Your task is to REMOVE ALL TEXT ELEMENTS from this colorized manga panel while PRESERVING everything else perfectly.

REMOVE COMPLETELY:
- All speech bubbles (the bubble shapes AND the text inside them)
- All thought bubbles
- All narration boxes and caption boxes
- All typography and lettering of any kind
- All panel border lines and dividing lines between panels{regions_hint}

PRESERVE PERFECTLY:
- All character art, poses, and expressions
- All sound effects (SFX / onomatopoeia — e.g. BOOM, CRASH, WHOOSH); keep them exactly as drawn
- All colors exactly as they appear
- All background artwork and environments
- All background effects (lighting, shadows, atmosphere, color grading)

Fill every removed bubble, text box, and border area by seamlessly continuing the background artwork that logically exists behind them. The result must look like a clean, text-free illustration.{nsfw_note}"""


ACTIVE_WEBTOON_REFRAME_CLEANUP_PROMPT = PromptTemplate(
    id="webtoon_reframe_cleanup",
    version="v1",
    model=MODEL_NAME,
    _render=_render_cleanup_prompt,
)
