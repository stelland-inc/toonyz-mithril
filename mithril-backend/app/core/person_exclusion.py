"""Person-exclusion guard for background prompts (PD critical principle).

Background prompts must describe only architecture, objects, lighting, material,
and color -- never a person/character, body part, silhouette, or any trace
implying a person's presence. This applies to the POSITIVE prompt text itself,
independent of any negative-prompt channel. The Gemini generate-from-reference
path has NO negative channel at all, so the positive prompt is the only guard.

Call assert_no_person_assoc() right before dispatching to the image provider.
On violation, regenerate from the planner stage.

Kept in parity with the frontend guard in
`src/lib/ai/personExclusion.ts` -- update both together.
"""

import re
from typing import Optional

PERSON_ASSOC_KEYWORDS = [
    "person",
    "people",
    "human",
    "man",
    "woman",
    "child",
    "character",
    "figure",
    "silhouette",
    "face",
    "hand",
    "hands",
    "foot",
    "footprint",
    "body",
    "crowd",
]

# Approved negation clauses ("no characters, no people") are allowed -- the
# banned thing is an AFFIRMATIVE person reference, not the literal token used to
# exclude one. Strip these before scanning so the guard does not reject the very
# wording it mandates.
_NEGATION_RE = re.compile(
    r"\bno (characters?|people|persons?|humans?|figures?|silhouettes?|bodies|body|faces?|hands?|feet|crowds?)\b",
    re.IGNORECASE,
)


def find_person_assoc(prompt_text: str) -> Optional[str]:
    """Return the first affirmative person-associated keyword, or None.

    Word-boundary matched so "surface" (face), "manga" (man), "handle" (hand),
    and "footpath" (foot) do NOT false-positive.
    """
    scrubbed = _NEGATION_RE.sub(" ", prompt_text.lower())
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
