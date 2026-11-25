"""Person-exclusion guard for background prompts (PD critical principle).

Background prompts must describe only architecture, objects, lighting, material,
and color -- never a person/character, body part, silhouette, or any trace
implying a person's presence. This applies to the POSITIVE prompt text itself,
independent of any negative-prompt channel. The Gemini generate-from-reference
path has NO negative channel at all, so the positive prompt is the only guard.

Call assert_no_person_assoc() right before dispatching to the image provider.
On violation, regenerate from the planner stage.

The keywords, the negation grammar and the benign idioms live in person_exclusion_rules.json,
which the frontend guard `src/lib/ai/personExclusion.ts` reads too; a golden list runs in both.
"""

import json
import re
from pathlib import Path

# One rule set for both guards (audit P0.5, VIS-01): the TS guard imports the same file. The
# negation grammar covers a whole list ("no characters or people", "without people, figures or
# silhouettes"); before 2026-11 this copy understood one word only and rejected the background
# template's own wording, while the TS copy had been fixed.
_RULES = json.loads((Path(__file__).with_name("person_exclusion_rules.json")).read_text(encoding="utf-8"))

PERSON_ASSOC_KEYWORDS: list[str] = list(_RULES["keywords"])

# Approved negation clauses ("no characters, no people") are allowed -- the banned thing is an
# AFFIRMATIVE person reference, not the literal token used to exclude one. Stripped before
# scanning, with benign idioms ("a body of water", "square-foot", "man-made").
_NEGATION_RE = re.compile(_RULES["negation"].replace("{noun}", _RULES["personNoun"]), re.IGNORECASE)
_BENIGN_RE = re.compile(_RULES["benign"], re.IGNORECASE)


def find_person_assoc(prompt_text: str) -> str | None:
    """Return the first affirmative person-associated keyword, or None.

    Word-boundary matched so "surface" (face), "manga" (man), "handle" (hand),
    and "footpath" (foot) do NOT false-positive.
    """
    scrubbed = _BENIGN_RE.sub(" ", _NEGATION_RE.sub(" ", prompt_text.lower()))
    for k in PERSON_ASSOC_KEYWORDS:
        if re.search(rf"\b{re.escape(k)}\b", scrubbed):
            return k
    return None


def person_assoc_message(keyword: str) -> str:
    """User-facing, actionable message for a person-exclusion violation.

    Keeps the raw keyword (quoted) so the user knows what to edit, but framed as
    guidance rather than a dev error string. Safe to surface in the job error.
    """
    return (
        f'This background\'s description mentions a person or character ("{keyword}"). '
        "Backgrounds must be empty scenes -- remove people/characters from the "
        "description, then regenerate."
    )


def assert_no_person_assoc(prompt_text: str) -> None:
    """Raise ValueError (user-facing message) if a person keyword is present."""
    hit = find_person_assoc(prompt_text)
    if hit:
        raise ValueError(person_assoc_message(hit))
