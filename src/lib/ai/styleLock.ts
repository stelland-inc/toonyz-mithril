/**
 * Hidden "style lock" for character sheet generation.
 *
 * A short rule string derived from the webnovel text (genre, era feel, visual-world
 * constraints) that is appended to the image prompt server-side. It is never shown
 * in the UI and never stored in the user-editable prompt textarea.
 */

export const STYLE_LOCK_MAX_CHARS = 600;

/** Strip code fences and clamp length so a runaway model answer can't bloat every image prompt. */
export function normalizeStyleLock(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  const flat = raw.replace(/```[a-z]*|```/gi, '').replace(/\r/g, '').trim();
  if (!flat) return '';
  return flat.length > STYLE_LOCK_MAX_CHARS ? flat.slice(0, STYLE_LOCK_MAX_CHARS).trimEnd() : flat;
}

/** Append the style lock to an image prompt. No-op when there is no (usable) lock. */
export function appendStyleLock(prompt: string, styleLock?: string | null): string {
  const lock = normalizeStyleLock(styleLock);
  if (!lock) return prompt;
  return `${prompt}\n\nSTYLE LOCK (world/genre constraints derived from the source story — obey these for setting, era, and visual world; do not render this text):\n${lock}`;
}

/** Stable, cheap fingerprint of the source text, used to invalidate a cached style lock. */
export function hashSourceText(text: string): string {
  let h = 5381;
  for (let i = 0; i < text.length; i++) h = ((h << 5) + h + text.charCodeAt(i)) | 0;
  return `${text.length}:${(h >>> 0).toString(36)}`;
}
