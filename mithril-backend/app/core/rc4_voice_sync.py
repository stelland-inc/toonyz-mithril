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

import math
from typing import Any

from app.core import lipsync_warp as warp
from app.core import rc4_mouth_voice

RETAKES = 2  # a take that repeats words is made again at most this often
RUN_WORDS = 3  # runs of up to this many words are compared
RUN_LETTERS = 2  # a run shorter than this many letters is never called a repeat
PIECE_GAP_S = 0.15  # the least silence between two laid lines
TEMPO_MIN, TEMPO_MAX = 0.5, 2.0  # a piece stretched past these sounds wrong: the line is then laid as before
EVEN_MIN, EVEN_MAX = warp.STRETCH_MIN, warp.STRETCH_MAX  # a voice played inside these still sounds like itself
PHRASE_GAP_S = 0.35  # mouths still for longer than this: the words on either side are never one piece
# How far a word inside a shared piece may start from its mouth. Freely, well inside what a viewer can notice (ITU-R
# BT.1359: 45 ms early, 125 ms late); to save a line from being laid off its mouth, what a viewer still accepts (90, 185).
EVEN_EARLY_S, EVEN_LATE_S = 0.04, 0.09
SAVED_EARLY_S, SAVED_LATE_S = 0.09, 0.185
# How far from its mouth an even pace may put a word: where the clip is still checked, as far as that check allows (a refusal
# there can cost another render); on a finished clip, what a viewer still accepts.
CHECKED = (0.045, 0.125)
FINISHED = (SAVED_EARLY_S, SAVED_LATE_S)
RING_S, RING_START_S, EASY = 0.15, 0.05, 1.15  # ``rung_out``: how much later a fast piece ends, its last word begins, and the pace aimed at
BREATH_S = 1.0  # the most of a take that is kept before its first word: a breath caught before it
JUMP = 1.12  # two words side by side whose paces differ by more than this are heard as a voice that stumbles
TOO_FAST = 1.25  # a line played faster than this over all has too little time in its clip: it is reported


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


def _atempo(piece: dict[str, Any]) -> str:
    return f"atempo={piece['tempo']:.4f}," if piece.get("tempo") else ""


def mix_args(take_path: str, laid: list[dict[str, Any]], out_wav: str) -> list[str]:
    """ffmpeg arguments that cut each line out of the take and lay it at its time, into one mono WAV."""
    chains = []
    for i, p in enumerate(laid):
        chains.append(f"[0:a]atrim=start={p['start']:.3f}:end={p['end']:.3f},asetpts=PTS-STARTPTS,"
                      f"{_atempo(p)}aformat=sample_rates=44100:channel_layouts=mono,adelay={round(p['at'] * 1000)}:all=1[p{i}]")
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


def once(text: str, words: list[dict]) -> list[dict]:
    """The take's words without the runs (up to ``RUN_WORDS`` words, ``RUN_LETTERS`` letters or more) it says more often
    than ``text`` has them: every copy past those the line has is left out, the first ones kept."""
    want = warp._norm(text)
    keep = list(words)
    for n in range(RUN_WORDS, 0, -1):
        i = 0
        while i + n <= len(keep):
            run = "".join(warp._norm(str(w.get("text") or "")) for w in keep[i:i + n])
            if len(run) >= RUN_LETTERS:
                before = sum(1 for j in range(i - n + 1) if "".join(warp._norm(str(w.get("text") or ""))
                                                                    for w in keep[j:j + n]) == run)  # not overlapping
                if before >= max(1, want.count(run)):
                    del keep[i:i + n]
                    continue
            i += 1
    return keep


def _span(words: list[dict]) -> dict:
    return {"text": " ".join(str(w.get("text") or "") for w in words), "start": float(words[0]["start"]),
            "end": float(words[-1]["end"])}


