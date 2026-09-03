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

const HANGUL_GLOBAL_RE = /[가-힣]/g;
const LATIN_GLOBAL_RE = /[A-Za-z]/g;

/**
 * True when a string is written *in* Korean, as opposed to merely containing
 * some — the distinction `containsHangul` cannot make.
 *
 * Needed because machine-built prompts are English templates with Korean
 * fragments interpolated into them (a character description, a genre label).
 * Those are English prompts by any useful definition: they should still get an
 * EN->KO reading rendering, and they are still template output rather than
 * hand-written direction. Treating them as Korean — which a bare
 * `containsHangul` does — suppresses both behaviours on essentially every
 * prompt in a Korean-authored project.
 *
 * Compares Hangul syllables against Latin letters only. Digits, punctuation and
 * whitespace are shared between the two scripts and carry no signal, and the
 * two populations are far enough apart in practice (a few percent for an
 * interpolated template, near-total for text a director typed) that the exact
 * threshold is not load-bearing.
 */
export function isPredominantlyKorean(text: string): boolean {
  const hangul = text.match(HANGUL_GLOBAL_RE)?.length ?? 0;
  if (hangul === 0) return false;
  const latin = text.match(LATIN_GLOBAL_RE)?.length ?? 0;
  return hangul > latin;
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

/**
 * Storyboard background ids are written as `<location>-<panel>` (`3-2`) and
 * appear inline in prompt text. They are not in the glossary, so they have to
 * be collected from the text itself.
 *
 * Over-collecting is harmless here: any `N-M` run is a numeric the translator
 * has no business rewriting, whether or not it is a background id.
 */
const BACKGROUND_ID_RE = /(?<![A-Za-z0-9가-힣-])\d+-\d+(?![A-Za-z0-9가-힣-])/g;

export function collectBackgroundIdTokens(text: string): string[] {
  return Array.from(new Set(text.match(BACKGROUND_ID_RE) ?? []));
}

/**
 * The full verbatim-token list for one translation call: everything from the
 * glossary plus any background id found in the text, deduped and sorted
 * longest-first so an overlapping shorter token never masks first.
 */
export function buildTokenList(
  glossary: PromptTranslateGlossary | null | undefined,
  text: string
): string[] {
  const tokens = new Set([
    ...collectVerbatimTokens(glossary),
    ...collectBackgroundIdTokens(text),
  ]);
  return Array.from(tokens).sort((a, b) => b.length - a.length);
}

function escapeRegExp(value: string): string {
  return value.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/**
 * Korean attaches particles directly to a noun with no space, so a Hangul
 * token cannot simply require a non-Hangul character after it — `한여름이`
 * is the ordinary way to write the name, not a longer word.
 *
 * Longest-first so the alternation prefers `으로` over `로`.
 */
const KOREAN_PARTICLES = [
  '으로서', '으로써', '이랑', '으로', '에게', '에서', '한테', '부터', '까지',
  '처럼', '보다', '같이', '이나', '라도', '마저', '조차', '밖에',
  '은', '는', '이', '가', '을', '를', '의', '에', '도', '만', '와', '과',
  '로', '께', '랑',
].sort((a, b) => b.length - a.length);

/**
 * Builds the match pattern for one token. A plain substring match is wrong:
 * an entity named `비` would mask the `비` inside `비밀`, leaving the model to
 * translate around a stranded `밀` fragment.
 *
 * The boundary rule differs by script:
 *
 * - **ASCII tokens (IDs, Latin names).** Boundary on both sides. The trailing
 *   guard also excludes `_` so `C_ELISA` cannot match inside
 *   `C_ELISA_BEFORE_30`. The leading guard deliberately allows `_`, because a
 *   variant id is stored bare (`ELISA_BEFORE_30`) while prompt text carries
 *   the prefixed form (`C_ELISA_BEFORE_30`) — the tail still masks and
 *   restores byte-identical.
 * - **Hangul tokens (character names).** Leading boundary, plus a trailing
 *   guard that accepts end-of-token, any non-Hangul character, or a particle.
 *   Another Hangul syllable that is not a particle means the token is sitting
 *   inside a longer word (`한여` in `한여름`) and must not be masked.
 */
function buildTokenPattern(token: string): RegExp {
  const escaped = escapeRegExp(token);
  if (HANGUL_RE.test(token)) {
    const particles = KOREAN_PARTICLES.join('|');
    return new RegExp(
      `(^|[^A-Za-z0-9가-힣])(${escaped})(?=$|[^가-힣]|${particles})`,
      'g'
    );
  }
  return new RegExp(`(^|[^A-Za-z0-9])(${escaped})(?![A-Za-z0-9_])`, 'g');
}

/**
 * Single-syllable Hangul tokens are skipped: with no trailing boundary
 * available (see above) a one-syllable name matches inside a large share of
 * ordinary Korean words, and mangling the surrounding prose is a worse
 * outcome than translating one short name.
 */
function isMaskable(token: string): boolean {
  if (!token) return false;
  if (HANGUL_RE.test(token) && token.length < 2) return false;
  return true;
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
): { masked: string; placeholders: Map<string, string>; skipped: string[] } {
  const placeholders = new Map<string, string>();
  const skipped: string[] = [];
  let masked = text;
  let counter = 0;

  for (const token of tokens) {
    if (!token) continue;
    if (!masked.includes(token)) continue;
    if (!isMaskable(token)) {
      skipped.push(token);
      continue;
    }

    const placeholder = `⟦TOK${counter}⟧`;
    const re = buildTokenPattern(token);

    // The pattern captures the boundary character so it can be put back —
    // it is context, not part of the token.
    let matched = false;
    masked = masked.replace(re, (_full, boundary: string) => {
      matched = true;
      return `${boundary}${placeholder}`;
    });

    // `includes` can be true while the boundary-aware pattern finds nothing
    // (the token only occurs inside a longer word). Do not burn a placeholder
    // number on it, and do not register a restore entry that never fires.
    if (!matched) continue;

    counter += 1;
    placeholders.set(placeholder, token);
  }

  return { masked, placeholders, skipped };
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

/**
 * SHA-256 hex digest, used as the cache key for #804's reading-layer
 * translation cache (`projects/{projectId}/promptTranslations/{hash}`).
 *
 * Uses Web Crypto (`globalThis.crypto.subtle`) rather than Node's `crypto`
 * module so this file stays importable from client components (it already
 * is, via `useTranslateOnSave`) without pulling a Node-only module into the
 * browser bundle. Available in both the Next.js Node runtime and browsers.
 */
export async function sha256Hex(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(text);
  const digest = await globalThis.crypto.subtle.digest('SHA-256', bytes);
  return Array.from(new Uint8Array(digest))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}
