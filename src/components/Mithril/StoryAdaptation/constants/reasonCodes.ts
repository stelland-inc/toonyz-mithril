import type { TranslationKey } from '@/lib/i18n';
import type { ReasonCode } from '../../services/firestore/types';

export interface ReasonCodeOption {
  code: ReasonCode;
  labelKey: TranslationKey;
  /** What the code is for, shown as the option title on hover. */
  hintKey: TranslationKey;
}

/**
 * The eight reason codes from the dataset-workflow doc (#733, section 9).
 *
 * The `code` values are load-bearing for adaptation-pair capture — they are stored on
 * the pair documents and grouped on in `npm run pairs:stats`. Only the labels moved
 * into `public/translations.csv` (#755); the identifiers are unchanged.
 *
 * Treat this list as provisional. Round one of collection is expected to yield a
 * *corrected taxonomy*, not a prompt rule — a code that collects eleven corrections with
 * eleven unrelated sentences is a bucket that needs splitting, not a finding.
 */
export const REASON_CODES: readonly ReasonCodeOption[] = [
  {
    code: 'CUT-01',
    labelKey: 'story_adaptation_reason_cut01',
    hintKey: 'story_adaptation_reason_cut01_hint',
  },
  {
    code: 'HOOK-01',
    labelKey: 'story_adaptation_reason_hook01',
    hintKey: 'story_adaptation_reason_hook01_hint',
  },
  {
    code: 'ORDER-01',
    labelKey: 'story_adaptation_reason_order01',
    hintKey: 'story_adaptation_reason_order01_hint',
  },
  {
    code: 'EMO-01',
    labelKey: 'story_adaptation_reason_emo01',
    hintKey: 'story_adaptation_reason_emo01_hint',
  },
  {
    code: 'CHAR-01',
    labelKey: 'story_adaptation_reason_char01',
    hintKey: 'story_adaptation_reason_char01_hint',
  },
  {
    code: 'SRC-01',
    labelKey: 'story_adaptation_reason_src01',
    hintKey: 'story_adaptation_reason_src01_hint',
  },
  {
    code: 'END-01',
    labelKey: 'story_adaptation_reason_end01',
    hintKey: 'story_adaptation_reason_end01_hint',
  },
  {
    code: 'LEN-01',
    labelKey: 'story_adaptation_reason_len01',
    hintKey: 'story_adaptation_reason_len01_hint',
  },
] as const;

/** Translation key for a reason code's label, or null for an unknown code. */
export function getReasonCodeLabelKey(code: ReasonCode): TranslationKey | null {
  return REASON_CODES.find((entry) => entry.code === code)?.labelKey ?? null;
}