def on_mouth(take_words: list[dict], text: str, heard: list[dict], even: bool = False, clip_sec: float | None = None) -> list[dict] | None:
    """The warp's pieces (``lipsync_warp.seamless_segments``) that lay the take's words on the heard words that say the
    line: each take word goes with the heard words its letters are aligned with, from the one its first letter is in (a
    heard word no letter reaches, like the "응." and "허!" the render of 3-3 added, is in no piece). A take word whose letters the render never said goes with the word before it when it ends
    the line (a cut-off end) and is left out when it does not (a word the take said twice, or one the render skipped).
    Lines of several speakers chained into one take are laid the same way, each word on its own mouth. ``None``
    when the render is not heard saying the line, a word has no time, or a piece would be stretched past
    ``TEMPO_MIN``-``TEMPO_MAX``. ``even``: see ``steady``."""
    found = line_run(text, heard)
    every = [w for w in take_words or [] if warp._norm(str(w.get("text") or ""))]
    words = once(text, every)
    if found is None or not words or any(w.get("start") is None or w.get("end") is None for w in words):
        return None
    said = [w for w in heard[found[0]:found[1] + 1] if warp._norm(str(w.get("text") or ""))]
    if not said or any(w.get("start") is None or w.get("end") is None for w in said):
        return None
    letters_a = [(k, ch) for k, w in enumerate(words) for ch in warp._norm(str(w["text"]))]
    letters_b = [(k, ch) for k, w in enumerate(said) for ch in warp._norm(str(w["text"]))]
    paired = _letters_paired([ch for _, ch in letters_a], [ch for _, ch in letters_b])
    owner: list[int | None] = [None] * len(words)  # the heard word the take word's first said letter is in
    reach: list[int] = [-1] * len(words)  # the last heard word any of its letters is in
    for (k, _), j in zip(letters_a, paired, strict=True):
        if j is not None:
            owner[k] = letters_b[j][0] if owner[k] is None else owner[k]
            reach[k] = max(reach[k], letters_b[j][0])
    paired_at = [k for k, at in enumerate(owner) if at is not None]
    if not paired_at:
        return None
    groups: list[list[Any]] = []  # [take words, first heard word index, last heard word index]
    for k, w in enumerate(words):
        at = owner[k]
        if at is None and k < paired_at[-1]:
            continue  # said by the take only, or skipped by the render: left out of every piece
        if groups and (at is None or at <= groups[-1][2]):
            groups[-1][0].append(w)  # cut off at the end, or said in the same heard word
        else:
            first = 0 if at is None else at
            groups.append([[w], first, first])
        groups[-1][2] = max(groups[-1][2], reach[k])
    segments = _pieces_of(steady(groups, said, every, FINISHED if even else None), said, every)
    if any(not TEMPO_MIN <= float(s["tempo"]) <= TEMPO_MAX for s in segments):
        return None
    if not even:
        return segments
    # Where the mouth begins each word that begins a mouth's word; the letters of the others share one.
    mouth = {id(g[0][0]): said[g[1]].get("start") for g in groups}
    return with_breath(rung_out(segments, every, clip_sec, [{"start": mouth.get(id(w))} for w in every], FINISHED[1]), every)


def _pieces_of(groups: list[list[Any]], said: list[dict], every: list[dict]) -> list[dict]:
    """The warp's pieces for ``[take words, first heard word, last heard word]`` groups."""
    ref = [_span(g[0]) for g in groups]
    # A piece is laid over the heard words its own words' letters were said in: a sound the render added between them
    # ("응.", "허!" in 3-3) is in no piece, so no word is stretched over it.
    seed = [_span(said[g[1]:g[2] + 1]) for g in groups]
    segments = warp.seamless_segments(ref, seed)
    # A piece never reaches into a word left out (its lead or tail would play the end or start of it).
    played = [w for g in groups for w in g[0]]
    left_out = [w for w in every if not any(w is p for p in played)]
    for seg, core in zip(segments, ref, strict=True):
        for w in left_out:
            if float(w["end"]) <= core["start"] + 1e-9:
                seg["ref_start"] = round(max(seg["ref_start"], float(w["end"])), 3)
            elif float(w["start"]) >= core["end"] - 1e-9:
                seg["ref_end"] = round(min(seg["ref_end"], float(w["start"])), 3)
        length = seg["seed_end"] - seg["seed_start"]
        seg["tempo"] = round((seg["ref_end"] - seg["ref_start"]) / length, 4) if length > 0 else 1.0
    return segments


