import words from '../../../../../mithril-backend/app/core/rc4_carry_words.json';
import type { Step3Text } from './step3RecordsApi';

/**
 * PV12-F1: whether an outfit says that the person carries something. A carried thing can change hands during a scene, so
 * the character page notes such an outfit (it blocks nothing): the thing is better written as its own accessory.
 *
 * The words are one list, `mithril-backend/app/core/rc4_carry_words.json`. The English rule is the look composer's
 * (`rc4_approved_look.carried`): a piece of the text that starts, at its beginning or after a `;` or `,`, with a carrying
 * word (optionally after "and"), up to the next `;` or `,`. A Korean word counts only as a word: no Hangul syllable right
 * before it, and a space, `,`, `.`, `;` or the end right after it.
 */

const ENGLISH: ReadonlySet<string> = new Set(words.en);
const KOREAN = new RegExp(`(?<![\\uAC00-\\uD7A3])(?:${words.ko.join('|')})(?=[\\s,.;]|$)`);

function isCarried(piece: string): boolean {
  const parts = piece.split(/\s+/).filter(Boolean);
  const first = parts[0]?.toLowerCase() === 'and' ? parts[1] : parts[0];
  return first !== undefined && ENGLISH.has(first.toLowerCase());
}

/** The carrying clauses of an English text, in order, as written. */
export function englishCarried(text: string): string[] {
  return text
    .split(/\s*[;,]\s*/)
    .filter(isCarried)
    .map((piece) => piece.trim());
}

/** Whether a text, in either language, says that something is carried. */
export function carriesSomething(text: Step3Text | null | undefined): boolean {
  return englishCarried(text?.en ?? '').length > 0 || KOREAN.test(text?.ko ?? '');
}
