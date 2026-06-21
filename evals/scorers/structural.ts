import type { ScorerResult, EvalKind } from './types';
import { validateStoryboardOutput } from '@/lib/ai/validators/storyboard';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';

export function scoreStructural(kind: EvalKind, output: unknown): ScorerResult {
  try {
    if (kind === 'storyboard') {
      validateStoryboardOutput(output);
    } else {
      validateImageOutput(output);
    }
    return { score: 1, breakdown: { valid: true, errorCount: 0 }, notes: [] };
  } catch (err) {
    if (err instanceof AIOutputError) {
      const fieldErrs = err.fieldErrors ? Object.values(err.fieldErrors).flat() : [];
      const notes = fieldErrs.length > 0 ? fieldErrs : [err.reason];
      return { score: 0, breakdown: { valid: false, errorCount: notes.length }, notes };
    }
    return { score: 0, breakdown: { valid: false, errorCount: 1 }, notes: [String(err)] };
  }
}
