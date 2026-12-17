/**
 * 12-17 (OpenAI migration): how a page marks a request as coming from an adult (NSFW) project. OpenAI's usage policy
 * refuses that material, so the server keeps such a request on Gemini (`isAdultRequest` in `routing.ts`).
 *
 * Client-safe (no server imports). The mark is a header, never a body field, so a request body stays byte-identical
 * whether or not the project is adult, and nothing is added when the page does not know.
 */

/** The header an adult project's page sends; the server also accepts the body's `isNsfw: true`. */
export const ADULT_HEADER = 'X-Mithril-Adult';

/** `headers` plus `X-Mithril-Adult: 1` when `adult` is true; the same headers, unchanged, otherwise. */
export function withAdultHeader(headers: Record<string, string>, adult: boolean | null | undefined): Record<string, string> {
  return adult === true ? { ...headers, [ADULT_HEADER]: '1' } : headers;
}
