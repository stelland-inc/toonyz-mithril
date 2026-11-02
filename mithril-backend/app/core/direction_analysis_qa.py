"""Deterministic rule-check QA harness over DirectionAnalysis output (issue #659).

Pure functions/dataclasses, no I/O, no LLM calls — follows the style of
`storyboard_qa.py`. Strictly observability-only: attaches a non-blocking QA
report to a completed direction-analysis job. Must never raise in a way that
fails or gates the job; the caller
(`app/workers/handlers/direction_analysis_generation.py`) wraps the entry
point in a try/except and sets `qa_report=None` on any failure.

Reuses (does not reimplement):
- `app.prompts.direction_analysis.AGE_BLIND_EN` / `AGE_BLIND_KO`
- `app.prompts.direction_analysis.ANTISLOP_EN` / `ANTISLOP_KO`
  (+ `ANTISLOP_STILLNESS_TERMS_EN` / `_KO` exception set)
- `app.core.direction_analysis.check_attention_action_motion`
"""

import dataclasses
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from app.core.camera_choreography import evaluate_camera_distribution_by_type, summarize_typed_distribution
from app.core.direction_analysis import check_attention_action_motion
from app.core.shot_prose import all_shots
from app.prompts.direction_analysis import (
    AGE_BLIND_EN,
    AGE_BLIND_KO,
    ANTISLOP_EN,
    ANTISLOP_KO,
    ANTISLOP_STILLNESS_TERMS_EN,
    ANTISLOP_STILLNESS_TERMS_KO,
)

QAStatus = Literal["pass", "fail", "not_applicable"]


@dataclass
class QARubricItem:
    """A single QA rubric evaluation result."""

    item: str
    label: str
    status: QAStatus
    metrics: dict = field(default_factory=dict)
    detail: str = ""


@dataclass
class DirectionAnalysisQAReport:
    """Top-level QA report attached to a completed direction-analysis job."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)


# Fields scanned per clip for banned-word / dialogue-leak / shot-size checks.
_TEXT_FIELDS = (
    "style_mood", "narrative_action",
    "dynamic_description_a", "dynamic_description_b",
    "dynamic_description_c", "dynamic_description_d",
    "static_description", "lighting_notes", "negative_constraints", "audio_notes",
)
_DYNAMIC_FIELDS = (
    "dynamic_description_a", "dynamic_description_b",
    "dynamic_description_c", "dynamic_description_d",
)


def _strip_annotation(term: str) -> str:
    """Strip a trailing clarifying "(...)" annotation from a prompt banlist entry.

    E.g. "cinematic (as filler)" -> "cinematic", "아름답다 (감탄 형용사)" -> "아름답다".
    """
    return term.split(" (", 1)[0].strip()


def _clip_text(clip: dict) -> str:
    return " ".join(str(clip.get(f) or "") for f in _TEXT_FIELDS)


# ============================================================================
# 1. Age-Blind linter
# ============================================================================

_AGE_BLIND_EN_TERMS = [_strip_annotation(t) for t in AGE_BLIND_EN]
_AGE_BLIND_KO_TERMS = [_strip_annotation(t) for t in AGE_BLIND_KO]
_AGE_BLIND_EN_RE = [
    (term, re.compile(rf"\b{re.escape(term)}\b", re.IGNORECASE))
    for term in _AGE_BLIND_EN_TERMS
]


def evaluate_age_blind_qa(clips: list[dict]) -> QARubricItem:
    """0 occurrences of the Age-Blind EN/KO banned words in direction fields."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        text = _clip_text(clip)
        for term, pattern in _AGE_BLIND_EN_RE:
            if pattern.search(text):
                violations.append({"clip_index": clip_index, "term": term, "lang": "en"})
        for term in _AGE_BLIND_KO_TERMS:
            if term in text:
                violations.append({"clip_index": clip_index, "term": term, "lang": "ko"})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="age_blind_linter",
        label="Age-Blind labeling linter (0 banned age-descriptor occurrences)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} age-blind violation(s) found",
    )


# ============================================================================
# 2. Antislop linter
# ============================================================================

