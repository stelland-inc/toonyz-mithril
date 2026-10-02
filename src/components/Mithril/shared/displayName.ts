import { STATE_TAGS } from './sheetMatching';

// Trailing state/age tags the ID converter appends to a character token.
const ID_STATE_TAGS = new Set([
  'PRESENT', 'PAST', 'FUTURE', 'ADULT', 'CHILD', 'YOUNG', 'OLD', 'TEEN', 'CONST', 'BEFORE', 'AFTER', 'DEFAULT', 'BASE',
]);

/**
 * Shows ID-converter tokens inside prose as readable names, e.g. "[C_SEOLYONGHO_BEFORE_ADULT]" ->
 * "Seolyongho", "C_한세훈_PRESENT" -> "한세훈". Display only: the stored text keeps the token,
 * because downstream steps match characters by it.
 */
export function humanizeIdTokens(text: string): string {
  if (!text) return text;
  return text.replace(/\[?(?<![A-Za-z0-9가-힣_])([CIB])_([A-Za-z0-9가-힣]+(?:_[A-Za-z0-9가-힣]+)*)(?![A-Za-z0-9가-힣_])\]?/g, (match, _kind: string, rest: string) => {
    const parts = rest.split('_').filter(Boolean);
    while (parts.length > 1 && (ID_STATE_TAGS.has(parts[parts.length - 1].toUpperCase()) || STATE_TAGS.has(parts[parts.length - 1].toUpperCase()))) parts.pop();
    // Korean names keep every word (C_멸망을_노래하는_고룡 -> 멸망을 노래하는 고룡); only the English state tags go.
    if (/[가-힣]/.test(parts[0])) return parts.join(' ');
    const name = parts.join(' ');
    if (!name) return match;
    return name.toLowerCase().replace(/(^|\s)([a-z])/g, (_m, sp: string, ch: string) => sp + ch.toUpperCase());
  });
}

/**
 * Short label for a character / item name, for display only.
 *
 * The ID converter can leave a description glued onto the id token, e.g.
 * "C_한세훈_PRESENT: The handsome but incompetent hunter who stole ...". The stored name
 * must stay as-is (backend character matching reads it), so screens show only the part
 * before the first colon: "C_한세훈_PRESENT".
 */
/**
 * Storyboard dialogue is stored as `C_ID[emotion](line)`. Shows it as "Name (emotion): line";
 * lines without a speaker (system messages) pass through unchanged. Display only.
 */
export function formatDialogue(text: string): string {
  if (!text) return text;
  const withSpeakers = text.replace(
    /\[?(?:[CIB]_[A-Za-z0-9가-힣_]+)\]?\[([^\]]*)\]\(([^)]*)\)/g,
    (match: string, emotion: string, line: string) => {
      const id = match.match(/[CIB]_[A-Za-z0-9가-힣_]+/)?.[0] ?? '';
      return `${humanizeIdTokens(id)}${emotion ? ` (${emotion})` : ''}: ${line}`;
    },
  );
  return humanizeIdTokens(withSpeakers);
}

export function shortDisplayName(name: string | null | undefined): string {
  const full = (name ?? '').trim();
  const colon = full.search(/[:：]/);
  if (colon <= 0) return full;
  return full.slice(0, colon).trim() || full;
}
