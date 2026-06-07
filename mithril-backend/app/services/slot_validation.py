"""Per-slot template adherence validation.

After template-driven storyboard generation produces one shot per slot, each shot
is re-classified and checked against its slot contract:

- **MG match** — the shot realizes the slot's prescribed ``mg_id``.
- **Hook match** — the shot realizes the slot's prescribed ``hook_id`` (hook-bearing slots only).
- **Strength floor** — estimated ``hook_strength`` clears ``slot.target_hook_strength``.

A failed slot is regenerated in isolation by the handler (this module only scores
a single attempt). Validation is best-effort: classification falls back to neutral
values on any provider error, so it never blocks job completion.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.models.job import TemplateSlot

logger = logging.getLogger(__name__)


@dataclass
class SlotAdherenceResult:
    """Outcome of validating one generated shot against its slot contract."""

    order: int
    structure_slot: str
    expected_mg_id: str
    expected_hook_id: str
    target_hook_strength: int
    observed_mg_id: str
    observed_hook_id: str
    observed_hook_strength: int
    mg_match: bool
    hook_match: bool
    strength_ok: bool
    passed: bool
    score: float
    attempts: int = 1
    inconclusive: bool = False

    def to_dict(self) -> dict:
        return {
            "order": self.order,
            "structureSlot": self.structure_slot,
            "expectedMgId": self.expected_mg_id,
            "expectedHookId": self.expected_hook_id,
            "targetHookStrength": self.target_hook_strength,
            "observedMgId": self.observed_mg_id,
            "observedHookId": self.observed_hook_id,
            "observedHookStrength": self.observed_hook_strength,
            "mgMatch": self.mg_match,
            "hookMatch": self.hook_match,
            "strengthOk": self.strength_ok,
            "passed": self.passed,
            "score": round(self.score, 3),
            "attempts": self.attempts,
            "inconclusive": self.inconclusive,
        }


def _clip_signals(clip: dict) -> tuple[str, str, str]:
    """Derive (scene_summary, key_line, transition_note) signals from a generated clip."""
    scene_summary = " | ".join(
        v for v in (
            str(clip.get("story", "")).strip(),
            str(clip.get("attentionMood", "")).strip(),
            str(clip.get("attentionExpression", "")).strip(),
        ) if v
    )
    key_line = str(clip.get("dialogue", "")).strip() or str(clip.get("narration", "")).strip()
    transition_note = str(clip.get("attentionAction", "")).strip()
    return scene_summary, key_line, transition_note


def evaluate_slot(clip: dict, slot: "TemplateSlot", api_key: str) -> SlotAdherenceResult:
    """Re-classify ``clip`` and score it against ``slot``'s prescribed contract.

    Runs synchronously (Gemini flash call via ``classify_shot``); call from a worker
    thread (``anyio.to_thread.run_sync``) inside the async handler.
    """
    # Imported lazily so this module is importable without the ChromaDB/examples chain.
    from app.services.examples import classify_shot

    scene_summary, key_line, transition_note = _clip_signals(clip)

    labels = classify_shot(
        scene_summary=scene_summary,
        key_line=key_line,
        transition_note=transition_note,
        structure_slot=slot.structure_slot,
        api_key=api_key,
    )

    observed_mg_id = labels.get("mg_id", "")
    observed_hook_id = labels.get("hook_id", "")
    observed_hook_strength = int(labels.get("hook_strength", 0) or 0)

    # A successful classify_shot always picks taxonomy keys, so both ids empty
    # reliably signals a classifier failure (e.g. transient provider error) rather
    # than a genuine classification. See issue #197.
    classifier_failed = not observed_mg_id and not observed_hook_id

    hook_bearing = slot.target_hook_strength > 0
    mg_match = bool(observed_mg_id) and observed_mg_id == slot.mg_id
    hook_match = (not hook_bearing) or (bool(observed_hook_id) and observed_hook_id == slot.hook_id)
    strength_ok = observed_hook_strength >= slot.target_hook_strength

    # Soft score for best-attempt selection: MG and hook are binary; strength is graded
    # by how close it gets to the floor (capped at 1.0).
    strength_component = 1.0 if slot.target_hook_strength <= 0 else min(
        1.0, observed_hook_strength / slot.target_hook_strength
    )

    if classifier_failed:
        # Validation is inconclusive: the clip may be fine and only the classifier
        # crashed. Accept it without penalty so the handler does not regenerate.
        logger.warning(
            "[SLOT-VALIDATION] Classifier returned empty result for slot %s (order=%d) "
            "— treating validation as inconclusive and accepting clip without regeneration",
            slot.structure_slot,
            slot.order,
        )
        passed = True
        score = 1.0
    else:
        passed = mg_match and hook_match and strength_ok
        score = (float(mg_match) + float(hook_match) + strength_component) / 3.0

    return SlotAdherenceResult(
        order=slot.order,
        structure_slot=slot.structure_slot,
        expected_mg_id=slot.mg_id,
        expected_hook_id=slot.hook_id,
        target_hook_strength=slot.target_hook_strength,
        observed_mg_id=observed_mg_id,
        observed_hook_id=observed_hook_id,
        observed_hook_strength=observed_hook_strength,
        mg_match=mg_match,
        hook_match=hook_match,
        strength_ok=strength_ok,
        passed=passed,
        score=score,
        inconclusive=classifier_failed,
    )