_ANTISLOP_EN_TERMS = [_strip_annotation(t) for t in ANTISLOP_EN]
_ANTISLOP_KO_TERMS = [_strip_annotation(t) for t in ANTISLOP_KO]
_ANTISLOP_STILLNESS_EN = {_strip_annotation(t) for t in ANTISLOP_STILLNESS_TERMS_EN}
_ANTISLOP_STILLNESS_KO = {_strip_annotation(t) for t in ANTISLOP_STILLNESS_TERMS_KO}

_STILLNESS_EXCEPTION_RE = re.compile(
    r"camera\s+(?:holds?|is)\s+fixed.{0,60}(?:micro|미세)"
    r"|카메라(?:는|가)?\s*고정된\s*채.{0,60}미세",
    re.IGNORECASE,
)


def evaluate_antislop_qa(clips: list[dict]) -> QARubricItem:
    """0 occurrences of Antislop EN/KO banned words, minus the stillness exception."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        text = _clip_text(clip)
        text_lower = text.lower()
        exception_present = bool(_STILLNESS_EXCEPTION_RE.search(text))

        for term in _ANTISLOP_EN_TERMS:
            if term in _ANTISLOP_STILLNESS_EN and exception_present:
                continue
            if term.lower() in text_lower:
                violations.append({"clip_index": clip_index, "term": term, "lang": "en"})

        for term in _ANTISLOP_KO_TERMS:
            if term in _ANTISLOP_STILLNESS_KO and exception_present:
                continue
            if term in text:
                violations.append({"clip_index": clip_index, "term": term, "lang": "ko"})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="antislop_linter",
        label="Antislop banlist linter (0 banned adjective/filler occurrences)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} antislop violation(s) found",
    )


# ============================================================================
# 3. No direct character names
# ============================================================================


def evaluate_character_name_leak_qa(
    clips: list[dict],
    character_names: list[str] | None = None,
) -> QARubricItem:
    """No character name may appear directly in direction fields (appearance/role only)."""
    if not character_names:
        return QARubricItem(
            item="character_name_leak",
            label="No direct character names in direction fields",
            status="not_applicable",
            metrics={"reason": "no character_names provided"},
            detail="character_names not provided; check skipped",
        )

    name_patterns = [
        (name, re.compile(rf"\b{re.escape(name)}\b", re.IGNORECASE))
        for name in character_names if name
    ]
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        text = _clip_text(clip)
        for name, pattern in name_patterns:
            if pattern.search(text):
                violations.append({"clip_index": clip_index, "name": name})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="character_name_leak",
        label="No direct character names in direction fields",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} character-name-leak violation(s) found",
    )


# ============================================================================
# 4. Shot size vocabulary
# ============================================================================

_VALID_SHOT_SIZES = ("ECU", "CU", "MS", "LS", "WS")
_VALID_SHOT_SIZE_RE = re.compile(r"\b(?:" + "|".join(_VALID_SHOT_SIZES) + r")\b")
_INVALID_SHOT_SIZE_ALIASES = ("XCU", "BCU", "ECS", "EWS", "MCU", "OTS", "POV", "FS")
_INVALID_SHOT_SIZE_RE = re.compile(
    r"\b(?:" + "|".join(_INVALID_SHOT_SIZE_ALIASES) + r")\b"
)


def evaluate_shot_size_qa(clips: list[dict]) -> QARubricItem:
    """Each non-empty dynamic_description must use only ECU/CU/MS/LS/WS shot-size labels."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        for field_name in _DYNAMIC_FIELDS:
            text = str(clip.get(field_name) or "")
            if not text.strip():
                continue
            invalid_tokens = sorted(set(_INVALID_SHOT_SIZE_RE.findall(text)))
            if invalid_tokens:
                violations.append({
                    "clip_index": clip_index,
                    "field": field_name,
                    "reason": "invalid_shot_size_token",
                    "tokens": invalid_tokens,
                })
            elif not _VALID_SHOT_SIZE_RE.search(text):
                violations.append({
                    "clip_index": clip_index,
                    "field": field_name,
                    "reason": "no_valid_shot_size_token",
                })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="shot_size_vocabulary",
        label="Shot size vocabulary (ECU/CU/MS/LS/WS only)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} shot-size violation(s) found",
    )


# ============================================================================
# 5. Not all shots micro (clip-level) + 6. Action variant hard rule
# ============================================================================

_MOTION_TOKENS = ("moderate", "large")
_MICRO_TOKEN = "micro"


