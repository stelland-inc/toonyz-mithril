"""Deterministic rule-check QA harness over StoryAdaptation output (issue #660).

Pure functions/dataclasses, no I/O, no LLM calls — follows the style of
`storyboard_qa.py`. Strictly observability-only: attaches a non-blocking QA
report to a completed story-adaptation job. Must never raise in a way that
fails or gates the job; the caller
(`app/workers/handlers/story_adaptation_generation.py`) wraps the entry point
in a try/except and sets `qa_report=None` on any failure.

Rule half only — the semantic "did the adaptation break the story" dual-model
judge is a separate, cost-gated track and is explicitly out of scope here.

Reuses (does not reimplement):
- `app.core.clip_duration.SEEDANCE_DURATIONS`
- `app.core.camera_choreography.evaluate_camera_distribution`
- `app.prompts.story_adaptation.STORY_ADAPTATION_SCHEMA` enum vocabularies
  (adaptationAction, sceneTier)
"""

import dataclasses
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

from app.core.camera_choreography import CORE_TIER, evaluate_camera_distribution
from app.core.clip_duration import SEEDANCE_DURATIONS, snap_to_grid
from app.prompts.story_adaptation import STORY_ADAPTATION_SCHEMA

# `warn` is "flag it, do not block on it" (#830, the separable half). It exists so a
# new evaluator can follow the house pattern -- warn-only first, promote to blocking
# once its threshold is calibrated on real jobs -- which `pass`/`fail` alone cannot
# express: `fail` flips `overall_pass` for the whole job on day one, and `pass` says
# nothing. `episode_splitting.py:36` widened its own copy of this alias first, for the
# same reason; this matches it.
#
# **`QAStatus` is per-module, not shared.** Seven `app/core/*_qa.py` modules each
# declare their own alias and their own `QARubricItem`, and nothing imports across
# them, so widening here changes nothing outside this file. #830 describes this as
# "the one breaking-shaped change in the slice" -- that was written from the type's
# name rather than its imports. Widen the others when they have a warn to emit, not
# preemptively.
QAStatus = Literal["pass", "warn", "fail", "not_applicable"]


@dataclass
class QARubricItem:
    """A single QA rubric evaluation result."""

    item: str
    label: str
    status: QAStatus
    metrics: dict = field(default_factory=dict)
    detail: str = ""


