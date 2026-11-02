import type { WebnovelTrailerFrame } from '../types';
import type { VideoPromptSource } from '../../services/firestore/types';

export type VariantKey = 'A' | 'B' | 'C' | 'D';
export type ProviderPromptField = 'soraPrompt' | 'veoPromptOverride' | 'pixaiPrompt' | 'veoPrompt';
export type VariantPromptField = 'videoPromptA' | 'videoPromptB' | 'videoPromptC' | 'videoPromptD';

export function getEffectivePromptField(provider: string): ProviderPromptField {
  if (provider === 'sora') return 'soraPrompt';
  if (provider === 'veo3' || provider === 'veo') return 'veoPromptOverride';
  if (provider === 'pixai') return 'pixaiPrompt';
  return 'veoPrompt';
}

export function getVariantPromptField(variant: VariantKey): VariantPromptField {
  return `videoPrompt${variant}` as VariantPromptField;
}

/** The prompt text for a frame and variant, and which branch produced it (#987). */
export function getEffectivePromptSource(
  frame: WebnovelTrailerFrame,
  provider: string,
  variant: VariantKey,
): { text: string; source: VideoPromptSource } {
  // videoPrompt(A-D) holds a manual edit or a CSV import, and an explicit edit outranks
  // everything: the prompt textarea is controlled by this value, so if DirectionAnalysis
  // won here every keystroke would be reverted on the next render and the field would
  // read as uneditable. Editing seeds this field from the DA text (see beginPromptEdit),
  // so the DA branch below is the source only until the director touches the prompt.
  // Clips built from the storyboard leave these empty (#959), so a later DA run shows.
  const variantPrompt = frame[getVariantPromptField(variant)]?.trim();
  if (variantPrompt) {
    const origin = frame[`videoPromptOrigin${variant}` as const];
    return {
      text: variantPrompt,
      source: {
        kind: origin ?? 'override_unknown',
        translatedFromKo: !!frame.promptSourceKo?.[getVariantPromptField(variant)],
      },
    };
  }
  // DirectionAnalysis authors the final motion-rich Seedance prompt; untouched clips
  // fall through to here.
  const da = frame.directionAnalysis;
  if (da) {
    // Written by the backend's one assembler (#987). A clip from before it has none and shows empty until Direction Analysis re-runs.
    const text = da.videoPrompts?.[variant] ?? '';
    return {
      text,
      source: {
        kind: 'direction_analysis',
        format: da.videoPrompts?.format,
        daPromptVersion: da.videoPromptVersion ?? null,
        daJobId: da.jobId ?? null,
      },
    };
  }
  const field = getEffectivePromptField(provider);
  if (field !== 'veoPrompt' && frame[field]?.trim()) return { text: frame[field]!, source: { kind: 'provider_field' } };
  return { text: frame.veoPrompt, source: { kind: 'storyboard_fallback' } };
}

export function getEffectivePromptValue(frame: WebnovelTrailerFrame, provider: string, variant: VariantKey): string {
  return getEffectivePromptSource(frame, provider, variant).text;
}
