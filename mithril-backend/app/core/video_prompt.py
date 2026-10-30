"""The one video prompt assembler (#987).

Takes a stored camelCase Direction Analysis doc and returns the text the trailer sends to the
video provider, per variant. Pure: no I/O, no LLM. The result is written to
`directionAnalysis.videoPrompts` and to the storyboard clip's `videoPrompt*`, so what readers
see is what is sent.

Output is held byte-identical to the TS assembler it replaces (`assembleSeedancePrompt.ts`) by
`tests/fixtures/video_prompt_parity.json`. The legacy branch keeps that assembler's quirks:
single-space joins, the untrimmed merged fallback, an empty `staticDescription` giving
`Setting: `.

The beat branch renders through `direction_beats.build_beat_prompt`, which trims `audioNotes`
where TS did not; they differ only on an `audioNotes` with surrounding whitespace.
"""

from app.core.direction_beats import ALWAYS_AVOID, build_beat_prompt

VARIANTS = ("A", "B", "C", "D")


def _has_beats(da: dict) -> bool:
    beats = da.get("beats")
    return isinstance(beats, list) and len(beats) > 0


def _beat_prompt(da: dict) -> str:
    avoid = list(da.get("avoid") or []) or list(ALWAYS_AVOID)
    return build_beat_prompt(
        setting=da.get("staticDescription") or "",
        beats=da["beats"],
        camera=da.get("cameraMove") or "",
        light=da.get("lightingNotes") or "",
        style=da.get("styleMood") or "",
        avoid=avoid,
        timestamps=bool(da.get("beatTimestamps")),
        audio=(da.get("audioNotes") or "") if da.get("archetypeCategory") == "dialogue" else "",
    )


def _legacy_prompt(da: dict, variant: str) -> str:
    dynamics = [da.get(f"dynamicDescription{v}") or "" for v in VARIANTS]
    dynamic = dynamics[VARIANTS.index(variant)].strip() or " ".join(d for d in dynamics if d)
    static = da.get("staticDescription") or ""
    style = da.get("styleMood") or ""
    narrative_action = da.get("narrativeAction")
    if narrative_action:
        parts = [
            f"Action: {narrative_action}",
            f"Camera: {dynamic}",
            f"Setting: {static}",
            f"Style & Mood: {style}",
        ]
    else:
        parts = [
            f"Style & Mood: {style}",
            f"Dynamic Description: {dynamic}",
            f"Static Description: {static}",
        ]
    if da.get("archetypeCategory") == "dialogue" and da.get("audioNotes"):
        parts.append(f"Audio: {da['audioNotes']}")
    return " ".join(parts)


def assemble_video_prompts(da: dict) -> dict:
    """`{"format": "beat" | "legacy", "A": str, "B": str, "C": str, "D": str}`.

    A doc with a non-empty `beats` list is `beat`: one prompt shared by all four variants.
    Everything else, multi-shot clips included, is `legacy`.
    """
    if _has_beats(da):
        prompt = _beat_prompt(da)
        return {"format": "beat", **{v: prompt for v in VARIANTS}}
    return {"format": "legacy", **{v: _legacy_prompt(da, v) for v in VARIANTS}}


def stamp_video_prompts(doc: dict, *, version: str, job_id: str) -> dict:
    """Write the assembled prompts onto a built Direction Analysis doc, with the prompt version
    and the job that made them, and return them. The trailer reads `doc["videoPrompts"]`; the
    storyboard clip's `videoPrompt*` are written from the return value, so both agree (#987)."""
    prompts = assemble_video_prompts(doc)
    doc["videoPrompts"] = prompts
    doc["videoPromptVersion"] = version
    doc["jobId"] = job_id
    return prompts
