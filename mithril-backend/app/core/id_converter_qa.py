"""Deterministic rule-check QA harness over IdConverter glossary output (issue #658).

Pure functions/dataclasses, no I/O, no LLM calls — follows the style of
`storyboard_qa.py`. Strictly observability-only: attaches a non-blocking QA
report to a completed glossary job. Must never raise in a way that fails or
gates the job; the caller (`app/workers/handlers/id_converter_generation.py`)
wraps the entry point in a try/except and sets `qa_report=None` on any
failure.

Out of scope: the "variant matches one of the 5 life-stage/outfit/body/
rebirth/status reasons" check is an AI-judge, tracked separately.
"""

import dataclasses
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
class IdConverterQAReport:
    """Top-level QA report attached to a completed glossary job."""

    job_id: str
    generated_at: str
    overall_pass: bool
    items: list[QARubricItem] = field(default_factory=list)
    repaired: list[dict] = field(default_factory=list)


# ============================================================================
# 1. Tag prefix convention
# ============================================================================

_TYPE_PREFIX: dict[str, str] = {
    "CHARACTER": "C_",
    "ITEM": "I_",
    "LOCATION": "L_",
}


def evaluate_tag_prefix_qa(glossary: list[dict]) -> QARubricItem:
    """Every variant id must carry the prefix matching its entity type."""
    violations: list[dict] = []

    for entity_index, entity in enumerate(glossary):
        entity_type = entity.get("type")
        expected_prefix = _TYPE_PREFIX.get(entity_type)
        for variant_index, variant in enumerate(entity.get("variants") or []):
            variant_id = str(variant.get("id") or "")
            if expected_prefix is None or not variant_id.startswith(expected_prefix):
                violations.append({
                    "entity_index": entity_index,
                    "entity_name": entity.get("name"),
                    "entity_type": entity_type,
                    "variant_index": variant_index,
                    "variant_id": variant_id,
                    "expected_prefix": expected_prefix,
                })

    status: QAStatus = "fail" if violations else "pass"
    detail = f"{len(violations)} tag-prefix violation(s) found"

    return QARubricItem(
        item="tag_prefix_convention",
        label="Tag prefix convention (C_/I_/L_ matches entity type)",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=detail,
    )


# ============================================================================
# 2. Exactly one protagonist
# ============================================================================


def evaluate_protagonist_qa(glossary: list[dict]) -> QARubricItem:
    """Exactly one entity with isProtagonist=true (fail if 0 or >1)."""
    protagonists = [
        entity.get("name")
        for entity in glossary
        if entity.get("isProtagonist") is True
    ]
    count = len(protagonists)
    status: QAStatus = "pass" if count == 1 else "fail"
    detail = f"{count} entity(ies) with isProtagonist=true (expected exactly 1)"

    return QARubricItem(
        item="single_protagonist",
        label="Exactly one entity flagged isProtagonist=true",
        status=status,
        metrics={"protagonist_count": count, "protagonist_names": protagonists},
        detail=detail,
    )


# ============================================================================
# 3. No tag token inside dialogue
# ============================================================================

_QUOTED_SPAN_RE = re.compile(r'"([^"]*)"')
_TAG_TOKEN_RE = re.compile(r'\b(?:C_|I_|L_)[A-Z0-9_]*\b')


def evaluate_dialogue_tag_leak_qa(source_text: str) -> QARubricItem:
    """No C_*/I_*/L_* tag token may appear inside a quoted dialogue span."""
    violations: list[dict] = []

    if source_text:
        for match in _QUOTED_SPAN_RE.finditer(source_text):
            quoted = match.group(1)
            for tag_match in _TAG_TOKEN_RE.finditer(quoted):
                violations.append({
                    "quoted_span": quoted[:120],
                    "matched_tag": tag_match.group(0),
                    "span_start": match.start(),
                })

    status: QAStatus = "fail" if violations else "pass"
    detail = f"{len(violations)} tag-in-dialogue violation(s) found"

    return QARubricItem(
        item="dialogue_tag_leak",
        label="No entity tag tokens leaked into quoted dialogue",
        status=status,
        metrics={"violations": violations, "violation_count": len(violations)},
        detail=detail,
    )


# ============================================================================
# Repair-in-code: safe deterministic tag-prefix fix (#658)
# ============================================================================

_KNOWN_PREFIXES: tuple[str, ...] = tuple(_TYPE_PREFIX.values())


def repair_tag_prefixes(glossary: list[dict]) -> list[dict]:
    """Prepend the correct C_/I_/L_ prefix to variant ids whose entity type is
    known but whose id carries no recognized prefix. Mutates `glossary` in place
    and returns the list of repair records (also used to populate `repaired[]`).

    Only unambiguous cases are touched:
      - entity `type` maps to a known prefix, and
      - the variant id does not already start with ANY known prefix.

    A variant id bearing a *wrong* recognized prefix (e.g. `C_` on an ITEM) is a
    genuine conflict, not a missing prefix — left untouched for reroll (#664).
    """
    repaired: list[dict] = []

    for entity_index, entity in enumerate(glossary):
        expected_prefix = _TYPE_PREFIX.get(entity.get("type"))
        if expected_prefix is None:
            continue
        for variant_index, variant in enumerate(entity.get("variants") or []):
            variant_id = str(variant.get("id") or "")
            if not variant_id or variant_id.startswith(expected_prefix):
                continue
            if variant_id.startswith(_KNOWN_PREFIXES):
                # wrong-but-recognized prefix -> conflict, leave for reroll
                continue
            new_id = expected_prefix + variant_id
            variant["id"] = new_id
            repaired.append({
                "entity_index": entity_index,
                "entity_name": entity.get("name"),
                "entity_type": entity.get("type"),
                "variant_index": variant_index,
                "old_id": variant_id,
                "new_id": new_id,
            })

    return repaired


# ============================================================================
# Top-level entry point
# ============================================================================


def build_id_converter_qa_report(
    job_id: str,
    glossary: list[dict],
    source_text: str = "",
    repaired: list[dict] | None = None,
) -> dict:
    """Run all QA evaluators over a completed glossary result and assemble the report.

    `repaired` carries any records produced by `repair_tag_prefixes` so the
    report surfaces which tags were auto-fixed pre-generation. Returns a plain
    dict (JSON/Firestore-serializable) via `dataclasses.asdict`.
    """
    items = [
        evaluate_tag_prefix_qa(glossary),
        evaluate_protagonist_qa(glossary),
        evaluate_dialogue_tag_leak_qa(source_text),
    ]

    overall_pass = all(item.status in ("pass", "not_applicable") for item in items)

    report = IdConverterQAReport(
        job_id=job_id,
        generated_at=datetime.now(timezone.utc).isoformat(),
        overall_pass=overall_pass,
        items=items,
        repaired=repaired or [],
    )

    return dataclasses.asdict(report)
