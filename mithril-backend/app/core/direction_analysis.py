"""Direction Analysis pure logic — Gemini output -> Firestore write-back shape.

No I/O, no genai/credits coupling. Used by
app.workers.handlers.direction_analysis_generation.
"""

from app.core.camera_choreography import CAMERA_TECHNIQUES
from app.core.direction_beats import build_avoid, normalize_beats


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


def _shot_fields(shot: dict) -> dict:
    """The stored shape of one shot: `shot_index` dropped, list order is the order (#988)."""
    return {
        "action": (shot.get("action") or "").strip(),
        "camera": (shot.get("camera") or "").strip(),
    }


def build_direction_analysis_result(
    da: dict,
    *,
    clip_seconds: float | None = None,
    direction_type: str | None = None,
    direction_type_borrowed: bool = False,
    beat_timestamps: bool = False,
) -> dict:
    """Convert a single `video_direction` item (LAYER 2 Gemini output) into the
    camelCase Firestore doc: `{"doc": ..., "shots_a": ...}`.

    The video prompts are not built here: `video_prompt.assemble_video_prompts(doc)` renders
    them from the stored doc, so the live path and the backfill share one assembler (#987).
    `shots_a` is the clamped multi-shot array, kept only as `final_shot`'s legacy input. The
    clamped shots of all four variants are also stored on the doc as `shotsA-D` (#988).

    A clip with usable `beats` (#923) gets the beat fields. Multi-shot clips and clips whose
    beats don't survive `normalize_beats` get them cleared.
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
    shots = {v: _clamp_shots(da.get(f"shots_{v.lower()}")) or [] for v in "ABCD"}
    shots_a = shots["A"] or None
    is_multi_shot = any(shots.values())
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
        # `[]` on every clip: the per-part write is a merge, so a clip that was multi-shot on an
        # earlier run must have its shots overwritten (#988).
        **{f"shots{v}": [_shot_fields(s) for s in shots[v]] for v in "ABCD"},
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
        return {"doc": direction_analysis_doc, "shots_a": shots_a}

    # Explicit empty values: the per-part write is a `set(..., merge=True)`, which deep-merges
    # maps, so a legacy-format regeneration must overwrite the beat fields of an earlier run.
    direction_analysis_doc.update(beats=[], beatTimestamps=False, cameraMove="", cameraTechnique="", avoid=[])
    return {"doc": direction_analysis_doc, "shots_a": shots_a}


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
