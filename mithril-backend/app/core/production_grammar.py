"""Production grammar resolver (Global Production Context, epic #634, slice-1 #636).

Deterministic lookup tables that turn a finite-dimension tag (e.g.
`movement_speed: run_fast`) into a short prompt fragment a downstream
consumer (DirectionAnalysis, ImageGenerator, ...) can inject verbatim.

Pure module: no genai, no credits, no I/O, no imports from providers/
services/handlers. See docs/global-production-context-spec.md ("Finite
dims" strategy). Fuzzy dims (tone, pacing) are explicitly out of scope —
those are injected as raw enum values into the LLM prompt elsewhere.
"""

MOVEMENT_SPEED_FRAGMENTS: dict[str, str] = {
    "walk_slow": "Slow, deliberate walking pace; measured steps, minimal camera shake, unhurried motion.",
    "run_fast": "Fast running pace; urgent, propulsive motion with hard footfalls and rapid camera tracking.",
    "static": "No locomotion; subject holds position, motion limited to breathing, posture shifts, or micro-gestures.",
    "erratic": "Unpredictable, jerky motion; sudden bursts and stops, irregular rhythm, unstable camera framing.",
}

LIGHTING_STYLE_FRAGMENTS: dict[str, str] = {
    "dramatic_backlight": "Dramatic backlight; strong rim light from behind the subject, silhouette-leaning contrast, deep foreground shadow.",
    "soft_ambient": "Soft ambient lighting; diffuse, even illumination with gentle shadows and low contrast.",
    "harsh_spotlight": "Harsh spotlight; a single hard, focused light source carving sharp-edged shadows and blown highlights.",
}

_TABLES: dict[str, dict[str, str]] = {
    "movement_speed": MOVEMENT_SPEED_FRAGMENTS,
    "lighting_style": LIGHTING_STYLE_FRAGMENTS,
}


def resolve(dimension: str, tag: str | None) -> str:
    """Resolve a (dimension, tag) pair to its prompt fragment.

    Returns "" (never raises) for an unknown dimension, an unknown tag,
    a None tag, or an empty-string tag.
    """
    if not tag:
        return ""
    table = _TABLES.get(dimension)
    if table is None:
        return ""
    return table.get(tag, "")
