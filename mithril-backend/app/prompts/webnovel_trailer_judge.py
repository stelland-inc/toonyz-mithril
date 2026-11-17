"""Gate 10 camera-motion judge prompt (#717 — moved verbatim from
app/workers/handlers/webnovel_trailer_judge.py, no wording changes).

The judge call mixes text with sampled video frame images (`types.Part`
objects), so the versioned text is split across two templates — one for the
frames-intro text (sent before the images) and one for the judging
instruction (sent after) — rather than a single template returning one string.
"""

from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.5-flash-lite"


def _render_frames_intro(frame_count: int) -> str:
    return (
        f"These {frame_count} images are ordered frames sampled at regular intervals "
        "from a single video clip, in chronological order."
    )


def _render_judge_instruction(technique: str, technique_description: str) -> str:
    return (
        f'The clip was instructed to use a "{technique}" camera movement '
        f'({technique_description}). Judge whether that camera movement is '
        "actually visible across the frame sequence (change in framing/distance/tracking "
        "consistent with the instruction), not just present in one frame. "
        'Return JSON only: {"observed": <bool>, "reason": "<one short phrase>"}'
    )


ACTIVE_WEBNOVEL_TRAILER_JUDGE_FRAMES_INTRO_PROMPT = PromptTemplate(
    id="gate10_webnovel_trailer_judge_frames_intro",
    version="v1",
    model=MODEL_NAME,
    _render=_render_frames_intro,
)

ACTIVE_WEBNOVEL_TRAILER_JUDGE_INSTRUCTION_PROMPT = PromptTemplate(
    id="gate10_webnovel_trailer_judge_instruction",
    version="v1",
    model=MODEL_NAME,
    _render=_render_judge_instruction,
)
