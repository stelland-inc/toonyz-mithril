"""Cut rules for a demo storyboard made from one finished video (#1186, spec D6-D8).

A video with N shots has N-1 cuts, in seconds. Piece i runs from cut i-1 (or 0) to cut i (or the end).
"""
MIN_PIECE_SEC = 0.5
_EPS = 1e-6  # so float subtraction does not reject a piece of exactly 0.5 s


def _require_long_enough(shots: int, duration: float) -> None:
    if not duration >= shots * MIN_PIECE_SEC - _EPS:
        raise ValueError(f"The video is too short: {shots} shots need at least {shots * MIN_PIECE_SEC:g} seconds.")


def pick_cuts(
    scored: list[tuple[float, float]], shots: int, duration: float
) -> tuple[list[float], list[float]]:
    """Choose shots-1 cuts from the detected (time, score) pairs. Returns (cuts, guessed), both rising."""
    if shots < 1:
        raise ValueError(f"A direction needs at least one shot, not {shots}.")
    _require_long_enough(shots, duration)
    cuts: list[float] = []
    for time, _score in sorted(scored, key=lambda cut: cut[1], reverse=True):
        if len(cuts) == shots - 1:
            break
        # Inside the video too: the detector's frame times and ffprobe's length can disagree near the end.
        inside = MIN_PIECE_SEC - _EPS <= time <= duration - MIN_PIECE_SEC + _EPS
        if inside and all(abs(time - other) >= MIN_PIECE_SEC - _EPS for other in cuts):
            cuts.append(time)

    guessed: list[float] = []
    while len(cuts) < shots - 1:
        edges = [0.0, *sorted(cuts), duration]
        start, end = max(zip(edges, edges[1:]), key=lambda piece: piece[1] - piece[0])
        if end - start < 2 * MIN_PIECE_SEC - _EPS:
            cuts = [duration * i / shots for i in range(1, shots)]
            return cuts, list(cuts)
        cuts.append((start + end) / 2)
        guessed.append(cuts[-1])
    return sorted(cuts), sorted(guessed)


def check_cuts(cuts: list[float], shots: int, duration: float) -> None:
    """Raise ValueError unless these cuts give `shots` pieces in order, each long enough."""
    _require_long_enough(shots, duration)
    if len(cuts) != shots - 1:
        raise ValueError(f"{shots} shots need exactly {shots - 1} cuts, not {len(cuts)}.")
    edges = [0.0, *cuts, duration]
    # `not >=` rather than `<`, so NaN is refused too.
    if any(not end - start >= MIN_PIECE_SEC - _EPS for start, end in zip(edges, edges[1:])):
        raise ValueError(f"Cuts must be in order, with every piece at least {MIN_PIECE_SEC:g} seconds.")
