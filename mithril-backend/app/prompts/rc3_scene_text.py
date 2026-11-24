"""RC3 on-screen text read-back prompt (#1037 D8).

After a clip of a shot that shows written text is stored, three frames are sent to a vision model
that only *reads* what is written on paper in the scene. Mithril compares the reading with the
expected words in code (``rc3_scene_text.check_result``); the model never judges.

The frames are sent after this text, in order, as images.
"""

from app.prompts.base import PromptTemplate

# Merge 2026-11-24: Gemini 2.5 is retired on this branch (D-1..D-13); the approved flash-class model reads.
MODEL_NAME = "gemini-3.5-flash-lite"


def _render_read(frame_count: int) -> str:
    return (
        f"These {frame_count} images are frames sampled in order from one short video clip. "
        "In each image, read any writing that is visible on an object in the scene: a paper note, "
        "a letter, a sign, a sheet of paper, a phone screen. Copy it exactly as written, in its "
        "original language, character by character. Do not correct, translate or complete it. "
        "Ignore subtitles, captions, interface text and any text that is not part of an object in "
        "the scene. If an image shows no such writing, or the writing is too small or unclear to "
        "read, give an empty list for that image. "
        'Return JSON only, one entry per image in order: {"frames": [{"index": 1, "texts": ["..."]}]}'
    )


ACTIVE_RC3_SCENE_TEXT_READ_PROMPT = PromptTemplate(
    id="rc3_scene_text_read",
    version="v1",
    model=MODEL_NAME,
    _render=_render_read,
)
