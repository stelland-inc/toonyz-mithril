/**
 * #968: checks for a gender the model claims to have read from the source text.
 *
 * TS port of `has_gender_cue` / `check_gender_evidence` in
 * mithril-backend/app/core/character_facts_lint.py — keep the two cue lists in step. Pure,
 * no I/O. A gender is kept only when its quote is verbatim in the text AND the quote itself
 * holds a cue; anything else is a guess with a quote attached, and unknown is a valid answer.
 */

export type SourceGender = 'female' | 'male';

export const MAX_GENDER_EVIDENCE_CHARS = 40;

const HANGUL = '가-힣';
const SUFFIX = '(?:님|은|이|가|을|를|의|에게|도)?';

// 그녀석 ("that guy") is 그 + 녀석, not the pronoun 그녀.
const SHE = /그녀(?!석)/;

const FEMALE_CUE = new RegExp(
  `그녀(?!석)|아가씨|공주|황후|영애|(?<![${HANGUL}])(?:언니|누나)${SUFFIX}(?![${HANGUL}])`,
);

// 그 counts only as a personal pronoun (그는/그가/...), never 그 + noun ("그 사람").
const MALE_CUE = new RegExp(
  `왕자|공자|도련님` +
    `|(?<![${HANGUL}])(?:오빠|형)${SUFFIX}(?![${HANGUL}])` +
    `|(?<![${HANGUL}])그(?:는|가|의|를|에게|도|만|와|로)(?![${HANGUL}])`,
);

// #1122 D7: the English cues of the backend twin, read only in a quote with no Hangul: an English novel has no other.
const SHE_EN = /\b(?:she|her|hers|herself)\b/i;
const FEMALE_CUE_EN = /\b(?:she|her|hers|herself|lady|princess|queen)\b/i;
const FEMALE_TITLE_EN = /\b(?:Ms|Mrs|Miss)\b/;
const MALE_CUE_EN = /\b(?:he|him|his|himself|lord|prince|king)\b/i;
const MALE_TITLE_EN = /\bMr\b/;

/**
 * True when `evidence` itself holds a cue for `gender`. A first-person pronoun (나는) or a
 * neutral job title (검사님, 박사) is not a cue. 그녀 outranks 그: a quote holding 그녀 is
 * never male evidence, and a quote mixing kinship terms of both genders is female evidence
 * only when it holds 그녀.
 */
export function hasGenderCue(evidence: string | null | undefined, gender: string | null | undefined): boolean {
  if (gender !== 'female' && gender !== 'male') return false;
  const quote = (evidence ?? '').trim();
  if (!quote) return false;
  const english = !new RegExp(`[${HANGUL}]`).test(quote);
  const female = english ? FEMALE_CUE_EN.test(quote) || FEMALE_TITLE_EN.test(quote) : FEMALE_CUE.test(quote);
  const male = english ? MALE_CUE_EN.test(quote) || MALE_TITLE_EN.test(quote) : MALE_CUE.test(quote);
  if (gender === 'female') return female && (!male || (english ? SHE_EN : SHE).test(quote));
  return male && !female;
}

const squash = (value: string) => value.replace(/\s+/g, '');

/** True when the quote is non-empty, short enough, and appears in the text (whitespace ignored). */
export function quoteInSource(evidence: string | null | undefined, text: string): boolean {
  const quote = (evidence ?? '').trim();
  if (!quote || quote.length > MAX_GENDER_EVIDENCE_CHARS) return false;
  return squash(text).includes(squash(quote));
}

/**
 * The gender to keep for one analyzed character: `female` / `male` when the claim is backed by
 * a verbatim quote that holds a cue, otherwise `""` (unset).
 */
export function enforceSourceGender(
  gender: unknown,
  evidence: unknown,
  text: string,
): SourceGender | '' {
  if (gender !== 'female' && gender !== 'male') return '';
  const quote = typeof evidence === 'string' ? evidence : '';
  return quoteInSource(quote, text) && hasGenderCue(quote, gender) ? gender : '';
}
