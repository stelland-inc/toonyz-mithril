/** #1122: the language an RC3 project's AI-written content is in. */
export type OutputLanguage = 'ko' | 'en';

/** `'en'` only for `'en'`: a missing or unknown value is Korean, as the backend reads it. */
export function projectOutputLanguage(project?: { outputLanguage?: string | null } | null): OutputLanguage {
  return project?.outputLanguage === 'en' ? 'en' : 'ko';
}

const SAMPLE_CHARS = 20_000;
const LATIN_SHARE = 0.9;

/** True when at least 90% of the letters at the start of `text` are Latin (spec D12). No model call. */
export function readsAsEnglish(text: string): boolean {
  const letters = text.slice(0, SAMPLE_CHARS).match(/\p{L}/gu);
  if (!letters) return false;
  const latin = letters.filter((letter) => /\p{Script=Latin}/u.test(letter)).length;
  return latin / letters.length >= LATIN_SHARE;
}