def evaluate_all_micro_qa(clips: list[dict]) -> QARubricItem:
    """Clip-level: not all shots may be micro (>=1 moderate/large required)."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        found_micro = False
        found_moderate_plus = False
        for field_name in _DYNAMIC_FIELDS:
            text = str(clip.get(field_name) or "").lower()
            if not text:
                continue
            if _MICRO_TOKEN in text:
                found_micro = True
            if any(token in text for token in _MOTION_TOKENS):
                found_moderate_plus = True

        if found_micro and not found_moderate_plus:
            violations.append({"clip_index": clip_index})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="all_micro_motion",
        label="Not all shots within a clip are micro (>=1 moderate/large required)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} all-micro clip violation(s) found",
    )


def evaluate_action_motion_hard_rule_qa(
    clips: list[dict],
    story_analyses: list[dict] | None = None,
) -> QARubricItem:
    """Hard rule: attention_action variants must carry moderate+/large motion.

    Re-runs `check_attention_action_motion` per clip (does not reimplement it).
    """
    if not story_analyses:
        return QARubricItem(
            item="action_variant_motion_hard_rule",
            label="Action-type shots are always >= moderate motion (hard rule)",
            status="not_applicable",
            metrics={"reason": "no story_analyses provided"},
            detail="story_analyses not provided; check skipped",
        )

    violations: list[dict] = []
    for clip_index, clip in enumerate(clips):
        story_analysis = story_analyses[clip_index] if clip_index < len(story_analyses) else {}
        warning = check_attention_action_motion(story_analysis or {}, clip)
        if warning:
            violations.append({"clip_index": clip_index, "detail": warning})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="action_variant_motion_hard_rule",
        label="Action-type shots are always >= moderate motion (hard rule)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} attention_action hard-rule violation(s) found",
    )


# ============================================================================
# 7. No dialogue/SFX/BGM content mixed into direction fields
# ============================================================================

_QUOTED_DIALOGUE_RE = re.compile(r'["“”「」][^"“”「」]{2,}["“”「」]')
_AUDIO_MARKER_RE = re.compile(
    r"\b(?:SFX|BGM|sound\s*effect|background\s*music)\b|효과음|배경음악|대사(?:는|:)",
    re.IGNORECASE,
)


def evaluate_audio_dialogue_leak_qa(clips: list[dict]) -> QARubricItem:
    """No dialogue/SFX/BGM content may be embedded in direction fields."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        for field_name in _TEXT_FIELDS:
            text = str(clip.get(field_name) or "")
            if not text:
                continue
            if _QUOTED_DIALOGUE_RE.search(text):
                violations.append({
                    "clip_index": clip_index, "field": field_name, "reason": "quoted_dialogue",
                })
            marker = _AUDIO_MARKER_RE.search(text)
            if marker:
                violations.append({
                    "clip_index": clip_index, "field": field_name,
                    "reason": "audio_marker", "matched": marker.group(0),
                })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="audio_dialogue_leak",
        label="No dialogue/SFX/BGM content in direction fields",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} audio/dialogue leak violation(s) found",
    )


# ============================================================================
# 8. directionArchetype change requires seed_override_reason
# ============================================================================


def evaluate_archetype_override_qa(
    clips: list[dict],
    seed_archetypes: list[str | None] | None = None,
) -> QARubricItem:
    """A scene_archetype that diverges from the Stage 05 seed directionArchetype
    must carry a non-empty seed_override_reason."""
    if not seed_archetypes:
        return QARubricItem(
            item="archetype_override_reason",
            label="directionArchetype change vs Stage 05 requires seed_override_reason",
            status="not_applicable",
            metrics={"reason": "no seed_archetypes provided"},
            detail="seed_archetypes not provided; check skipped",
        )

    violations: list[dict] = []
    checked = 0

    for clip_index, clip in enumerate(clips):
        seed = seed_archetypes[clip_index] if clip_index < len(seed_archetypes) else None
        if not seed:
            continue
        checked += 1
        actual = clip.get("scene_archetype")
        if actual and actual != seed and not (clip.get("seed_override_reason") or "").strip():
            violations.append({
                "clip_index": clip_index,
                "seed_archetype": seed,
                "actual_archetype": actual,
            })

    status: QAStatus = "fail" if violations else ("pass" if checked > 0 else "not_applicable")
    return QARubricItem(
        item="archetype_override_reason",
        label="directionArchetype change vs Stage 05 requires seed_override_reason",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "checked": checked,
        },
        detail=f"{len(violations)} unexplained archetype change(s) across {checked} seeded clip(s)",
    )


