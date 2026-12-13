"""Audio V6 (intent rc3-shots-with-two-speakers-ship-silent): the episode dialogue record.

Pure. Built by code from the plan, the direction (scene graph) and the script when the video plan
is made: one entry per spoken line, in episode order (audit §7.3). It says who speaks to whom,
who listens, whether the speaker is on screen, which line interrupts which, and how the clip
plays the line:

- ``lipsync``: the clip's one lip-synced line (``rc3_dialogue.job_lines``'s rule);
- ``offscreen``: laid after it, mouths closed;
- ``layer``: laid over a render where every mouth is closed;
- ``narration``: a voice-over line (never a mouth);
- ``unvoiced``: no speaker the pipeline can voice.

``issues`` are warnings for the PD, never blocks. ``attribution`` compares the record with what the
clips voiced (acceptance test 7).
"""

from __future__ import annotations

from typing import Any

from app.core import rc3_dialogue, rc3_scene_graph, speech_language

LIPSYNC = "lipsync"
OFFSCREEN = "offscreen"
LAYER = "layer"
NARRATION = "narration"
UNVOICED = "unvoiced"

SECOND_SPEAKER_ON_SCREEN = "SECOND_SPEAKER_ON_SCREEN"
UNKNOWN_SPEAKER = "UNKNOWN_SPEAKER"
VOICE_SPEAKER_MISMATCH = "VOICE_SPEAKER_MISMATCH"
LINE_NOT_VOICED = "LINE_NOT_VOICED"
NO_BIBLE_VOICE = "NO_BIBLE_VOICE"

# Nuances a listener voices when they react (rendered by the vocal layer, V7).
REACTION_FAMILIES = ("surprise", "fear", "laugh", "cry", "anger")


def _role(found: dict[str, Any], index: int) -> str:
    line = found["lines"][index]
    if not line["voiceable"]:
        return UNVOICED
    if line["delivery"] == rc3_dialogue.VOICEOVER:
        return NARRATION
    if index in found["main"]:
        return LIPSYNC
    return OFFSCREEN if found["mode"] == rc3_dialogue.MODE_LIPSYNC else LAYER


def _reactions(performances: list[dict[str, Any]], speaker: str | None) -> list[dict[str, Any]]:
    out = []
    for p in performances:
        nuance = p.get("end_nuance") or p.get("nuance") or ""
        if p.get("entity_id") == speaker or nuance.split(".", 1)[0] not in REACTION_FAMILIES:
            continue
        if p.get("role") in ("listener", "reactor", "witness") and (p.get("intensity") or 0) >= 3:
            out.append({"entityId": p.get("entity_id"), "nuance": nuance, "intensity": p.get("intensity"),
                        "reactsTo": p.get("reacts_to")})
    return out


def build(plan_jobs: list[dict[str, Any]], direction_doc: dict[str, Any], script: dict[str, Any]) -> dict[str, Any]:
    """``{"lines": [...], "issues": n}`` for the whole plan, in episode order."""
    direction = direction_doc.get("direction") or {}
    entries: list[dict[str, Any]] = []
    for job in plan_jobs:
        in_frame = {s: rc3_scene_graph.in_frame_of(direction_doc, s) for s in job.get("shot_ids") or []}
        found = rc3_dialogue.job_lines(job, direction, script, in_frame)
        for index, line in enumerate(found["lines"]):
            shot = line["shotId"]
            performances = rc3_scene_graph.performances_in(direction_doc, shot)
            own = next((p for p in performances if p.get("entity_id") == line["speaker"]), None) or {}
            visible = in_frame.get(shot) or []
            role = _role(found, index)
            issues = []
            if not line["voiceable"]:
                issues.append(UNKNOWN_SPEAKER)
            elif role in (OFFSCREEN, LAYER) and line["onScreen"]:
                issues.append(SECOND_SPEAKER_ON_SCREEN)
            entries.append(
                {
                    **{k: v for k, v in line.items() if k != "voiceable"},
                    "order": len(entries),
                    "jobId": job.get("job_id"),
                    "clipShotId": (job.get("shot_ids") or [shot])[0],
                    "role": role,
                    "language": speech_language.detect(line["text"]).get("primary"),
                    "addressee": (own.get("line") or {}).get("addressee"),
                    "listeners": [e for e in visible if e != line["speaker"]],
                    "reactions": _reactions(performances, line["speaker"]),
                    "issues": issues,
                }
            )
    return {"lines": entries, "issues": sum(len(e["issues"]) for e in entries)}


def _voice_of(voiced: Any, speaker: Any) -> dict[str, Any]:
    """CC-7 (the 9 Dec audit's S7-1): what the clip voiced for ``speaker``. A lip-sync clip stores one voice (a map); a
    native clip (#1041) stores one entry per speaker (a list), on which ``.get`` raised: the entry of that speaker, else
    the first one (so another speaker is reported as voiced), else nothing."""
    if isinstance(voiced, dict):
        return voiced
    if isinstance(voiced, list):
        entries = [v for v in voiced if isinstance(v, dict)]
        return next((v for v in entries if v.get("speaker") == speaker), entries[0] if entries else {})
    return {}


def attribution(record: dict[str, Any] | None, clips: list[dict[str, Any]], *, bible: bool) -> list[dict[str, Any]]:
    """Test 7: each voiced line against what its clip voiced. ``[{lineId, code, message}]``.

    - a lip-synced line whose clip spoke another speaker;
    - a laid line the clip neither voiced nor reported as not fitting;
    - with the Voice Bible, a voiced line with no Bible profile.
    """
    by_shot = {c.get("shotId"): c for c in clips}
    out: list[dict[str, Any]] = []
    for line in (record or {}).get("lines") or []:
        clip = by_shot.get(line.get("clipShotId"))
        if not clip or clip.get("status") != "done" or line.get("role") == UNVOICED:
            continue
        line_id = line.get("lineId")
        if line.get("role") == LIPSYNC:
            voice = _voice_of(clip.get("lipsyncVoice"), line.get("speaker"))
            if voice and voice.get("speaker") != line.get("speaker"):
                out.append({"lineId": line_id, "code": VOICE_SPEAKER_MISMATCH,
                            "message": f"{line_id} is {line.get('speaker')}'s, the clip voiced {voice.get('speaker')}"})
            elif bible and voice and not voice.get("profile"):
                # Phase B review M-2: a render sent without its voice references (the provider chose the voice) says so.
                why = " (the voice references were dropped)" if voice.get("referencesDropped") else ""
                out.append({"lineId": line_id, "code": NO_BIBLE_VOICE,
                            "message": f"{line_id} has no Voice Bible voice{why}"})
            continue
        layers = clip.get("dialogueLayers") or {}
        placed = {layer.get("lineId"): layer for layer in layers.get("placed") or []}
        overflow = {item.get("lineId") for item in layers.get("overflow") or []}
        if line_id in overflow:
            continue
        layer = placed.get(line_id)
        if layer is None:
            out.append({"lineId": line_id, "code": LINE_NOT_VOICED, "message": f"{line_id} was not voiced"})
        elif layer.get("speaker") != line.get("speaker"):
            out.append({"lineId": line_id, "code": VOICE_SPEAKER_MISMATCH,
                        "message": f"{line_id} is {line.get('speaker')}'s, the clip voiced {layer.get('speaker')}"})
        elif bible and not layer.get("profile"):
            out.append({"lineId": line_id, "code": NO_BIBLE_VOICE, "message": f"{line_id} has no Voice Bible voice"})
    return out
