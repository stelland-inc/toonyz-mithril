"""The first viewer of a finished film (Step 6 story audit, 2026-12-19, part 4; ``rc4_first_viewer_enabled``).

Someone who knows nothing about the story watches the whole film and says what they understood; that account is then
compared with the story the person approved. The result says which scenes and key moments came through, and at which
second the story breaks. It only informs: nothing is made again, and no approval is touched.

Pure: the timeline, what the two calls are sent, whether their answers hold together, and what the page is given. The
calls are ``app/services/rc4_first_viewer.py``'s.
"""

from __future__ import annotations

import re
from typing import Any

from jsonschema import Draft202012Validator

from app.prompts.rc4_first_viewer import COMPARE_SCHEMA, WATCH_SCHEMA

VERSION = "rc4.viewer.v1"
WATCH_STAGE, COMPARE_STAGE = "rc4_first_viewer_watch", "rc4_first_viewer_compare"
SPEND = "rc4_first_viewer"  # the price of both calls (credit_limit.JOB_ESTIMATE_USD)
LANGUAGES = {"ko": "Korean", "en": "English"}

# The copy of the film the viewer is sent: small enough to go with the request (``rc3_visual_qa.MAX_INLINE_BYTES``).
COPY_BYTES = 16 * 1024 * 1024
COPY_SIDE, COPY_FPS = 480, 12
MOST_VIDEO_BPS, LEAST_VIDEO_BPS, AUDIO_BPS = 1_000_000, 120_000, 64_000


# A time this little after the end of the film is the end of the film.
PAST_END_SEC = 3


def _clean(value: Any) -> str:
    return " ".join(value.split()) if isinstance(value, str) else ""


def stamp(second: float) -> str:
    """Seconds as the two calls read and write them: MM:SS."""
    return f"{round(second) // 60:02d}:{round(second) % 60:02d}"


def seconds(text: str, length_sec: float) -> int | None:
    """A written time in seconds; None when it is no time in the film."""
    said = re.fullmatch(r"\s*(\d{1,3}):([0-5]\d)\s*", text or "")
    at = int(said[1]) * 60 + int(said[2]) if said else None
    return None if at is None or at > length_sec + PAST_END_SEC else min(at, int(length_sec))


# --- the film ---------------------------------------------------------------------------------------------------------


