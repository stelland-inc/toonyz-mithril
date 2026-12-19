"""The acting a person approved is what is asked for (Step 6 story audit, 2026-12-19; ``rc4_story_in_clips_enabled``).

Beside the Direction's own words the request carried a stock list of expressions (``rc3_performance_lexicon``): "disgust" is
"nose wrinkled, upper lip raised, head pulled back, hand raised to keep away", whatever the approved acting says the hands do.
A woman whose approved acting is an angry question raised her palm at the camera (paid test, shot 4-2). So for somebody
whose acting is written, the stock list speaks of the face only; the body, the hands and what is done come from the words.
The check asks the same. And about one person's hair only one source is asked: the approved record where it says it.

Pure: no I/O, no settings, no model call. No story, name or language is assumed.
"""

from __future__ import annotations

import re
from typing import Any

from app.core import rc3_scene_graph as sg
from app.core import rc3_step4_words

HEAD = "PERFORMANCE"
BODY = ("What bodies and hands do, and how people move, comes only from the approved direction; the lines above are their faces "
        "and where they look, and where the approved direction says it otherwise, it wins.")
_MORE_THAN_A_FACE = re.compile(
    r"\b(?:hands?|arms?|fists?|fingers?|shoulders?|chest|bod(?:y|ies)|head|neck|stomach|knees?|posture|movements?|steps?|"
    r"leaning|bending|edging|shrinking|flinch|freez\w*|frozen|shak\w+|nods?|gasp\w*|breath\w*|exhale|sob\w*|laughter|half-laugh|wiping|\w*blink\w*|"
    r"looking|gaze|glances?|stare|stillness|following|watching|fidgeting|unable)\b", re.I)
_ASKED = re.compile(r"(?P<head>(?:.*\b)?does (?P<who>.+?) show )(?P<cues>.+)\?", re.I)


def face_only(cues: str) -> str:
    """The stock cues that speak of nothing but the face ("" for none)."""
    said = (c.strip().replace(" and unblinking", "") for c in cues.split(","))
    return ", ".join(c for c in said if c and not _MORE_THAN_A_FACE.search(c))


def acts(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    """Whose acting the approved Direction writes for the shot (entity IDs)."""
    return {str(a.get("actor_ref")) for a in rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []
            if isinstance(a, dict) and str(a.get("instruction") or "").strip()}


def _names(direction_doc: dict[str, Any] | None, shot_id: str) -> set[str]:
    written = acts(direction_doc, shot_id)
    return {str(n) for e, n in sg.names_for_shot(direction_doc, shot_id).items() if e in written} if written else set()


def _path(cues: str) -> str:
    """An expression and what it changes to, each step the face only, with what it is a reaction to."""
    kept: list[str] = []
    asides = re.findall(r"\([^()]*\)", cues)
    masked = re.sub(r"\([^()]*\)", "\0", cues)
    for join, step in zip(["", *re.findall(r", (then|shifting to) ", masked)], re.split(r", (?:then|shifting to) ", masked), strict=True):
        why = " " + asides.pop(0) if "\0" in step and asides else ""
        face = face_only(step.replace("\0", "").strip())
        if face:
            kept.append(f"{f'{join} ' if join and kept else ''}{face}{why}")
    return ", ".join(kept)


def as_approved(performance: str | None, direction_doc: dict[str, Any] | None, shot_id: str,
                feelings: dict[str, str] | None = None) -> str | None:
    """The PERFORMANCE block without what the stock list makes up for a body. ``feelings``: ``{name: one plain word}``,
    said where nothing of the face is left. The block as it is for somebody whose acting is not written."""
    names = _names(direction_doc, shot_id)
    if not performance or not names:
        return performance
    out, changed = [], False
    for line in performance.split("\n"):
        who, colon, said = line.partition(": ")
        if not colon or who not in names:
            out.append(line)
            continue
        cut = re.search(r"; looking at |\. (?:Over the shot|Intent|Not )|\.$", said)
        cues, rest = (said[:cut.start()], said[cut.start():]) if cut else (said, "")
        against = re.search(r" Not ([^.]*)\.$", rest)
        if against and _MORE_THAN_A_FACE.search(against.group(1)):
            rest = rest[:against.start()]
        face = _path(cues) or (feelings or {}).get(who) or ""
        new = f"{who}: {face}{rest}" if face else f"{who}: {rest.removeprefix('; ').removeprefix('. ')}"
        changed = changed or new != line
        out.append(new)
    return "\n".join([*out, BODY] if changed else out)


def questions(items: list[dict[str, Any]] | None, direction_doc: dict[str, Any] | None, shot_id: str) -> list[dict[str, Any]]:
    """The check's questions as the picture was asked for: an expression is asked of the face only, and hair once, as the
    approved record has it (words read off an older sheet made the check order the other colour)."""
    names = _names(direction_doc, shot_id)
    record = [str(it.get("question")) for it in items or [] if it.get("kind") == "record_hair"]
    out = []
    for it in items or []:
        asked = str(it.get("question"))
        if it.get("kind") == "identity" and (hair := re.search(r"\bIs (.+?)'s hair the same colour", asked)) and any(
                q.startswith(f"Does {hair.group(1)}'s hair look like this") for q in record):
            continue
        m = _ASKED.fullmatch(asked) if it.get("kind") == "expression" else None
        if m and m["who"] in names:
            face = face_only(m["cues"])
            if not face:
                continue
            it = {**it, "question": f"{m['head']}{face}?", "correction": str(it.get("correction")).replace(m["cues"], face)}
        out.append(it)
    return out
