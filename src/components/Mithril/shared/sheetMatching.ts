/**
 * Which character / item sheets a frame prompt refers to.
 *
 * Prompts carry ID-converter tokens (`C_설용호_ADULT_BEFORE_REGRESSION`, `I_진홍빛_바위_심장`). A sheet used
 * to be attached only when its id or name appeared in the prompt letter for letter, so a character with
 * several age/state tokens needed one sheet per token, and a sheet named for the character alone never
 * matched. Character tokens now also match by the character's base name (state tags dropped); items
 * stay exact, since many items share a first word.
 */

export interface SheetLike {
  id: string;
  name: string;
}

// Trailing age / state tags the ID converter appends to a character token.
export const STATE_TAGS = new Set([
  'PRESENT', 'PAST', 'FUTURE', 'ADULT', 'CHILD', 'YOUNG', 'OLD', 'TEEN', 'CONST', 'BEFORE', 'AFTER', 'DEFAULT', 'BASE',
  'REGRESSION', 'REGRESSED', 'FLASHBACK', 'DREAM', 'SOUL', 'AWAKENED',
]);

const TOKEN_RE = /[CIB]_[A-Za-z0-9가-힣]+(?:_[A-Za-z0-9가-힣]+)*/g;

const escapeRegExp = (v: string) => v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** Letter-for-letter match of an id/name inside the prompt (the original behaviour). */
function appearsInPrompt(prompt: string, value: string): boolean {
  if (!value) return false;
  return new RegExp(`(^|[^a-zA-Z0-9가-힣])${escapeRegExp(value)}(?![a-zA-Z0-9가-힣])`, 'i').test(prompt);
}

/** `C_설용호_ADULT_BEFORE_REGRESSION` -> `설용호`; `C_SEOLYONGHO_BEFORE_ADULT` -> `SEOLYONGHO`; non-character tokens -> null. */
export function characterBaseKey(token: string): string | null {
  // "C_한세훈_PRESENT: The handsome hunter..." -> only the token before the description counts.
  const m = /^C_(.+)$/i.exec(token.split(/[:：]/)[0].trim());
  if (!m) return null;
  const parts = m[1].split('_').filter(Boolean);
  if (parts.length === 0) return null;
  const kept: string[] = [];
  for (const part of parts) {
    if (STATE_TAGS.has(part.toUpperCase()) && kept.length > 0) break;
    kept.push(part);
  }
  return kept.join('_').toUpperCase();
}

export function characterTokens(prompt: string): string[] {
  return [...new Set((prompt.match(TOKEN_RE) ?? []).filter((t) => /^C_/i.test(t)))];
}

const keysOf = (asset: SheetLike) => [characterBaseKey(asset.id), characterBaseKey(asset.name)].filter((k): k is string => !!k);

/**
 * Sheets referenced by the prompt: exact id/name matches first (as before), then, for each character token
 * still without a sheet, the sheet of the same character under another state tag.
 */
export function matchSheetsForPrompt<T extends SheetLike>(prompt: string, assets: T[]): T[] {
  const matched = new Set<T>();
  for (const asset of assets) {
    if (appearsInPrompt(prompt, asset.id) || appearsInPrompt(prompt, asset.name.split(/[:：]/)[0].trim())) matched.add(asset);
  }
  for (const token of characterTokens(prompt)) {
    const key = characterBaseKey(token);
    if (!key) continue;
    const covered = [...matched].some((a) => keysOf(a).includes(key));
    if (covered) continue;
    const candidate = assets.find((a) => keysOf(a).includes(key));
    if (candidate) matched.add(candidate);
  }
  return [...matched];
}

/** Character tokens in the prompts that no sheet covers (by exact id/name or by base name). */
export function missingCharacterSheets(prompts: string[], assets: SheetLike[]): string[] {
  const missing = new Map<string, string>();
  for (const prompt of prompts) {
    for (const token of characterTokens(prompt)) {
      const key = characterBaseKey(token);
      if (!key || missing.has(key)) continue;
      const covered = assets.some((a) => keysOf(a).includes(key) || appearsInPrompt(token, a.id) || appearsInPrompt(token, a.name.split(/[:：]/)[0].trim()));
      if (!covered) missing.set(key, token);
    }
  }
  return [...missing.values()];
}