@dataclass
class StoryAdaptationQAReport:
    """Top-level QA report attached to a completed story-adaptation job."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)


_SCENE_PROPS = STORY_ADAPTATION_SCHEMA["properties"]["adapted_scenes"]["items"]["properties"]
VALID_ADAPTATION_ACTIONS: tuple[str, ...] = tuple(_SCENE_PROPS["adaptation_action"]["enum"])
# `sceneTier` is model-tagged standard/filler; `core` is a deterministic
# post-hoc classification (see _derive_scene_tier), never model-authored, but
# a legitimate value on the persisted scene.
VALID_SCENE_TIERS: tuple[str, ...] = (*_SCENE_PROPS["scene_tier"]["enum"], CORE_TIER)

# 1, not the prompt's 2: on short targets the clip budget overrides 2-8 (a 30s video fits
# at most 6 clips), and the #943 opening hook is exactly one clip by design. Zero is the bug.
_MIN_CLIPS_PER_SCENE = 1
_MAX_CLIPS_PER_SCENE = 8


def _clips_of(scene: dict) -> list[dict]:
    """Defensive clip-list accessor: never raises on malformed `scene["clips"]`
    (non-list, or a list containing non-dict entries)."""
    raw = scene.get("clips") if isinstance(scene, dict) else None
    if not isinstance(raw, list):
        return []
    return [c for c in raw if isinstance(c, dict)]


# ============================================================================
# 1. adaptationAction vocabulary
# ============================================================================


def evaluate_adaptation_action_qa(scenes: list[dict]) -> QARubricItem:
    """adaptationAction must be one of the canonical enum values."""
    violations: list[dict] = []
    for scene_index, scene in enumerate(scenes):
        action = scene.get("adaptationAction")
        if action not in VALID_ADAPTATION_ACTIONS:
            violations.append({"scene_index": scene_index, "adaptationAction": action})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="adaptation_action_vocabulary",
        label=f"adaptationAction in {VALID_ADAPTATION_ACTIONS}",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} invalid adaptationAction value(s) found",
    )


# ============================================================================
# 2. sceneTier vocabulary
# ============================================================================


def evaluate_scene_tier_qa(scenes: list[dict]) -> QARubricItem:
    """sceneTier, when present, must be one of standard/filler/core."""
    violations: list[dict] = []
    for scene_index, scene in enumerate(scenes):
        tier = scene.get("sceneTier")
        if tier is None:
            continue
        if tier not in VALID_SCENE_TIERS:
            violations.append({"scene_index": scene_index, "sceneTier": tier})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="scene_tier_vocabulary",
        label="sceneTier in {standard, filler} where tagged (core auto-classified)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} invalid sceneTier value(s) found",
    )


# ============================================================================
# 3. Clips per scene (1-8)
# ============================================================================


def evaluate_clips_per_scene_qa(scenes: list[dict]) -> QARubricItem:
    """Each scene must have between 1 and 8 clips."""
    violations: list[dict] = []
    for scene_index, scene in enumerate(scenes):
        count = len(_clips_of(scene))
        if not (_MIN_CLIPS_PER_SCENE <= count <= _MAX_CLIPS_PER_SCENE):
            violations.append({"scene_index": scene_index, "clip_count": count})

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="clips_per_scene",
        label=f"Each scene has {_MIN_CLIPS_PER_SCENE}-{_MAX_CLIPS_PER_SCENE} clips",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} scene(s) outside the clip-count range",
    )


# ============================================================================
# 4. Clip duration grid
# ============================================================================


def evaluate_clip_duration_qa(scenes: list[dict]) -> QARubricItem:
    """estimatedDurationSeconds must be on the Seedance grid (already enforced
    by `apply_clip_durations`; this asserts + reports drift)."""
    violations: list[dict] = []
    for scene_index, scene in enumerate(scenes):
        for clip_index, clip in enumerate(_clips_of(scene)):
            duration = clip.get("estimatedDurationSeconds")
            if duration not in SEEDANCE_DURATIONS:
                violations.append({
                    "scene_index": scene_index,
                    "clip_index": clip.get("clipIndex", clip_index),
                    "estimatedDurationSeconds": duration,
                })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="clip_duration_grid",
        label=f"estimatedDurationSeconds in {SEEDANCE_DURATIONS}",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} clip(s) off the Seedance duration grid",
    )


# ============================================================================
# 5. Content-density per length (PROVISIONAL — warn only, never fail)
# ============================================================================

_BEAT_SPLIT_RE = re.compile(r"[.!?;\n]+|,\s*(?:그리고|then)\b", re.IGNORECASE)
# duration -> max beats considered "in budget" (5s=1 beat, 8s=1 beat + short
# transition ~= 2, 10s <=2 beats + transition ~= 3).
_DENSITY_BUDGET: dict[int, int] = {5: 1, 8: 2, 10: 3}


def _count_beats(text: str) -> int:
    if not text or not text.strip():
        return 0
    segments = [s.strip() for s in _BEAT_SPLIT_RE.split(text) if s.strip()]
    return len(segments) or 1


def evaluate_content_density_qa(scenes: list[dict]) -> QARubricItem:
    """PROVISIONAL: flag clips whose clipNarrative beat count exceeds the
    duration's budget. Never fails — status stays pass/not_applicable, flagged
    clips are reported in metrics for human review."""
    flagged: list[dict] = []
    checked = 0

    for scene_index, scene in enumerate(scenes):
        for clip_index, clip in enumerate(_clips_of(scene)):
            narrative = clip.get("clipNarrative") or clip.get("action") or ""
            if not narrative:
                continue
            duration = clip.get("estimatedDurationSeconds")
            budget = _DENSITY_BUDGET.get(duration)
            if budget is None:
                continue
            checked += 1
            beats = _count_beats(narrative)
            if beats > budget:
                flagged.append({
                    "scene_index": scene_index,
                    "clip_index": clip.get("clipIndex", clip_index),
                    "estimatedDurationSeconds": duration,
                    "beat_count": beats,
                    "budget": budget,
                })

    status: QAStatus = "pass" if checked > 0 else "not_applicable"
    return QARubricItem(
        item="content_density",
        label="Content density vs clip length (5s=1 beat, 8s<=2, 10s<=3)",
        status=status,
        metrics={
            "provisional": True,
            "flagged": flagged,
            "flagged_count": len(flagged),
            "checked": checked,
        },
        detail=f"{len(flagged)} clip(s) potentially over-dense (warn-only, provisional)",
    )


# ============================================================================
# 6. Camera technique distribution (reuse camera_choreography)
# ============================================================================


def _flatten_clips_with_tiers(scenes: list[dict]) -> tuple[list[dict], list[str]]:
    clips: list[dict] = []
    tiers: list[str] = []
    for scene in scenes:
        tier = scene.get("sceneTier") or "standard"
        for clip in _clips_of(scene):
            clips.append(clip)
            tiers.append(tier)
    return clips, tiers


def evaluate_camera_technique_distribution_qa(scenes: list[dict]) -> QARubricItem:
    """No single camera technique > 50% of clips. Reuses
    `evaluate_camera_distribution`. StoryAdaptation clips don't carry a
    `cameraTechnique` field as of #655 (moved to storyboard authority) — if
    no clip carries the key at all, this check is not_applicable rather than
    reporting a permanent false failure."""
    clips, tiers = _flatten_clips_with_tiers(scenes)

    if not any("cameraTechnique" in clip for clip in clips):
        return QARubricItem(
            item="camera_technique_balance",
            label="No single camera technique > 50% of clips",
            status="not_applicable",
            metrics={"reason": "no clip carries a cameraTechnique field at this stage"},
            detail="cameraTechnique not produced by StoryAdaptation; check skipped",
        )

    dist = evaluate_camera_distribution(clips, clip_tiers=tiers)
    status: QAStatus = "fail" if dist.exceeds_hard_limit else "pass"
    return QARubricItem(
        item="camera_technique_balance",
        label="No single camera technique > 50% of clips",
        status=status,
        metrics={
            "histogram": dist.histogram,
            "total": dist.total,
            "max_technique": dist.max_technique,
            "max_share": dist.max_share,
            "exceeds_hard_limit": dist.exceeds_hard_limit,
            "invalid_count": dist.invalid_count,
        },
        detail=f"max_technique={dist.max_technique!r} max_share={dist.max_share * 100:.1f}%",
    )


# ============================================================================
# 7. No camera terms in action_script / clip_narrative
# ============================================================================

_CAMERA_TERMS: tuple[str, ...] = (
    "ecu", "cu", "ms", "ls", "ws", "push-in", "push in", "pull-out", "pull out",
    "tracking shot", "tracking", "dutch angle", "handheld", "dolly", "pan",
    "tilt", "zoom", "crane", "steadicam", "gimbal", "close-up", "close up",
    "wide shot", "medium shot", "fixed camera", "camera",
)
# Korean camera vocabulary. Kept in its own tuple because the matching rules
# differ from the English list in two ways:
#
#   1. No word-boundary anchors. Hangul syllables are word characters, so a
#      boundary anchor never fires between two syllables -- and Korean is
#      agglutinative, so these terms almost always arrive suffixed
#      ("클로즈업으로", "카메라가", "트래킹하며"). Plain substring matching is the
#      correct semantics here, not a weaker fallback.
#   2. Compounds only, for any term whose bare form collides with ordinary
#      prose. This rule FAILS a job, so precision outranks recall -- a false
#      positive blocks a legitimate run:
#        * bare "줌" collides with the verb nominalizer -아/어 줌 ("도와줌",
#          "보여줌"), so only 줌인 / 줌 인 / 줌아웃 / 줌 아웃 are listed.
#        * bare "팬" collides with 팬티 / 팬클럽, so only 패닝 / 팬닝.
#        * bare "달리" collides with the verb 달리다 and the adverb 달리
#          ("differently"), so only the spaced shot forms are listed.
#        * bare "컷", "샷" and "숏" sit inside common non-camera words, so only
#          their compounds are listed.
_CAMERA_TERMS_KO: tuple[str, ...] = (
    "클로즈업", "클로즈 업", "익스트림 클로즈업",
    "풀샷", "풀 샷", "풀숏", "풀 숏",
    "미디엄샷", "미디엄 샷", "미디엄숏", "미디엄 숏",
    "와이드샷", "와이드 샷", "와이드숏", "와이드 숏",
    "롱샷", "롱 샷", "롱숏", "롱 숏",
    "바스트샷", "바스트 샷", "투샷", "투 샷",
    "카메라", "화각", "앵글", "로우앵글", "하이앵글", "더치앵글",
    "부감", "앙각", "부감샷", "앙각샷",
    "줌인", "줌 인", "줌아웃", "줌 아웃",
    "패닝", "팬닝", "틸트", "트래킹", "핸드헬드",
    "달리 인", "달리 아웃", "달리 샷", "돌리샷", "돌리 샷",
    "크레인샷", "크레인 샷", "스테디캠", "짐벌",
    "인서트컷", "인서트 컷",
)

_CAMERA_TERM_RE = re.compile(
    r"\b(?:" + "|".join(re.escape(t) for t in _CAMERA_TERMS) + r")\b",
    re.IGNORECASE,
)

# Longest-first so leftmost alternation reports the fuller match ("더치앵글", not
# the "앵글" nested inside it) in the violation record.
_CAMERA_TERM_KO_RE = re.compile(
    "|".join(re.escape(t) for t in sorted(_CAMERA_TERMS_KO, key=len, reverse=True))
)


def _camera_term_matches(text: str) -> list[str]:
    """Every camera-vocabulary term in `text`, English and Korean."""
    return [m.group(0) for m in _CAMERA_TERM_RE.finditer(text)] + [
        m.group(0) for m in _CAMERA_TERM_KO_RE.finditer(text)
    ]


def evaluate_no_camera_terms_qa(scenes: list[dict]) -> QARubricItem:
    """actionScript / clipNarrative must contain 0 camera-vocabulary terms.

    Checks English and Korean vocabulary. Stage 05 writes its narrative fields in
    the source text's language (the 언어 규칙 in `app/prompts/story_adaptation.py`),
    so on a Korean source this rule matches nothing at all unless
    `_CAMERA_TERMS_KO` is checked alongside the English list.
    """
    violations: list[dict] = []

    for scene_index, scene in enumerate(scenes):
        # #704: actionScript is a beat array; joining avoids matching against the
        # Python repr (brackets/quotes) of a bare `str(list)` call.
        raw_action_script = scene.get("actionScript")
        if isinstance(raw_action_script, list):
            action_script = " ".join(b for b in raw_action_script if isinstance(b, str))
        else:
            action_script = str(raw_action_script or "")
        for term in _camera_term_matches(action_script):
            violations.append({
                "scene_index": scene_index, "field": "actionScript", "term": term,
            })
        for clip_index, clip in enumerate(_clips_of(scene)):
            narrative = str(clip.get("clipNarrative") or "")
            for term in _camera_term_matches(narrative):
                violations.append({
                    "scene_index": scene_index,
                    "clip_index": clip.get("clipIndex", clip_index),
                    "field": "clipNarrative",
                    "term": term,
                })

    status: QAStatus = "fail" if violations else "pass"
    return QARubricItem(
        item="no_camera_terms",
        label="action_script / clip_narrative contain 0 camera terms",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} camera-term violation(s) found",
    )


# ============================================================================
# 8. Language match (PROVISIONAL — warn only, never fail)
# ============================================================================

_HANGUL_RE = re.compile(r"[가-힣]")


def _hangul_ratio(text: str) -> float:
    if not text:
        return 0.0
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    hangul = sum(1 for c in letters if _HANGUL_RE.match(c))
    return hangul / len(letters)


def evaluate_language_match_qa(scenes: list[dict]) -> QARubricItem:
    """PROVISIONAL: actionScript/clipNarrative should stay in the same
    language as the clip's source action/dialogue text (not translated).
    Never fails — reports flagged clips for human review."""
    flagged: list[dict] = []
    checked = 0

    for scene_index, scene in enumerate(scenes):
        for clip_index, clip in enumerate(_clips_of(scene)):
            narrative = clip.get("clipNarrative")
            if not narrative:
                continue
            source_text = str(clip.get("action") or "") + " " + str(clip.get("dialogue") or "")
            if not source_text.strip():
                continue
            checked += 1
            source_is_ko = _hangul_ratio(source_text) > 0.1
            narrative_is_ko = _hangul_ratio(narrative) > 0.1
            if source_is_ko != narrative_is_ko:
                flagged.append({
                    "scene_index": scene_index,
                    "clip_index": clip.get("clipIndex", clip_index),
                    "source_is_korean": source_is_ko,
                    "clip_narrative_is_korean": narrative_is_ko,
                })

    status: QAStatus = "pass" if checked > 0 else "not_applicable"
    return QARubricItem(
        item="language_match",
        label="action_script / clip_narrative language matches source (not translated)",
        status=status,
        metrics={
            "provisional": True,
            "flagged": flagged,
            "flagged_count": len(flagged),
            "checked": checked,
        },
        detail=f"{len(flagged)} clip(s) with a possible language mismatch (warn-only, provisional)",
    )


# ============================================================================
# Repair-in-code: snap off-grid clip durations onto the Seedance grid (#660)
# ============================================================================


def repair_clip_durations(scenes: list[dict]) -> list[dict]:
    """Snap numeric off-grid `estimatedDurationSeconds` values onto the Seedance
    grid (5/8/10) via `snap_to_grid` (e.g. 7->8, 11->10). Mutates `scenes` in
    place and returns the list of repair records (also used to populate
    `repaired[]`).

    Only numeric drift is repaired. A missing / non-numeric duration is left
    untouched for reroll (#664) — snapping ``None`` to a default would mask a
    genuine generation failure rather than fix off-grid drift.
    """
    repaired: list[dict] = []

    for scene_index, scene in enumerate(scenes):
        for clip_index, clip in enumerate(_clips_of(scene)):
            duration = clip.get("estimatedDurationSeconds")
            if duration in SEEDANCE_DURATIONS:
                continue
            if isinstance(duration, bool) or not isinstance(duration, (int, float)):
                continue  # missing / non-numeric -> leave for reroll
            snapped = snap_to_grid(duration)
            clip["estimatedDurationSeconds"] = snapped
            repaired.append({
                "scene_index": scene_index,
                "clip_index": clip.get("clipIndex", clip_index),
                "old_duration": duration,
                "new_duration": snapped,
            })

    return repaired


# ============================================================================
# Top-level entry point
# ============================================================================


def build_story_adaptation_qa_report(
    job_id: str,
    adapted_scenes: list[dict],
    repaired: list[dict] | None = None,
) -> dict:
    """Run all QA evaluators over a completed story-adaptation result and
    assemble the report.

    ``adapted_scenes`` is the camelCase persisted scene list (as written to
    `storyAdaptation/data/parts/part_N`). ``repaired`` carries any records
    produced by `repair_clip_durations` so the report surfaces which durations
    were auto-snapped pre-persist.

    Returns a plain dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    """
    scenes = [s for s in (adapted_scenes or []) if isinstance(s, dict)]

    items = [
        evaluate_adaptation_action_qa(scenes),
        evaluate_scene_tier_qa(scenes),
        evaluate_clips_per_scene_qa(scenes),
        evaluate_clip_duration_qa(scenes),
        evaluate_content_density_qa(scenes),
        evaluate_camera_technique_distribution_qa(scenes),
        evaluate_no_camera_terms_qa(scenes),
        evaluate_language_match_qa(scenes),
    ]

    # Allowlist rather than `!= "fail"` (which is what `episode_splitting.py:628`
    # uses): a fifth status added later defaults to blocking and gets noticed, instead
    # of defaulting to passing and going silent.
    overall_pass = all(item.status in ("pass", "warn", "not_applicable") for item in items)

    report = StoryAdaptationQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
        repaired=repaired or [],
    )

    return dataclasses.asdict(report)
