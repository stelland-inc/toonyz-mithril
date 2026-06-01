import type { ScorerResult } from './types';

// Detects unreplaced template placeholders in AI-generated output strings
const PLACEHOLDER_PATTERNS: RegExp[] = [
  /\[INSERT [A-Z''\s-]+\]/gi,
  /\[DESCRIBE [A-Z''\s-]+\]/gi,
  /\[WEBNOVEL/gi,
  /\[COLOR SCHEME/gi,
  /\[EXAMPLE[^\]]*\]/gi,
  /\[EXTRACT [A-Z\s]+\]/gi,
  /\[COUNTRY\]/gi,
  /INSERT COUNTRY/gi,
  /\{gender\}|\{genre\}|\{style\}|\{character\}/gi,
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

export function scorePlaceholderLeakage(output: unknown): ScorerResult {
  const strings = extractStrings(output);
  const found: string[] = [];

  for (const str of strings) {
    for (const pattern of PLACEHOLDER_PATTERNS) {
      const matches = str.match(pattern);
      if (matches) found.push(...matches);
    }
  }

  const unique = [...new Set(found)];
  return {
    score: unique.length === 0 ? 1 : 0,
    breakdown: { leakedCount: unique.length, leaked: unique.slice(0, 10) },
    notes: unique.slice(0, 5).map(p => `Unreplaced placeholder: "${p}"`),
  };
}
