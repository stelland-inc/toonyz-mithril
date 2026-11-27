import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { IdConverterEntity } from '../../services/firestore/types';
import { variantKeyOf } from '../components/variantWord';
import { spellId } from './entityLabels';
import type { Rc3SheetRow } from './sheets';

/**
 * Step 3 raw-ID follow-up (owner decision OQ-7; plan STEP3_RAW_ID_FOLLOWUP_PLAN_2026-11-26, approved Q1 to Q8): the
 * names Step 3 shows, and only Step 3. Never a raw ID and never a raw ID ending in lower case:
 *
 * 1. A card's name is its display name; with none, its ID spelled out: for a character, with a known last word in
 *    brackets; a place or a prop is spelled as before (review M1: a person's age words do not fit places and objects).
 * 2. Cards of one kind that share a name get their version word in brackets (the 7 shared words, and the 3 life-stage
 *    endings the glossary prompt asks for: PRETEEN, TEEN, ELDER).
 * 3. Cards still sharing a name (no known word, the name already ends with it, or two words alike) get "모습 n" /
 *    "version n" instead, n counting them in the page's card order.
 * 4. A last check numbers any names still equal, so every name is unique within its kind.
 *
 * The shared helpers (`entityLabels`, `spellId`, `variantWord`) and their words are unchanged on every other step.
 * Nothing here is sent anywhere: these names are only shown.
 */

type Translate = (key: TranslationKey) => string;

/** The life-stage endings the glossary prompt asks for (`id_converter.py`) that the shared version words lack. */
const STEP3_VERSION_KEYS: Readonly<Record<string, TranslationKey>> = {
  PRETEEN: 'rc3_sheets_variant_preteen',
  TEEN: 'rc3_sheets_variant_teen',
  ELDER: 'rc3_sheets_variant_elder',
};

const lastToken = (id: string): string => id.split('_').filter(Boolean).pop() ?? '';

const versionN = (t: Translate, n: number): string => interpolate(t('rc3_sheets_version_n'), { n });

/** An ID's last word as a version word in the page's language (the 7 shared words and the 3 above), else null. */
export function step3VersionWord(t: Translate, token: string): string | null {
  if (!token) return null;
  const key = variantKeyOf(token) ?? STEP3_VERSION_KEYS[token.toUpperCase()] ?? null;
  return key ? t(key) : null;
}

/**
 * Rule 1 for an ID with no name: spelled out (`spellId`). A character's known last word goes in brackets: "Narin
 * (초등학생 무렵)". A place or a prop is spelled exactly as before ("New Dreamscape Past").
 */
export function step3SpelledName(id: string, t: Translate, kind: Rc3SheetRow['kind'] = 'character'): string {
  const spelled = spellId(id);
  if (kind !== 'character') return spelled;
  const words = spelled.split(' ').filter(Boolean);
  const word = words.length > 1 ? step3VersionWord(t, lastToken(id)) : null;
  return word ? `${words.slice(0, -1).join(' ')} (${word})` : spelled;
}

/** `name (word)` when the ID's last word is known and the name does not already end with it; else null. */
function worded(name: string, id: string, t: Translate): string | null {
  const token = lastToken(id);
  const word = step3VersionWord(t, token);
  return word && !name.toUpperCase().endsWith(token.toUpperCase()) ? `${name} (${word})` : null;
}

/** Rule 4: names still equal are numbered after the first, never given an ID. Returns the IDs it renamed. */
function numberRepeats(order: string[], names: Record<string, string>, t: Translate): string[] {
  const used = new Set<string>();
  const renamed: string[] = [];
  for (const id of order) {
    let name = names[id];
    if (used.has(name)) {
      const stem = name;
      let n = 2;
      while (used.has(`${stem} (${versionN(t, n)})`)) n += 1;
      name = `${stem} (${versionN(t, n)})`;
      names[id] = name;
      renamed.push(id);
    }
    used.add(name);
  }
  return renamed;
}

/**
 * Rules 1 to 4 for the cards of one kind, in the page's card order. `guarded` lists the cards rule 4 renamed (never
 * expected on real runs; tests check it stays empty on the stored runs).
 */
export function step3NamesDetail(
  cards: ReadonlyArray<{ id: string; displayName?: string }>,
  t: Translate,
  kind: Rc3SheetRow['kind'] = 'character'
): { names: Record<string, string>; guarded: string[] } {
  const base = cards.map(({ id, displayName }) => {
    const shown = displayName?.trim() ?? '';
    return { id, name: shown || step3SpelledName(id, t, kind), spelled: !shown };
  });
  const groups = new Map<string, typeof base>();
  for (const card of base) groups.set(card.name, [...(groups.get(card.name) ?? []), card]);
  const names: Record<string, string> = {};
  for (const [name, group] of groups) {
    if (group.length < 2) {
      names[group[0].id] = name;
      continue;
    }
    // A spelled name already carries its version word (rule 1), so only a display name takes one here (rule 2).
    const words = group.map((card) => (card.spelled ? null : worded(name, card.id, t)));
    const uses = new Map<string, number>();
    for (const word of words) if (word) uses.set(word, (uses.get(word) ?? 0) + 1);
    let n = 0;
    group.forEach((card, i) => {
      const word = words[i];
      names[card.id] = word && uses.get(word) === 1 ? word : `${name} (${versionN(t, ++n)})`;
    });
  }
  const guarded = numberRepeats(base.map((card) => card.id), names, t);
  return { names, guarded };
}

