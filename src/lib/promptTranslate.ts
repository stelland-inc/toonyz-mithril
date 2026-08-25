/**
 * Pure helpers for #803 — normalize Korean prompt edits to English before
 * they reach image/video providers.
 *
 * The load-bearing piece is mask/restore: canonical glossary IDs and entity
 * names must survive an LLM translation call byte-identical. This is
 * enforced by masking them to placeholders before the model call and
 * restoring them after, never by instructing the model to preserve them —
 * an instructed model occasionally re-spells a token, silently.
 */

export interface PromptTranslateGlossaryVariant {
  id: string;
}

export interface PromptTranslateGlossaryEntity {
  name: string;
  variants: PromptTranslateGlossaryVariant[];
}

/** Matches the `IdConverterEntity[]` shape returned by `getIdConverter`. */
export type PromptTranslateGlossary = PromptTranslateGlossaryEntity[];

const HANGUL_RE = /[가-힣]/;

export function containsHangul(text: string): boolean {
  return HANGUL_RE.test(text);
}

/**
 * Collects every verbatim token (glossary entity name + every variant id)
 * from the glossary, deduped and sorted longest-first so a longer token
 * (e.g. `C_ELISA_BEFORE_30`) is never partially masked by a shorter
 * overlapping one (e.g. `C_ELISA`).
 */
export function collectVerbatimTokens(
  glossary: PromptTranslateGlossary | null | undefined
): string[] {
  if (!glossary) return [];
  const tokens = new Set<string>();
  for (const entity of glossary) {
    if (entity.name) tokens.add(entity.name);
    for (const variant of entity.variants || []) {
      if (variant.id) tokens.add(variant.id);
    }
  }
  return Array.from(tokens).sort((a, b) => b.length - a.length);
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Masks every occurrence of every token in `text` with a placeholder that is
 * unlikely to be "corrected" by an LLM (plain brackets/braces look like
 * markdown a model might strip or reformat, so use ⟦...⟧ delimiters).
 *
 * Tokens must be pre-sorted longest-first by the caller (as
 * `collectVerbatimTokens` returns them) so overlapping tokens mask correctly.
 */
export function maskVerbatimTokens(
  text: string,
  tokens: string[]
): { masked: string; placeholders: Map<string, string> } {
  const placeholders = new Map<string, string>();
  let masked = text;
  let counter = 0;

  for (const token of tokens) {
    if (!token) continue;
    if (!masked.includes(token)) continue;

    const placeholder = `⟦TOK${counter}⟧`;
    counter += 1;
    placeholders.set(placeholder, token);

    const re = new RegExp(escapeRegExp(token), 'g');
    masked = masked.replace(re, placeholder);
  }

  return { masked, placeholders };
}

/**
 * Restores every placeholder in `text` back to its original token. Applied
 * after the translation call, on the model's output.
 */
export function restoreVerbatimTokens(
  text: string,
  placeholders: Map<string, string>
): string {
  let restored = text;
  for (const [placeholder, token] of placeholders) {
    restored = restored.split(placeholder).join(token);
  }
  return restored;
}
