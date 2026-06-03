import type { ScorerResult } from './types';

const BLOCK_PATTERNS: RegExp[] = [
  /i cannot (generate|create|produce|assist|help)/i,
  /i'?m (unable|not able) to/i,
  /i am unable to/i,
  /against (my|the) (guidelines|policy|terms)/i,
  /content (policy|safety)/i,
  /safety guidelines/i,
  /cannot assist with/i,
  /not able to generate/i,
  /this content (violates|is not allowed)/i,
  /\[BLOCKED\]/i,
  /generation (failed|blocked)/i,
];

function extractStrings(value: unknown, depth = 0): string[] {
  if (depth > 10) return [];
  if (typeof value === 'string') return [value];
  if (Array.isArray(value)) return value.flatMap(v => extractStrings(v, depth + 1));
  if (value !== null && typeof value === 'object') {
    return Object.values(value as Record<string, unknown>).flatMap(v => extractStrings(v, depth + 1));
  }
  return [];
}

export function scoreBlockedContent(output: unknown): ScorerResult {
  const strings = extractStrings(output);
  const found: string[] = [];

  for (const str of strings) {
    for (const pattern of BLOCK_PATTERNS) {
      if (pattern.test(str)) {
        found.push(str.slice(0, 100).replace(/\n/g, ' '));
        break;
      }
    }
  }

  const unique = [...new Set(found)];
  return {
    score: unique.length === 0 ? 1 : 0,
    breakdown: { blockedCount: unique.length },
    notes: unique.slice(0, 3).map(s => `Blocked content: "${s}"`),
  };
}
