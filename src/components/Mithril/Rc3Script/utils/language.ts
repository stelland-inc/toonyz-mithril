import type { Rc3ProviderTextCheck } from '../../services/firestore/types';
import type { Rc3SheetRow } from './sheets';

/**
 * Hangul share of text bound for a provider (#1010 D5), the page-side twin of the backend's
 * `app/core/rc3_language.py`. Same rule: Hangul letters over all letters, after quoted spans and
 * known names are removed; `flagged` means more than 5%. Warn-only.
 *
 * The backend records this for frames and clips when it sends them. A sheet draw has no handler
 * of ours that sees the final text (the Prop Designer job does), so the page measures the prompt
 * the next draw would send instead, before it is sent.
 */

export const FLAG_SHARE = 0.05;

const QUOTED = /"[^"]*"|“[^”]*”|「[^」]*」|『[^』]*』/g;
const HANGUL = /[ᄀ-ᇿ㄰-㆏ꥠ-꥿가-힣ힰ-퟿]/;
const LETTER = /\p{L}/u;

function stripAllowed(text: string, exclude: string[]): string {
  let out = text.replace(QUOTED, ' ');
  // Longest first, so a short name does not eat part of a longer one.
  for (const name of [...new Set(exclude.filter(Boolean))].sort((a, b) => b.length - a.length)) {
    out = out.split(name).join(' ');
  }
  return out;
}

export function hangulShare(text: string, exclude: string[] = []): number {
  const letters = [...stripAllowed(text ?? '', exclude)].filter((c) => LETTER.test(c));
  if (letters.length === 0) return 0;
  return letters.filter((c) => HANGUL.test(c)).length / letters.length;
}

export function providerTextCheck(text: string, names: string[] = []): Rc3ProviderTextCheck {
  const share = hangulShare(text, names);
  return { hangulShare: Math.round(share * 10000) / 10000, flagged: share > FLAG_SHARE };
}

/**
 * The check for the prompt the next sheet draw sends: the stored edit when the PD made one, else
 * the default built from the current description. Names (the row label) are not counted.
 */
export function sheetPromptCheck(
  row: Rc3SheetRow,
  defaultPrompt: (row: Rc3SheetRow) => string
): Rc3ProviderTextCheck | undefined {
  if (!row.docId) return undefined; // no entry yet: nothing can be drawn
  const edited = Boolean(row.promptBasis && row.prompt);
  const sent = edited ? (row.prompt ?? '') : defaultPrompt(row);
  if (!sent.trim()) return undefined;
  return providerTextCheck(sent, [row.label, row.id]);
}
