import type { Rc3ProviderTextCheck } from '../../services/firestore/types';

/**
 * Hangul share of text bound for a provider (#1010 D5), the page-side twin of the backend's
 * `app/core/rc3_language.py`. Same rule: Hangul letters over all letters, after quoted spans and
 * known names are removed; `flagged` means more than 5%. Warn-only.
 *
 * The backend records this for frames and clips when it sends them. Sheets have no flag (#1097): the
 * card no longer shows a prompt, and a check made before the draw can't know the draw translates first.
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