# ============================================================================
# 9. Direction-type avoid rules (#924)
# ============================================================================
#
# File B's avoid rules are mostly judgement calls; these are the ones a keyword can check.
# Every type bans shake and flicker (v1.1 decision). Emotional scenes also ban fast camera
# moves on the emotional peak (File B: 감정 정점 클립 — read as clips of a `core`-tier scene) and
# psychological ones sudden zooms. The `avoid` list of a beat prompt names the banned terms on
# purpose, so it is never scanned.

_SHAKE_FLICKER_RE = re.compile(r"hand-?held|camera\s+shake|shaky|jitter|flicker", re.IGNORECASE)
_FAST_MOVE_RE = re.compile(r"whip[\s-]?pan|(?:fast|rapid|quick|snap|crash)\s+zoom", re.IGNORECASE)
_SUDDEN_ZOOM_RE = re.compile(r"sudden\s+zoom|(?:snap|crash|quick|rapid)\s+zoom|whip\s+zoom", re.IGNORECASE)
# (rule name, pattern, peak-only)
_TYPE_AVOID_PATTERNS: dict[str, tuple[str, re.Pattern, bool]] = {
    "emotional": ("fast_camera_move", _FAST_MOVE_RE, True),
    "psychological": ("sudden_zoom", _SUDDEN_ZOOM_RE, False),
}
_LEGACY_PROMPT_FIELDS = ("dynamicDescriptionA", "dynamicDescriptionB", "dynamicDescriptionC", "dynamicDescriptionD")


def _beat_prompt_text(doc: dict) -> str:
    """The text that reaches the clip's video prompt: beats + camera + light + style for a beat clip,
    the dynamic descriptions + light for a legacy-format clip."""
    parts = [str(doc.get("cameraMove") or ""), str(doc.get("lightingNotes") or ""), str(doc.get("styleMood") or "")]
    beats = [b for b in doc.get("beats") or [] if isinstance(b, dict)]
    if beats:
        parts += [str(b.get("action") or "") for b in beats]
    else:
        parts += [str(doc.get(f) or "") for f in _LEGACY_PROMPT_FIELDS]
    return " ".join(parts)


def evaluate_type_avoid_rules_qa(docs: list[dict]) -> QARubricItem:
    """Warn when a clip's camera or prompt text breaks its scene's direction-type avoid rules.

    ``docs`` are the built Direction Analysis docs (camelCase, with `directionType`). A clip with
    no direction type still gets the shake/flicker check, which holds for every type.
    """
    violations: list[dict] = []
    checked = 0
    for clip_index, doc in enumerate(docs):
        text = _beat_prompt_text(doc)
        technique = doc.get("cameraTechnique")
        if not text.strip() and not technique:
            continue
        checked += 1
        direction_type = doc.get("directionType") or ""
        if technique == "handheld":
            violations.append({"clip_index": clip_index, "direction_type": direction_type, "rule": "handheld_technique"})
        match = _SHAKE_FLICKER_RE.search(text)
        if match:
            violations.append({
                "clip_index": clip_index, "direction_type": direction_type,
                "rule": "shake_or_flicker", "matched": match.group(0),
            })
        type_rule = _TYPE_AVOID_PATTERNS.get(direction_type)
        if type_rule and (not type_rule[2] or doc.get("sceneTier") == "core"):
            match = type_rule[1].search(text)
            if match:
                violations.append({
                    "clip_index": clip_index, "direction_type": direction_type,
                    "rule": type_rule[0], "matched": match.group(0),
                })
    status: QAStatus = "fail" if violations else ("pass" if checked else "not_applicable")
    return QARubricItem(
        item="direction_type_avoid_rules",
        label="Direction-type avoid rules (no shake/flicker; no fast moves on an emotional peak, no sudden zoom in psychological)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations), "checked": checked},
        detail=f"{len(violations)} avoid-rule violation(s) across {checked} clip(s)",
    )


# ============================================================================
# 9b. Direction-type camera variety on the rendered camera (#924)
# ============================================================================


