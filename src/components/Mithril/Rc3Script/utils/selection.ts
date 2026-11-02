/**
 * RC3 step selection (#991 D6). Each step works on one approved item from the step before:
 * the user's pick when it is still approved, else the newest approved one. `items` are expected
 * newest first, as the `subscribeToRc3*` helpers deliver them.
 */
export function pickApproved<T extends { id: string }>(
  items: T[],
  isApproved: (item: T) => boolean,
  selectedId: string | null | undefined
): { options: T[]; selected: T | null } {
  const options = items.filter(isApproved);
  const selected = options.find((item) => item.id === selectedId) ?? options[0] ?? null;
  return { options, selected };
}
