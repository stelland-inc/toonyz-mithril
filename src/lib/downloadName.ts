/**
 * SR-2 (Phase 0, P0-4): a file name chosen by the page, made safe for a `Content-Disposition` header and for a ZIP
 * entry (owner's choice, 2026-11-28).
 *
 * - Only the last path segment is kept (no folders, no `..`), without control characters, invisible format characters
 *   (bidi controls, zero-width characters) or quotes, at most 150 characters. A name made only of dots and spaces is no
 *   name.
 * - The fallback is cleaned the same way (it can come from a key, which a page chooses too); only the fixed last resort
 *   is used as it is.
 * - The header gives a plain-ASCII `filename` (other characters become `_`) and the full name as UTF-8 in `filename*`
 *   (RFC 6266 / 8187), so a Korean name reaches the browser and the header stays valid.
 */
const MAX_LENGTH = 150;

/** The cleaned name, or null when nothing usable is left. */
function clean(name: unknown): string | null {
  if (typeof name !== "string") return null;
  const last = name.toWellFormed().split(/[\\/]/).pop() ?? "";
  // Invisible format characters go first (U+FEFF also counts as whitespace); then whitespace (tabs and line breaks
  // included) becomes one space; then any other control character and the quote go.
  const cleaned = Array.from(
    last.replace(/\p{Cf}/gu, "").replace(/\s+/g, " ").replace(/[\u0000-\u001f\u007f-\u009f"]/g, "").trim()
  )
    .slice(0, MAX_LENGTH)
    .join("")
    .trim();
  return /^[. ]*$/.test(cleaned) ? null : cleaned;
}

export function safeFileName(name: unknown, fallback: unknown, lastResort = "file"): string {
  return clean(name) ?? clean(fallback) ?? lastResort;
}

/** RFC 8187 encoding: everything but its attribute characters percent-encoded. */
function encodeExtValue(value: string): string {
  return encodeURIComponent(value).replace(/['()*]/g, (c) => `%${c.charCodeAt(0).toString(16).toUpperCase()}`);
}

export function attachmentHeader(name: unknown, fallback: unknown, lastResort = "file"): string {
  const safe = safeFileName(name, fallback, lastResort);
  const ascii = safe.replace(/[^\x20-\x7e]/g, "_").replace(/[\\%]/g, "_");
  return `attachment; filename="${ascii}"; filename*=UTF-8''${encodeExtValue(safe)}`;
}
