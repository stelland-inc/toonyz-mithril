/** Glossary ID prefix of an item. An `I_` ref is always an item, never a character (#1039 D1). */
export const ITEM_ID_PREFIX = 'I_';

/** Mirrors the backend `rc3_direction.is_item_ref`. */
export function isRc3ItemRef(ref: unknown): boolean {
  return typeof ref === 'string' && ref.trim().startsWith(ITEM_ID_PREFIX);
}
