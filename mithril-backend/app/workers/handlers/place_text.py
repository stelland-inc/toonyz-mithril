"""The text of an RC3 place drawing (#1161): the page route's lines (``src/lib/ai/placeLines.ts``) in Python.

The page route (``/api/generate_bg_sheet/generate-image``) used to draw RC3 places; a job draws them now and must send
the same words. ``tests/fixtures/place_text_cases.json`` holds inputs and the exact text expected; the frontend's
``placeLines.test.ts`` asserts the same file, so the two copies cannot drift unnoticed.
"""

from typing import Any

from app.core.person_exclusion import find_person_assoc

MAX_CONNECTED = 8
MAX_NAME_CHARS = 80


def next_door_line(name: str) -> str:
    """The line for an attached place that this one opens onto."""
    return (
        f"The attached picture is {name}, a different place that the place to draw opens directly onto. Keep the two "
        "consistent where they meet: the same doors and door frames, matching wall and floor finish, colours and light. "
        "Do not copy the attached picture's framing or what it shows; show the place described above."
    )


def connected_line(names: Any) -> str:
    """The places this one opens onto, by name; a name the person guard refuses is left out, never sent."""
    said = [
        name.strip()[:MAX_NAME_CHARS]
        for name in (names if isinstance(names, list) else [])
        if isinstance(name, str) and name.strip() and not find_person_assoc(name)
    ][:MAX_CONNECTED]
    if not said:
        return ""
    return (
        f"\n\nThe place described above opens directly onto: {'; '.join(said)}. A door, doorway or passage in the "
        "picture leads there. Show only the place described above, never a second room of its own."
    )


def home_line(home_name: str) -> str:
    """The line that asks for a part of a home drawn from the home's picture."""
    return (
        f"The attached picture is {home_name}. The place to draw is part of that same home: keep exactly the same "
        "wall finish and wallpaper, floor, ceiling, doors and door frames, windows, kitchen fittings, colours and "
        "light, as if the camera turned to look at this part of that home. Do not copy the attached picture's "
        "framing or what it shows; show the place described above."
    )


def place_text(
    prompt: str,
    negatives: str | None,
    connected_places: Any = None,
    home: dict | None = None,
    home_used: bool = False,
) -> str:
    """What is sent to the provider as text: prompt, connected places, "Do not include", then (when the home's picture
    is attached, ``home_used``) the same-home or next-door line."""
    text = f"{prompt}{connected_line(connected_places)}"
    if negatives and negatives.strip():
        text += f"\n\nDo not include any of these: {negatives.strip()}"
    if home and home_used:
        name = (home.get("name") or "").strip() or "the home"
        line = next_door_line(name) if home.get("relation") == "connected" else home_line(name)
        text += f"\n\n{line}"
    return text