def evaluate_type_camera_variety_qa(docs: list[dict]) -> QARubricItem:
    """Per-type camera variety over Direction Analysis's own `cameraTechnique` — the camera a
    beat clip's prompt actually carries (#923), not the storyboard's. Legacy-format clips have
    no technique (``""``) and are skipped; `core`-tier clips are excluded as in the storyboard
    check."""
    picked = [d for d in docs if d.get("cameraTechnique")]
    if not picked:
        return QARubricItem(
            item="direction_type_camera_variety",
            label="Camera variety per direction type (Direction Analysis camera)",
            status="not_applicable",
            metrics={"reason": "no beat-format clip carries a cameraTechnique"},
            detail="No beat-format clips.",
        )
    groups = evaluate_camera_distribution_by_type(
        [{"cameraTechnique": d["cameraTechnique"]} for d in picked],
        [d.get("directionType") or None for d in picked],
        [d.get("sceneTier") or "standard" for d in picked],
    )
    ok, group_metrics = summarize_typed_distribution(groups)
    failing = [t for t, m in group_metrics.items() if m["judged"] and not m["is_ok"]]
    return QARubricItem(
        item="direction_type_camera_variety",
        label="Camera variety per direction type (Direction Analysis camera)",
        status="pass" if ok else "fail",
        metrics={"by_direction_type": group_metrics, "checked": len(picked)},
        detail=f"failing_types={failing} across {len(picked)} clip(s)",
    )


# ============================================================================
# 10. Direction-type beat pacing (#924)
# ============================================================================

# Allowed gap between consecutive beats, in seconds, widened from each type's `pacing` text to
# the shortest and longest gap it names: emotional 1.5-8 (hold to peak), action 0.5-4 (기본 컷 2~4초;
# the 4-5s breather between fights is a scene rhythm, not a beat gap inside one clip), psychological
# 1-8 shrinking to a sudden stop, default 1-5. The last beat runs to the clip end and is the
# End-State Hold, so only its upper bound is checked.
PACING_GAP_SECONDS: dict[str, tuple[float, float]] = {
    "emotional": (1.5, 8.0),
    "action": (0.5, 4.0),
    "psychological": (1.0, 8.0),
    "default": (1.0, 5.0),
}


def evaluate_type_pacing_qa(docs: list[dict]) -> QARubricItem:
    """Warn when a clip's beat gaps fall outside its direction type's pacing range.

    ``docs`` are the built Direction Analysis docs; each needs `beats` (already normalized),
    `directionType` and `clipSeconds` (the last beat's gap). Clips without beats, or without a
    known direction type, are skipped.
    """
    violations: list[dict] = []
    checked = 0
    for clip_index, doc in enumerate(docs):
        beats = doc.get("beats") or []
        gap_range = PACING_GAP_SECONDS.get(doc.get("directionType") or "")
        if len(beats) < 2 or not gap_range:
            continue
        checked += 1
        low, high = gap_range
        times = [float(b["t"]) for b in beats]
        seconds = doc.get("clipSeconds")
        ends = times[1:] + ([float(seconds)] if seconds else [])
        for beat_index, (start, end) in enumerate(zip(times, ends)):
            gap = end - start
            is_hold = beat_index == len(times) - 1
            if gap > high or (gap < low and not is_hold):
                violations.append({
                    "clip_index": clip_index, "direction_type": doc["directionType"],
                    "beat_index": beat_index, "gap_seconds": gap, "allowed": [low, high],
                })
    status: QAStatus = "fail" if violations else ("pass" if checked else "not_applicable")
    return QARubricItem(
        item="direction_type_pacing",
        label="Beat gaps inside the direction type's pacing range",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations), "checked": checked},
        detail=f"{len(violations)} out-of-range beat gap(s) across {checked} clip(s)",
    )


# ============================================================================
# 11. Final-shot variety and approach agreement (#969)
# ============================================================================


