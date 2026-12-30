"""The text of an RC3 place drawing (#1161): the page route's lines (``src/lib/ai/placeLines.ts``) in Python.

The page route (``/api/generate_bg_sheet/generate-image``) used to draw RC3 places; a job draws them now and must send
the same words. ``tests/fixtures/place_text_cases.json`` holds inputs and the exact text expected; the frontend's
``placeLines.test.ts`` asserts the same file, so the two copies cannot drift unnoticed.
"""

from typing import Any

from app.core.person_exclusion import find_person_assoc

MAX_CONNECTED = 8
MAX_NAME_CHARS = 80


def next_door_line(name: str, subject: str = "The attached picture", its: str = "the attached") -> str:
    """The line for an attached place that this one opens onto."""
    return (
        f"{subject} is {name}, a different place that the place to draw opens directly onto. Keep the two "
        "consistent where they meet: the same doors and door frames, matching wall and floor finish, colours and light. "
        f"Do not copy {its} picture's framing or what it shows; show the place described above."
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


STYLE_LINE = (
    "The last attached picture shows the drawing style only: match its line, colouring and shading, not what it shows."
)


def panel_line(count: int) -> str:
    """#1209: the line for the comic panels of the place, which are the first pictures."""
    said = "picture is a panel" if count == 1 else f"{count} attached pictures are panels"
    first = "The first attached" if count == 1 else "The first"
    return (
        f"{first} {said} of the original webtoon showing this place. Draw this same place: the same architecture, "
        "layout, furniture, materials, colours and light. Where the description differs from the panels, follow the "
        "panels. Leave out every person, speech bubble, lettering and effect, and complete what they cover. Do not copy "
        "the panels' framing."
    )


def home_line(home_name: str, subject: str = "The attached picture", its: str = "the attached") -> str:
    """The line that asks for a part of a home drawn from the home's picture."""
    return (
        f"{subject} is {home_name}. The place to draw is part of that same home: keep exactly the same "
        "wall finish and wallpaper, floor, ceiling, doors and door frames, windows, kitchen fittings, colours and "
        f"light, as if the camera turned to look at this part of that home. Do not copy {its} picture's "
        "framing or what it shows; show the place described above."
    )


def place_text(
    prompt: str,
    negatives: str | None,
    connected_places: Any = None,
    home: dict | None = None,
    home_used: bool = False,
    panels: int = 0,
    style: bool = False,
) -> str:
    """What is sent to the provider as text: prompt, connected places, "Do not include", the comic panels' line (#1209),
    then (when the home's picture is attached, ``home_used``) the same-home or next-door line, then the style line.
    The pictures are attached in the order panels, home, style."""
    text = f"{prompt}{connected_line(connected_places)}"
    if negatives and negatives.strip():
        text += f"\n\nDo not include any of these: {negatives.strip()}"
    if panels:
        text += f"\n\n{panel_line(panels)}"
    if home and home_used:
        name = (home.get("name") or "").strip() or "the home"
        line = next_door_line if home.get("relation") == "connected" else home_line
        # Beside other pictures, the home is said by its number.
        named = (f"Attached picture {panels + 1}", "that") if panels or style else ()
        text += f"\n\n{line(name, *named)}"
    if style:
        text += f"\n\n{STYLE_LINE}"
    return text
