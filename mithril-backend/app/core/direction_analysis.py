"""Direction Analysis pure logic — Gemini output -> Firestore write-back shape.

No I/O, no genai/credits coupling. Used by
app.workers.handlers.direction_analysis_generation.
"""

from app.core.camera_choreography import CAMERA_TECHNIQUES
from app.core.direction_beats import build_avoid, build_beat_prompt, normalize_beats


# #666: start frame already encodes setting/style/mood — restating them in
# videoPrompt wastes conditioning. Lighting is the one dimension that can
# legitimately change mid-clip, so it's kept only when the notes describe a
# shift away from the start frame rather than a static restatement of it.
_LIGHTING_TRANSITION_MARKERS = (
    "shift", "transition", "fade", "melt", "turn to", "turns to", "turning to",
    "cross-fade", "crossfade", "warms to", "cools to", "brightens", "dims to",
    "flickers on", "kicks in", "cuts to",
)


def _lighting_departs_start_frame(lighting_notes: str) -> bool:
    lowered = lighting_notes.lower()
    return any(marker in lowered for marker in _LIGHTING_TRANSITION_MARKERS)


def _clamp_shots(shots: object) -> list[dict] | None:
    """Defensive re-clamp of a Gemini-emitted shots_X array (#668): drop malformed
    entries, cap at 2 regardless of what the model returned, return None (not an
    empty list) when fewer than 2 valid shots survive — a single leftover shot
    isn't a multi-shot clip and must fall back to the ordinary rendering."""
    if not isinstance(shots, list):
        return None
    valid = [
        s for s in shots
        if isinstance(s, dict) and (s.get("action") or "").strip()
    ][:2]
    return valid if len(valid) >= 2 else None


def _build_video_prompt(
    dynamic: str,
    lighting_notes: str,
    negative_constraints: str,
    narrative_action: str = "",
    shots: list[dict] | None = None,
) -> str:
    if shots:
        parts = [
            f"Shot {i}: {(s.get('action') or '').strip()}, camera {(s.get('camera') or '').strip()}."
            for i, s in enumerate(shots, start=1)
        ]
    elif narrative_action:
        parts = [f"Action: {narrative_action}", f"Camera: {dynamic}"]
    else:
        parts = [f"Dynamic Description: {dynamic}"]
    if lighting_notes and _lighting_departs_start_frame(lighting_notes):
        parts.append(f"Lighting: {lighting_notes}")
    if negative_constraints:
        parts.append(f"Avoid: {negative_constraints}")
    return " ".join(parts).strip()


