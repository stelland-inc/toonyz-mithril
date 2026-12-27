"""Audit P1.5 (RC-06, DUR-01/02/03/05/07, STY-16): the speech-first duration planner. Pure: no I/O.

**What went wrong.** The 2026-11-13 ep.1 targeted 60 s and planned 80 s. Several things caused it:
- no upper bound on the plan total;
- shot lengths that were each scene's estimate split equally;
- speech that was not measured before shots were timed;
- clips capped at 10 s, though Seedance takes 15 s, so long lines were cut off.

**What this module does.** It times every shot from its speech first:
- the measured TTS length where the plan stage has one, else an estimate from the text (Korean
  syllables or English words);
- plus the onset and a tail.

A small dynamic program then picks each shot's render length (4–15 s) so that the total lands
within the tolerance of the target, with the smallest change from each shot's share. A line never
gets less time than it needs:

- **A plan that cannot fit** (the speech alone is over the target) is reported as
  ``over_infeasible``, with ranked remedies, before anything is rendered.
- **A plan that cannot reach the target** is ``under``.
- **A line longer than any clip** is ``LINE_LONGER_THAN_CLIP``. The shot must be split; the line is
  never truncated.
"""

from __future__ import annotations

import math
import re
from typing import Any

SOLVER = "dp-v1"
RENDER_MIN, RENDER_MAX = 4, 15
TESTED_MAX = 10  # lengths above this work (Seedance 4–15 s) but are less tested: a small cost
ACTION_MAX = 10  # a shot with no speech is never stretched past this
SYLLABLES_PER_SEC = 5.5  # Korean drama delivery, short pauses included
WORDS_PER_SEC = 2.6  # English
LEAD_SEC = 0.5  # the speech onset (rc3_dialogue.ONSET_ALLOWANCE_S)
TAIL_SEC = 0.7  # a beat after the last word
# Owner review of 3-1 2026-12-20 (rc4_action_time_enabled): what is done before a line, or between lines, in a shot.
# The render of 3-1 took 2.6 s to open the door and walk into Eunho before her line began.
ACTION_BEAT_SEC = 2.0
SPEECH_LOAD_WARN = 0.65
# Steps 6-7 audit (gap 6): a glance is on screen about this long. Its clip is still rendered at RENDER_MIN and cut shorter.
GLANCE_MIN, GLANCE_SEC = 2, 2.5
GLANCE_WEIGHT = 2.0  # above TARGET_WEIGHT: a glance is held longer only to reach the target's tolerance
GLANCE_KINDS = frozenset({"insert", "reaction", "cut_in"})
TARGET_WEIGHT = 1.5  # the cost of one second between the plan total and the target

FITS, OVER, UNDER = "fits", "over_infeasible", "under"
OVER_TARGET = "DURATION_OVER_TARGET"
UNDER_TARGET = "DURATION_UNDER_TARGET"
LINE_TOO_LONG = "LINE_LONGER_THAN_CLIP"
SPEECH_LOAD_HIGH = "SPEECH_LOAD_HIGH"

_HANGUL = re.compile(r"[가-힣]")
_LATIN_WORD = re.compile(r"[A-Za-zÀ-ɏ]+(?:['’][A-Za-z]+)?")  # "don’t" is one word, with either apostrophe


def tolerance(target: float) -> float:
    """max(3 s, 10 % of the target) (architecture §9)."""
    return max(3.0, 0.10 * float(target))


def _valid_target(target: Any) -> bool:
    return type(target) in (int, float) and math.isfinite(target) and target > 0


def speech_sec(text: str) -> float:
    """Spoken seconds of a line from its text: Hangul syllables and Latin words."""
    syllables = len(_HANGUL.findall(text or ""))
    words = len(_LATIN_WORD.findall(text or ""))
    return round(syllables / SYLLABLES_PER_SEC + words / WORDS_PER_SEC, 2)


