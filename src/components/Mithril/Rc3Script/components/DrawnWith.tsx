'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { GEMINI_IMAGE_PRO_MODEL, SEEDREAM_IMAGE_MODEL } from '@/lib/ai/imageModels';
import { OPENAI_IMAGE_MODEL } from '@/lib/ai/openaiImage';
import { interpolate } from '@/lib/i18n';

/** The picker's names, by the project's choice. */
export const IMAGE_MODEL_NAMES: Record<string, string> = {
  seedream: 'Seedream 4.5',
  nano_banana: 'Nano Banana Pro',
  openai: 'GPT Image 2.6',
};

const NAME_OF_MODEL: Record<string, string> = {
  [SEEDREAM_IMAGE_MODEL]: IMAGE_MODEL_NAMES.seedream,
  [GEMINI_IMAGE_PRO_MODEL]: IMAGE_MODEL_NAMES.nano_banana,
  'gemini-3-pro-image-preview': IMAGE_MODEL_NAMES.nano_banana, // the same model's id on older pictures
  [OPENAI_IMAGE_MODEL]: IMAGE_MODEL_NAMES.openai,
};

/** #1200: which model drew this picture. Nothing for a picture drawn before the model was kept; an unlisted model by its id. */
export function DrawnWith({ model }: { model?: string | null }) {
  const { t } = useLanguage();
  if (!model) return null;
  return (
    <p className="text-xs text-ink-subtle" data-testid="drawn-with">
      {interpolate(t('rc3_drawn_with'), { model: NAME_OF_MODEL[model] ?? model })}
    </p>
  );
}
