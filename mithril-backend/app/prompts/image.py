from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3-pro-image-preview"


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
