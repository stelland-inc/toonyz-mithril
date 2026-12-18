"""RC3 music brief prompt (#1044 D3).

One flash call turns the run's script into a short English prompt for an instrumental
underscore. The scene purposes (Korean, in story order) go in; the model names a mood arc that
follows the story's turns. The provider only ever sees the English output (#1010); the prompt
asks for room for dialogue and forbids artists, songs and vocals.

The response schema is a module constant so a change to it moves the content hash.
"""

from app.prompts.base import PromptTemplate

# Merge (#1057): Gemini 2.5 is retired on rc4; the flash class is gemini-3.5-flash-lite (not in the hash).
MODEL_NAME = "gemini-3.5-flash-lite"

MAX_PROMPT_CHARS = 450
MAX_MOODS = 6

RESPONSE_SCHEMA = {
    "type": "object",
    "properties": {
        "prompt": {"type": "string"},
        "mood": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["prompt", "mood"],
}


TIMES_LINE = (
    "The seconds in front of each scene say when it plays. Where the music should turn, name that second in the prompt, "
    "and keep one theme through the whole piece. "
)


def _render_brief(purposes: list[str], length_sec: int, timed: bool = False) -> str:
    """``timed`` (audit gap 10, ``rc4_music_scene_times_enabled``): the purposes carry their scene's seconds."""
    scenes = "\n".join(f"{i}. {purpose}" for i, purpose in enumerate(purposes, 1))
    return (
        "You write the brief for the background music of a short story video. "
        f"The video runs about {length_sec} seconds. Below, in story order, is what each scene "
        "is for (the text may be in Korean).\n\n"
        f"{scenes}\n\n"
        "Write one prompt, in English, for an instrumental music generator. It must describe a "
        "single underscore that follows the story's turns: name the mood at the start, how it "
        "changes where the story turns, and how it ends, in that order. Name instruments, tempo "
        "and texture in plain words. Keep it sparse and low in the mix so spoken dialogue stays "
        f"clear. {TIMES_LINE if timed else ''}Do not name any artist, band, song, film or franchise. Do not ask for vocals, "
        "singing, lyrics, choir or spoken words. "
        f"The prompt is at most {MAX_PROMPT_CHARS} characters. "
        f"Also list the moods you used, in order, as at most {MAX_MOODS} short English words. "
        'Return JSON only: {"prompt": "...", "mood": ["..."]}'
    )


ACTIVE_RC3_MUSIC_BRIEF_PROMPT = PromptTemplate(
    id="rc3_music_brief",
    version="v1",
    model=MODEL_NAME,
    _render=_render_brief,
    _hash_extra=(repr(RESPONSE_SCHEMA), str(MAX_PROMPT_CHARS), str(MAX_MOODS)),
)
