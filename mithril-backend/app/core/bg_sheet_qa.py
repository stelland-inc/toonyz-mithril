"""Deterministic rule-check QA harness over BgSheetGenerator 9-angle prompts (#662).

Pure functions/dataclasses, no I/O, no LLM calls — follows the style of
`storyboard_qa.py` / `id_converter_qa.py`. Strictly observability-only:
attaches a non-blocking QA report; must never raise in a way that fails or
gates a bg job. Callers wrap the entry point in a try/except.

**Rule half ONLY** (#662). Deliberately deferred to a separate probe track:
- Perceptual-hash "similarity score" gating between angle images — the
  BG-depth-gate probe (#629) showed the speced anchor-ratio method over-fires
  (71% flag rate), the same failure mode as the pulled grid-retry gate
  (see project_grid_retry_gate memory). Not reintroduced here.
- The AI-judge "is a person/silhouette actually rendered in the image" check
  — semantic, needs calibration, tracked separately from this deterministic
  gate.

The 9-angle prompt text lives client-side (`BgSheetGenerator/index.tsx`
`angleToDetailedPrompt` / `NOVEL_VIEW_CLAUSE`, and the `plan-prompts` Gemini
route that generates the same 9 prompts). This module checks whatever prompt
text the caller has in hand — one angle (a single `BgJobSubmitRequest`) up to
the full 9-angle set (a `BgBatchSubmitRequest`) — degrading checks that need
multiple angles to `not_applicable` when their sibling prompts aren't present.
"""