def _strain(tempo: float) -> float:
    """How far a tempo is outside what still sounds like the voice itself; 0 inside."""
    if tempo <= 0:
        return math.inf
    return max(0.0, math.log(EVEN_MIN / tempo), math.log(tempo / EVEN_MAX))


def _off_mouth(group: list[Any], segment: dict, said: list[dict], starts: dict[int, float]) -> tuple[float, float]:
    """``(earliest, latest)`` seconds a word of the piece starts before and after its own mouth (``starts``)."""
    errors = [segment["seed_start"] + (float(w["start"]) - segment["ref_start"]) / segment["tempo"] - starts[id(w)]
              for w in group[0] if id(w) in starts]
    return max(0.0, -min(errors, default=0.0)), max(0.0, max(errors, default=0.0))


def _skips(a: list[Any], b: list[Any], left_out: list[float]) -> bool:
    """Whether the take says a word between two groups that no piece plays."""
    return any(float(a[0][-1]["end"]) - 1e-9 <= t < float(b[0][0]["start"]) + 1e-9 for t in left_out)


def _whole_phrases(groups: list[list[Any]], said: list[dict], every: list[dict], even: tuple[float, float],
                   starts: dict[int, float], left_out: list[float]) -> list[list[Any]]:
    """The groups with every phrase (no pause of the mouth, no word left out) as one piece, where its paces differ by more
    than ``JUMP``, one pace strains the voice no more than the worst of them, and keeps each word within ``even``."""
    segments = _pieces_of(groups, said, every)
    ends = [i for i in range(1, len(groups)) if _skips(groups[i - 1], groups[i], left_out)
            or float(said[groups[i][1]]["start"]) - float(said[groups[i - 1][2]]["end"]) > PHRASE_GAP_S]
    out: list[list[Any]] = []
    for a, b in zip([0, *ends], [*ends, len(groups)], strict=True):
        phrase, tempos = groups[a:b], [float(s["tempo"]) for s in segments[a:b]]
        if len(phrase) > 1 and min(tempos) > 0 and max(tempos) / min(tempos) > JUMP:
            joined = [[w for g in phrase for w in g[0]], phrase[0][1], max(g[2] for g in phrase)]
            piece = _pieces_of([*groups[:a], joined, *groups[b:]], said, every)[a]
            early, late = _off_mouth(joined, piece, said, starts)
            if early <= even[0] and late <= even[1] and _strain(piece["tempo"]) <= max(map(_strain, tempos)) + 1e-6:
                phrase = [joined]
        out += phrase
    return out


