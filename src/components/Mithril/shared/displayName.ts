/**
 * Short label for a character / item name, for display only.
 *
 * The ID converter can leave a description glued onto the id token, e.g.
 * "C_한세훈_PRESENT: The handsome but incompetent hunter who stole ...". The stored name
 * must stay as-is (backend character matching reads it), so screens show only the part
 * before the first colon: "C_한세훈_PRESENT".
 */
export function shortDisplayName(name: string | null | undefined): string {
  const full = (name ?? '').trim();
  const colon = full.search(/[:：]/);
  if (colon <= 0) return full;
  return full.slice(0, colon).trim() || full;
}