def build_direction_analysis_result(
    da: dict,
    *,
    clip_seconds: float | None = None,
    direction_type: str | None = None,
    direction_type_borrowed: bool = False,
    beat_timestamps: bool = False,
) -> dict:
    """Convert a single `video_direction` item (LAYER 2 Gemini output) into the
    camelCase Firestore doc + the four per-variant video prompts.

    A clip with usable `beats` (#923) gets PD's beat-format prompt — one shared prompt for all
    four variants, since the beats are the clip's single truth. Multi-shot clips and clips
    whose beats don't survive `normalize_beats` keep the legacy per-variant prompts.
    """
    style_mood = da.get("style_mood", "")
    narrative_action = da.get("narrative_action", "")
    dynamic_desc_a = da.get("dynamic_description_a", "")
    dynamic_desc_b = da.get("dynamic_description_b", "")
    dynamic_desc_c = da.get("dynamic_description_c", "")
    dynamic_desc_d = da.get("dynamic_description_d", "")
    static_description = da.get("static_description", "")
    lighting_notes = da.get("lighting_notes", "")
    negative_constraints = da.get("negative_constraints", "")
    shots_a = _clamp_shots(da.get("shots_a"))
    shots_b = _clamp_shots(da.get("shots_b"))
    shots_c = _clamp_shots(da.get("shots_c"))
    shots_d = _clamp_shots(da.get("shots_d"))
    is_multi_shot = any((shots_a, shots_b, shots_c, shots_d))
    # Multi-shot clips are excluded from the beat format: "Avoid: cuts" contradicts them (#923).
    beats = [] if is_multi_shot else normalize_beats(da.get("beats"), clip_seconds)

    direction_analysis_doc = {
        "archetypeCategory": da.get("archetype_category", ""),
        "sceneArchetype": da.get("scene_archetype", ""),
        "styleMood": style_mood,
        "dynamicDescriptionA": dynamic_desc_a,
        "dynamicDescriptionB": dynamic_desc_b,
        "dynamicDescriptionC": dynamic_desc_c,
        "dynamicDescriptionD": dynamic_desc_d,
        "staticDescription": static_description,
        "lightingNotes": lighting_notes,
        "negativeConstraints": negative_constraints,
    }
    if narrative_action:
        direction_analysis_doc["narrativeAction"] = narrative_action
    if da.get("audio_notes"):
        direction_analysis_doc["audioNotes"] = da["audio_notes"]
    if da.get("seed_override_reason"):
        direction_analysis_doc["seedOverrideReason"] = da["seed_override_reason"]
    if direction_type:
        direction_analysis_doc["directionType"] = direction_type
        direction_analysis_doc["directionTypeBorrowed"] = direction_type_borrowed

    if beats:
        camera_move = (da.get("camera_move") or "").strip()
        avoid = build_avoid(da.get("avoid"))
        direction_analysis_doc["beats"] = beats
        direction_analysis_doc["beatTimestamps"] = beat_timestamps
        direction_analysis_doc["cameraMove"] = camera_move
        direction_analysis_doc["avoid"] = avoid
        # "" rather than absent: the merge write would otherwise keep an earlier run's value.
        technique = da.get("camera_technique")
        direction_analysis_doc["cameraTechnique"] = technique if technique in CAMERA_TECHNIQUES else ""
        is_dialogue = da.get("archetype_category") == "dialogue"
        beat_prompt = build_beat_prompt(
            setting=static_description,
            beats=beats,
            camera=camera_move,
            light=lighting_notes,
            style=style_mood,
            avoid=avoid,
            timestamps=beat_timestamps,
            audio=(da.get("audio_notes") or "") if is_dialogue else "",
        )
        return {
            "doc": direction_analysis_doc,
            "video_prompt_a": beat_prompt,
            "video_prompt_b": beat_prompt,
            "video_prompt_c": beat_prompt,
            "video_prompt_d": beat_prompt,
        }

    # Explicit empty values: the per-part write is a `set(..., merge=True)`, which deep-merges
    # maps, so a legacy-format regeneration must overwrite the beat fields of an earlier run.
    direction_analysis_doc.update(beats=[], beatTimestamps=False, cameraMove="", cameraTechnique="", avoid=[])
    return {
        "doc": direction_analysis_doc,
        "video_prompt_a": _build_video_prompt(dynamic_desc_a, lighting_notes, negative_constraints, narrative_action, shots_a),
        "video_prompt_b": _build_video_prompt(dynamic_desc_b, lighting_notes, negative_constraints, narrative_action, shots_b),
        "video_prompt_c": _build_video_prompt(dynamic_desc_c, lighting_notes, negative_constraints, narrative_action, shots_c),
        "video_prompt_d": _build_video_prompt(dynamic_desc_d, lighting_notes, negative_constraints, narrative_action, shots_d),
    }


def check_narrative_action_emitted(narrative_entry: dict | None, video_direction: dict) -> str | None:
    """#633 QA: a clip with a resolved clip_narrative must emit a non-empty
    narrative_action. Non-fatal — returns a warning string for the caller to
    log, or None if OK / not applicable."""
    if not narrative_entry or not (narrative_entry.get("clip_narrative") or "").strip():
        return None
    if not (video_direction.get("narrative_action") or "").strip():
        return "clip has clip_narrative but narrative_action is empty"
    return None


_MOTION_TOKENS = ("moderate", "large")


def check_attention_action_motion(story_analysis: dict, video_direction: dict) -> str | None:
    """PS-2 (#544) QA: the variant whose Layer-1 attention role is `attention_action`
    must carry a moderate+/large motion-amplitude tag in its Layer-2 dynamic_description.
    Non-fatal — returns a warning string for the caller to log, or None if OK / not applicable."""
    for letter in ("a", "b", "c", "d"):
        role_text = story_analysis.get(f"attention_{letter}") or ""
        if "attention_action" not in role_text:
            continue
        desc = (video_direction.get(f"dynamic_description_{letter}") or "").lower()
        if not any(token in desc for token in _MOTION_TOKENS):
            return (
                f"attention_action variant (dynamic_description_{letter}) has no "
                f"moderate+/large motion-amplitude token"
            )
    return None
