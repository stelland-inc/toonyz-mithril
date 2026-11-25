"""Panel colorizer prompts (#717 — moved verbatim from
app/workers/handlers/panel_colorizer_generation.py, no wording changes).
"""

from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_PRO_MODEL  # image-model audit IM-1/IM-2

_LIGHTING_PRESETS = {
    "Morning": "LIGHTING: Morning (Cool, blueish tint, soft shadows, fresh atmosphere).",
    "Daylight": "LIGHTING: Daylight (Neutral, bright, high contrast, clear visibility).",
    "Evening": "LIGHTING: Evening (Golden hour, warm orange/purple tint, long shadows, dramatic sunset).",
    "Night": "LIGHTING: Night (Dark, blue/purple ambient, strong contrast, moonlight or artificial lights).",
}


def _render_character_palette_text(characters: list[dict]) -> str:
    """
    Build a text block listing hex colour assignments per character.

    Only includes characters that have at least one colour defined.
    Returns an empty string when no characters have colours.
    """
    lines = []
    for char in characters:
        colors = char.get("colors", [])
        if not colors:
            continue
        name = char.get("name", "Unknown")
        description = char.get("description", "")
        color_parts = [
            f"{c.get('role', 'color')}={c.get('hex', '#000000')}"
            for c in colors
            if c.get("hex")
        ]
        if not color_parts:
            continue
        desc_suffix = f" ({description})" if description else ""
        lines.append(f'- "{name}"{desc_suffix}: {", ".join(color_parts)}')

    if not lines:
        return ""

    header = (
        "CHARACTER COLOR ASSIGNMENTS "
        "(apply exactly — use description to identify each character):"
    )
    return header + "\n" + "\n".join(lines)


def _render_cleanup_prompt() -> str:
    """Build prompt for removing text/bubbles from a colorized panel."""
    return """You are a manga/comic art processor. Your task is to REMOVE ALL TEXT ELEMENTS from this colorized manga panel while PRESERVING everything else perfectly.

REMOVE COMPLETELY:
- All speech bubbles (the bubble shapes AND the text inside them)
- All thought bubbles
- All narration boxes and caption boxes
- All sound effects (SFX / onomatopoeia — e.g. BOOM, CRASH, WHOOSH)
- All typography and lettering of any kind
- All panel border lines and dividing lines between panels

PRESERVE PERFECTLY:
- All character art, poses, and expressions
- All colors exactly as they appear
- All background artwork and environments
- All background effects (lighting, shadows, atmosphere, color grading)

Fill every removed bubble, text box, and border area by seamlessly continuing the background artwork that logically exists behind them."""


def _render_colorizer_prompt(
    global_prompt: str,
    has_references: bool,
    reference_count: int,
    mode: str = "colorize",
    time_of_day: str | None = None,
    character_palette_text: str = "",
) -> str:
    """
    Build the prompt for manga panel colorization.

    Args:
        mode: "colorize" applies flat colorization to the line art;
              "remix" uses raw global_prompt as the sole user instruction.
        time_of_day: Optional lighting preset that tints the applied colors.
    """
    if mode == "remix":
        return global_prompt or "Refine this image."

    if has_references:
        reference_section = f"""INPUT:
- IMAGES 1–{reference_count}: COLOR REFERENCE IMAGES (character sheets / color guides).
- IMAGE {reference_count + 1}: TARGET MANGA PANEL (black-and-white line art).

COLOR EXTRACTION:
- Extract Hair Color, Eye Color, Skin Tone, and Clothing Colors from the REFERENCE IMAGES.
- Apply those exact colors to the matching elements in the TARGET MANGA PANEL.
- The reference images are COLOR GUIDES ONLY. They must NEVER appear in the output in any form — do not embed, render, inset, or copy any visual element from them into the output image."""
    else:
        reference_section = """INPUT:
- IMAGE 1: TARGET MANGA PANEL (black-and-white line art)."""

    lighting_section = ""
    if time_of_day:
        lighting_text = _LIGHTING_PRESETS.get(time_of_day, f"LIGHTING: {time_of_day}.")
        lighting_section = f"""
LIGHTING:
{lighting_text}
Apply this lighting as a color tint over the scene while keeping all line art intact.
"""

    extra = f"\nADDITIONAL INSTRUCTIONS: {global_prompt}" if global_prompt else ""

    palette_section = f"\n\n{character_palette_text}" if character_palette_text else ""

    prompt = f"""You are a manga colorist. You add flat color to a black-and-white manga panel — nothing else.

THE ONE RULE: Change color only; add nothing and remove nothing. Every line, shape, mark, bubble, piece of text, border, and the framing/aspect ratio stay exactly as drawn. Do not crop, outpaint, redraw, soften, or invent.

{reference_section}
{lighting_section}
HOW TO COLOR:
- Fill the areas between the existing black lines with flat color; the lines stay black. Light or grey areas stay light — never darken them.
- Match the original's shading density. Faint grey shading or stubble stays light skin with only subtle shadow — it never becomes solid hair. Do not add, thicken, or extend any hair, beard, moustache, or eyebrows beyond the strokes actually drawn.
- A shape with NO internal lines (a flat black or back-lit silhouette) stays a flat dark shape — invent no face, eyes, or detail inside it. A shape WITH internal lines (visible face, folds, hands, weapon) is a normal figure — colorize it fully, even when dark or back-lit; never flatten it into a featureless silhouette. When unsure, colorize.

ADD NOTHING NEW:
- No new characters, objects, clouds, foliage, water, gradients, or textures. Empty, white, and sky areas stay empty — flat color only.
- No new text of ANY kind: no speech or thought bubbles, no narration or caption boxes, no dialogue, letters, numbers, CJK characters, sound effects, logos, watermarks, stamps, seals, branding, or page numbers — even if the scene "looks like" it should have them. Ignore the meaning of any existing dialogue; draw only what the lines show.{extra}{palette_section}"""

    return prompt


ACTIVE_PANEL_COLORIZER_PROMPT = PromptTemplate(
    id="panel_colorizer",
    version="v1",
    model=MODEL_NAME,
    _render=_render_colorizer_prompt,
    _hash_extra=(str(_LIGHTING_PRESETS),),
)

ACTIVE_PANEL_COLORIZER_CLEANUP_PROMPT = PromptTemplate(
    id="panel_colorizer_cleanup",
    version="v1",
    model=MODEL_NAME,
    _render=_render_cleanup_prompt,
)

ACTIVE_PANEL_COLORIZER_PALETTE_TEXT = PromptTemplate(
    id="panel_colorizer_palette_text",
    version="v1",
    model=MODEL_NAME,
    _render=_render_character_palette_text,
)
