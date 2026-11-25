/**
 * Lower-case hex SHA-256 of a string's UTF-8 bytes.
 *
 * Matches the backend's `hashlib.sha256(text.encode("utf-8")).hexdigest()`, which RC3 stores as
 * `rc3Runs/{run}.source.textDigest` (mithril-backend/app/services/firestore.py), so the browser can
 * tell whether a script was written from the story text that is current now.
 */
export async function sha256Hex(text: string): Promise<string> {
  const subtle = globalThis.crypto?.subtle;
  if (!subtle) throw new Error("Web Crypto is not available");
  const hash = await subtle.digest("SHA-256", new TextEncoder().encode(text));
  return Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, "0")).join("");
}
