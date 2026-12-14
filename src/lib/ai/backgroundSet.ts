import { findPersonAssoc } from './personExclusion';

// ---------------------------------------------------------------------------
// Output checks for the background set rewrite (#1121 D5). Pure, no I/O, so the
// route and its tests share them. A text that fails is never drawn from: the
// caller falls back to the literal copy.
// ---------------------------------------------------------------------------

export interface GlossaryEntityLike {
  name?: string;
  type?: string;
  variants?: Array<{ id?: string }>;
}

export interface CharacterNames {
  /** Names with no Hangul, matched case-sensitively as whole words. */
  latin: string[];
  /** Names with Hangul, matched with the particles of PARTICLES. */
  hangul: string[];
  /** Variant IDs, matched case-insensitively as whole words. */
  ids: string[];
}

export type SetFallbackReason = 'invalid' | 'person_word' | 'character_name';

export const SET_EN_MAX_CHARS = 800;

const HANGUL_RE = /[가-힣]/;

/** Particles that may follow a Hangul name, longest first. */
const PARTICLES = ['이랑', '에서', '에게', '한테', '이', '가', '은', '는', '을', '를', '의', '와', '과', '도', '에', '랑'];

const ALNUM_LEFT = '(?<![A-Za-z0-9])';
const ALNUM_RIGHT = '(?![A-Za-z0-9])';
const HANGUL_LEFT = '(?<![\\p{L}\\p{N}])';
const END_OR_BREAK = '(?=$|[\\s\\p{P}])';

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

export function characterNames(glossary: GlossaryEntityLike[] | null | undefined): CharacterNames {
  const names: CharacterNames = { latin: [], hangul: [], ids: [] };
  for (const entity of glossary ?? []) {
    if (entity.type !== 'CHARACTER') continue;
    const name = (entity.name ?? '').trim();
    if (name.length > 1) (HANGUL_RE.test(name) ? names.hangul : names.latin).push(name);
    for (const variant of entity.variants ?? []) {
      const id = (variant.id ?? '').trim();
      if (id.length > 1) names.ids.push(id);
    }
  }
  return names;
}

/** The first character name or variant ID found in `text` as a whole word, or null. */
export function findCharacterName(text: string, names: CharacterNames): string | null {
  for (const id of names.ids) {
    if (new RegExp(`${ALNUM_LEFT}${escapeRegExp(id)}${ALNUM_RIGHT}`, 'i').test(text)) return id;
  }
  for (const name of names.latin) {
    if (new RegExp(`${ALNUM_LEFT}${escapeRegExp(name)}${ALNUM_RIGHT}`).test(text)) return name;
  }
  const particles = PARTICLES.join('|');
  for (const name of names.hangul) {
    const re = new RegExp(`${HANGUL_LEFT}${escapeRegExp(name)}(?:(?:${particles})${END_OR_BREAK}|${END_OR_BREAK})`, 'u');
    if (re.test(text)) return name;
  }
  return null;
}

/** null when the rewrite may be used, else the reason it may not. */
export function checkSetOutput(
  out: { en: string; ko: string },
  names: CharacterNames,
): SetFallbackReason | null {
  const { en, ko } = out;
  if (!en || HANGUL_RE.test(en) || en.length > SET_EN_MAX_CHARS || !ko) return 'invalid';
  if (findPersonAssoc(en)) return 'person_word';
  if (findCharacterName(en, names) || findCharacterName(ko, names)) return 'character_name';
  return null;
}
