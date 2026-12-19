"""Audio V2 (intent rc3-lines-are-voiced-with-one-word): a line's delivery compiled from its performance.

Pure. The staging pass (batch 4, plus the V2 ``line`` field) says how a speaker feels at the start
and end of the shot, what they hide, how fast and loud they speak; the scene state says whether
they are hurt. This module turns that into what eleven_v3 takes:

- **segments**: the line's sentences, or two clauses when one sentence changes emotion;
- **inline tags** per segment: emotion, a hidden feeling leaking through, loudness, condition. A
  segment whose tags equal the previous one's gets none;
- **voice_settings**: ``speed`` from pace, ``stability`` from the character's Voice Bible
  expressiveness. Sent only when they differ from the voice's own (an untouched line keeps the
  voice exactly as the profile has it);
- **seed**: from the line's digest, so a cache miss asks for the same take.

The PD's delivery tag for a job replaces all of this (the caller does not compile then).
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

from app.prompts.rc3_performance_lexicon import known_path, tts_tag

# A hidden feeling leaks into the voice as one of these, by its family.
CONCEAL_LEAKS = {
    "fear": "voice trembling slightly",
    "anger": "tense",
    "cry": "voice catching",
    "social": "strained",
    "cognition": "uneasy",
    "surprise": "unsettled",
    "laugh": "suppressing a laugh",
    "smile": "hiding a smile",
}
LOUDNESS_TAGS = {"whisper": "whispers", "soft": "softly", "loud": "loudly", "shout": "shouting"}
PACE_SPEED = {"slow": 0.9, "fast": 1.1}
# Words of a scene-state condition (English, from the staging pass) and the tag they give.
CONDITION_TAGS = (
    (("injur", "hurt", "wound", "bleed", "pain", "bruis"), "in pain"),
    (("breath", "panting", "gasping"), "out of breath"),
    (("exhaust", "tired", "weak", "faint"), "weakly"),
    (("shiver", "freez", "cold and wet", "soaked"), "shivering"),
    (("drunk",), "slurring"),
    (("sick", "fever", "ill"), "hoarse"),
)
# Audit P3.1 (perf2): the most tags one segment carries, in this order of importance.
MAX_TAGS = 2
# A one-word emotion tag is graded by intensity: "slightly angry" (2), "angry" (3), "very angry" (4-5).
_UNGRADED = {"terrified", "hysterical", "chuckles", "cold", "calm"}
EXPRESSIVENESS = {"robust": 1.0, "natural": 0.5, "creative": 0.0}
DEFAULT_EXPRESSIVENESS = "natural"
INTENSE = 4

# "Mr. Harlan" is no sentence end.
_SENTENCE = re.compile(
    r"(?<=[.!?…~。！？])(?<!\bMr\.)(?<!\bMrs\.)(?<!\bMs\.)(?<!\bDr\.)(?<!\bSt\.)(?<!\bJr\.)(?<!\bSr\.)(?<!\bProf\.)(?<!\bCapt\.)(?<!\bvs\.)\s+")


@dataclass
class Delivery:
    segments: list[dict[str, Any]]
    spoken: str
    voice_settings: dict[str, float] | None
    seed: int
    key: str
    sources: dict[str, Any] = field(default_factory=dict)

    def record(self) -> dict[str, Any]:
        """What the clip stores (`lipsyncDelivery`)."""
        return {
            "spoken": self.spoken,
            "segments": self.segments,
            "voiceSettings": self.voice_settings,
            "seed": self.seed,
            "key": self.key,
            "sources": self.sources,
        }


def split_segments(text: str, shift: bool) -> list[str]:
    """Sentences; one sentence that changes emotion splits at its last comma, else mid-words."""
    text = " ".join((text or "").split())
    if not text:
        return []
    parts = [p for p in _SENTENCE.split(text) if p.strip()]
    if len(parts) > 1 or not shift:
        return parts
    if ", " in text:
        head, tail = text.rsplit(", ", 1)
        return [head + ",", tail]
    words = text.split(" ")
    if len(words) >= 4:
        half = len(words) // 2
        return [" ".join(words[:half]), " ".join(words[half:])]
    return [text]


def _nuances(count: int, start: str | None, end: str | None, sudden: bool) -> list[str | None]:
    """Start then end over the segments: a reaction changes after the first, a gradual shift at the
    middle. One segment that could not split keeps the start, or the end for a reaction."""
    if count == 0:
        return []
    if count == 1:
        return [end if sudden and end else (start or end)]
    if not end or end == start:
        return [start] * count
    switch = 1 if sudden else (count + 1) // 2
    return [start if i < switch else end for i in range(count)]


def condition_tags(condition: str | None) -> list[str]:
    text = (condition or "").lower()
    out = []
    for words, tag in CONDITION_TAGS:
        # "ill" and "pain" as words of their own: somebody "standing still" in a "painted" corridor is not hoarse or hurt.
        if any(re.search(rf"\b{w}(?:ful|s|ness)?\b" if w in ("ill", "pain") else re.escape(w), text) for w in words) and tag not in out:
            out.append(tag)
    return out[:2]


def leak_tag(conceal: str | None, shown: str | None) -> str | None:
    if not conceal or conceal == shown:
        return None
    return CONCEAL_LEAKS.get(conceal.split(".", 1)[0])


def _settings(line: dict[str, Any], intensity: int | None, expressiveness: str | None) -> dict[str, float] | None:
    out: dict[str, float] = {}
    speed = PACE_SPEED.get(str(line.get("pace") or ""))
    if speed:
        out["speed"] = speed
    floor = EXPRESSIVENESS.get(expressiveness or DEFAULT_EXPRESSIVENESS, 0.5)
    if floor == 1.0:
        out["stability"] = 1.0
    elif floor == 0.0 and (intensity or 0) >= INTENSE:
        out["stability"] = 0.0
    return out or None


def graded(tag: str | None, intensity: int | None) -> str | None:
    """Audit P3.1: a one-word emotion tag carries its intensity."""
    if not tag or " " in tag or tag in _UNGRADED or tag.endswith(("ing", "ly")):
        return tag
    if intensity == 2:
        return f"slightly {tag}"
    if (intensity or 0) >= INTENSE:
        return f"very {tag}"
    return tag


def seed_for(*parts: Any) -> int:
    """A 32-bit seed from the line's digest (the provider takes 0..4294967295)."""
    digest = hashlib.sha256(json.dumps(parts, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return int(digest[:8], 16)


def _path_nuances(count: int, path: list[dict[str, Any]]) -> list[str | None]:
    """W5: the line starts on the path's first step and ends on its last; a segment in between
    takes the step in force at its midpoint."""
    steps = sorted((s for s in path if s.get("nuance")), key=lambda s: float(s.get("at") or 0))
    out: list[str | None] = []
    for i in range(count):
        if i == 0 or i == count - 1:
            out.append(steps[0 if i == 0 else -1]["nuance"])
            continue
        middle = (i + 0.5) / count
        current = steps[0]["nuance"]
        for step in steps:
            if float(step.get("at") or 0) <= middle:
                current = step["nuance"]
        out.append(current)
    return out


def compile_line(
    text: str,
    performance: dict[str, Any] | None,
    *,
    voice_id: str,
    model: str,
    condition: str | None = None,
    expressiveness: str | None = None,
    direction: dict[str, Any] | None = None,
    vocal: list[dict[str, Any]] | None = None,
    perf2: bool = False,
) -> Delivery | None:
    """The line's delivery, or None when there is nothing to direct (no performance and no
    condition), so the caller keeps today's single tag.

    ``perf2`` (audit P3.1): the emotion tag is graded by intensity; the PD's ``direction``
    (``{tag, loudness, pace}``) steers the compiled line instead of replacing it; voice-only
    ``vocal`` states (``rc3_vocal_state``) join the conditions; a segment carries at most
    ``MAX_TAGS`` tags (emotion, loudness, condition, leak, in that order).
    """
    performance = performance or {}
    direction = {k: v for k, v in (direction or {}).items() if v} if perf2 else {}
    line = {**(performance.get("line") or {}), **{k: direction[k] for k in ("loudness", "pace") if k in direction}}
    start = performance.get("start_nuance") or performance.get("nuance")
    end = performance.get("end_nuance") or performance.get("nuance")
    intensity = performance.get("intensity")
    conditions = condition_tags(condition)
    if perf2:
        conditions = list(dict.fromkeys([*conditions, *(v["kind"] for v in vocal or [])]))
    if not (start or end or line or conditions or direction.get("tag")):
        return None
    sudden = bool(performance.get("reacts_to"))
    path = known_path(performance.get("nuance_path"))
    texts = split_segments(text, bool(end and start and end != start) or len({s["nuance"] for s in path}) > 1)
    # W5: a nuance path sets each segment's nuance by where it falls in the line.
    nuances = _path_nuances(len(texts), path) if len(path) >= 2 else _nuances(len(texts), start, end, sudden)
    loud = LOUDNESS_TAGS.get(str(line.get("loudness") or ""))
    segments: list[dict[str, Any]] = []
    spoken_parts: list[str] = []
    previous: list[str] | None = None
    for segment_text, nuance in zip(texts, nuances, strict=True):
        if perf2:
            emotion = direction.get("tag") or graded(tts_tag(nuance, intensity), intensity)
            tags = [t for t in (emotion, loud, *conditions, leak_tag(line.get("conceal"), nuance)) if t]
            tags = list(dict.fromkeys(tags))[:MAX_TAGS]
        else:
            tags = [t for t in (tts_tag(nuance, intensity), leak_tag(line.get("conceal"), nuance), loud, *conditions) if t]
            tags = list(dict.fromkeys(tags))
        written = tags if tags != previous else []
        segments.append({"text": segment_text, "nuance": nuance, "tags": tags})
        spoken_parts.append("".join(f"[{t}]" for t in written) + (" " if written else "") + segment_text)
        previous = tags
    spoken = " ".join(spoken_parts).strip()
    settings = _settings(line, intensity, expressiveness)
    seed = seed_for(voice_id, model, spoken, settings)
    key = ("perf2:" if perf2 else "perf1:") + hashlib.sha256(
        json.dumps([spoken, settings, seed], ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()[:20]
    sources = {
        "start": start,
        "end": end,
        "intensity": intensity,
        "reactsTo": performance.get("reacts_to"),
        **({"path": [s["nuance"] for s in path]} if len(path) >= 2 else {}),
        "line": line or None,
        "condition": condition or None,
        "expressiveness": expressiveness or DEFAULT_EXPRESSIVENESS,
        **({"direction": direction or None, "vocal": vocal or None} if perf2 else {}),
    }
    return Delivery(segments, spoken, settings, seed, key, sources)
