"""Automated sequence-QA harness over completed storyboard JSON (issue #280).

Pure functions/dataclasses, no I/O, no LLM calls — follows the style of
`camera_choreography.py`. This module is strictly observability-only: it
attaches a non-blocking QA report to a completed storyboard job. It must
never raise in a way that fails or gates the storyboard job; the caller
(`app/workers/handlers/storyboard_generation.py`) wraps the entry point in
a try/except and sets `qa_report=None` on any failure.

Reuses (does not reimplement):
- `app.core.camera_choreography.evaluate_camera_distribution`
- `app.prompts.scene_redirection.detect_hard_categories`
- `app.prompts.expression_dictionary.EXPRESSION_DICTIONARY`
"""

import dataclasses
import difflib
import json
import re
import statistics
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from app.core.camera_choreography import evaluate_camera_distribution
from app.core.clip_duration import SEEDANCE_DURATIONS, snap_to_grid
from app.prompts.expression_dictionary import EXPRESSION_DICTIONARY
from app.prompts.scene_redirection import detect_hard_categories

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
class StoryboardQAReport:
    """Top-level QA report attached to a completed storyboard job."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)


# ============================================================================
# 1. Camera technique distribution
# ============================================================================


def evaluate_camera_qa(
    clips: list[dict],
    clip_tiers: list[str] | None = None,
) -> QARubricItem:
    """Reuse `evaluate_camera_distribution` from camera_choreography.py.

    ``clip_tiers`` is a per-clip sceneTier list positionally aligned with
    ``clips`` (see `_clip_tiers_from_scenes`). When provided, clips in `core`
    scenes are excluded from the distribution balance so sustained-tension
    passages that deliberately repeat a technique don't false-fail the gate.
    """
    dist = evaluate_camera_distribution(clips, clip_tiers=clip_tiers)
    status: QAStatus = "pass" if dist.is_ok else "fail"
    detail = (
        f"max_technique={dist.max_technique!r} max_share={dist.max_share * 100:.1f}% "
        f"distinct_count={dist.distinct_count} invalid_count={dist.invalid_count} "
        f"excluded_core_count={dist.excluded_core_count}"
    )
    return QARubricItem(
        item="camera_technique_balance",
        label="Camera technique distribution balance",
        status=status,
        metrics={
            "histogram": dist.histogram,
            "total": dist.total,
            "max_technique": dist.max_technique,
            "max_share": dist.max_share,
            "distinct_count": dist.distinct_count,
            "invalid_count": dist.invalid_count,
            "excluded_core_count": dist.excluded_core_count,
            "exceeds_target": dist.exceeds_target,
            "exceeds_hard_limit": dist.exceeds_hard_limit,
        },
        detail=detail,
    )


# ============================================================================
# 2. Background ID continuity
# ============================================================================


def _location_num(bg_id: str) -> str:
    """Return the location portion of a background ID like '3-7' -> '3'.

    Defensive against malformed/empty values.
    """
    if not bg_id:
        return ""
    bg_id = str(bg_id).strip()
    if not bg_id:
        return ""
    return bg_id.split("-", 1)[0]


def _consistency_signal(text: str) -> str:
    """Cheap consistency signal for a backgroundPrompt: first sentence or first ~80 chars."""
    if not text:
        return ""
    first_sentence = text.split(".")[0].strip().lower()
    if first_sentence:
        return first_sentence[:80]
    return text.strip().lower()[:80]


def evaluate_background_continuity_qa(clips: list[dict]) -> QARubricItem:
    """Detect backgroundId values whose clips disagree on backgroundPrompt content."""
    id_to_signals: dict[str, set[str]] = {}
    id_to_count: dict[str, int] = {}

    for clip in clips:
        bg_id = str(clip.get("backgroundId") or "").strip()
        if not bg_id:
            continue
        bg_prompt = str(clip.get("backgroundPrompt") or "")
        signal = _consistency_signal(bg_prompt)

        id_to_count[bg_id] = id_to_count.get(bg_id, 0) + 1
        if signal:
            id_to_signals.setdefault(bg_id, set()).add(signal)

    unique_background_ids = len(id_to_count)
    reused_id_count = sum(1 for count in id_to_count.values() if count >= 2)

    conflicting_ids = sorted(
        bg_id for bg_id, signals in id_to_signals.items() if len(signals) > 1
    )
    conflict_count = len(conflicting_ids)

    status: QAStatus = "fail" if conflict_count > 0 else "pass"
    detail = (
        f"unique_background_ids={unique_background_ids} reused_id_count={reused_id_count} "
        f"conflict_count={conflict_count}"
    )

    return QARubricItem(
        item="background_id_continuity",
        label="Background ID continuity (same ID = same physical location)",
        status=status,
        metrics={
            "unique_background_ids": unique_background_ids,
            "conflicting_ids": conflicting_ids,
            "conflict_count": conflict_count,
            "reused_id_count": reused_id_count,
        },
        detail=detail,
    )


# ============================================================================
# 3. Clip count / pacing
# ============================================================================


# Keywords mirroring _TRANSFORMATION_KEYWORDS in storyboard_generation.py (#298).
_TRANSFORMATION_KEYWORDS_QA: frozenset[str] = frozenset([
    "transform", "morph", "teleport", "metamorphos", "scale change",
    "environment shift", "state change", "sudden shift", "instant change",
    "before and after", "변신", "텔레포트", "순간이동", "변형", "환경 전환",
])


def _is_transformation_scene_qa(scene: dict) -> bool:
    """Mirror of storyboard_generation._is_transformation_scene for QA use."""
    fields = (
        str(scene.get("narrativeBeat") or scene.get("narrative_beat") or ""),
        str(scene.get("cinematicApproach") or scene.get("cinematic_approach") or ""),
        str(scene.get("directionArchetype") or scene.get("direction_archetype") or ""),
        str(scene.get("sceneTitle") or scene.get("scene_title") or ""),
    )
    haystack = " ".join(fields).lower()
    return any(kw in haystack for kw in _TRANSFORMATION_KEYWORDS_QA)


def build_split_reconciliation(
    output_scenes: list[dict],
    adapted_scenes: list[dict],
) -> dict:
    """Check that each transformation scene in adapted_scenes produced ≥ 2 output clips (#298).

    Uses positional correlation: adapted_scenes[i] -> output_scenes[i].
    Returns a dict embedded in the clip_count_pacing QA metrics.
    """
    if not adapted_scenes:
        return {
            "feature_implemented": True,
            "transformation_scenes_found": 0,
            "splits_verified": 0,
            "splits_missing": 0,
            "violations": [],
            "note": "No adapted_scenes provided; transformation split check skipped.",
        }

    violations: list[dict] = []
    transformation_count = 0

    for idx, adapted_scene in enumerate(adapted_scenes):
        if not _is_transformation_scene_qa(adapted_scene):
            continue
        transformation_count += 1
        if idx >= len(output_scenes):
            violations.append({
                "adapted_index": idx,
                "scene_title": adapted_scene.get("sceneTitle") or adapted_scene.get("scene_title") or "",
                "reason": "no corresponding output scene at this index",
                "output_clip_count": 0,
            })
            continue
        output_clip_count = len(output_scenes[idx].get("clips") or [])
        if output_clip_count < 2:
            violations.append({
                "adapted_index": idx,
                "scene_title": adapted_scene.get("sceneTitle") or adapted_scene.get("scene_title") or "",
                "reason": f"only {output_clip_count} clip(s) produced; expected >= 2 (before + after)",
                "output_clip_count": output_clip_count,
            })

    splits_verified = transformation_count - len(violations)
    return {
        "feature_implemented": True,
        "transformation_scenes_found": transformation_count,
        "splits_verified": splits_verified,
        "splits_missing": len(violations),
        "violations": violations,
    }


def evaluate_clip_count_qa(
    clips: list[dict],
    exact_clip_count: int | None,
    scenes: list[dict],
    adapted_scenes: list[dict] | None = None,
) -> QARubricItem:
    """Check actual clip count against the requested exact_clip_count, plus pacing regularity."""
    actual_count = len(clips)

    if exact_clip_count is None:
        status: QAStatus = "not_applicable"
        detail = f"actual_count={actual_count}; exact_clip_count not provided"
    else:
        status = "pass" if actual_count == exact_clip_count else "fail"
        detail = f"actual_count={actual_count} expected={exact_clip_count}"

    clips_per_scene = [len(scene.get("clips", []) or []) for scene in scenes]

    pacing_regularity_cv = 0.0
    if len(clips_per_scene) >= 2:
        mean = statistics.fmean(clips_per_scene)
        if mean > 0:
            stdev = statistics.pstdev(clips_per_scene)
            pacing_regularity_cv = stdev / mean

    split_reconciliation = build_split_reconciliation(scenes, adapted_scenes or [])

    return QARubricItem(
        item="clip_count_pacing",
        label="Clip count accuracy and scene pacing regularity",
        status=status,
        metrics={
            "actual_count": actual_count,
            "expected_count": exact_clip_count,
            "clips_per_scene": clips_per_scene,
            "pacing_regularity_cv": pacing_regularity_cv,
            "split_reconciliation": split_reconciliation,
        },
        detail=detail,
    )


# ============================================================================
# 4. Bare-emotion linter
# ============================================================================


BARE_EMOTION_KO_WORDS: list[str] = [
    word for entry in EXPRESSION_DICTIONARY for word in entry.get("ko", [])
]

# One short bare phrase per dictionary entry id (in EXPRESSION_DICTIONARY order).
BARE_EMOTION_EN_PHRASES: list[str] = [
    "sad face",
    "happy face",
    "angry face",
    "fearful face",
    "surprised face",
    "disgusted face",
    "contemptuous face",
    "embarrassed face",
    "determined face",
    "exhausted face",
    "anxious face",
    "jealous face",
    "heartbroken face",
    "longing face",
    "confused face",
    "relieved face",
]

EXPANSION_MARKER_WORDS: list[str] = [
    # English visual/lighting markers
    "eyes", "brow", "eyebrow", "mouth", "lip", "jaw", "light", "lighting",
    "shadow", "glow", "tear", "cheek",
    # Korean visual/lighting markers
    "눈", "눈썹", "입", "입술", "턱", "조명", "빛", "그림자", "눈물", "뺨",
]

# Fields scanned per clip for the bare-emotion linter.
_BARE_EMOTION_FIELDS = ("attentionExpression", "imagePromptC", "videoPrompt")

# Fields scanned per clip for hard-category and VFX/glow linting.
_PROHIBITED_VFX_FIELDS = (
    "story", "imagePrompt", "imagePromptA", "imagePromptB",
    "imagePromptC", "imagePromptD", "videoPrompt",
)

VFX_GLOW_KEYWORDS: list[str] = [
    "glow", "glowing", "aura", "energy", "magical effect", "shimmering light",
    "particle effect", "light burst", "energy burst", "ethereal light",
    "광채", "기운", "마법 효과", "빛나는", "오라", "에너지 파동",
]


def is_bare_emotion(text: str) -> tuple[bool, str | None]:
    """Detect a bare emotion word/phrase with insufficient visual expansion.

    Returns (is_bare, matched_word_or_None). Matching is case-insensitive for
    EN phrases and exact substring matching for KO words (same style as
    `detect_hard_categories`). If a match is found, count how many
    EXPANSION_MARKER_WORDS appear in the text (case-insensitive); the emotion
    is considered "bare" only if the marker count is below 2.
    """
    if not text:
        return False, None

    haystack_lower = text.lower()
    matched_word: str | None = None

    for ko_word in BARE_EMOTION_KO_WORDS:
        if ko_word in text:
            matched_word = ko_word
            break

    if matched_word is None:
        for en_phrase in BARE_EMOTION_EN_PHRASES:
            if en_phrase.lower() in haystack_lower:
                matched_word = en_phrase
                break

    if matched_word is None:
        return False, None

    marker_count = sum(
        1 for marker in EXPANSION_MARKER_WORDS if marker.lower() in haystack_lower
    )

    is_bare = marker_count < 2
    return is_bare, matched_word if is_bare else None


def evaluate_bare_emotion_qa(clips: list[dict]) -> QARubricItem:
    """Scan attentionExpression/imagePromptC/videoPrompt for bare emotion words."""
    violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        for field_name in _BARE_EMOTION_FIELDS:
            value = clip.get(field_name)
            if not isinstance(value, str) or not value:
                continue
            is_bare, matched_word = is_bare_emotion(value)
            if is_bare:
                violations.append({
                    "clip_index": clip_index,
                    "field": field_name,
                    "matched_word": matched_word,
                })

    status: QAStatus = "fail" if violations else "pass"
    detail = f"{len(violations)} bare emotion violation(s) found"

    return QARubricItem(
        item="bare_emotion_linter",
        label="Bare emotion word linter (expression dictionary expansion)",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
        },
        detail=detail,
    )


# ============================================================================
# 5. Prohibited scene category + VFX/glow term linter
# ============================================================================


def evaluate_prohibited_and_vfx_qa(clips: list[dict]) -> QARubricItem:
    """Scan story/image/video prompt fields for hard scene categories and VFX/glow terms."""
    hard_category_violations: list[dict] = []
    vfx_term_violations: list[dict] = []

    for clip_index, clip in enumerate(clips):
        for field_name in _PROHIBITED_VFX_FIELDS:
            value = clip.get(field_name)
            if not isinstance(value, str) or not value:
                continue

            categories = detect_hard_categories(value)
            if categories:
                hard_category_violations.append({
                    "clip_index": clip_index,
                    "field": field_name,
                    "categories": categories,
                })

            value_lower = value.lower()
            matched_terms = [
                term for term in VFX_GLOW_KEYWORDS if term.lower() in value_lower
            ]
            if matched_terms:
                vfx_term_violations.append({
                    "clip_index": clip_index,
                    "field": field_name,
                    "matched_terms": matched_terms,
                })

    status: QAStatus = (
        "fail" if (hard_category_violations or vfx_term_violations) else "pass"
    )
    detail = (
        f"{len(hard_category_violations)} hard-category violation(s), "
        f"{len(vfx_term_violations)} vfx/glow term violation(s)"
    )

    return QARubricItem(
        item="prohibited_and_vfx_term_linter",
        label="Prohibited scene category and VFX/glow term linter",
        status=status,
        metrics={
            "hard_category_violations": hard_category_violations,
            "vfx_term_violations": vfx_term_violations,
            "hard_category_violation_count": len(hard_category_violations),
            "vfx_term_violation_count": len(vfx_term_violations),
        },
        detail=detail,
    )


# ============================================================================
# 5b. Series-guide `prohibitions` linter (#703 Part 2, step 1)
# ============================================================================
#
# This is the measurement that gates the rest of Part A. `prohibitions` is the
# only deterministically checkable guide field — negative constraints are
# lintable, positive ones ("direct it like X") are not. It answers one question
# with a yes/no: does the injected guide reach the output at all?
#
# If the guide cannot even suppress the descriptors it explicitly bans, the
# richer subjective fields are almost certainly not landing either, and the
# expensive half of Part A should be reconsidered rather than measured with a
# costlier judge. Precedent for pulling a built feature on a measurement:
# the grid-retry gate (#3/20 -> 2/20, 1.8x cost) and the BG anchor-ratio gate
# (71% flag rate).

# Leading/trailing negation markers stripped to recover the banned descriptor
# from a free-text prohibition. "no unmotivated slow motion" -> "unmotivated
# slow motion"; "동기 없는 슬로우모션 금지" -> "동기 없는 슬로우모션".
_PROHIBITION_NEGATION_RE = re.compile(
    r"^\s*(?:no|not|never|avoid|don'?t|do\s+not|ban(?:ned)?|prohibit(?:ed)?|"
    r"forbidden|disallow(?:ed)?)\b[:\s]*"
    r"|[\s,]*(?:금지|하지\s*마세요|하지\s*말\s*것|하지\s*않는다|안\s*됨|불가)\s*\.?\s*$",
    re.IGNORECASE,
)
_QUOTED_SPAN_RE = re.compile(r"[\"'“‘«]([^\"'”’»]{2,60})[\"'”’»]")
_PROHIBITION_MIN_TERM_LEN = 3
# Free-text fields of a generated storyboard clip that a prohibition could
# plausibly govern. Same set the VFX/hard-category linter scans, plus the
# background prompt — prohibitions are frequently about the world, not the subject.
_PROHIBITION_SCAN_FIELDS = (*_PROHIBITED_VFX_FIELDS, "backgroundPrompt")


def extract_prohibition_terms(prohibition: str) -> list[str]:
    """Recover the checkable banned descriptor(s) from one free-text prohibition.

    Quoted spans win when present — the model was pointing at literal wording,
    which is the highest-precision signal available. Otherwise the whole
    prohibition minus its negation markers is treated as one term, and
    slash-separated alternatives ("epic/majestic") are split apart.

    Returns [] for a prohibition with nothing checkable left, which the caller
    counts separately rather than silently treating as satisfied.
    """
    text = (prohibition or "").strip()
    if not text:
        return []

    quoted = [q.strip() for q in _QUOTED_SPAN_RE.findall(text)]
    raw_terms = quoted if quoted else [_PROHIBITION_NEGATION_RE.sub("", text).strip()]

    terms: list[str] = []
    for raw in raw_terms:
        for part in re.split(r"\s*[/|]\s*", raw):
            part = part.strip(" .,;:·—-")
            if len(part) >= _PROHIBITION_MIN_TERM_LEN:
                terms.append(part)
    return terms


def evaluate_series_prohibitions_qa(
    clips: list[dict],
    series_guide: dict | None,
) -> QARubricItem:
    """Do the guide's own `prohibitions` show up in the generated storyboard?

    `not_applicable` when there is no guide or it declared no prohibitions —
    the overwhelming majority of jobs while the gate is OFF, and never a `fail`.

    `uncheckable_prohibition_count` is reported deliberately: a prohibition
    whose wording yields no literal term is NOT evidence of compliance, and
    reading a 0-violation result without it would overstate what was measured.
    """
    prohibitions = [
        str(p).strip() for p in ((series_guide or {}).get("prohibitions") or []) if p
    ]
    if not prohibitions:
        return QARubricItem(
            item="series_guide_prohibitions_linter",
            label="Series Video Guide prohibitions linter (0 banned-descriptor occurrences)",
            status="not_applicable",
            metrics={},
            detail="No series video guide prohibitions to check",
        )

    checkable: list[tuple[str, str]] = []  # (prohibition, term)
    uncheckable: list[str] = []
    for prohibition in prohibitions:
        terms = extract_prohibition_terms(prohibition)
        if not terms:
            uncheckable.append(prohibition)
            continue
        checkable.extend((prohibition, term) for term in terms)

    violations: list[dict] = []
    for clip_index, clip in enumerate(clips):
        for field_name in _PROHIBITION_SCAN_FIELDS:
            value = clip.get(field_name)
            if not isinstance(value, str) or not value:
                continue
            value_lower = value.lower()
            for prohibition, term in checkable:
                if term.lower() in value_lower:
                    violations.append({
                        "clip_index": clip_index,
                        "field": field_name,
                        "term": term,
                        "prohibition": prohibition,
                    })

    violated_terms = {v["term"] for v in violations}
    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="series_guide_prohibitions_linter",
        label="Series Video Guide prohibitions linter (0 banned-descriptor occurrences)",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "prohibition_count": len(prohibitions),
            "checkable_term_count": len(checkable),
            "uncheckable_prohibitions": uncheckable,
            "uncheckable_prohibition_count": len(uncheckable),
            "violated_term_count": len(violated_terms),
        },
        detail=(
            f"{len(violations)} prohibition violation(s) across {len(violated_terms)} "
            f"distinct term(s); {len(uncheckable)} of {len(prohibitions)} prohibition(s) "
            "had no literal term to check"
        ),
    )


_CHARACTER_SHEET_ANCHOR_RE = re.compile(
    r'\[Character sheet:\s*[^\]]+\]', re.IGNORECASE
)
_EXPRESSION_ANCHOR_RE = re.compile(
    r'\[Concrete expression:\s*[^\]]+\]', re.IGNORECASE
)
_VARIANT_CAMERA_PATTERN: dict[str, re.Pattern] = {
    "A": re.compile(r"push.in", re.IGNORECASE),
    "B": re.compile(r"tracking", re.IGNORECASE),
    "C": re.compile(r"fixed|locked.off", re.IGNORECASE),
    "D": re.compile(r"pull.out", re.IGNORECASE),
}
_PROMPT_REQUIRED_FIELDS = (
    "imagePromptA", "imagePromptB", "imagePromptC", "imagePromptD",
    "videoPrompt", "soraVideoPrompt", "veoVideoPrompt",
    "videoPromptA", "videoPromptB", "videoPromptC", "videoPromptD",
    "backgroundPrompt", "backgroundId",
    "backgroundIdA", "backgroundIdB", "backgroundIdC", "backgroundIdD",
)
_CHARACTER_ANCHOR_FIELDS = ("imagePromptC", "videoPrompt")


# ============================================================================
# 6. Prompt integrity (null fields, anchors, camera-work phrases)
# ============================================================================


def evaluate_prompt_integrity_qa(
    clips: list[dict],
    character_appearances: dict[str, str] | None = None,
) -> QARubricItem:
    """Check prompt fields for null/empty values, missing anchors, and camera phrases.

    Violation A: null or empty required prompt fields.
    Violation B: imagePromptC/videoPrompt missing [Character sheet: ...] anchor
                 (only checked when character_appearances is non-empty).
    Violation C: imagePromptC/videoPrompt missing [Concrete expression: ...] anchor.
    Violation D: videoPromptA/B/C/D missing their expected camera-work keyword.
    """
    violations: list[dict] = []

    for i, clip in enumerate(clips):
        # Violation A: null/empty required fields
        for field_name in _PROMPT_REQUIRED_FIELDS:
            value = clip.get(field_name)
            if value is None or (isinstance(value, str) and not value.strip()):
                violations.append({"clip_index": i, "violation": "null_field", "field": field_name})

        # Violation B: missing character-sheet anchor (only when character_appearances present)
        if character_appearances:
            for field_name in _CHARACTER_ANCHOR_FIELDS:
                value = clip.get(field_name)
                if value and isinstance(value, str) and value.strip():
                    if not _CHARACTER_SHEET_ANCHOR_RE.search(value):
                        violations.append({
                            "clip_index": i,
                            "violation": "missing_character_sheet_anchor",
                            "field": field_name,
                        })

        # Violation C: missing expression anchor
        for field_name in _CHARACTER_ANCHOR_FIELDS:
            value = clip.get(field_name)
            if value and isinstance(value, str) and value.strip():
                if not _EXPRESSION_ANCHOR_RE.search(value):
                    violations.append({
                        "clip_index": i,
                        "violation": "missing_expression_anchor",
                        "field": field_name,
                    })

        # Violation D: missing camera phrase in variant prompts. For a #668
        # multi-shot prompt ("Shot 1: ... Shot 2: cut to ..."), the variant's
        # designated camera move belongs to Shot 1 (it must match the start
        # frame) — check only that segment so Shot 2's different camera move
        # can't paper over a missing/wrong Shot 1 camera.
        for letter, pattern in _VARIANT_CAMERA_PATTERN.items():
            field_name = f"videoPrompt{letter}"
            value = clip.get(field_name)
            if value and isinstance(value, str) and value.strip():
                shot1_split = re.split(r"Shot\s*2\s*:", value, maxsplit=1, flags=re.IGNORECASE)
                check_value = shot1_split[0]
                if not pattern.search(check_value):
                    violations.append({
                        "clip_index": i,
                        "violation": "missing_camera_phrase",
                        "field": field_name,
                        "expected_pattern": pattern.pattern,
                    })

    null_count = sum(1 for v in violations if v["violation"] == "null_field")
    char_count = sum(1 for v in violations if v["violation"] == "missing_character_sheet_anchor")
    expr_count = sum(1 for v in violations if v["violation"] == "missing_expression_anchor")
    cam_count = sum(1 for v in violations if v["violation"] == "missing_camera_phrase")

    status: QAStatus = "fail" if violations else "pass"
    detail = (
        f"{len(violations)} violation(s): {null_count} null-field, "
        f"{char_count} missing-character-sheet, {expr_count} missing-expression, "
        f"{cam_count} missing-camera-phrase"
    )

    return QARubricItem(
        item="prompt_integrity",
        label="Prompt integrity (null fields, character-sheet anchors, expression anchors, camera-work phrases)",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "null_field_count": null_count,
            "missing_character_sheet_count": char_count,
            "missing_expression_count": expr_count,
            "missing_camera_phrase_count": cam_count,
        },
        detail=detail,
    )


# ============================================================================
# 7. Camera purpose adherence (codebook-mandated techniques for scene_purpose)
# ============================================================================


def evaluate_camera_purpose_qa(
    clips: list[dict],
    result_scenes: list[dict] | None = None,
) -> QARubricItem:
    """Check that clips in scenes with a recognised scene_purpose use a codebook-mandated cameraTechnique.

    Iterates over result_scenes (each scene must carry a 'clips' list).
    For every scene whose scenePurpose/scene_purpose maps to a CAMERA_CODEBOOK entry,
    each clip's cameraTechnique is validated against the entry's candidate_techniques.
    """
    from app.services.datasets.camera_codebook import get_codebook_entry

    if not result_scenes:
        return QARubricItem(
            item="camera_purpose_adherence",
            label="Camera purpose adherence (codebook-mandated techniques for scene_purpose)",
            status="not_applicable",
            metrics={"reason": "no adapted scenes with scene_purpose"},
            detail="No adapted scenes with recognised scene_purpose found.",
        )

    violations: list[dict] = []
    checked = 0
    # #670: observability only — this does NOT gate pass/fail. Reports, per
    # technique, the mean emotionIntensity of clips assigned to it among
    # multi-candidate scene_purpose entries, so the emotionIntensity-tiebreaker
    # instruction in camera_purpose.py can be A/B'd (intensity should trend
    # higher for the more energetic candidate) without a hard rule to violate.
    intensity_by_technique: dict[str, list[int]] = {}

    for scene_idx, scene in enumerate(result_scenes):
        purpose = scene.get("scenePurpose") or scene.get("scene_purpose")
        entry = get_codebook_entry(purpose)
        if entry is None:
            continue
        # Clips for this scene: scenes and clips are co-indexed — read scene's clips list
        scene_clips = scene.get("clips", [])
        for clip_idx, clip in enumerate(scene_clips):
            checked += 1
            technique = clip.get("cameraTechnique") or clip.get("camera_technique") or ""
            if technique not in entry["candidate_techniques"]:
                violations.append({
                    "scene_index": scene_idx,
                    "clip_index": clip_idx,
                    "scene_purpose": purpose,
                    "expected_techniques": entry["candidate_techniques"],
                    "actual_technique": technique,
                })
            elif len(entry["candidate_techniques"]) > 1:
                intensity = clip.get("emotionIntensity")
                if isinstance(intensity, (int, float)):
                    intensity_by_technique.setdefault(technique, []).append(intensity)

    intensity_by_technique_mean = {
        technique: round(sum(values) / len(values), 1)
        for technique, values in intensity_by_technique.items()
    }

    status: QAStatus = "fail" if violations else ("pass" if checked > 0 else "not_applicable")
    return QARubricItem(
        item="camera_purpose_adherence",
        label="Camera purpose adherence (codebook-mandated techniques for scene_purpose)",
        status=status,
        metrics={
            "violations": violations,
            "violation_count": len(violations),
            "clips_checked": checked,
            "mean_emotion_intensity_by_technique": intensity_by_technique_mean,
        },
        detail=f"{len(violations)} violation(s) across {checked} purpose-tagged clip(s).",
    )


# ============================================================================
# 9. Clip duration grid + Stage 05 drift (#661 gap)
# ============================================================================

_CLIP_LENGTH_DIGITS_RE = re.compile(r"\d+")


def _parse_output_clip_seconds(clip: dict) -> int | None:
    """Read a completed storyboard clip's duration in seconds.

    Prefers the Korean `length` string (e.g. "8초"); falls back to
    `estimatedDurationSeconds` when `length` is absent/unparseable.
    """
    raw = clip.get("length")
    if raw:
        m = _CLIP_LENGTH_DIGITS_RE.search(str(raw))
        if m:
            return int(m.group())
    dur = clip.get("estimatedDurationSeconds")
    if dur is not None:
        try:
            return int(dur)
        except (TypeError, ValueError):
            return None
    return None


def evaluate_clip_duration_qa(
    scenes: list[dict],
    adapted_scenes: list[dict] | None = None,
) -> QARubricItem:
    """Clip duration must be on the Seedance grid {5,8,10} with zero unauthorized
    drift from the Stage 05 (story-adaptation) value.

    Grid membership is checked for every output clip. The Stage-05 comparison is
    positional (adapted[i].clips[j] <-> scenes[i].clips[j], same correlation as
    `_clip_tiers_from_scenes`) and only runs for a scene where both sides have
    the same clip count — a mismatch (e.g. the #298 transformation split) means
    the mapping is unknown, so that scene is skipped for drift but its clips are
    still checked for grid membership.
    """
    off_grid: list[dict] = []
    unauthorized_changes: list[dict] = []
    checked_against_stage05 = 0
    adapted = adapted_scenes or []

    for scene_idx, scene in enumerate(scenes):
        clips = scene.get("clips", []) or []
        adapted_clips = (
            adapted[scene_idx].get("clips", []) or []
            if scene_idx < len(adapted) else []
        )
        compare_stage05 = bool(adapted_clips) and len(adapted_clips) == len(clips)

        for clip_idx, clip in enumerate(clips):
            actual = _parse_output_clip_seconds(clip)
            if actual not in SEEDANCE_DURATIONS:
                off_grid.append({"scene_index": scene_idx, "clip_index": clip_idx, "actual": actual})

            if compare_stage05:
                stage05_raw = adapted_clips[clip_idx].get("estimatedDurationSeconds")
                if stage05_raw is not None:
                    expected = snap_to_grid(stage05_raw)
                    checked_against_stage05 += 1
                    if actual is not None and actual != expected:
                        unauthorized_changes.append({
                            "scene_index": scene_idx, "clip_index": clip_idx,
                            "expected": expected, "actual": actual,
                        })

    status: QAStatus = "fail" if (off_grid or unauthorized_changes) else "pass"
    detail = (
        f"{len(off_grid)} off-grid clip(s), {len(unauthorized_changes)} unauthorized "
        f"change(s) vs Stage 05 (checked {checked_against_stage05} clip(s))"
    )
    return QARubricItem(
        item="clip_duration_grid",
        label="Clip duration on Seedance grid (5/8/10s), no unauthorized drift vs Stage 05",
        status=status,
        metrics={
            "off_grid_clips": off_grid,
            "unauthorized_changes": unauthorized_changes,
            "off_grid_count": len(off_grid),
            "unauthorized_change_count": len(unauthorized_changes),
            "checked_against_stage05": checked_against_stage05,
        },
        detail=detail,
    )


# ============================================================================
# 10. Mode-B (WebnovelTrailerStoryboardGenerator) trailer-script checks (#661)
# ============================================================================
#
# Mode-B scans `job.selected_trailer_script` (the JSON line array chosen from
# the 3 trailer-script options and used to drive `_generate_trailer_storyboard_
# with_gemini`), NOT the storyboard output — that is where the copywriting
# rules from `storyboard_jobs.py` (TRAILER_OPTIONS_PROMPT_TEMPLATE) apply.
# Each check is a deterministic proxy for a dimension the existing (AI-judge,
# semantic, separate track) TRAILER_JUDGE_PROMPT_TEMPLATE already scores.

_TRAILER_DIALOGUE_RE = re.compile(r'^([^:()\[\]]+):\s*(?:\[[^\]]*\]\s*)?(.+)$')
_TRAILER_MONOLOGUE_RE = re.compile(r'^([^:()\[\]]+)\(독백\):\s*(?:\[[^\]]*\]\s*)?(.+)$')
_TRAILER_SILENT_RE = re.compile(r'^\[무음\]')

# Mirrors the ❌ examples in TRAILER_OPTIONS_PROMPT_TEMPLATE (storyboard_jobs.py):
# "~한 장면에서", "~가 일어났다", "~를/을 보며" — third-person scene description,
# which a monologue/copywriting line must never contain.
_SCENE_DESCRIPTION_MARKERS: tuple[str, ...] = ("장면에서", "일어났다", "를 보며", "을 보며")

# Each category must match ALL of its keywords on at least one `[무음]` line.
_SILENT_SCREEN_CATEGORIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("company_logo", ("로고", "기입화면")),
    ("author_credit", ("작가", "크레딧")),
    ("title", ("타이틀",)),
)

_TRAILER_NEAR_DUPLICATE_THRESHOLD = 0.82


def parse_trailer_script_lines(selected_trailer_script: str | None) -> list[str]:
    """Parse `job.selected_trailer_script` (a JSON string array) into a flat line list.

    Mirrors the parsing in `storyboard_generation._generate_trailer_storyboard_with_gemini`.
    Fail-soft: any malformed input yields an empty list.
    """
    if not selected_trailer_script:
        return []
    try:
        parsed = json.loads(selected_trailer_script)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(parsed, list):
        return []
    return [str(line) for line in parsed if str(line).strip()]


def _trailer_not_applicable(item: str, label: str) -> QARubricItem:
    return QARubricItem(item=item, label=label, status="not_applicable", detail="Not trailer mode (Mode-B).")


def evaluate_trailer_dialogue_verbatim_qa(
    trailer_lines: list[str],
    source_text: str,
    is_trailer_mode: bool,
) -> QARubricItem:
    """Every `Name:` dialogue line (not `Name(독백):`) must be verbatim source text."""
    label = "Trailer dialogue line (Name:) verbatim from source (Mode-B)"
    if not is_trailer_mode:
        return _trailer_not_applicable("trailer_dialogue_verbatim", label)

    normalized_source = " ".join((source_text or "").split())
    violations: list[dict] = []
    checked = 0

    for i, line in enumerate(trailer_lines):
        if _TRAILER_SILENT_RE.match(line) or _TRAILER_MONOLOGUE_RE.match(line):
            continue
        m = _TRAILER_DIALOGUE_RE.match(line)
        if not m:
            continue
        checked += 1
        text = " ".join(m.group(2).split())
        if text and text not in normalized_source:
            violations.append({"line_index": i, "line": line, "text": text})

    status: QAStatus = "fail" if violations else ("pass" if checked else "not_applicable")
    return QARubricItem(
        item="trailer_dialogue_verbatim",
        label=label,
        status=status,
        metrics={"violations": violations, "violation_count": len(violations), "checked": checked},
        detail=f"{len(violations)}/{checked} dialogue line(s) not found verbatim in source",
    )


def evaluate_trailer_monologue_scene_free_qa(
    trailer_lines: list[str],
    is_trailer_mode: bool,
) -> QARubricItem:
    """Every `Name(독백):` monologue line must contain no scene-description sentence."""
    label = "Trailer monologue line (Name(독백):) has no scene-description sentence (Mode-B)"
    if not is_trailer_mode:
        return _trailer_not_applicable("trailer_monologue_scene_free", label)

    violations: list[dict] = []
    checked = 0
    for i, line in enumerate(trailer_lines):
        m = _TRAILER_MONOLOGUE_RE.match(line)
        if not m:
            continue
        checked += 1
        text = m.group(2)
        matched = [marker for marker in _SCENE_DESCRIPTION_MARKERS if marker in text]
        if matched:
            violations.append({"line_index": i, "line": line, "matched_markers": matched})

    status: QAStatus = "fail" if violations else ("pass" if checked else "not_applicable")
    return QARubricItem(
        item="trailer_monologue_scene_free",
        label=label,
        status=status,
        metrics={"violations": violations, "violation_count": len(violations), "checked": checked},
        detail=f"{len(violations)}/{checked} monologue line(s) contain scene-description phrasing",
    )


def evaluate_trailer_no_repetition_qa(
    trailer_lines: list[str],
    is_trailer_mode: bool,
) -> QARubricItem:
    """No two dialogue/monologue lines in one trailer-script option may be near-duplicates."""
    label = "No repeated/near-duplicate phrasing within trailer-script option (Mode-B)"
    if not is_trailer_mode:
        return _trailer_not_applicable("trailer_no_repetition", label)

    texts: list[tuple[int, str]] = []
    for i, line in enumerate(trailer_lines):
        if _TRAILER_SILENT_RE.match(line):
            continue
        m = _TRAILER_MONOLOGUE_RE.match(line) or _TRAILER_DIALOGUE_RE.match(line)
        text = m.group(2).strip() if m else line.strip()
        if text:
            texts.append((i, text))

    violations: list[dict] = []
    for a in range(len(texts)):
        idx_a, text_a = texts[a]
        for b in range(a + 1, len(texts)):
            idx_b, text_b = texts[b]
            ratio = difflib.SequenceMatcher(None, text_a, text_b).ratio()
            if ratio >= _TRAILER_NEAR_DUPLICATE_THRESHOLD:
                violations.append({"line_index_a": idx_a, "line_index_b": idx_b, "ratio": round(ratio, 3)})

    status: QAStatus = "fail" if violations else ("pass" if texts else "not_applicable")
    return QARubricItem(
        item="trailer_no_repetition",
        label=label,
        status=status,
        metrics={"violations": violations, "violation_count": len(violations), "lines_checked": len(texts)},
        detail=f"{len(violations)} near-duplicate pair(s) found among {len(texts)} line(s)",
    )


def evaluate_trailer_silent_screens_qa(
    trailer_lines: list[str],
    is_trailer_mode: bool,
) -> QARubricItem:
    """All 3 silent screens (company logo / author credit / title) must be present.

    Detection-only. The #661 "inject missing silent screen at head of script"
    repair is **N/A in this handler**: `trailer_lines` come from
    `job.selected_trailer_script`, which is generation *input* already consumed to
    produce the storyboard `result` and is not re-persisted here — mutating it
    would neither fix this run's output nor survive the handler. The correct home
    for that repair is trailer-script selection (`storyboard_jobs.py`), where the
    script is authored and persisted before consumption; deferred, not done here.
    Clip-duration repair (see `repair_clip_durations`) *is* applied because it
    mutates the persisted `result`.
    """
    label = "All 3 silent screens present: logo / author credit / title (Mode-B)"
    if not is_trailer_mode:
        return _trailer_not_applicable("trailer_silent_screens", label)

    silent_lines = [line for line in trailer_lines if _TRAILER_SILENT_RE.match(line)]
    found: dict[str, bool] = {
        category: any(all(kw in line for kw in keywords) for line in silent_lines)
        for category, keywords in _SILENT_SCREEN_CATEGORIES
    }
    missing = [category for category, present in found.items() if not present]

    status: QAStatus = "fail" if missing else "pass"
    return QARubricItem(
        item="trailer_silent_screens",
        label=label,
        status=status,
        metrics={"found": found, "missing": missing, "silent_line_count": len(silent_lines)},
        detail=f"missing categories: {missing}" if missing else "all 3 silent screens present",
    )


# ============================================================================
# Repair-in-code: snap off-grid / Stage-05-drifted clip durations (#661)
# ============================================================================


def _rewrite_length_string(raw: object, snapped: int) -> object:
    """Rewrite the numeric part of a `length` string (e.g. "7초" -> "8초"),
    preserving the unit suffix. Non-string / no-digit input is returned as-is."""
    if raw is None:
        return None
    new = _CLIP_LENGTH_DIGITS_RE.sub(str(snapped), str(raw), count=1)
    return new if _CLIP_LENGTH_DIGITS_RE.search(str(raw)) else raw


def repair_clip_durations(
    scenes: list[dict],
    adapted_scenes: list[dict] | None = None,
) -> list[dict]:
    """Snap clip durations onto the Seedance grid and correct unauthorized drift
    from the Stage 05 value. Mirrors `evaluate_clip_duration_qa`'s comparison
    logic, then overwrites in place (`length` + `estimatedDurationSeconds`).

    Priority per clip:
      - Stage-05 anchor available (same clip count in that scene) -> snap the
        Stage-05 value and force the output onto it (fixes both drift and
        off-grid in one move).
      - No anchor -> snap the output value onto the grid only if it is off-grid.

    A clip with no readable duration and no Stage-05 anchor is left untouched
    for reroll (#664). Returns the list of repair records (for `repaired[]`).
    """
    repaired: list[dict] = []
    adapted = adapted_scenes or []

    for scene_idx, scene in enumerate(scenes):
        clips = scene.get("clips", []) or []
        adapted_clips = (
            adapted[scene_idx].get("clips", []) or []
            if scene_idx < len(adapted) else []
        )
        compare_stage05 = bool(adapted_clips) and len(adapted_clips) == len(clips)

        for clip_idx, clip in enumerate(clips):
            actual = _parse_output_clip_seconds(clip)

            expected: int | None = None
            source = "grid_snap"
            if compare_stage05:
                stage05_raw = adapted_clips[clip_idx].get("estimatedDurationSeconds")
                if stage05_raw is not None:
                    expected = snap_to_grid(stage05_raw)
                    source = "stage05"

            if expected is None:
                # No Stage-05 anchor: only snap a readable, off-grid value.
                if actual is None or actual in SEEDANCE_DURATIONS:
                    continue
                expected = snap_to_grid(actual)

            if actual == expected:
                continue

            clip["estimatedDurationSeconds"] = expected
            if clip.get("length") is not None:
                clip["length"] = _rewrite_length_string(clip.get("length"), expected)

            repaired.append({
                "scene_index": scene_idx,
                "clip_index": clip_idx,
                "old_seconds": actual,
                "new_seconds": expected,
                "source": source,
            })

    return repaired


# ============================================================================
# Top-level entry point
# ============================================================================


def _flatten(result: dict) -> list[dict]:
    """Flatten all clips across all scenes in a storyboard result into a single list."""
    return [
        clip
        for scene in result.get("scenes", [])
        for clip in scene.get("clips", [])
    ]


_VALID_TIERS = ("core", "standard", "filler")


def _clip_tiers_from_scenes(
    result_scenes: list[dict],
    adapted_scenes: list[dict] | None,
) -> list[str]:
    """Build a per-clip sceneTier list aligned with `_flatten(result)` order.

    sceneTier lives on the upstream adapted scene, not the storyboard output.
    Uses the same positional adapted[i] <-> output[i] correlation as
    `build_split_reconciliation`. Iterates output scenes/clips in the exact
    order `_flatten` does, so the returned list lines up index-for-index with
    the flattened clip list. Scenes without a resolvable tier default to
    "standard" (i.e. counted toward the distribution, never excluded).
    """
    adapted = adapted_scenes or []
    tiers: list[str] = []
    for i, scene in enumerate(result_scenes):
        tier = "standard"
        if i < len(adapted):
            raw = adapted[i].get("sceneTier") or adapted[i].get("scene_tier")
            if raw in _VALID_TIERS:
                tier = raw
        for _ in scene.get("clips", []) or []:
            tiers.append(tier)
    return tiers


def build_storyboard_qa_report(
    job_id: str,
    result: dict,
    exact_clip_count: int | None,
    character_appearances: dict[str, str] | None = None,
    adapted_scenes: list[dict] | None = None,
    is_trailer_mode: bool = False,
    selected_trailer_script: str | None = None,
    source_text: str | None = None,
    repaired: list[dict] | None = None,
    series_guide: dict | None = None,
) -> dict:
    """Run all QA evaluators over a completed storyboard result and assemble the report.

    Returns a plain dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    `is_trailer_mode`/`selected_trailer_script`/`source_text` drive the Mode-B
    (WebnovelTrailerStoryboardGenerator) checks (#661); they no-op (not_applicable)
    outside trailer mode. `repaired` carries any records produced by
    `repair_clip_durations` so the report surfaces which clips were auto-fixed.
    """
    scenes = result.get("scenes", []) or []
    clips = _flatten(result)
    clip_tiers = _clip_tiers_from_scenes(scenes, adapted_scenes)
    trailer_lines = parse_trailer_script_lines(selected_trailer_script) if is_trailer_mode else []

    items = [
        evaluate_camera_qa(clips, clip_tiers=clip_tiers),
        evaluate_background_continuity_qa(clips),
        evaluate_clip_count_qa(clips, exact_clip_count, scenes, adapted_scenes=adapted_scenes),
        evaluate_bare_emotion_qa(clips),
        evaluate_prohibited_and_vfx_qa(clips),
        evaluate_series_prohibitions_qa(clips, series_guide),
        evaluate_prompt_integrity_qa(clips, character_appearances=character_appearances),
        evaluate_camera_purpose_qa(clips, result_scenes=result.get("scenes")),
        evaluate_clip_duration_qa(scenes, adapted_scenes=adapted_scenes),
        evaluate_trailer_dialogue_verbatim_qa(trailer_lines, source_text or "", is_trailer_mode),
        evaluate_trailer_monologue_scene_free_qa(trailer_lines, is_trailer_mode),
        evaluate_trailer_no_repetition_qa(trailer_lines, is_trailer_mode),
        evaluate_trailer_silent_screens_qa(trailer_lines, is_trailer_mode),
    ]

    overall_pass = all(item.status in ("pass", "not_applicable") for item in items)

    report = StoryboardQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
        repaired=repaired or [],
    )

    return dataclasses.asdict(report)
