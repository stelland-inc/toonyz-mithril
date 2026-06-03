import { z } from 'zod';
import { AIOutputError } from '@/lib/ai/errors';

// Validates the raw AI JSON shape returned by Gemini before any transformation.
// Shape: { cliffhangerSentences: string[], partAnalysis: [{ cliffhangers: [{ sentence, reason }] }] }

const CliffhangerSchema = z.object({
  sentence: z.string().min(1),
  reason: z.string().min(1),
});

const PartAnalysisSchema = z.object({
  cliffhangers: z.array(CliffhangerSchema),
});

const StorySplitterOutputSchema = z.object({
  cliffhangerSentences: z.array(z.string()),
  partAnalysis: z.array(PartAnalysisSchema).min(1),
});

export type StorySplitterOutput = z.infer<typeof StorySplitterOutputSchema>;

export function validateStorySplitterOutput(raw: unknown): asserts raw is StorySplitterOutput {
  const result = StorySplitterOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'storySplitter',
      `Invalid story splitter output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}
