"""Panel splitter (manga/comic panel detection) prompt (#717 — moved verbatim
from app/workers/handlers/panel_splitter_generation.py, no wording changes).
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.1-pro-preview"


def _render_detect_prompt(reading_direction: str) -> str:
    direction_desc = "right-to-left (Manga)" if reading_direction == "rtl" else "left-to-right (Western Comic)"

    return f"""You are an expert at analyzing manga and comic pages for animation storyboard creation.
Analyze the image and detect individual panels that could be animated separately.

Reading Direction: {direction_desc}

For each panel, return bounding box coordinates in [ymin, xmin, ymax, xmax] format using 0-1000 scale.
Order panels according to the reading direction.

Include:
- Main story panels (separate overlapping panels)
- Character close-ups
- Action sequences
- Background/scenery panels

Exclude:
- Speech bubbles (they're part of containing panel)
- Sound effects only
- Page margins"""


ACTIVE_PANEL_SPLITTER_DETECT_PROMPT = PromptTemplate(
    id="panel_splitter_detect",
    version="v1",
    model=MODEL_NAME,
    _render=_render_detect_prompt,
)
