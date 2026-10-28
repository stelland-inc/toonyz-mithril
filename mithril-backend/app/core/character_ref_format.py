"""Character reference format inheritance for Direction Analysis (#978, FR4).

Storyboard stamps the format on each scene it writes; Direction Analysis reads those stamps
instead of the live setting, so a change to the setting mid-run can't mix formats in a project.
Pure logic: no Firestore, no genai.
"""

from collections.abc import Iterable

from app.models.job import CharacterRefFormat

SCENE_STAMP_KEY = "__scene_char_ref_format"


def parse_stamp(value: object) -> CharacterRefFormat | None:
    """A stamp as an enum, or None (Default) for a missing or unknown value."""
    try:
        return CharacterRefFormat(value)
    except ValueError:
        return None


def inherit_from_clips(clips: Iterable[dict]) -> tuple[CharacterRefFormat | None, bool]:
    """The format the clips' scenes were made with, and whether their stamps disagree.

    The format slot sits in a job-wide system prompt, so differing stamps (for example a scene
    regenerated through `storyboard/revise-scene`, which doesn't stamp) fall back to Default.
    """
    stamps = {parse_stamp(c.get(SCENE_STAMP_KEY)) for c in clips}
    if len(stamps) > 1:
        return None, True
    return (stamps.pop() if stamps else None), False


def char_ref_meta(character_ref_format: CharacterRefFormat | None, common_rules: bool) -> dict:
    """LLM-call meta for the format. It only takes effect with the common-rules gate ON, so
    `applied` says whether the prompt actually changed."""
    return {
        "character_ref_format": character_ref_format.value if character_ref_format else None,
        "character_ref_format_applied": character_ref_format is not None and common_rules,
    }


def stamp_direction_analysis(
    doc: dict, character_ref_format: CharacterRefFormat | None, common_rules: bool
) -> dict:
    """`doc` with `characterRefFormat` set, only when the format took effect."""
    if character_ref_format is not None and common_rules:
        doc["characterRefFormat"] = character_ref_format.value
    return doc
