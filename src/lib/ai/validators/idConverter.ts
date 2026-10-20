import { z } from 'zod';
import { AIOutputError } from '@/lib/ai/errors';

// -----------------------------------------------------------------------
// analyze-entity output
// -----------------------------------------------------------------------

const VariantSchema = z.object({
  id: z.string().min(1),
  description: z.string().min(1),
  tags: z.array(z.string()).optional().default([]),
  ageCategory: z.string().optional(),
  gender: z.enum(['female', 'male', 'unknown']).optional(),
  genderEvidence: z.string().optional(),
});

const EntitySchema = z.object({
  name: z.string().min(1),
  type: z.enum(['CHARACTER', 'ITEM', 'LOCATION']),
  role: z.enum(['main', 'supporting', 'extra']),
  variants: z.array(VariantSchema).min(1),
});

const AnalyzeEntityOutputSchema = z.object({
  entity: EntitySchema.nullable(),
});

export type AnalyzeEntityOutput = z.infer<typeof AnalyzeEntityOutputSchema>;

export function validateAnalyzeEntityOutput(raw: unknown): asserts raw is AnalyzeEntityOutput {
  const result = AnalyzeEntityOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'idConverter.analyzeEntity',
      `Invalid analyze-entity output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}

// -----------------------------------------------------------------------
// analyze-glossary output
// -----------------------------------------------------------------------

const AnalyzeGlossaryOutputSchema = z.object({
  entities: z.array(EntitySchema),
});

export type AnalyzeGlossaryOutput = z.infer<typeof AnalyzeGlossaryOutputSchema>;

export function validateAnalyzeGlossaryOutput(raw: unknown): asserts raw is AnalyzeGlossaryOutput {
  const result = AnalyzeGlossaryOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'idConverter.analyzeGlossary',
      `Invalid analyze-glossary output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}

// -----------------------------------------------------------------------
// convert-chunk output
// -----------------------------------------------------------------------

const ConvertChunkOutputSchema = z.object({
  translatedText: z.string().min(1),
});

export type ConvertChunkOutput = z.infer<typeof ConvertChunkOutputSchema>;

export function validateConvertChunkOutput(raw: unknown): asserts raw is ConvertChunkOutput {
  const result = ConvertChunkOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'idConverter.convertChunk',
      `Invalid convert-chunk output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}
