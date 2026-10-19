import type { WebnovelTrailerFrame } from '../types';
import { assembleSeedanceVariantPrompt } from '../../VideoGenerator/utils/assembleSeedancePrompt';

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

export function getEffectivePromptValue(frame: WebnovelTrailerFrame, provider: string, variant: VariantKey): string {
  // videoPrompt(A-D) holds a manual edit or a CSV import, and an explicit edit outranks
  // everything: the prompt textarea is controlled by this value, so if DirectionAnalysis
  // won here every keystroke would be reverted on the next render and the field would
  // read as uneditable. Editing seeds this field from the DA text (see beginPromptEdit),
  // so the DA branch below is the source only until the director touches the prompt.
  // Clips built from the storyboard leave these empty (#959), so a later DA run shows.
  const variantPrompt = frame[getVariantPromptField(variant)]?.trim();
  if (variantPrompt) return variantPrompt;
  // DirectionAnalysis authors the final motion-rich Seedance prompt; untouched clips
  // fall through to here.
  if (frame.directionAnalysis) {
    return assembleSeedanceVariantPrompt(frame.directionAnalysis, variant);
  }
  const field = getEffectivePromptField(provider);
  if (field !== 'veoPrompt' && frame[field]?.trim()) return frame[field]!;
  return frame.veoPrompt;
}
