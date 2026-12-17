"""The words the 2026-12-17 fixes added to a keyframe request, taken out again: an off baseline recorded before them
still compares every other byte (the golden files are not re-recorded). Nothing else may differ."""

from __future__ import annotations

import re

from app.core import rc3_world_model as wm
from app.core import rc4_render_contract as rc

_LOOKS = re.compile(r"\n?How these things look \(approved; the same in every shot\):(?:\n- [^\n]*)+")


def before(value):
    """``value`` (any JSON shape) as it was worded before: the rule naming the layout guide whether or not it was sent,
    no approved look in words, no rule about names and numbers."""
    if isinstance(value, dict):
        return {k: before(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [before(v) for v in value]
    if not isinstance(value, str):
        return value
    text = _LOOKS.sub("", value).replace(wm.world_rule(False), wm.WORLD_RULE).replace(f" {rc.NO_LABELS}", "")
    return text or None if text != value else value
