"""One theme through all the songs of a film (owner, 2026-12-31; ``rc4_music_theme_enabled``, with ``rc4_music_songs_enabled``).

Each song was asked for by itself: a key in common and the words "one recurring theme" say nothing of a melody to a model that has
not heard the other song. Here one song of the film is the home of the theme: it is asked for a short melody one can hum, stated
plainly (left to itself the demo's was four held notes in eleven seconds, nothing to know again). Every other is made with that
piece of it to listen to (``conditioning_ref`` of the provider's music_v2 models) and with what the theme does there: it comes back
in minor and broken where the story is tense, or as its first notes only where the music is faint. How closely a song keeps to
the piece follows how near its feeling is: a warm theme copied into a threat would tell the wrong story.

Pure: no I/O, no settings, no model."""

from __future__ import annotations

from typing import Any

from app.core import rc4_music_sections as sections

RANGE_MAX_MS = 30_000  # the provider's longest piece to listen to
HEARD_SEC = 8.0  # a theme needs this long to be heard as one
# Where a theme is born: music with a melody that has room to be heard; the threat and the drone answer it.
HOMES = (("tender", "sorrow", "grand", "plain"), ("bright",))
RETURNS = {
    "tender": "the main theme returns, quiet and simple",
    "plain": "the main theme returns, quiet and simple",
    "sorrow": "the main theme returns in minor, slow and bare",
    "grand": "the main theme returns in full, broad and high",
    "bright": "the main theme returns, quick and light",
    "tense": "the main theme returns in minor, broken into short pieces that do not resolve",
    "still": "only the first notes of the main theme, very slow and far away",
}
AGAIN = "the main theme returns as it was first heard"


def _sounding(piece: dict[str, Any], silent: list[dict[str, Any]]) -> float:
    return sum(s["length"] for s in sections.spans(piece, silent))


def linked(pieces: list[dict[str, Any]], silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pieces, each with its part in the theme (``theme``: ``{home}`` or ``{says, strength}``). As they are where fewer than
    two are heard."""
    heard = [p for p in pieces if p.get("kind") and _sounding(p, silent) > 0]
    if len(heard) < 2:
        return pieces
    long = [p for p in heard if _sounding(p, silent) >= HEARD_SEC] or heard
    # The first with a melody: the viewer must have heard it before it can come back.
    home = next((p for kinds in HOMES for p in long if p["kind"] in kinds), None) or max(long, key=lambda p: _sounding(p, silent))
    out = []
    for piece in pieces:
        if piece is home:
            piece = {**piece, "theme": {"home": True}}
        elif any(piece is p for p in heard):
            same = piece["kind"] == home["kind"]
            piece = {**piece, "theme": {
                "home": False, "says": AGAIN if same else RETURNS[piece["kind"]],
                "strength": "high" if same else "low" if piece["kind"] == "still" else "medium"}}
        out.append(piece)
    return out


def home_range(plan: dict[str, Any]) -> dict[str, int]:
    """The piece of the home song the others listen to: its longest part with music, from the beginning, never the few seconds
    asked for past its end."""
    at, best = 0, (0, 0)
    chunks = plan["chunks"]
    for i, chunk in enumerate(chunks):
        tail = i == len(chunks) - 1 and i > 0 and chunk["duration_ms"] == round(sections.TAIL_SEC * 1000)
        if not _rest(chunk) and not tail and chunk["duration_ms"] > best[1] - best[0]:
            best = (at, at + chunk["duration_ms"])
        at += chunk["duration_ms"]
    return {"start_ms": best[0], "end_ms": min(best[1], best[0] + RANGE_MAX_MS)}


def stated(plan: dict[str, Any], identity: list[str]) -> dict[str, Any]:
    """What the home song is asked for: the theme said plainly by its leading instrument, in the piece the others listen to."""
    lead = next((x.removeprefix("led by ") for x in identity if x.startswith("led by ")), "one instrument")
    since, at, chunks = home_range(plan)["start_ms"], 0, []
    for chunk in plan["chunks"]:
        if at == since:
            chunk = {**chunk, "positive_styles": [f"a simple main theme of a few notes that one can hum, stated plainly by {lead}", "a clear singing melody",
                                                  *chunk["positive_styles"]],
                     "negative_styles": [*chunk["negative_styles"], "only long held chords", "no melody"]}
        chunks.append(chunk)
        at += chunk["duration_ms"]
    return {"chunks": chunks}


def _rest(chunk: dict[str, Any]) -> bool:
    return chunk["text"] == "[Rest]"


def _enters(chunks: list[dict[str, Any]]) -> list[int]:
    """Where the music comes in: at the beginning, and after each rest."""
    return [i for i, c in enumerate(chunks) if not _rest(c) and (i == 0 or _rest(chunks[i - 1]))]


def said(plan: dict[str, Any], says: str) -> dict[str, Any]:
    """What a song that is not the home is asked for: the theme named where it comes in, in place of "opens the score"."""
    chunks = [dict(c) for c in plan["chunks"]]
    for i in _enters(chunks):
        chunks[i]["positive_styles"] = [says, *(x for x in chunks[i]["positive_styles"] if x != "opens the score")]
    return {"chunks": chunks}


def listening(plan: dict[str, Any], song_id: str, piece: dict[str, int], strength: str) -> dict[str, Any]:
    """The same request with the home song to listen to, where the music comes in: the first chunk leads all after it."""
    enters = set(_enters(plan["chunks"]))
    return {"chunks": [{**c, "conditioning_ref": {"song_id": song_id, "range": dict(piece)}, "condition_strength": strength}
                       if i in enters else c for i, c in enumerate(plan["chunks"])]}
