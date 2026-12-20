"""Each speaker's words where that speaker's mouth says them, and a take that says its line once (owner review, 3-3,
2026-12-20; ``rc4_clip_review_words_enabled``).

Two things went wrong in clip 3-3, and neither was about that story:

1. **The take said part of its line twice** ("지금, 뭐라고?" twice): the approved voice's eleven_v3 take is used as it comes,
   and nothing compared what it says with the line. ``repeats`` finds a run of words the take says more often than the
   line has it; the take is then made again with another seed, at most ``RETAKES`` times.
2. **Two speakers' lines were laid as one piece**: when the render's own words were refused, the chained take of both
   speakers was laid at one onset, with 0.3 s between them, while the second speaker's mouth only moved 3.7 s after the
   first stopped, so his voice came 2.5 s early. ``pieces`` cuts the take into its lines and lays each where the
   render says that line (``rc4_mouth_voice.line_onset``), never over the line before it and inside the clip.

3. **A line the render said around extra sounds was laid in one piece (3-1).** The render added "어?" before the line
   and cut its end off, so the check refused it and the take was laid whole, near the mouth but at its own pace: the
   render said the line in 1.36 s, the take in 2.0 s, so no single placing could match the mouth. ``on_mouth`` finds the
   run of heard words that is the line, pairs the take's words with them letter by letter (a word the render ran together,
   "앞에서" for "앞에 서", is one piece; a word it cut off goes with the last word it said), and gives the warp's pieces,
   so the take is stretched word by word onto the mouth as a matched line is.

Pure: no I/O. Text is compared by letters and digits only, so Korean, English or any other script reads the same way.
"""

from __future__ import annotations

from typing import Any

from app.core import lipsync_warp as warp
from app.core import rc4_mouth_voice

RETAKES = 2  # a take that repeats words is made again at most this often
RUN_WORDS = 3  # runs of up to this many words are compared
RUN_LETTERS = 2  # a run shorter than this many letters is never called a repeat
PIECE_GAP_S = 0.15  # the least silence between two laid lines
TEMPO_MIN, TEMPO_MAX = 0.5, 2.0  # a piece stretched past these sounds wrong: the line is then laid as before


def repeats(text: str, words: list[dict]) -> bool:
    """Whether the take says a run of words (up to three) more often than the line has it."""
    heard = [warp._norm(str(w.get("text") or "")) for w in words or []]
    heard = [h for h in heard if h]
    want = warp._norm(text)
    if not heard or not want:
        return False
    for n in range(1, RUN_WORDS + 1):
        for i in range(len(heard) - n + 1):
            run = "".join(heard[i:i + n])
            if len(run) < RUN_LETTERS:
                continue
            said = sum(1 for j in range(len(heard) - n + 1) if "".join(heard[j:j + n]) == run)
            if said > max(1, want.count(run)):
                return True
    return False


def pieces(take_words: list[dict], beats: list[dict], heard: list[dict], clip_sec: float,
           take_sec: float) -> list[dict[str, Any]] | None:
    """``[{beatId, start, end, at}]``: each line of the take (``start``-``end`` in the take) and when it is laid (``at``).

    A line is laid where the render says it, searched only after the line before it; one the render is not heard saying
    follows the line before it after the least silence (the first one: from the clip's start). A line never starts before
    the one before it has ended, and the last ends inside the clip as far as moving it earlier allows. ``None`` with fewer than two lines or words."""
    timing = warp.beat_timing(beats, take_words)
    if len(timing) < 2 or len(timing) != len(beats):
        return None
    out: list[dict[str, Any]] = []
    for i, (beat, t) in enumerate(zip(beats, timing, strict=True)):
        start = 0.0 if i == 0 else round((timing[i - 1]["endSec"] + t["startSec"]) / 2, 3)
        end = take_sec if i == len(timing) - 1 else round((t["endSec"] + timing[i + 1]["startSec"]) / 2, 3)
        lead = t["startSec"] - start  # the take's silence before this line's first word
        floor = out[-1]["at"] + (out[-1]["end"] - out[-1]["start"]) + PIECE_GAP_S if out else 0.0
        after = [w for w in heard or [] if float(w.get("start") or 0.0) >= floor - 1e-9]
        found = rc4_mouth_voice.line_onset(str(beat.get("text") or ""), after)
        at = found - lead if found is not None else floor
        out.append({"beatId": t["beatId"], "start": start, "end": end, "at": round(max(floor, at, 0.0), 3)})
    room = max(0.0, clip_sec - rc4_mouth_voice.CLIP_TAIL_S)
    over = out[-1]["at"] + (out[-1]["end"] - out[-1]["start"]) - room
    if over > 0:
        floor = out[-2]["at"] + (out[-2]["end"] - out[-2]["start"]) + PIECE_GAP_S
        out[-1]["at"] = round(max(floor, out[-1]["at"] - over), 3)
    return out


def laid_words(take_words: list[dict], laid: list[dict[str, Any]]) -> list[dict]:
    """The take's words at the times they are heard once its lines are laid by ``pieces``."""
    out = []
    for w in take_words:
        piece = next((p for p in laid if p["start"] - 1e-9 <= float(w["start"]) < p["end"] + 1e-9), laid[-1])
        shift = piece["at"] - piece["start"]
        out.append({**w, "start": round(w["start"] + shift, 3), "end": round(w["end"] + shift, 3)})
    return out


