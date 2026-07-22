import type { ScorerResult, EvalKind } from './types';

const STORYBOARD_CLIP_REQUIRED = [
  'story', 'imagePrompt', 'imagePromptA', 'imagePromptB', 'imagePromptC', 'imagePromptD',
  'backgroundId', 'backgroundIdA', 'backgroundIdB', 'backgroundIdC', 'backgroundIdD',
  'length', 'accumulatedTime', 'backgroundPrompt',
] as const;

function isNonEmpty(v: unknown): boolean {
  return typeof v === 'string' && v.trim().length > 0;
}

export function scoreRequiredFields(kind: EvalKind, output: unknown): ScorerResult {
  if (kind === 'image') {
    const img = output as Record<string, unknown>;
    const ok = isNonEmpty(img?.imageBase64);
    return {
      score: ok ? 1 : 0,
      breakdown: { imageBase64Present: ok },
      notes: ok ? [] : ['imageBase64 is missing or empty'],
    };
  }

  const sb = output as { scenes?: { clips?: Record<string, unknown>[] }[] };
  const clips = (sb?.scenes ?? []).flatMap(s => s?.clips ?? []);
  if (clips.length === 0) {
    return { score: 0, breakdown: { clipCount: 0, missingFields: [] }, notes: ['No clips found'] };
  }

  let totalChecks = 0;
  let passed = 0;
  const missingFields: string[] = [];

  for (const clip of clips) {
    for (const field of STORYBOARD_CLIP_REQUIRED) {
      totalChecks++;
      if (isNonEmpty((clip as Record<string, unknown>)[field])) {
        passed++;
      } else {
        missingFields.push(field);
      }
    }
  }

  const unique = [...new Set(missingFields)];
  const score = totalChecks > 0 ? passed / totalChecks : 0;
  return {
    score,
    breakdown: { totalChecks, passed, missingFields: unique },
    notes: unique.map(f => `Required field '${f}' missing or empty in one or more clips`),
  };
}