def steady(groups: list[list[Any]], said: list[dict], every: list[dict], even: tuple[float, float] | None = None) -> list[list[Any]]:
    """The groups with a word that would be played much too fast or slow joined to the word beside it (3-7, 2026-12-31).

    One word the voice says longer than the mouth did ("이러면" at 1.9x between words at 1.0x) made the voice jump, and past
    2.0x the whole line was laid at its own pace: 1.3 s of 3-7's voice was heard over a still mouth, though the line as a
    whole was only a little longer than the mouth's. Two words share one even pace when no word then starts further from
    its mouth than a viewer notices. A piece past ``TEMPO_MIN``-``TEMPO_MAX`` may go as far as a viewer still accepts, and
    at last as far as it must: starting and ending with its mouth is nearer to it than no stretch at all. Words are never
    joined over a pause of the mouth, nor over a take word left out.

    ``even`` (owner review of 3-1, 2027-01-01: "not clean, as if too fast"): words whose paces differ by more than ``JUMP``
    share one too, as long as no word is further from its mouth than ``even`` (seconds early, late). 3-1 was five pieces
    at 1.23, 1.0, 1.27, 1.05 and 1.41 in 1.4 s; one pace of 1.3 is 0.1 s from the mouth at most and is one voice. A whole
    phrase is tried first: joined two by two, 3-1 made again stopped at five paces from 1.21 to 1.0, one word being too
    far on the way, though one pace of 1.11 keeps every word within the same distance."""
    groups = [list(g) for g in groups]
    starts = {id(g[0][0]): float(said[g[1]]["start"]) for g in groups}
    played = {id(w) for g in groups for w in g[0]}
    left_out = [float(w["start"]) for w in every if id(w) not in played]
    if even:
        groups = _whole_phrases(groups, said, every, even, starts, left_out)
    while len(groups) > 1:
        segments = _pieces_of(groups, said, every)
        broken = [not TEMPO_MIN <= s["tempo"] <= TEMPO_MAX for s in segments]
        options: list[tuple[int, float, int, list[Any]]] = []
        for i in range(len(groups) - 1):
            a, b = groups[i], groups[i + 1]
            worst = max(_strain(segments[i]["tempo"]), _strain(segments[i + 1]["tempo"]))
            jump = abs(math.log(segments[i]["tempo"] / segments[i + 1]["tempo"])) if even and min(
                segments[i]["tempo"], segments[i + 1]["tempo"]) > 0 else 0.0
            jumps = jump > math.log(JUMP)
            if (worst <= 0 and not jumps) or float(said[b[1]]["start"]) - float(said[a[2]]["end"]) > PHRASE_GAP_S:
                continue
            if _skips(a, b, left_out):
                continue
            joined = [[*a[0], *b[0]], a[1], max(a[2], b[2])]
            piece = _pieces_of([*groups[:i], joined, *groups[i + 2:]], said, every)[i]
            gain = worst - _strain(piece["tempo"])
            early, late = _off_mouth(joined, piece, said, starts)
            limit = 0 if early <= EVEN_EARLY_S and late <= EVEN_LATE_S else (
                1 if early <= SAVED_EARLY_S and late <= SAVED_LATE_S else 2)
            if gain > 1e-6 and (limit == 0 or broken[i] or broken[i + 1]):
                options.append((limit, -gain, i, joined))
            elif jumps and gain > -1e-6 and even and early <= even[0] and late <= even[1]:
                options.append((limit, -jump, i, joined))
        if not options:
            break
        _, _, i, joined = min(options, key=lambda o: o[:3])
        groups[i:i + 2] = [joined]
    return groups


def even_segments(take_words: list[dict], heard: list[dict], even: bool = False, clip_sec: float | None = None) -> list[dict]:
    """``lipsync_warp.seamless_segments`` for words paired one to one, over-stretched ones sharing an even pace."""
    if len(take_words) != len(heard) or not take_words:
        raise ValueError("word counts differ — Seedance did not say the reference line")
    segments = _pieces_of(steady([[[w], i, i] for i, w in enumerate(take_words)], heard, take_words, CHECKED if even else None), heard, take_words)
    return with_breath(rung_out(segments, take_words, clip_sec, heard), take_words) if even else segments


def rung_out(segments: list[dict], every: list[dict], clip_sec: float | None, heard: list[dict] | None = None,
             latest: float = CHECKED[1]) -> list[dict]:
    """The pieces with the ones played too fast ending a little later where nothing is said after them: a word drawn out ("잠깐…",
    3-3) was pressed into the short word the mouth says, at 1.8 times its pace, with a second of silence behind it. No later than a
    viewer accepts, and no word of the piece begins noticeably later (``heard``, one for each word: nor more than ``latest`` after
    its mouth)."""
    out = []
    for i, s in enumerate(segments):
        long, laid = s["ref_end"] - s["ref_start"], s["seed_end"] - s["seed_start"]
        end = segments[i + 1]["seed_start"] if i + 1 < len(segments) else clip_sec if clip_sec else math.inf
        more = min(RING_S, end - 0.05 - s["seed_end"], long / EASY - laid)
        inside = [k for k, w in enumerate(every) if w.get("start") is not None and s["ref_start"] <= float(w["start"]) < s["ref_end"]]
        for k in inside if more > 0 and laid > 0 else ():
            share = (float(every[k]["start"]) - s["ref_start"]) / long  # of ``more``, how much later this word begins
            spare = RING_START_S
            if heard and heard[k].get("start") is not None:
                spare = min(spare, max(0.0, latest - (s["seed_start"] + share * laid - float(heard[k]["start"]))))
            more = min(more, spare / share) if share > 0 else more
        if more >= 0.02 and laid > 0 and inside:
            s = {**s, "seed_end": round(s["seed_end"] + more, 3), "tempo": round(long / (laid + more), 4)}
        out.append(s)
    return out