def evaluate_scene_shot_variety_qa(docs: list[dict]) -> QARubricItem:
    """Warn on a multi-clip scene whose clips all open on one shot size (direction_type_rules
    v1.1: vary shot size within a scene).

    ``docs`` are the built Direction Analysis docs with `finalShot` and `sceneIndex`. Only
    scenes where every clip has an opening shot are judged: a clip with no decided shot says
    nothing about variety.
    """
    openings: dict[object, list[str | None]] = {}
    for doc in docs:
        final = doc.get("finalShot")
        if not isinstance(final, dict) or doc.get("sceneIndex") is None:
            continue
        openings.setdefault(doc["sceneIndex"], []).append(final.get("openingShot"))
    judged = {s: o for s, o in openings.items() if len(o) >= 2 and all(o)}
    uniform = sorted(s for s, o in judged.items() if len(set(o)) == 1)
    status: QAStatus = "fail" if uniform else ("pass" if judged else "not_applicable")
    return QARubricItem(
        item="scene_shot_variety",
        label="Shot size varies within a multi-clip scene",
        status=status,
        metrics={"uniform_scenes": uniform, "uniform_count": len(uniform), "checked": len(judged)},
        detail=f"{len(uniform)} single-shot scene(s) across {len(judged)} judged scene(s)",
    )


def evaluate_approach_shot_agreement_qa(docs: list[dict]) -> QARubricItem:
    """Warn when a clip's opening shot is not named in its scene's `cinematicApproach`
    (v1.1: `cinematicApproach` must agree with `shotType`).

    ``docs`` need `finalShot`, `cinematicApproach` and `sceneIndex`. A clip with no opening
    shot, or a scene with no approach text, is skipped.
    """
    disagreements: list[dict] = []
    checked = 0
    for clip_index, doc in enumerate(docs):
        final = doc.get("finalShot")
        opening = final.get("openingShot") if isinstance(final, dict) else None
        named = all_shots(doc.get("cinematicApproach"))
        if not opening or not named:
            continue
        checked += 1
        if opening not in named:
            disagreements.append({
                "clip_index": clip_index, "scene_index": doc.get("sceneIndex"),
                "opening_shot": opening, "approach_shots": sorted(named),
            })
    status: QAStatus = "fail" if disagreements else ("pass" if checked else "not_applicable")
    return QARubricItem(
        item="approach_shot_agreement",
        label="Clip opening shot is named in the scene's cinematic approach",
        status=status,
        metrics={"disagreements": disagreements, "disagreement_count": len(disagreements), "checked": checked},
        detail=f"{len(disagreements)} clip(s) disagree with their scene approach across {checked} checked",
    )


# ============================================================================
# Top-level entry point
# ============================================================================


def build_direction_analysis_qa_report(
    job_id: str,
    clips: list[dict],
    story_analyses: list[dict] | None = None,
    character_names: list[str] | None = None,
    seed_archetypes: list[str | None] | None = None,
    built_docs: list[dict] | None = None,
) -> dict:
    """Run all QA evaluators over a completed direction-analysis batch and
    assemble the report.

    ``clips`` is the list of raw ``video_direction`` dicts (snake_case Layer-2
    output). ``story_analyses`` (optional) is the positionally-aligned Layer-1
    ``story_analysis`` dict list, used for the attention_action hard rule.
    ``character_names`` (optional) enables the name-leak check.
    ``seed_archetypes`` (optional) is the positionally-aligned Stage-05
    ``directionArchetype`` seed per clip, used for the override-reason check.

    ``built_docs`` (optional, #924) are the written Direction Analysis docs with `clipSeconds`
    and `sceneTier` added, for the three direction-type checks; without them those checks are not applicable.

    Returns a plain dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    """
    items = [
        evaluate_age_blind_qa(clips),
        evaluate_antislop_qa(clips),
        evaluate_character_name_leak_qa(clips, character_names=character_names),
        evaluate_shot_size_qa(clips),
        evaluate_all_micro_qa(clips),
        evaluate_action_motion_hard_rule_qa(clips, story_analyses=story_analyses),
        evaluate_audio_dialogue_leak_qa(clips),
        evaluate_archetype_override_qa(clips, seed_archetypes=seed_archetypes),
        evaluate_type_avoid_rules_qa(built_docs or []),
        evaluate_type_camera_variety_qa(built_docs or []),
        evaluate_type_pacing_qa(built_docs or []),
        evaluate_scene_shot_variety_qa(built_docs or []),
        evaluate_approach_shot_agreement_qa(built_docs or []),
    ]

    overall_pass = all(item.status in ("pass", "not_applicable") for item in items)

    report = DirectionAnalysisQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
    )

    return dataclasses.asdict(report)
