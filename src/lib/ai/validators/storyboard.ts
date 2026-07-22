import { z } from 'zod';
import { AIOutputError } from '@/lib/ai/errors';

const ClipSchema = z.object({
  story: z.string().min(1),
  imagePrompt: z.string().min(1),
  imagePromptA: z.string().min(1),
  imagePromptB: z.string().min(1),
  imagePromptC: z.string().min(1),
  imagePromptD: z.string().min(1),
  // May be empty string when no dialogue/narration/sfx/bgm/character is present
  dialogue: z.string(),
  dialogueEn: z.string(),
  narration: z.string(),
  narrationEn: z.string(),
  sfx: z.string(),
  sfxEn: z.string(),
  bgm: z.string(),
  bgmEn: z.string(),
  length: z.string().min(1),
  accumulatedTime: z.string().min(1),
  backgroundPrompt: z.string().min(1),
  // May be empty string for extreme close-ups or clips without characters
  backgroundId: z.string(),
  backgroundIdA: z.string(),
  backgroundIdB: z.string(),
  backgroundIdC: z.string(),
  backgroundIdD: z.string(),
  characterInfo: z.string(),
});

const SceneSchema = z.object({
  sceneTitle: z.string().min(1),
  clips: z.array(ClipSchema).min(1),
});

const StoryboardOutputSchema = z.object({
  scenes: z.array(SceneSchema).min(1),
});

export type StoryboardOutput = z.infer<typeof StoryboardOutputSchema>;

export function validateStoryboardOutput(raw: unknown): asserts raw is StoryboardOutput {
  const result = StoryboardOutputSchema.safeParse(raw);
  if (!result.success) {
    const flat = result.error.flatten();
    const fieldErrors: Record<string, string[]> = {};
    for (const [key, msgs] of Object.entries(flat.fieldErrors)) {
      if (Array.isArray(msgs)) fieldErrors[key] = msgs as string[];
    }
    throw new AIOutputError(
      'storyboard',
      `Invalid storyboard output: ${result.error.issues.map((i) => i.message).join('; ')}`,
      JSON.stringify(raw).slice(0, 500),
      fieldErrors
    );
  }
}