def with_breath(segments: list[dict], every: list[dict]) -> list[dict]:
    """The pieces with what the take has before its first word: a breath caught before a shout was cut off with the silence
    there. It is played as it was taken, right before the line, as far as the clip has room for it."""
    first = segments[0]
    before = max([float(w["end"]) for w in every if float(w["end"]) <= first["ref_start"] + 1e-9], default=0.0)
    length = round(min(BREATH_S, first["ref_start"] - before, first["seed_start"]), 3)
    if length < 0.1:
        return segments
    # It fades into the line over the same moment of the take.
    over = min(warp.XFADE_S, max(0.0, first["ref_end"] - first["ref_start"]))
    return [{"text": "", "breath": True, "ref_start": round(first["ref_start"] - length, 3), "ref_end": round(first["ref_start"] + over, 3),
             "seed_start": round(first["seed_start"] - length, 3), "seed_end": round(first["seed_start"] + over, 3), "tempo": 1.0,
             "fade_in": False, "fade_out": True}, {**first, "fade_in": True}, *segments[1:]]


def pace(segments: list[dict] | None) -> dict[str, Any] | None:
    """How fast a stretched line is played over all, against its take: ``{"tempo", "tooFast"}`` (its clip gives it too little
    time: a longer shot is the cure, not a faster voice)."""
    words = [s for s in segments or [] if not s.get("breath")]
    laid = sum(s["seed_end"] - s["seed_start"] for s in words)
    if laid <= 0:
        return None
    tempo = round(sum(s["ref_end"] - s["ref_start"] for s in words) / laid, 2)
    return {"tempo": tempo, "tooFast": tempo > TOO_FAST}


def off_mouth(laid: list[dict], text: str, heard: list[dict]) -> dict[str, int] | None:
    """How far the laid voice is from the mouth that says the line: ``startMs`` (its first word after the mouth's, below 0
    before it) and ``pastEndMs`` (its last word's end after the mouth's). ``None`` when the render is not heard saying it."""
    found = line_run(text, heard)
    words = [w for w in laid or [] if w.get("start") is not None and w.get("end") is not None]
    if found is None or not words:
        return None
    first, last = heard[found[0]], heard[found[1]]
    if first.get("start") is None or last.get("end") is None:
        return None
    return {"startMs": round((float(words[0]["start"]) - float(first["start"])) * 1000),
            "pastEndMs": round((float(words[-1]["end"]) - float(last["end"])) * 1000)}


def noticeable(gap: dict[str, int] | None) -> bool:
    """Whether a viewer would see the voice miss the mouth (past what ITU-R BT.1359 calls acceptable)."""
    return bool(gap) and (gap["startMs"] < -SAVED_EARLY_S * 1000 or gap["startMs"] > SAVED_LATE_S * 1000
                          or gap["pastEndMs"] > SAVED_LATE_S * 1000)


def warped_words(take_words: list[dict], segments: list[dict]) -> list[dict]:
    """The take's words at the times they are heard once ``segments`` are laid by the warp; a word no piece plays (one
    ``on_mouth`` left out) is not heard, so it has no time."""
    out = []
    for w in take_words:
        start = float(w.get("start") or 0.0)
        seg = next((s for s in segments if not s.get("breath") and s["ref_start"] - 1e-9 <= start < s["ref_end"] - 1e-9), None)
        if seg is None:
            continue
        tempo = float(seg["tempo"]) or 1.0

        def at(t: float, seg: dict = seg, tempo: float = tempo) -> float:
            return round(seg["seed_start"] + (t - seg["ref_start"]) / tempo, 3)

        out.append({**w, "start": at(start), "end": at(float(w.get("end") or start))})
    return out


PAUSE_SEC = 0.5


