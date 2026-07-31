"""Webtoon bubble-detection prompt (#717 — moved verbatim from
app/workers/handlers/webtoon_bubble_detect_generation.py, no wording changes).
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.1-pro-preview"

_DETECT_PROMPT_TEXT = """Detect EVERY speech bubble, thought bubble, and narration/caption box in this manga/comic page.

For each detection, return:
- "box_2d": its bounding box as [ymin, xmin, ymax, xmax] on a 0-1000 normalized scale.
- "text": the verbatim text inside it (empty string if there is none).
- "kind": exactly one of "speech", "thought", or "narration".

Bounding box rules (CRITICAL):
- The box MUST enclose the ENTIRE bubble shape — its full outline and whole filled
  interior (white / colored / screentoned), INCLUDING the pointing tail — NOT just
  the text. The text is almost always smaller than the bubble; never box only the
  text glyphs, or the bubble will be clipped.
- If a bubble is partially cut off by a panel border or the page edge, still box its
  full visible extent up to that edge.
- Give each distinct bubble its own box. Do NOT merge two touching or overlapping
  bubbles into one box, and do NOT split a single bubble into several boxes.

Kinds:
- "speech": a tailed, rounded/oval speech bubble.
- "thought": a cloud-shaped or dotted-tail thought bubble.
- "narration": a rectangular narration/caption box with no tail.

Detection rules:
- Include EVERY bubble, even if it is small, faint, low-contrast, off-white / grey /
  screentoned, borderless (text with no drawn outline), or overlaps artwork or a
  panel border.
- Do NOT include sound effects (SFX / onomatopoeia) drawn directly on the art,
  outside any bubble.
- Do NOT emit a detection for empty regions or plain artwork."""


def _render_detect_prompt() -> str:
    return _DETECT_PROMPT_TEXT


ACTIVE_WEBTOON_BUBBLE_DETECT_PROMPT = PromptTemplate(
    id="webtoon_bubble_detect",
    version="v1",
    model=MODEL_NAME,
    _render=_render_detect_prompt,
    # _render's body is just `return _DETECT_PROMPT_TEXT` — fold in the actual
    # constant so content_hash moves when the prompt text changes (see #715).
    _hash_extra=(_DETECT_PROMPT_TEXT,),
)
