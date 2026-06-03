import { z } from 'zod';
import { AIOutputError } from '@/lib/ai/errors';

const ImageOutputSchema = z.object({
  imageBase64: z.string().min(1, { message: 'imageBase64 must be a non-empty string' }),
});

export type ImageOutput = z.infer<typeof ImageOutputSchema>;

export function validateImageOutput(raw: unknown): asserts raw is ImageOutput {
  const result = ImageOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'image',
      `Invalid image output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}
