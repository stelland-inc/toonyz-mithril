import type { ScorerResult } from './types';

const MIN_BASE64_LENGTH = 200;
const VALID_BASE64 = /^[A-Za-z0-9+/=\s]+$/;
const DATA_URL_PREFIX = /^data:[^;]+;base64,/;

export function scoreImageOutput(output: unknown): ScorerResult {
  const img = output as Record<string, unknown>;
  const raw = img?.imageBase64;

  if (typeof raw !== 'string' || raw.trim().length === 0) {
    return { score: 0, breakdown: { hasBase64: false, length: 0 }, notes: ['imageBase64 is missing or empty'] };
  }

  const stripped = raw.replace(DATA_URL_PREFIX, '');
  const isValidChars = VALID_BASE64.test(stripped);
  const length = stripped.replace(/\s/g, '').length;
  const isLongEnough = length >= MIN_BASE64_LENGTH;

  // Too-short is a hard fail regardless of char validity — real images are always much larger.
  const notes: string[] = [];
  let score = 1;
  if (!isLongEnough) {
    score = 0;
    notes.push(`imageBase64 too short (${length} chars, min ${MIN_BASE64_LENGTH}) — likely blank or placeholder`);
  } else if (!isValidChars) {
    score = 0.5;
    notes.push('imageBase64 contains invalid characters');
  }

  return { score, breakdown: { hasBase64: true, length, isValidChars, isLongEnough }, notes };
}
