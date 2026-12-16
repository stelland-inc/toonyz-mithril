/** #1122: the language an RC3 project's AI-written content is in. */
export type OutputLanguage = 'ko' | 'en';

/** `'en'` only for `'en'`: a missing or unknown value is Korean, as the backend reads it. */
export function projectOutputLanguage(project?: { outputLanguage?: string | null } | null): OutputLanguage {
  return project?.outputLanguage === 'en' ? 'en' : 'ko';
}

const SAMPLE_CHARS = 20_000;
const LATIN_SHARE = 0.9;
const HANGUL_SHARE = 0.5;

/** The share of letters at the start of `text` that match `script`; 0 when it has no letters. */
function letterShare(text: string, script: RegExp): number {
  const letters = text.slice(0, SAMPLE_CHARS).match(/\p{L}/gu);
  if (!letters) return 0;
  return letters.filter((letter) => script.test(letter)).length / letters.length;
}

/** True when at least 90% of the letters at the start of `text` are Latin (#1122 D12). No model call. */
export function readsAsEnglish(text: string): boolean {
  return letterShare(text, /\p{Script=Latin}/u) >= LATIN_SHARE;
}

/** True when more than half of the letters at the start of `text` are Hangul (#1148 D3). */
export function readsAsKorean(text: string): boolean {
  return letterShare(text, /\p{Script=Hangul}/u) > HANGUL_SHARE;
}
