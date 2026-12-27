"""What staging is told when one scene is staged again with a person's corrections (``rc4_scene_restage_enabled``, off;
``app.core.rc4_scene_restage``).

The scene's first request is sent again as it was stored, its system text and its reply schema word for word, with this block
last. Nothing here is sent by any other call. Pure: no I/O."""

from __future__ import annotations

VERSION = "restage-v1"

PREVIOUS, CORRECTIONS, SHOTS, ENTRY = "previous_reply", "corrections", "shots_to_change", "entry_to_change"

_BEFORE_THE_SHOT = """- A correction "at the start" of a shot says how that shot's first picture is. When the shot before ends otherwise, write the event that makes the difference in the corrected shot itself, with timing "before". Never change how the shot before ends for it, unless that shot is in {SHOTS} too."""
_NO_TIMING = """- A correction "at the start" of a shot says how that shot's first picture is. It is so when the shot before has ended that way: the event that brings it belongs to the shot before, which is then in {SHOTS} too."""

RC4_SCENE_RESTAGE_TEXT = """CORRECTIONS TO THIS SCENE
{PREVIOUS} is this scene as it is staged now. A person compared it with the direction and decided what is right: {CORRECTIONS}. Write the whole scene again in the same form, with every correction true and everything else as it is.
- What a correction says is decided. It outranks the direction's sentences, the source text and {PREVIOUS} wherever they say otherwise. words are the person's own words: do what they mean.
- Only the shots in {SHOTS} may be written differently, and in them only what a correction needs. Copy every other shot exactly as {PREVIOUS} has it. In entry, only the people and openings in {ENTRY} may be written differently. look and geography stay exactly as they are: use no zone and no opening that is not there.
{START}
- What a correction changes stays so in the shots after it, until one of their own events changes it. Do not put it back by an event nobody asked for.
- What somebody has in their hands or wears, and what is in it, goes where they go, unless a correction says otherwise.
- Nobody else moves, changes how they hold themselves, comes or goes because of a correction, and no door changes, unless a correction says so.
- When the form has no way to say what a correction asks for, leave the scene as it is there. Never write something similar in its place."""


def text(timed: bool) -> str:
    """The block; ``timed``: whether the scene's reply form has ``timing`` on its events (``rc3_first_picture``)."""
    names = {"PREVIOUS": PREVIOUS, "CORRECTIONS": CORRECTIONS, "SHOTS": SHOTS, "ENTRY": ENTRY}
    return RC4_SCENE_RESTAGE_TEXT.format(START=(_BEFORE_THE_SHOT if timed else _NO_TIMING).format(**names), **names)


class StoredTemplate:
    """The stored system text with the block, for ``call_stage``: it is already in the project's language, so no sibling of it is
    ever looked for (``rc3_calls.stage_template``)."""

    id = "rc4_scene_restage"
    version = VERSION

    def __init__(self, system: str, timed: bool):
        self._text = f"{system}\n\n{text(timed)}"

    def render(self) -> str:
        return self._text
