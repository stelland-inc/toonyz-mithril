import { z } from 'zod';
import { AIOutputError } from '@/lib/ai/errors';

const CharacterSheetOutputSchema = z.object({
  imageBase64: z.string().min(1),
});

export type CharacterSheetOutput = z.infer<typeof CharacterSheetOutputSchema>;

export function validateCharacterSheetOutput(raw: unknown): asserts raw is CharacterSheetOutput {
  const result = CharacterSheetOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'characterSheet',
      `Invalid character sheet output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}
