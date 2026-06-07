from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3-pro-image-preview"


def _render_bg(prompt: str) -> str:
    return prompt.strip()


ACTIVE_BG_PROMPT = PromptTemplate(
    id="bg_generation",
    version="v1",
    model=MODEL_NAME,
    _render=_render_bg,
)
