"""One theme through all the songs of a film (owner, 2026-12-31; ``rc4_music_theme_enabled``, with ``rc4_music_songs_enabled``).

Each song was asked for by itself: a key in common and the words "one recurring theme" say nothing of a melody to a model that has
not heard the other song. So the theme is written first, by itself, as a composer does: a few bars one can hum, played alone.
Every song is then made with it to listen to (``conditioning_ref`` of the provider's music_v2 models) and is told what the theme
does there: it is first heard in its home song, comes back in minor and broken where the story is tense, or as its first notes only
where the music is faint. How closely a song keeps to it follows how near its feeling is: a warm theme copied into a threat would
tell the wrong story.

Not born in a song of the film: a song that must stay under the voices has no room for a melody. Asked for one all the same, the
demo's first song came back as five held chords in 30 s (2027-01-01). For the same reason the theme is measured before any song is
bought (``notes``, ``is_melody``).

Pure: no I/O, no settings, no model."""

from __future__ import annotations

from typing import Any

from app.core import rc4_music_sections as sections

THEME_SEC = 14
# Who plays it alone. A piano first: each note is struck, so there are notes. The second only where the first has no melody.
PLAYERS = ("a solo piano", "a solo violin")
MOVES, PITCHES = 6.0, 4  # a melody: at least so many new notes in 10 s, on so many pitches (held chords: 2 in 10 s)
HEARD_SEC = 8.0  # a theme needs this long to be heard as one
# Where the theme is first heard: music with a melody that has room to be heard; the threat and the drone answer it.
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
FIRST = "the main theme is heard for the first time, simply and clearly"
AGAIN = "the main theme returns as it was first heard"


def _sounding(piece: dict[str, Any], silent: list[dict[str, Any]]) -> float:
    return sum(s["length"] for s in sections.spans(piece, silent))


def linked(pieces: list[dict[str, Any]], silent: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pieces, each with its part in the theme (``theme``: ``{home, says, strength}``). As they are where fewer than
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
            piece = {**piece, "theme": {"home": True, "says": FIRST, "strength": "high"}}
        elif any(piece is p for p in heard):
            same = piece["kind"] == home["kind"]
            piece = {**piece, "theme": {
                "home": False, "says": AGAIN if same else RETURNS[piece["kind"]],
                "strength": "high" if same else "low" if piece["kind"] == "still" else "medium"}}
        out.append(piece)
    return out


def written(identity: list[str], player: str) -> dict[str, Any]:
    """The theme by itself, in the key and the tempo of its home song."""
    own = [x for x in identity if not x.startswith("led by ")]
    return {"chunks": [{
        "text": "[Theme]", "duration_ms": THEME_SEC * 1000,
        "positive_styles": [f"{player} alone plays one clear singing melody", "a short theme of about eight notes that one can hum, said once and then answered",
                            "the melody moves from note to note, one or two notes to each beat", "no accompaniment", "begins at once", *own],
        "negative_styles": [*sections.base.NEVER, "long held chords", "drone", "pads", "ambient", "slow swells", "percussion"]}]}


def notes(samples: Any, rate: int) -> list[tuple[float, int]]:
    """When a new note begins, and which (MIDI): a pitch that rises over its own last half second, near the loudest of its moment."""
    import numpy as np

    size, hop, low = 4096, round(rate * 0.05), 48
    if len(samples) < size + 6 * hop:
        return []
    window, bins, rows = np.hanning(size), np.fft.rfftfreq(4 * size, 1 / rate), []
    of = [(bins >= 440 * 2 ** ((m - 69.4) / 12)) & (bins <= 440 * 2 ** ((m - 68.6) / 12)) for m in range(low, 96)]
    for at in range(0, len(samples) - size, hop):
        spectrum = np.abs(np.fft.rfft(samples[at : at + size] * window, 4 * size))
        rows.append([spectrum[x].max() for x in of])
    levels = 20 * np.log10(np.array(rows) + 1e-9)
    loudest, out = levels.max(), []
    for i in range(3, len(levels) - 2):
        top = levels[i].max()
        new = (levels[i : i + 3].min(axis=0) > levels[max(0, i - 10) : i - 1].max(axis=0) + 7) & (levels[i] > top - 9)
        if top > loudest - 40 and new.any() and (not out or (i * hop / rate) - out[-1][0] > 0.18):
            out.append((round(i * hop / rate, 2), low + int(np.where(new, levels[i], -999).argmax())))
    return out


def is_melody(found: list[tuple[float, int]], seconds: float) -> bool:
    return seconds > 0 and len(found) * 10 / seconds >= MOVES and len({pitch for _, pitch in found}) >= PITCHES


def _rest(chunk: dict[str, Any]) -> bool:
    return chunk["text"] == "[Rest]"


def _enters(chunks: list[dict[str, Any]]) -> list[int]:
    """Where the music comes in: at the beginning, and after each rest."""
    return [i for i, c in enumerate(chunks) if not _rest(c) and (i == 0 or _rest(chunks[i - 1]))]


def said(plan: dict[str, Any], says: str) -> dict[str, Any]:
    """What a song with the theme is asked for: what the theme does where the music comes in, in place of "opens the score"; and,
    but where only its first notes are wanted, soft in place of a few long notes: those leave no room for it."""
    faint, soft = sections.SAID[sections.FAINT], "soft and low, the melody still clear"
    chunks = [dict(c) for c in plan["chunks"]]
    for i in _enters(chunks):
        chunks[i]["positive_styles"] = [says, *(x for x in chunks[i]["positive_styles"] if x != "opens the score")]
    if says != RETURNS["still"]:
        for chunk in chunks:
            chunk["positive_styles"] = [soft if x == faint else x for x in chunk["positive_styles"]]
            chunk["text"] = "[Soft]" if chunk["text"] == "[Faint]" else chunk["text"]
    return {"chunks": chunks}


def listening(plan: dict[str, Any], song_id: str, strength: str) -> dict[str, Any]:
    """The same request with the theme to listen to, where the music comes in: the first chunk leads all after it."""
    enters = set(_enters(plan["chunks"]))
    return {"chunks": [{**c, "conditioning_ref": {"song_id": song_id, "range": {"start_ms": 0, "end_ms": THEME_SEC * 1000}},
                        "condition_strength": strength} if i in enters else c for i, c in enumerate(plan["chunks"])]}