def sec_without_pauses(words: list[dict]) -> float:
    """When the take's last word ends, with every pause longer than ``PAUSE_SEC`` (between two words, or before the first)
    counted as that: what it needs of a clip whose mouth says when each word comes."""
    if any(w.get("start") is None or w.get("end") is None for w in words):
        return max((w["end"] for w in words if w.get("end") is not None), default=0.0)
    timed = sorted((w["start"], w["end"]) for w in words)
    out = at = 0.0
    for start, end in timed:
        out += min(max(start - at, 0.0), PAUSE_SEC) + max(end - max(start, at), 0.0)
        at = max(at, end)
    return round(out, 3)


def shorter_pauses(words: list[dict], take_sec: float, longest: float = PAUSE_SEC, lead: bool = False) -> list[dict[str, Any]] | None:
    """The take cut so that every pause longer than ``PAUSE_SEC`` is that long, as ``mix_args`` lays it: what makes
    ``sec_without_pauses`` true where no mouth says when each word comes. ``None``: no such pause, or a word has no time.
    ``longest``: another length than ``PAUSE_SEC``; ``lead``: what comes before the first word (its breath) stays."""
    if not words or any(w.get("start") is None or w.get("end") is None for w in words):
        return None
    out: list[dict[str, Any]] = []
    start = at = heard = 0.0  # where the piece begins in the take, where it is laid, and when the last word ended
    for i, (begin, end) in enumerate(sorted((float(w["start"]), float(w["end"])) for w in words)):
        if begin - heard > longest + 1e-6 and (i or not lead):
            keep = longest / 2 if i else 0.0  # half after the word before the cut, half before the next
            if i:
                out.append({"start": start, "end": round(heard + keep, 3), "at": round(at, 3)})
                at += heard + keep - start
            start = round(begin - (longest - keep), 3)
        heard = max(heard, end)
    if not out and start == 0.0:
        return None
    return [*out, {"start": start, "end": round(max(take_sec, heard), 3), "at": round(at, 3)}]


HURRIED_LEAST = 0.05  # less than this is not worth cutting a line for
HURRIED_PAUSE, HURRIED = 0.3, 1.1  # of a line nobody is seen saying: its longest pause, and how much faster it may be played


def hurried(words: list[dict], take_sec: float, save: float) -> tuple[list[dict[str, Any]], list[dict]] | None:
    """``(pieces for mix_args, the words' new times)`` of a line that has to take ``save`` seconds less, to begin at its moment and
    still end in its clip (1-4, 2027-01-01): its pauses first, the longest before the others and by no more than is needed, then its
    pace, neither more than goes unnoticed. ``None``: nothing to save, or a word has no time. Only for a line with no mouth to keep
    to."""
    if save < HURRIED_LEAST or not words or any(w.get("start") is None or w.get("end") is None for w in words):
        return None
    timed, heard, pauses = sorted((float(w["start"]), float(w["end"])) for w in words), 0.0, []
    for i, (begin, end) in enumerate(timed):
        pauses += [begin - heard] if i else []
        heard = max(heard, end)
    longest, low = max([HURRIED_PAUSE, *pauses]), HURRIED_PAUSE
    if sum(max(0.0, p - HURRIED_PAUSE) for p in pauses) <= save:
        longest = HURRIED_PAUSE
    else:
        for _ in range(20):
            middle = (low + longest) / 2
            low, longest = (middle, longest) if sum(max(0.0, p - middle) for p in pauses) >= save else (low, middle)
        longest = low
    pieces = shorter_pauses(words, take_sec, longest, lead=True) or [{"start": 0.0, "end": round(take_sec, 3), "at": 0.0}]
    last = max(float(w["end"]) for w in words)
    now = pieces[-1]["at"] + last - pieces[-1]["start"]
    tempo = round(min(HURRIED, max(1.0, now / max(0.1, last - save))), 4)
    pieces = [{**p, "at": round(p["at"] / tempo, 3), **({"tempo": tempo} if tempo > 1.0 else {})} for p in pieces]

    def at(t: float) -> float:
        p = next((p for p in reversed(pieces) if t >= p["start"] - 1e-6), pieces[0])
        return round(p["at"] + (min(t, p["end"]) - p["start"]) / tempo, 3)

    return pieces, [{**w, "start": at(float(w["start"])), "end": at(float(w["end"]))} for w in words]
