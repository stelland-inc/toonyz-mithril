from app.prompts.base import PromptTemplate

MODEL_NAME = "gemini-3.8-flash"


def _render(episode_text: str, series_id: str, episode_label: str) -> str:
    """Build the extraction prompt from the CharacterSheetGenerator analyze shape."""
    label_line = f"Episode label: {episode_label}" if episode_label else "Episode label: unknown"
    return f"""
You are a story analyst for a creative studio. Read the episode text and extract structured character information for character design and master-data review.

Series ID: {series_id}
{label_line}

For each character, extract:
- name: Character's name. If appearance/clothing changes, use "Name_Situation" format.
- role: one of "protagonist", "antagonist", "supporting", or "minor".
- isProtagonist: true only for the main hero/protagonist.
- age: age or age range if stated or clearly implied.
- gender: gender if stated or clearly implied.
- traits: visual features useful for character art, especially hair, eyes, scars, tattoos, or distinctive features.
- appearance: detailed physical description.
- clothing: attire description with colors, style, and era.
- personality: key traits in 4-5 words.
- backgroundStory: relevant history, occupation, or role in the episode.

Rules:
1. Identify every character who has at least one line of dialogue or is visually/story-relevant to the episode.
2. Do not invent unsupported details. Use empty strings for unknown fields.
3. If a character's appearance changes significantly, create separate entries using "Name_Situation" format.
4. A character's name or nickname is often a metaphor or epithet (e.g. a person called "the Crocodile" or "Fox" for being ruthless or cunning), not a literal species. Only describe non-human physical features (scales, fur, animal ears, a literal animal body, etc.) in `appearance`/`traits` when the text explicitly states the character IS that creature or has that literal trait — never infer it from the name/nickname alone. When in doubt, describe the character as human.
5. Output JSON only in the requested schema.

Episode Text:
---
{episode_text[:30000]}
---
(Text truncated if too long)
"""


ACTIVE_CHARACTER_LABELING_PROMPT = PromptTemplate(
    id="character_labeling",
    version="v2",
    model=MODEL_NAME,
    _render=_render,
)