def timeline(cut: dict[str, Any] | None, clips: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """``[{shot, start, end}]``: where each shot is in the film. From what the cut stored; for a cut made before it did,
    from the export's own trims (``clips``), brought to the film's measured length. [] when neither says."""
    stored = [(t.get("shotId"), t.get("sec")) for t in (cut or {}).get("timeline") or [] if isinstance(t, dict)]
    if not stored:
        trims = [(c.get("shot_id"), c.get("trim_in"), c.get("trim_out"), c.get("playback_rate")) for c in clips or []]
        if any(end is None for _, _, end, _ in trims):
            return []
        stored = [(shot, (end - (start or 0.0)) / (rate or 1.0)) for shot, start, end, rate in trims]
        total, length = sum(sec for _, sec in stored), (cut or {}).get("durationSec")
        if length and total > 0:
            stored = [(shot, sec * length / total) for shot, sec in stored]
    out: list[dict[str, Any]] = []
    at = 0.0
    for shot, sec in stored:
        if not shot or not isinstance(sec, int | float) or sec <= 0:
            return []
        out.append({"shot": shot, "start": at, "end": at + sec})
        at += sec
    return out


def copy_args(source: str, target: str, length_sec: float) -> list[str] | None:
    """ffmpeg's arguments for the viewer's copy, without the file's own title or notes; None when the film is too long to
    send whole."""
    video = int(min(MOST_VIDEO_BPS, COPY_BYTES * 8 / max(length_sec, 1.0) * 0.95 - AUDIO_BPS))
    if video < LEAST_VIDEO_BPS:
        return None
    size = f"scale='if(gt(iw,ih),-2,{COPY_SIDE})':'if(gt(iw,ih),{COPY_SIDE},-2)',fps={COPY_FPS}"
    return ["-y", "-i", source, "-map_metadata", "-1", "-vf", size, "-c:v", "libx264", "-preset", "veryfast", "-b:v", str(video), "-maxrate", str(video),
            "-bufsize", str(video), "-pix_fmt", "yuv420p", "-c:a", "aac", "-ac", "1", "-b:a", str(AUDIO_BPS),
            "-movflags", "+faststart", target]


# --- the approved story -----------------------------------------------------------------------------------------------


def story(direction_doc: dict[str, Any] | None, script: dict[str, Any] | None,
          film: list[dict[str, Any]]) -> dict[str, Any]:
    """The approved story as far as the film holds it, in the film's order: its scenes with what must turn in them, the key
    moments with the effect approved for them, and the question the viewer should be left with."""
    doc = direction_doc or {}
    reading = doc.get("reading") if isinstance(doc.get("reading"), dict) else {}
    shots = {s.get("shot_id"): s for s in (doc.get("direction") or {}).get("shots") or [] if isinstance(s, dict)}
    beats = {b.get("beat_id"): _clean(b.get("text")) for s in (script or {}).get("scenes") or [] for b in s.get("beats") or []}
    purpose = {s.get("scene_id"): _clean(s.get("purpose")) for s in (script or {}).get("scenes") or []}
    turn = {s.get("scene_id"): _clean(s.get("turn")) for s in reading.get("scenes") or [] if isinstance(s, dict)}

    scenes: dict[str, dict[str, Any]] = {}
    when: dict[str, tuple[float, float]] = {}
    for piece in film:
        shot = shots.get(piece["shot"])
        if shot is None:
            continue
        scene = scenes.setdefault(shot.get("scene_id"), {
            "scene_id": shot.get("scene_id"), "from_sec": piece["start"], "to_sec": piece["end"], "turn": "", "beats": []})
        scene["to_sec"] = piece["end"]
        for beat in shot.get("primary_beat_ids") or []:
            if beat not in when and beats.get(beat):
                scene["beats"].append(beats[beat])
            when[beat] = (when.get(beat, (piece["start"], 0.0))[0], piece["end"])
    for scene in scenes.values():
        scene["turn"] = turn.get(scene["scene_id"]) or purpose.get(scene["scene_id"]) or ""
    effects: dict[str, list[str]] = {}  # a moment the reading lists twice is one moment, with both its effects
    for m in reading.get("must_land") or []:
        if isinstance(m, dict) and m.get("beat_id") in when and _clean(m.get("effect")):
            effects.setdefault(m["beat_id"], []).append(_clean(m["effect"]))
    moments = [{"beat_id": beat, "from_sec": when[beat][0], "to_sec": when[beat][1], "what": beats.get(beat, ""),
                "effect": " / ".join(dict.fromkeys(said))} for beat, said in effects.items()]
    question = _clean(reading.get("viewer_question"))
    return {"scenes": list(scenes.values()), "moments": moments, **({"question": question} if question else {})}


# --- what is asked ----------------------------------------------------------------------------------------------------


def watch_payload(length_sec: float, language: str) -> dict[str, Any]:
    """Nothing of the story: not its title, its names or its language beyond the one to answer in."""
    return {"length": stamp(length_sec), "answer_language": LANGUAGES[language]}


def compare_payload(approved: dict[str, Any], account: dict[str, Any], language: str) -> dict[str, Any]:
    def timed(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [{"from": stamp(x["from_sec"]), "to": stamp(x["to_sec"]),
                 **{k: v for k, v in x.items() if k not in ("from_sec", "to_sec")}} for x in items]

    told = {**approved, "scenes": timed(approved["scenes"]), "moments": timed(approved["moments"])}
    return {"story": told, "viewer": account, "answer_language": LANGUAGES[language]}


def _shape(schema: dict[str, Any], reply: Any) -> list[str]:
    return [f"{'/'.join(map(str, e.absolute_path))}: {e.message}" for e in Draft202012Validator(schema).iter_errors(reply)]


def watch_errors(reply: Any, length_sec: float) -> list[str]:
    errors = _shape(WATCH_SCHEMA, reply)
    if errors:
        return errors
    if not reply["happened"] or not _clean(reply["in_short"]):
        errors.append("the viewer told nothing")
    times = [t for part in reply["happened"] for t in (part["from"], part["to"])] + [x["at"] for x in reply["lost"]]
    errors += [f"{t!r} is no time in the film" for t in times if seconds(t, length_sec) is None]
    return errors


def compare_errors(reply: Any, approved: dict[str, Any], length_sec: float) -> list[str]:
    """Every scene and moment judged exactly once, nothing that is not in the story, and every second in the film."""
    errors = _shape(COMPARE_SCHEMA, reply)
    if errors:
        return errors
    for kind, key in (("scenes", "scene_id"), ("moments", "beat_id")):
        if sorted(x[key] for x in reply[kind]) != sorted(x[key] for x in approved[kind]):
            errors.append(f"{kind}: not each of the story's exactly once")
    errors += [f"{x['at']!r} is no time in the film" for x in reply["breaks"] if seconds(x["at"], length_sec) is None]
    return errors


# --- what the page is given -------------------------------------------------------------------------------------------


def _cut_at(film: list[dict[str, Any]], second: int) -> str | None:
    """The shot a break is in. The viewer writes whole seconds, so one seen as the picture cuts at 11.6 s is written as 11:
    the clip that comes in within that second is the one it speaks of."""
    return next((p["shot"] for p in film if second < p["start"] < second + 1), None) or _shot_at(film, second)


def _shot_at(film: list[dict[str, Any]], second: float) -> str | None:
    if not film:
        return None
    return next((p["shot"] for p in film if second < p["end"]), film[-1]["shot"])


def result(approved: dict[str, Any], film: list[dict[str, Any]], account: dict[str, Any],
           compared: dict[str, Any], length_sec: float) -> dict[str, Any]:
    """The account, the verdicts in the story's order and each break with the shot it falls in."""
    def at(text: str) -> int:
        return seconds(text, length_sec) or 0

    scenes = {x["scene_id"]: x for x in compared["scenes"]}
    moments = {x["beat_id"]: x for x in compared["moments"]}
    return {
        "version": VERSION,
        "inShort": _clean(account["in_short"]),
        "questionLeft": _clean(account["question_left"]),
        "happened": [{"fromSec": at(h["from"]), "toSec": at(h["to"]), "what": _clean(h["what"]), "why": _clean(h["why"]),
                      "felt": _clean(h["felt"])} for h in account["happened"]],
        "lost": [{"atSec": at(x["at"]), "shotId": _shot_at(film, at(x["at"])), "what": _clean(x["what"])} for x in account["lost"]],
        "scenes": [{"sceneId": s["scene_id"], "fromSec": round(s["from_sec"]), "toSec": round(s["to_sec"]),
                    "understood": scenes[s["scene_id"]]["understood"], "missing": _clean(scenes[s["scene_id"]]["missing"])}
                   for s in approved["scenes"]],
        "moments": [{"beatId": m["beat_id"], "fromSec": round(m["from_sec"]), "shotId": _shot_at(film, m["from_sec"]),
                     "effect": m["effect"], "landed": moments[m["beat_id"]]["landed"], "felt": _clean(moments[m["beat_id"]]["felt"])}
                    for m in approved["moments"]],
        "question": {"approved": approved.get("question"),
                     "left": compared["question"] if approved.get("question") else "none"},
        "breaks": [{"atSec": at(b["at"]), "shotId": _cut_at(film, at(b["at"])), "what": _clean(b["what"]), "why": _clean(b["why"]),
                    "cause": b["cause"]} for b in sorted(compared["breaks"], key=lambda b: at(b["at"]))],
    }
