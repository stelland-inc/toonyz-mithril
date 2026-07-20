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

# Slot detection: ask for the FULL colored rectangle of each panel AND, separately, the text label box
# under it. The panel box must cover the whole backdrop (top gradient strip + bottom ground/boots strip),
# not a tight character box, or a sliver of old backdrop survives the whiteout. The label box is the hard
# floor the whiteout stops above, so the "DAYLIGHT/BACKLIT/NIGHT" words are never erased even if the panel
# box under-reports. box_2d only — masks truncate.
SLOT_DETECT_PROMPT = (
    "The bottom-right of this character reference sheet has three side-by-side rectangular lighting "
    "panels, each showing the character on a colored or dark background and labeled underneath with a "
    "lighting condition word (DAYLIGHT, BACKLIT, NIGHT). For each panel report TWO boxes:\n"
    "- panel_box: the FULL colored/dark rectangle of the panel — from the thin gradient strip at its "
    "very top, down through the character, to the bottom of the ground/boots strip. Include the entire "
    "colored background, NOT a tight box around the character. Do NOT include the text label word.\n"
    "- label_box: a tight box around just the lighting-condition WORD printed below that panel.\n"
    'Output a JSON list of exactly three objects: {"panel_box": [ymin, xmin, ymax, xmax], '
    '"label_box": [ymin, xmin, ymax, xmax], "label": "DAYLIGHT|BACKLIT|NIGHT"}, all normalized 0-1000.'
)
