/**
 * RC3 step selection (#991 D6). Each step works on one approved item from the step before:
 * the user's pick when it is still approved, else the newest approved one that `prefer` accepts,
 * else the newest approved one. `items` are expected newest first, as the `subscribeToRc3*`
 * helpers deliver them. `prefer` only changes the default; `options` still lists every approved item.
 */
export function pickApproved<T extends { id: string }>(
  items: T[],
  isApproved: (item: T) => boolean,
  selectedId: string | null | undefined,
  prefer?: (item: T) => boolean
): { options: T[]; selected: T | null } {
  const options = items.filter(isApproved);
  const selected =
    options.find((item) => item.id === selectedId) ??
    (prefer ? options.find(prefer) : undefined) ??
    options[0] ??
    null;
  return { options, selected };
}
