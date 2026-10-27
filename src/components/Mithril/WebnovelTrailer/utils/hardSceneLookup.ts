/**
 * Hard-scene lookup (#971). An assessment is keyed by the SHA-256 of the exact text the video
 * model receives, so the UI finds it by hashing the clip's current effective prompt. Staleness
 * is then a plain miss, not a write. `normalize` / `textHash` mirror `app/core/hard_scene.py`;
 * `mithril-backend/tests/fixtures/hard_scene_effective_prompt.json` holds the two together.
 */

/** NFC, CRLF/CR to LF, trimmed. */
export function normalize(text: string): string {
  return text.normalize("NFC").replace(/\r\n?/g, "\n").trim();
}

/** SHA-256 hex of the normalized text. Detects change; not a security control. */
export async function textHash(text: string): Promise<string> {
  const bytes = new TextEncoder().encode(normalize(text));
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}
