from app.core.image_models import GEMINI_IMAGE_PRO_MODEL
from app.prompts.base import PromptTemplate

MODEL_NAME = GEMINI_IMAGE_PRO_MODEL  # image-model audit IM-1/IM-2


def _render_image(prompt: str, style_prompt: str | None = None) -> str:
    full = ""
    if style_prompt:
        full += f"STYLE: {style_prompt.strip()}\n"
    full += prompt.strip()
    return full


ACTIVE_IMAGE_PROMPT = PromptTemplate(
    id="image_generation",
    version="v1",
    model=MODEL_NAME,
    _render=_render_image,
)


# Role-aware wording for scene-frame references (#967). The legend is written once and each
# reference carries only its role tag, so the added text stays short however many references
# there are (Gemini 400s on long image prompts, NFR4). Fixed text (header + closing) is held
# under REFERENCE_ROLES_FIXED_MAX_CHARS by a test.
REFERENCE_ROLES_FIXED_MAX_CHARS = 300

REFERENCE_ROLES_HEADER = (
    "REFERENCE IMAGES — each is named below. A sheet shows how a character or item looks: "
    "keep its face, hair, outfit, colors. A background shows the setting. An earlier frame is "
    "identity only: ignore its pose, framing, background, lighting."
)
REFERENCE_ROLES_CLOSING = "Draw the scene from the prompt above."

# Allowlisted role -> the word the legend above uses for it.
REFERENCE_ROLE_TAGS: dict[str, str] = {
    "sheet": "sheet",
    "master": "sheet",
    "upload": "sheet",
    "background": "background",
    "ref_frame": "earlier frame",
    "prior_frame": "earlier frame",
    "previous_shot": "previous shot",
    "continuity": "previous shot",
    "next_shot": "next shot",
}

# Batch 3: the one role the header's "identity only" line does not cover. v3 (intent
# rc3-keyframes-drift-from-their-sheets): faces and hair come from the sheets, never from the
# previous shot, so one drifted frame no longer carries its drift down the scene.
PREVIOUS_SHOT_NOTE = (
    "keep the place, light, clothes, held objects and who is where; "
    "faces and hair always from the sheets; framing and pose from the prompt"
)


# Audit P1.4 (VIS-15): the previous shot without the place or positions; the set comes from the
# background and SET block, framing and positions from FRAMING.
CONTINUITY_NOTE = (
    "keep the light, clothes and held objects; the place from the background, framing and positions "
    "from the prompt; faces and hair from the sheets"
)

# Owner decision R-2 (2026-11-18): on a redraw, the shot right after this one, so the new frame still leads into it.
# Like CONTINUITY_NOTE: never the place, the framing or who is where.
NEXT_SHOT_NOTE = (
    "this frame leads into it: keep the light, clothes and held objects consistent with it; the place from the "
    "background, framing and positions from the prompt; faces and hair from the sheets"
)


def _render_reference_roles(part: str, index: int = 0, label: str = "", role: str = "") -> str:
    if part == "header":
        return REFERENCE_ROLES_HEADER
    if part == "closing":
        return REFERENCE_ROLES_CLOSING
    if part == "intro":
        if role == "previous_shot":
            return f"Reference {index + 1} — {label or 'previous shot'} (previous shot: {PREVIOUS_SHOT_NOTE}):"
        if role == "continuity":
            return f"Reference {index + 1} — {label or 'previous shot'} (previous shot: {CONTINUITY_NOTE}):"
        if role == "next_shot":
            return f"Reference {index + 1} — {label or 'next shot'} (next shot: {NEXT_SHOT_NOTE}):"
        return f"Reference {index + 1} — {label or 'reference'} ({REFERENCE_ROLE_TAGS[role]}):"
    raise ValueError(f"unknown reference-roles part: {part}")


ACTIVE_IMAGE_REFERENCE_ROLES_PROMPT = PromptTemplate(
    id="image_reference_roles",
    version="v5",
    model=MODEL_NAME,
    _render=_render_reference_roles,
    _hash_extra=(
        REFERENCE_ROLES_HEADER,
        REFERENCE_ROLES_CLOSING,
        repr(sorted(REFERENCE_ROLE_TAGS.items())),
        PREVIOUS_SHOT_NOTE,
        CONTINUITY_NOTE,
        NEXT_SHOT_NOTE,
    ),
)
