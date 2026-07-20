"""Prompts for the character-sheet lighting-panel fix (see app/core/lighting_panels.py).

Pure strings — no I/O, no genai. The lighting clauses lean hard on "background stays pure white"
because the tokens "backlit"/"night" otherwise pull a dark backdrop, which is the whole defect. On a
lone subject (as opposed to inside the multi-panel sheet) that pull is controllable, which is why the
fix regenerates each figure standalone rather than trying to repair the sheet in place.
"""

# Left-to-right order of the three lighting panels in the sheet's row 4.
LIGHTS: tuple[str, ...] = ("daylight", "backlit", "night")

LIGHTING_DESC: dict[str, str] = {
    "daylight": "Lit by soft neutral daylight from the front.",
    "backlit": (
        "Backlit: a bright rim light outlines the character from behind, the front in gentle shadow. "
        "The background stays pure solid white — do NOT darken it, no dark backdrop."
    ),
    "night": (
        "Lit by cool blue moonlight, as if at night. The background stays pure solid white — do NOT "
        "paint a night sky, gradient, or any dark or colored backdrop."
    ),
}


def build_lighting_figure_prompt(identity: str, lighting_desc: str) -> str:
    """Prompt for a single standalone lighting figure on white.

    `identity` describes the locked appearance (hair, eyes, outfit) so the figure stays on-model even
    though the reference image already carries it — belt-and-suspenders against drift.
    """
    return (
        "One single full-body anime character, standing straight, facing forward, on a pure solid "
        "white background with nothing behind them. The character is identical to the reference: "
        f"{identity}. {lighting_desc} Only the light on the character changes; the background is "
        "always pure white. Full body, head to boots, entirely inside the frame."
    )


# Default identity clause when the job carries no explicit locked-appearance description.
DEFAULT_IDENTITY = "same hair, hairstyle, eye color, outfit, and colors as the reference character"

# Slot detection: ask for the FULL colored rectangle of each panel, not a tight character box (a tight
# box leaves a sliver of old backdrop when whited out). box_2d only — masks truncate.
SLOT_DETECT_PROMPT = (
    "The bottom-right of this character reference sheet has three side-by-side rectangular lighting "
    "panels, each filled with a colored or dark background and labeled with a lighting condition "
    "(DAYLIGHT, BACKLIT, NIGHT). Give the bounding box of each FULL rectangular panel — the entire "
    "colored/dark rectangle including its background, NOT a tight box around the character. Output a "
    'JSON list of exactly three {"box_2d": [ymin, xmin, ymax, xmax] normalized 0-1000, "label": "..."}.'
)
