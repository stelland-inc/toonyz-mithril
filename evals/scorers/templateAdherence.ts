import type { ScorerResult } from './types';

interface SlotAdherence {
  order?: number;
  structureSlot?: string;
  passed?: boolean;
  mgMatch?: boolean;
  hookMatch?: boolean;
  strengthOk?: boolean;
  score?: number;
}

/**
 * Scores per-slot template adherence emitted by the template-driven storyboard handler
 * (`result.templateAdherence`). Each entry records whether a generated shot realized its
 * slot's prescribed MG / hook type and cleared the target hook strength.
 *
 * Free-form (non-template) outputs have no `templateAdherence` field — they score a neutral
 * 1 with a note, so this scorer never penalizes golden samples that aren't template-driven.
 */
export function scoreTemplateAdherence(output: unknown): ScorerResult {
  const sb = output as { templateAdherence?: SlotAdherence[] };
  const slots = sb?.templateAdherence;

  if (!Array.isArray(slots) || slots.length === 0) {
    return {
      score: 1,
      breakdown: { applicable: false, slotCount: 0 },
      notes: ['No templateAdherence (free-form output) — not applicable'],
    };
  }

  const notes: string[] = [];
  let passedCount = 0;
  let mgFailures = 0;
  let hookFailures = 0;
  let strengthFailures = 0;

  for (const slot of slots) {
    if (slot.passed) {
      passedCount++;
      continue;
    }
    const label = slot.structureSlot ?? `#${slot.order ?? '?'}`;
    if (slot.mgMatch === false) mgFailures++;
    if (slot.hookMatch === false) hookFailures++;
    if (slot.strengthOk === false) strengthFailures++;
    notes.push(
      `Slot "${label}" failed (mg=${slot.mgMatch}, hook=${slot.hookMatch}, strength=${slot.strengthOk})`,
    );
  }

  const score = passedCount / slots.length;
  return {
    score,
    breakdown: {
      applicable: true,
      slotCount: slots.length,
      passedCount,
      mgFailures,
      hookFailures,
      strengthFailures,
    },
    notes,
  };
}