def mix_args(take_path: str, laid: list[dict[str, Any]], out_wav: str) -> list[str]:
    """ffmpeg arguments that cut each line out of the take and lay it at its time, into one mono WAV."""
    chains = []
    for i, p in enumerate(laid):
        chains.append(f"[0:a]atrim=start={p['start']:.3f}:end={p['end']:.3f},asetpts=PTS-STARTPTS,"
                      f"aformat=sample_rates=44100:channel_layouts=mono,adelay={round(p['at'] * 1000)}:all=1[p{i}]")
    labels = "".join(f"[p{i}]" for i in range(len(laid)))
    mix = f"{labels}amix=inputs={len(laid)}:normalize=0:duration=longest[a]"
    return ["-y", "-v", "error", "-i", take_path, "-filter_complex", ";".join([*chains, mix]), "-map", "[a]",
            "-c:a", "pcm_s16le", out_wav]


def line_run(text: str, heard: list[dict]) -> tuple[int, int] | None:
    """``(first, last)`` index of the run of heard words closest to ``text`` (``rc4_mouth_voice.line_onset``'s search,
    which skips a sound said before the line and a cut-off end), or ``None`` when no run is close enough."""
    want = warp._norm(text)
    if not want or not heard:
        return None
    best: tuple[float, int, int] | None = None
    for i in range(len(heard)):
        said = ""
        for j in range(i, len(heard)):
            said += warp._norm(str(heard[j].get("text") or ""))
            if len(said) > 2 * len(want):
                break
            score = warp._edit_distance(want, said) / len(want)
            if best is None or score < best[0] - 1e-9:
                best = (score, i, j)
    if best is None or best[0] > rc4_mouth_voice.ONSET_MATCH_MAX:
        return None
    return best[1], best[2]


def _letters_paired(a: list[str], b: list[str]) -> list[int | None]:
    """For each letter of ``a``, the index of the letter of ``b`` it is aligned with (same or changed), or ``None`` (a
    letter ``b`` does not have): the cheapest edit alignment."""
    n, m = len(a), len(b)
    cost = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n + 1):
        cost[i][0] = i
    for j in range(m + 1):
        cost[0][j] = j
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            cost[i][j] = min(cost[i - 1][j - 1] + (a[i - 1] != b[j - 1]), cost[i - 1][j] + 1, cost[i][j - 1] + 1)
    out: list[int | None] = [None] * n
    i, j = n, m
    while i > 0 and j > 0:
        if cost[i][j] == cost[i - 1][j - 1] + (a[i - 1] != b[j - 1]):
            out[i - 1] = j - 1
            i, j = i - 1, j - 1
        elif cost[i][j] == cost[i - 1][j] + 1:
            i -= 1
        else:
            j -= 1
    return out


def _span(words: list[dict]) -> dict:
    return {"text": " ".join(str(w.get("text") or "") for w in words), "start": float(words[0]["start"]),
            "end": float(words[-1]["end"])}


def on_mouth(take_words: list[dict], text: str, heard: list[dict]) -> list[dict] | None:
    """The warp's pieces (``lipsync_warp.seamless_segments``) that lay the take's words on the heard words that say the
    line: each take word goes with the heard word its first letter is aligned with (a heard word nobody's letter reaches
    joins the one before it; a take word whose letters the render never said goes with the word before it). ``None``
    when the render is not heard saying the line, a word has no time, or a piece would be stretched past
    ``TEMPO_MIN``-``TEMPO_MAX``."""
    found = line_run(text, heard)
    words = [w for w in take_words or [] if warp._norm(str(w.get("text") or ""))]
    if found is None or not words or any(w.get("start") is None or w.get("end") is None for w in words):
        return None
    said = [w for w in heard[found[0]:found[1] + 1] if warp._norm(str(w.get("text") or ""))]
    if not said or any(w.get("start") is None or w.get("end") is None for w in said):
        return None
    letters_a = [(k, ch) for k, w in enumerate(words) for ch in warp._norm(str(w["text"]))]
    letters_b = [(k, ch) for k, w in enumerate(said) for ch in warp._norm(str(w["text"]))]
    paired = _letters_paired([ch for _, ch in letters_a], [ch for _, ch in letters_b])
    owner: list[int | None] = [None] * len(words)
    for (k, _), j in zip(letters_a, paired, strict=True):
        if owner[k] is None and j is not None:
            owner[k] = letters_b[j][0]
    groups: list[tuple[list[dict], int]] = []  # (take words, first heard word index)
    for k, w in enumerate(words):
        at = owner[k]
        if groups and (at is None or at <= groups[-1][1]):
            groups[-1][0].append(w)  # cut off, or said in the same heard word
        else:
            groups.append(([w], 0 if at is None else at))
    starts = [g[1] for g in groups]
    ref = [_span(g[0]) for g in groups]
    seed = [_span(said[a:b]) for a, b in zip(starts, [*starts[1:], len(said)], strict=True)]
    segments = warp.seamless_segments(ref, seed)
    if any(not TEMPO_MIN <= float(s["tempo"]) <= TEMPO_MAX for s in segments):
        return None
    return segments


def warped_words(take_words: list[dict], segments: list[dict]) -> list[dict]:
    """The take's words at the times they are heard once ``segments`` are laid by the warp."""
    out = []
    for w in take_words:
        start = float(w.get("start") or 0.0)
        seg = next((s for s in segments if s["ref_start"] - 1e-9 <= start < s["ref_end"] + 1e-9), segments[-1])
        tempo = float(seg["tempo"]) or 1.0

        def at(t: float, seg: dict = seg, tempo: float = tempo) -> float:
            return round(seg["seed_start"] + (t - seg["ref_start"]) / tempo, 3)

        out.append({**w, "start": at(start), "end": at(float(w.get("end") or start))})
    return out