/** Every card's Step 3 name, keyed `${kind}:${id}` like the page's rows; unique within each kind. */
export function step3CardNames(rows: readonly Rc3SheetRow[], t: Translate): Record<string, string> {
  const out: Record<string, string> = {};
  const kinds: Rc3SheetRow['kind'][] = ['character', 'background', 'item'];
  for (const kind of kinds) {
    const { names } = step3NamesDetail(
      rows
        .filter((row) => row.kind === kind)
        // As before: a label equal to the ID is no name.
        .map((row) => ({ id: row.id, displayName: row.label === row.id ? undefined : row.label })),
      t,
      kind
    );
    for (const [id, name] of Object.entries(names)) out[`${kind}:${id}`] = name;
  }
  return out;
}

/**
 * A name for an ID that is not a card here (an old sheet's ID): the glossary record that lists it, with its version
 * word for a character; else rule 1.
 */
export function step3IdName(
  id: string,
  glossary: readonly IdConverterEntity[] | null | undefined,
  t: Translate,
  kind: Rc3SheetRow['kind'] = 'character'
): string {
  const entity = (glossary ?? []).find((e) =>
    (e?.variants ?? []).some((v) => typeof v?.id === 'string' && v.id.trim() === id)
  );
  const name = typeof entity?.name === 'string' ? entity.name.trim() : '';
  if (!name) return step3SpelledName(id, t, kind);
  return kind === 'character' ? (worded(name, id, t) ?? name) : name;
}

/** The old-sheet options' names, in order; two that read the same are numbered "모습 n" (rule 3), never given an ID. */
export function step3IdNames(
  ids: readonly string[],
  glossary: readonly IdConverterEntity[] | null | undefined,
  t: Translate,
  kind: Rc3SheetRow['kind'] = 'character'
): string[] {
  const names = ids.map((id) => step3IdName(id, glossary, t, kind));
  const count = new Map<string, number>();
  for (const name of names) count.set(name, (count.get(name) ?? 0) + 1);
  const seen = new Map<string, number>();
  const out = names.map((name) => {
    if ((count.get(name) ?? 0) < 2) return name;
    const n = (seen.get(name) ?? 0) + 1;
    seen.set(name, n);
    return `${name} (${versionN(t, n)})`;
  });
  // Rule 4 over the options, so no two read the same.
  const byKey: Record<string, string> = Object.fromEntries(out.map((name, i) => [String(i), name]));
  numberRepeats(out.map((_, i) => String(i)), byKey, t);
  return out.map((_, i) => byKey[String(i)]);
}

/** I4: a voice language code (`ko`, `en`, `ja`, `zh`) as a language name; any other code as it is. */
const LANGUAGE_KEYS: Readonly<Record<string, TranslationKey>> = {
  ko: 'korean',
  en: 'english',
  ja: 'japanese',
  zh: 'rc3_voice_language_zh',
};
export function step3LanguageName(t: Translate, code: string): string {
  const key = LANGUAGE_KEYS[code];
  return key ? t(key) : code;
}

/**
 * E3: the identity finding's colour change ("black → brown", the backend's `f"{b} → {a}"` over its closed hair and eye
 * colour lists) in the page's words. Anything that does not parse into two known colours is left exactly as sent.
 */
const COLOUR_KEYS: Readonly<Record<string, TranslationKey>> = {
  black: 'rc3_identity_colour_black',
  brown: 'rc3_identity_colour_brown',
  blonde: 'rc3_identity_colour_blonde',
  red: 'rc3_identity_colour_red',
  light: 'rc3_identity_colour_light',
  blue: 'rc3_identity_colour_blue',
  green: 'rc3_identity_colour_green',
  purple: 'rc3_identity_colour_purple',
  pink: 'rc3_identity_colour_pink',
  grey: 'rc3_identity_colour_grey',
  gold: 'rc3_identity_colour_gold',
};
export function step3ColourDetail(t: Translate, detail: string): string {
  // Review N2: a finding without a detail is passed through, never a crash.
  if (typeof detail !== 'string') return detail;
  const parts = detail.split(' → ');
  if (parts.length !== 2) return detail;
  const keys = parts.map((part) => COLOUR_KEYS[part]);
  if (!keys[0] || !keys[1]) return detail;
  return `${t(keys[0])} → ${t(keys[1])}`;
}
