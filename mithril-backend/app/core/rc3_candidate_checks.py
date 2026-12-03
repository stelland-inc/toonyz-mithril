"""Candidate checks and 07 items for the correction-rule trials (#1077 C1).

Pure: nothing here reads Firestore, a provider or the clock, and the RC3 handlers do not import this module. It is the
registry ``scripts/rc3_eval/trial.py`` looks a trial's ``change`` up in. A check that is kept is shipped on its own
switch, warn-only, by a separate change (spec S12); being in ``CHECKS`` does not run it anywhere.

A check is ``(script, paragraphs, story_pack, brief) -> list[beat_id]``: the beats it would flag. ``paragraphs`` is
``[{"id", "text"}]`` as ``split_paragraphs`` returns it.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

Check = Callable[[dict[str, Any], list[dict[str, str]], dict[str, Any], dict[str, Any]], list[str]]


def example_every_dialogue_beat(
    script: dict[str, Any], paragraphs: list[dict[str, str]], story_pack: dict[str, Any], brief: dict[str, Any]
) -> list[str]:
    """Flags every dialogue beat. It measures nothing: it exists to exercise the trial runner end to end (it must
    show full catch, a high false-alarm rate and ``too_few`` on small data). Remove it when the first real check lands."""
    flagged = []
    for scene in script.get("scenes") or []:
        for beat in (scene.get("beats") or []) if isinstance(scene, dict) else []:
            if isinstance(beat, dict) and beat.get("beat_id") and beat.get("kind") == "dialogue":
                flagged.append(str(beat["beat_id"]))
    return flagged


# too_long (first drafted 2026-12-03): the longest beat text each kind normally has. Set from uncorrected beats only,
# as the 95th percentile per kind over the 12 corrected sandbox runs of that day (195 beats), so false alarms are near
# 5% by construction on those runs and catch is measured on corrections the limits never saw. Characters, as written.
TOO_LONG_LIMITS: dict[str, int] = {"dialogue": 44, "action": 58, "reaction": 57}


def too_long_by_kind(
    script: dict[str, Any], paragraphs: list[dict[str, str]], story_pack: dict[str, Any], brief: dict[str, Any]
) -> list[str]:
    """Flags a beat whose text is longer than ``TOO_LONG_LIMITS`` allows for its kind. Kinds without a limit are not
    flagged."""
    flagged = []
    for scene in script.get("scenes") or []:
        for beat in (scene.get("beats") or []) if isinstance(scene, dict) else []:
            if not (isinstance(beat, dict) and beat.get("beat_id")):
                continue
            limit = TOO_LONG_LIMITS.get(str(beat.get("kind")))
            if limit is not None and len(str(beat.get("text") or "")) > limit:
                flagged.append(str(beat["beat_id"]))
    return flagged


CHECKS: dict[str, Check] = {
    "example_every_dialogue_beat": example_every_dialogue_beat,
    "too_long_by_kind": too_long_by_kind,
}

# 07 candidates: name -> the one line added to 07 in a trial. The rule ID is appended when it is rendered, so a line
# written here carries none.
REVIEW_ITEM_CANDIDATES: dict[str, str] = {}