def _beats(script: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {b.get("beat_id"): b for scene in script.get("scenes") or [] for b in scene.get("beats") or []}


def action_before_lines(direction: dict[str, Any], script: dict[str, Any]) -> dict[str, float]:
    """Per dialogue shot, the seconds of what is done in it before its last line (``ACTION_BEAT_SEC`` for each of its
    non-dialogue beats that comes before that line in the script). An action after the last line is played under the
    tail and the next shot, so it adds nothing; a shot with no line has none."""
    order = {b.get("beat_id"): i for i, b in enumerate(
        b for scene in script.get("scenes") or [] for b in scene.get("beats") or [])}
    beats = _beats(script)
    out: dict[str, float] = {}
    for shot in direction.get("shots") or []:
        ids = [b for b in shot.get("primary_beat_ids") or [] if b in beats]
        spoken = [order[b] for b in ids if (beats[b] or {}).get("kind") == "dialogue"]
        if not spoken:
            continue
        done = [b for b in ids if (beats[b] or {}).get("kind") != "dialogue" and order[b] < max(spoken)]
        if done:
            out[shot["shot_id"]] = round(ACTION_BEAT_SEC * len(done), 2)
    return out


def shot_speech(direction: dict[str, Any], script: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Per shot, the dialogue beats it carries and their estimated spoken seconds."""
    beats = _beats(script)
    out: dict[str, dict[str, Any]] = {}
    for shot in direction.get("shots") or []:
        spoken = [beats[b] for b in shot.get("primary_beat_ids") or [] if (beats.get(b) or {}).get("kind") == "dialogue"]
        out[shot["shot_id"]] = {
            "beats": [b.get("beat_id") for b in spoken],
            "estimateSec": round(sum(speech_sec(b.get("text") or "") for b in spoken), 2),
        }
    return out


def speech_load(script: dict[str, Any] | None, target: Any) -> dict[str, Any] | None:
    """Script stage (warn-only): the dialogue's spoken seconds and the scenes' estimates against the
    target. Above about 65 % of the target, the cut will not breathe, or will not fit."""
    if not script or not _valid_target(target):
        return None
    speech = round(sum(speech_sec(b.get("text") or "") for b in _beats(script).values() if b.get("kind") == "dialogue"), 1)
    scenes = round(sum(float(s.get("estimated_duration_sec") or 0) for s in script.get("scenes") or []), 1)
    share = round(speech / float(target), 2)
    return {
        "speechSec": speech, "scenesSec": scenes, "targetSec": target, "share": share,
        "warnings": [SPEECH_LOAD_HIGH] if share > SPEECH_LOAD_WARN else [],
    }


_WATCHED = {"characters": ("present", "posture", "facing", "holding", "outfit", "appearance"),
            "props": ("holder", "condition"), "openings": None, "openingsV2": ("blockedBy",)}


def something_happens(direction_doc: dict[str, Any] | None, shot_id: str) -> bool:
    """Whether something is done in the shot: the approved staging leaves it otherwise than it found it (a door is stopped, a
    thing is picked up, somebody leaves), or the approved acting plays more than one thing, one after the other."""
    from app.core import rc3_scene_graph as sg
    from app.core import rc3_step4_words

    played = [a for a in rc3_step4_words.shot_of(direction_doc, shot_id).get("acting") or []
              if isinstance(a, dict) and str(a.get("instruction") or "").strip()]
    if len(played) > 1:
        return True
    graph = sg._current_graph_with(direction_doc, shot_id)
    shots = sg._scene(graph).get("shots") or [] if graph else []
    index = next((i for i, s in enumerate(shots) if s.get("shot_id") == shot_id), None)
    if index is None:
        return False
    states = sg.walk(sg.up_to_shot(graph, index))[0]

    def seen(state: dict[str, Any]) -> dict[str, Any]:
        return {(kind, key): {f: (v or {}).get(f) for f in fields} if fields else v
                for kind, fields in _WATCHED.items() for key, v in (state.get(kind) or {}).items()}

    return seen(states[index]) != seen(states[index + 1])


def glances(direction_doc: dict[str, Any], script: dict[str, Any]) -> frozenset[str]:
    """Gap 6 (``rc4_on_screen_length_enabled``): the shots that are only a glance: a detail, a look or a step closer by
    the staging's own label, with nobody speaking. Never a shot the next one goes straight on from: that one starts at
    this clip's last picture. Nor a shot a moment that must land is in, nor one in which something is done: what happens
    in front of the camera has to be seen happening (a foot stops a closing door: two seconds were not enough)."""
    from app.core import rc3_key_shots
    from app.core import rc3_scene_graph as sg

    speech = shot_speech(direction_doc.get("direction") or {}, script)
    into = {shot_id: sg.transition_into(direction_doc, shot_id) or {} for shot_id in speech}
    goes_on = {t.get("previous") for t in into.values() if t.get("kind") == "continuous"}
    key = {x["shot_id"] for x in rc3_key_shots.shot_intent(direction_doc) if x.get("key")}
    return frozenset(s for s, t in into.items() if t.get("kind") in GLANCE_KINDS and not speech[s]["beats"]
                     and s not in goes_on and s not in key and not something_happens(direction_doc, s))


def _lipsync_need(seconds: float, floor: int, stretch_max: float) -> int:
    """E2E 2026-11-18 (L-1): the shortest whole render, from ``floor``, whose clip carries a line of ``seconds`` with
    lip sync by the clip's own rule (``rc3_dialogue.fits_duration``). Past ``RENDER_MAX`` it is the first length that
    fits, so ``solve`` reports the line as too long."""
    from app.core import rc3_dialogue

    need = floor
    while not rc3_dialogue.fits_duration(seconds, need, stretch_max) and need < 4 * RENDER_MAX:
        need += 1
    return need


def needs(
    direction: dict[str, Any], script: dict[str, Any], measured: dict[str, dict[str, Any]] | None = None,
    shares: dict[str, float] | None = None, stretch_max: float | None = None, glance: frozenset[str] = frozenset(),
    laid_after: bool = False, action_time: bool = False,
) -> list[dict[str, Any]]:
    """Each shot's input to the solver, in direction order.

    ``measured`` (``{shotId: {"lineSec"}}``) wins over the text estimate. ``needSec`` is the
    shortest render that carries the shot's speech untruncated (at least 4 s); ``desiredSec`` is
    its share of its scene's estimate, or its need when there is no estimate.

    E2E 2026-11-18 (L-1, the owner: mouths and voices did not match): with ``stretch_max`` (lip sync on, a voiced
    plan) a dialogue shot's need is also long enough for the clip to lip-sync its line, by the same rule the clip
    applies (``rc3_dialogue.fits_duration``). It was speech + 1.2 s, so a 7.2 s line got a 9 s shot whose clip can
    lip-sync only 6.3 s, and the line was laid unsynced. Without it, as before.

    Only the lip-synced line can run slower in the render than in its take: what is laid beside it (``layerSec``) keeps its
    own time. ``laid_after`` (False: as before): the approved voice is laid on the finished render, so a line the longest
    clip holds with its lead and its tail is not "longer than any clip", though a slower render could not be told by it.

    ``glance`` (``glances``): these shots count for about 2.5 s on screen, whatever their scene's estimate gives them.

    ``action_time`` (``rc4_action_time_enabled``; False: as before): a dialogue shot also holds what is done before its
    lines (``action_before_lines``, ``actionSec``), so the line is not cut off by the end of the clip (3-1).
    """
    speech = shot_speech(direction, script)
    acted = action_before_lines(direction, script) if action_time else {}
    out = []
    for shot in direction.get("shots") or []:
        shot_id = shot["shot_id"]
        found = speech.get(shot_id) or {"beats": [], "estimateSec": 0.0}
        line = (measured or {}).get(shot_id)
        if found["beats"]:
            seconds = float(line["lineSec"]) if line and line.get("lineSec") else found["estimateSec"]
            source = "measured" if line and line.get("lineSec") else "estimate"
            need = max(RENDER_MIN, math.ceil(seconds + LEAD_SEC + TAIL_SEC - 1e-9))
            if stretch_max is not None:
                beside = float((line or {}).get("layerSec") or 0.0)
                plain, synced = need, max(0.0, seconds - beside)
                if synced:
                    need = max(need, math.ceil(_lipsync_need(synced, RENDER_MIN, stretch_max) + beside - 1e-9)) if beside \
                        else _lipsync_need(seconds, need, stretch_max)
                if laid_after and plain <= RENDER_MAX < need:
                    need = RENDER_MAX
            if acted.get(shot_id):
                need = min(max(RENDER_MIN, math.ceil(need + acted[shot_id] - 1e-9)), max(need, RENDER_MAX))
        else:
            seconds, source, need = 0.0, None, RENDER_MIN
        share = float((shares or {}).get(shot_id) or 0)
        out.append({
            "shotId": shot_id,
            "sceneId": shot.get("scene_id"),
            "kind": "dialogue" if found["beats"] else "action",
            "lines": found["beats"],
            "speechSec": round(seconds, 2),
            "speechSource": source,
            "needSec": need,
            "desiredSec": round(share, 2) if share else float(need),
        })
        if acted.get(shot_id):
            out[-1]["actionSec"] = acted[shot_id]
        if shot_id in glance and not found["beats"]:
            out[-1].update({"glance": True, "needSec": GLANCE_MIN, "desiredSec": GLANCE_SEC})
    return out


def _bounds(shot: dict[str, Any]) -> tuple[int, int]:
    low = min(max(GLANCE_MIN if shot.get("glance") else RENDER_MIN, int(shot["needSec"])), RENDER_MAX)
    high = RENDER_MAX if shot["kind"] == "dialogue" else max(low, ACTION_MAX)
    if shot.get("floorSec"):
        # Stream C (rc4_beat_shot_allocation_enabled): a climax or resolution shot is never cut below its share.
        low = min(max(low, int(shot["floorSec"])), high)
    return low, high


def _cost(shot: dict[str, Any], seconds: int) -> float:
    # Stream C: ``weight`` (only with the beat allocation) makes a more important shot's deviation cost more, so the
    # solver takes seconds from minor shots first. Absent, the cost is exactly as before.
    weight = shot.get("weight", 1.0) * (GLANCE_WEIGHT if shot.get("glance") else 1.0)
    return weight * abs(seconds - shot["desiredSec"]) + 0.5 * max(0, seconds - TESTED_MAX)


def solve(shots: list[dict[str, Any]], target: Any) -> dict[str, Any]:
    """Render lengths for every shot: within tolerance of the target, closest to each share.

    A deterministic DP over the running total. Returns the ``plan.duration`` record (architecture
    §3.11): the verdict, every shot's lengths, and the ranked remedies when it does not fit.
    """
    too_long = [s["shotId"] for s in shots if s["needSec"] > RENDER_MAX]
    if not _valid_target(target) or not shots:
        lengths = [_bounds(s)[0] for s in shots]
        return _record(shots, lengths, target, None, FITS if shots else UNDER, too_long)
    tol = tolerance(target)
    # Sandbox QA 2026-11-15: the scenes' shares summed to about 80 s for a 60 s target, so the closest
    # fit to them sat at the top of the tolerance (66 s). Each share is scaled to the target first.
    # A glance keeps its length; the others share what is left.
    held = sum(s["desiredSec"] for s in shots if s.get("glance"))
    wanted = sum(s["desiredSec"] for s in shots) - held
    if wanted > 0 and float(target) > held:
        scale = (float(target) - held) / wanted
        shots = [s if s.get("glance") else
                 {**s, "shareSec": s["desiredSec"], "desiredSec": round(s["desiredSec"] * scale, 2)} for s in shots]
    # best[total] = (cost, lengths); built shot by shot.
    best: dict[int, tuple[float, list[int]]] = {0: (0.0, [])}
    for shot in shots:
        low, high = _bounds(shot)
        nxt: dict[int, tuple[float, list[int]]] = {}
        for total, (cost, lengths) in best.items():
            for seconds in range(low, high + 1):
                key = total + seconds
                value = cost + _cost(shot, seconds)
                if key not in nxt or value < nxt[key][0] - 1e-9:
                    nxt[key] = (value, [*lengths, seconds])
        best = nxt
    fitting = [t for t in best if abs(t - target) <= tol]
    if fitting:
        # Each second away from the target costs more than a second away from one shot's share: ep.1's
        # three long lines pushed every other shot to keep its share, and the plan sat at 66 s.
        total = min(fitting, key=lambda t: (best[t][0] + TARGET_WEIGHT * abs(t - target), abs(t - target), t))
        return _record(shots, best[total][1], target, tol, FITS, too_long)
    lowest, highest = min(best), max(best)
    if lowest > target + tol:
        return _record(shots, best[lowest][1], target, tol, OVER, too_long)
    return _record(shots, best[highest][1], target, tol, UNDER, too_long)


def _record(shots, lengths, target, tol, verdict, too_long) -> dict[str, Any]:
    planned = [
        {
            **{k: s[k] for k in ("shotId", "kind", "lines", "speechSec", "speechSource", "needSec", "desiredSec")},
            "renderSec": max(RENDER_MIN, seconds),
            "onScreenSec": seconds,
            "truncation": False,
        }
        for s, seconds in zip(shots, lengths, strict=True)
    ]
    total = sum(lengths)
    out = {
        "targetSec": target, "toleranceSec": tol, "solver": SOLVER,
        "speech": {
            "measuredLines": sum(1 for s in shots if s["speechSource"] == "measured"),
            "estimatedLines": sum(1 for s in shots if s["speechSource"] == "estimate"),
            "totalSec": round(sum(s["speechSec"] for s in shots), 2),
        },
        "shots": planned, "plannedTotalSec": total, "verdict": verdict,
        "lineTooLong": too_long,
        "remedies": remedies(shots, target, tol, too_long) if verdict != FITS or too_long else [],
    }
    return out


def remedies(shots: list[dict[str, Any]], target: Any, tol: float | None, too_long: list[str]) -> list[dict[str, Any]]:
    """What the PD can do, most seconds saved first (split shots for over-long lines come first)."""
    out: list[dict[str, Any]] = [{"kind": "split_shot", "shots": [s], "savesSec": None} for s in too_long]
    if not _valid_target(target) or tol is None:
        return out
    lows = [_bounds(s)[0] for s in shots]
    over = sum(lows) - (target + tol)
    if over > 0:
        found = []
        for s, low in zip(shots, lows, strict=True):
            if s["kind"] == "action":
                found.append({"kind": "drop_shot", "shots": [s["shotId"]], "savesSec": low})
            elif s["speechSec"] > 2:
                found.append({"kind": "shorten_line", "shots": [s["shotId"]], "lines": s["lines"],
                              "savesSec": round(0.3 * s["speechSec"], 1)})
        for a, b, low_a, low_b in zip(shots, shots[1:], lows, lows[1:], strict=False):
            if a["sceneId"] == b["sceneId"] and a["kind"] == b["kind"] == "action":
                found.append({"kind": "merge_shots", "shots": [a["shotId"], b["shotId"]], "savesSec": min(low_a, low_b)})
        found.sort(key=lambda r: (-(r["savesSec"] or 0), r["kind"], r["shots"]))
        out.extend(found)
        out.append({"kind": "raise_target", "toSec": math.ceil(sum(lows) - tol), "savesSec": round(over, 1)})
    else:
        most = sum(_bounds(s)[1] for s in shots)
        if most < target - tol:
            out.append({"kind": "add_shots", "missingSec": round(target - tol - most, 1)})
    return out


def plan_codes(duration: dict[str, Any]) -> tuple[list[str], list[str]]:
    """``(errors, warnings)`` of a solved plan. A line longer than any clip blocks; the rest warn."""
    errors = [LINE_TOO_LONG] if duration.get("lineTooLong") else []
    warnings = {OVER: [OVER_TARGET], UNDER: [UNDER_TARGET]}.get(duration.get("verdict"), [])
    return errors, warnings


def lengths(duration: dict[str, Any]) -> dict[str, int]:
    return {s["shotId"]: s["renderSec"] for s in duration.get("shots") or []}


DURATIONS = list(range(RENDER_MIN, RENDER_MAX + 1))
