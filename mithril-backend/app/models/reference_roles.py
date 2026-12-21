"""Roles for scene-frame reference images (#967).

The frontend decides what each reference is (a character sheet, a background, an earlier
frame ...) and sends that as `reference_roles`, parallel to `reference_urls`. The role, never
the label text, picks the instruction the model gets, so a client cannot invent one: unknown
roles are rejected here. Labels are built from sheet names users write, so they are cleaned
before they reach the prompt.

Pure logic: no provider calls, no settings.
"""

import re

REFERENCE_ROLES: tuple[str, ...] = (
    "sheet",
    "background",
    "master",
    "ref_frame",
    "prior_frame",
    "upload",
    # Batch 3: the previous shot's frame, for continuity (not identity only).
    "previous_shot",
    # Audit P1.4 (VIS-15): the previous shot for light, clothes and held objects only; it no longer
    # says "keep the place … and who is where", one of four signals that copied the composition.
    "continuity",
    # Owner decision R-2 (2026-11-18): on a redraw, the next shot's frame, for light, clothes and held objects.
    "next_shot",
)

# Roles the model is told to take identity from, not the scene.
IDENTITY_ONLY_ROLES: frozenset[str] = frozenset({"ref_frame", "prior_frame"})

MAX_LABEL_CHARS = 80
# RC3 composes its own labels (what a picture shows and what must not be copied from it); cut at 80 they lose the rule.
MAX_COMPOSED_LABEL_CHARS = 600

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f  ]+")


def sanitize_label(label: str | None, limit: int = MAX_LABEL_CHARS) -> str:
    """One line, no control characters, at most ``limit`` characters."""
    return _CONTROL.sub(" ", label or "").strip()[:limit].strip()


def validate_reference_roles(roles: list[str], urls: list[str]) -> list[str]:
    """Return `roles` when it is empty (legacy) or parallel to `urls` with known roles.

    Raises ValueError otherwise.
    """
    if not roles:
        return roles
    if len(roles) != len(urls):
        raise ValueError(
            f"reference_roles must be empty or match reference_urls in length "
            f"({len(roles)} roles, {len(urls)} urls)"
        )
    unknown = sorted({r for r in roles if r not in REFERENCE_ROLES})
    if unknown:
        raise ValueError(f"unknown reference role(s): {', '.join(unknown)}")
    return roles