import dataclasses
import difflib
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Literal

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
class BgSheetQAReport:
    """Top-level QA report attached to a bg sheet's prompt set."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)


# The 9 canonical angle labels in N-1..N-9 order (BgSheetGenerator/index.tsx
# `BACKGROUND_ANGLES`; positionally identical to the storyboard backgroundId
# angle glossary: 1=Front, 2=Worm/Low, 3=Char A, 4=Char B, 5=Rear,
# 6=Bird's Eye, 7=OTS-A, 8=OTS-B, 9=Floor).
CANONICAL_ANGLES: tuple[str, ...] = (
    "Front View", "Worm View", "Character A View", "Character B View",
    "Rear View", "Bird's Eye View", "Over-Shoulder A", "Over-Shoulder B",
    "Floor Close-up",
)

ANGLE_PAIR_N3_N4: tuple[str, str] = ("Character A View", "Character B View")
ANGLE_PAIR_N7_N8: tuple[str, str] = ("Over-Shoulder A", "Over-Shoulder B")


# ============================================================================
# 1. Banned-word linter (person/text/UI-chrome terms)
# ============================================================================

# Single words matched with \b...\b; multi-word phrases matched as substrings.
_BANNED_SINGLE_WORDS: tuple[str, ...] = (
    "people", "person", "human", "man", "woman", "child", "nobles",
    "face", "body", "figure", "silhouette",
    "text", "caption", "captions", "watermark", "watermarks",
    "border", "borders", "letterbox",
)
_BANNED_PHRASES: tuple[str, ...] = ("speech bubble", "speech bubbles")

_BANNED_WORD_PATTERNS: list[tuple[str, re.Pattern]] = [
    (w, re.compile(rf"\b{re.escape(w)}\b", re.IGNORECASE)) for w in _BANNED_SINGLE_WORDS
] + [
    (p, re.compile(re.escape(p), re.IGNORECASE)) for p in _BANNED_PHRASES
]

# The mandated person-exclusion safety clause ("No characters, no people.",
# BgSheetGenerator/index.tsx) is baked into every prompt on purpose — it
# *asserts absence*, so its own banned tokens ("characters", "people") don't
# count as a violation. Strip it before scanning.
_PERSON_EXCLUSION_CLAUSE_RE = re.compile(
    r"no\s+(?:characters?|people|persons?|figures?|silhouettes?|humans?)\.?", re.IGNORECASE
)


def evaluate_banned_words_qa(prompts_by_angle: dict[str, str]) -> QARubricItem:
    """0 occurrences of person/text/UI-chrome terms in any bg prompt.

    The mandated negation clause ("No characters, no people.") is stripped
    before scanning — see `_PERSON_EXCLUSION_CLAUSE_RE`.
    """
    violations: list[dict] = []

    for angle, prompt in prompts_by_angle.items():
        if not prompt:
            continue
        scanned = _PERSON_EXCLUSION_CLAUSE_RE.sub("", prompt)
        for word, pattern in _BANNED_WORD_PATTERNS:
            if pattern.search(scanned):
                violations.append({"angle": angle, "matched_word": word})

    status: QAStatus = "fail" if violations else ("pass" if prompts_by_angle else "not_applicable")
    return QARubricItem(
        item="banned_word_linter",
        label="Banned person/text/UI-chrome word linter (0 occurrences)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=f"{len(violations)} banned-word violation(s) across {len(prompts_by_angle)} prompt(s)",
    )


# ============================================================================
# 2. Novel-view clause presence
# ============================================================================

# Verbatim clause from BgSheetGenerator/index.tsx `NOVEL_VIEW_CLAUSE`, also
# specced as the mandatory verbatim clause in the `plan-prompts` Gemini route.
NOVEL_VIEW_CLAUSE = (
    "Same location seen from a NEW camera position — redraw the scene fully "
    "at this angle/distance. Do NOT reproduce the reference/master frame composition."
)

_NOVEL_VIEW_CLAUSE_NORM = " ".join(NOVEL_VIEW_CLAUSE.split()).lower()


def evaluate_novel_view_clause_qa(prompts_by_angle: dict[str, str]) -> QARubricItem:
    """Every angle prompt must contain the verbatim novel-view-per-angle clause."""
    missing: list[str] = []

    for angle, prompt in prompts_by_angle.items():
        normalized = " ".join((prompt or "").split()).lower()
        if _NOVEL_VIEW_CLAUSE_NORM not in normalized:
            missing.append(angle)

    status: QAStatus = "fail" if missing else ("pass" if prompts_by_angle else "not_applicable")
    return QARubricItem(
        item="novel_view_clause",
        label="Novel-view-per-angle clause present verbatim in every prompt",
        status=status,
        metrics={"missing_angles": missing, "missing_count": len(missing)},
        detail=f"{len(missing)}/{len(prompts_by_angle)} prompt(s) missing the clause",
    )


# ============================================================================
# 3. N-3/N-4 and N-7/N-8 object distinctness
# ============================================================================

# Deterministic proxy — no NLP object-extraction available (rule-only, no
# LLM). Every angle prompt shares the same fixed scaffolding by design (the
# verbatim novel-view clause, the "Distance: ... frame height" band, the
# person-exclusion tail), so a raw whole-string ratio stays high even when the
# assigned object genuinely differs. Strip the known-fixed spans first so the
# ratio measures only the variable (object-bearing) residual text.
_DISTANCE_BAND_RE = re.compile(r"distance:.*?frame height\.?", re.IGNORECASE)

_ANGLE_PAIR_NEAR_DUPLICATE_THRESHOLD = 0.95


def _strip_fixed_boilerplate(prompt: str) -> str:
    text = prompt.replace(NOVEL_VIEW_CLAUSE, "")
    text = _DISTANCE_BAND_RE.sub("", text)
    text = _PERSON_EXCLUSION_CLAUSE_RE.sub("", text)
    return " ".join(text.split())


def evaluate_angle_pair_distinct_qa(
    prompts_by_angle: dict[str, str],
    angle_a: str,
    angle_b: str,
    item_id: str,
    label: str,
) -> QARubricItem:
    """The two prompts for an angle pair (e.g. N-3/N-4) must not be near-duplicates
    once the shared fixed scaffolding is stripped out."""
    prompt_a = prompts_by_angle.get(angle_a)
    prompt_b = prompts_by_angle.get(angle_b)

    if not prompt_a or not prompt_b:
        return QARubricItem(
            item=item_id, label=label, status="not_applicable",
            detail=f"'{angle_a}' and/or '{angle_b}' prompt not supplied",
        )

    residual_a = _strip_fixed_boilerplate(prompt_a)
    residual_b = _strip_fixed_boilerplate(prompt_b)
    ratio = difflib.SequenceMatcher(None, residual_a, residual_b).ratio()
    is_duplicate = ratio >= _ANGLE_PAIR_NEAR_DUPLICATE_THRESHOLD
    status: QAStatus = "fail" if is_duplicate else "pass"

    return QARubricItem(
        item=item_id,
        label=label,
        status=status,
        metrics={"ratio": round(ratio, 3), "threshold": _ANGLE_PAIR_NEAR_DUPLICATE_THRESHOLD},
        detail=(
            f"{angle_a} vs {angle_b} similarity={ratio:.3f} "
            f"({'likely same object' if is_duplicate else 'distinct'})"
        ),
    )


# ============================================================================
# 4. Location glossary number reuse
# ============================================================================


def evaluate_glossary_reuse_qa(
    bg_id: str,
    bg_name: str,
    known_glossary: dict[str, str] | None,
) -> QARubricItem:
    """A location already registered under a bg_id must keep that same bg_id.

    `known_glossary` maps {location_name: bg_id} for backgrounds already
    persisted in the project (excluding the one currently being generated).
    Populating it is the caller's responsibility (a project-scoped Firestore
    read) — when omitted, this check no-ops rather than false-failing on
    missing data.
    """
    if known_glossary is None:
        return QARubricItem(
            item="glossary_number_reuse",
            label="Existing location keeps its previously assigned bg_id",
            status="not_applicable",
            detail="No known_glossary supplied",
        )

    existing_id = known_glossary.get(bg_name)
    if existing_id is None or existing_id == bg_id:
        status: QAStatus = "pass"
        detail = "No conflicting prior assignment" if existing_id is None else "Reused prior bg_id"
    else:
        status = "fail"
        detail = f"'{bg_name}' previously assigned bg_id={existing_id!r}, now generating under {bg_id!r}"

    return QARubricItem(
        item="glossary_number_reuse",
        label="Existing location keeps its previously assigned bg_id",
        status=status,
        metrics={"bg_id": bg_id, "bg_name": bg_name, "existing_id": existing_id},
        detail=detail,
    )


# ============================================================================
# Repair-in-code: append missing novel-view clause + resolve glossary bg_id (#662)
# ============================================================================


def repair_novel_view_clause(prompt: str) -> tuple[str, bool]:
    """Append the verbatim `NOVEL_VIEW_CLAUSE` to an angle prompt that is missing
    it. Returns (possibly-updated prompt, changed?). Idempotent — a prompt that
    already contains the clause is returned unchanged.
    """
    normalized = " ".join((prompt or "").split()).lower()
    if _NOVEL_VIEW_CLAUSE_NORM in normalized:
        return prompt, False
    base = (prompt or "").rstrip()
    new = f"{base} {NOVEL_VIEW_CLAUSE}" if base else NOVEL_VIEW_CLAUSE
    return new, True


def resolve_glossary_bg_id(
    bg_id: str,
    bg_name: str,
    known_glossary: dict[str, str] | None,
) -> tuple[str, bool]:
    """If a location already exists in the glossary under a different bg_id,
    return that existing bg_id (deterministic reuse). Returns (bg_id, changed?).

    `known_glossary` maps {location_name: bg_id} for backgrounds already
    persisted in the project. No glossary / no prior assignment / already
    matching -> returned unchanged.
    """
    if not known_glossary:
        return bg_id, False
    existing = known_glossary.get(bg_name)
    if existing and existing != bg_id:
        return existing, True
    return bg_id, False


# ============================================================================
# Top-level entry point
# ============================================================================


def build_bg_sheet_qa_report(
    job_id: str,
    bg_id: str,
    bg_name: str,
    prompts_by_angle: dict[str, str],
    known_glossary: dict[str, str] | None = None,
    repaired: list[dict] | None = None,
) -> dict:
    """Run all QA evaluators over a bg sheet's available angle prompts.

    `prompts_by_angle` may hold anywhere from 1 (a single-angle submit) to all
    9 (a full batch submit) canonical angle labels — checks requiring a
    sibling angle degrade to `not_applicable` when it's absent. Returns a
    plain dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    """
    items = [
        evaluate_banned_words_qa(prompts_by_angle),
        evaluate_novel_view_clause_qa(prompts_by_angle),
        evaluate_angle_pair_distinct_qa(
            prompts_by_angle, *ANGLE_PAIR_N3_N4,
            item_id="n3_n4_object_distinct",
            label="N-3/N-4 (Character A/B View) assigned objects differ",
        ),
        evaluate_angle_pair_distinct_qa(
            prompts_by_angle, *ANGLE_PAIR_N7_N8,
            item_id="n7_n8_object_distinct",
            label="N-7/N-8 (Over-Shoulder A/B) assigned objects differ",
        ),
        evaluate_glossary_reuse_qa(bg_id, bg_name, known_glossary),
    ]

    overall_pass = all(item.status in ("pass", "not_applicable") for item in items)

    report = BgSheetQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
        repaired=repaired or [],
    )

    return dataclasses.asdict(report)
