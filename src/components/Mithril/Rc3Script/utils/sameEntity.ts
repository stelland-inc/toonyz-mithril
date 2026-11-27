import type { IdConverterEntity } from '../../services/firestore/types';
import type { Rc3SheetRow } from './sheets';

/**
 * Step 3 M0 (S3-005): the glossary lists two or more versions of one character (a child and an adult) under one
 * entity. The sheets step shows them as possibly the same person and lets the PD choose which version, if any, is the
 * base the others are drawn on. Nothing is ranked or suggested as the base (fix pass 3: no classifier score decides
 * it), and nothing is linked or merged until the PD saves a link.
 */
export interface Rc3SameEntitySuggestion {
  /** The glossary entity's name. */
  entityName: string;
  /** The script IDs of this entity's versions that have a character row, in glossary order (not a ranking). */
  memberIds: string[];
}

function text(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

/**
 * One group per glossary CHARACTER entity record with at least two versions among the character rows, from the
 * entity's own `variants` (never from names: two entities with the same name stay two groups). An ID is claimed by
 * the first entity that lists it.
 */
export function sameEntitySuggestions(args: {
  glossary: IdConverterEntity[] | null | undefined;
  rows: Rc3SheetRow[];
}): Rc3SameEntitySuggestion[] {
  const characters = new Set(args.rows.filter((r) => r.kind === 'character').map((r) => r.id));
  const out: Rc3SameEntitySuggestion[] = [];
  const claimed = new Set<string>();
  for (const entity of args.glossary ?? []) {
    if (text(entity?.type).toUpperCase() !== 'CHARACTER') continue;
    const memberIds: string[] = [];
    for (const variant of entity.variants ?? []) {
      const id = text(variant?.id);
      if (id && characters.has(id) && !memberIds.includes(id) && !claimed.has(id)) memberIds.push(id);
    }
    if (memberIds.length < 2) continue;
    memberIds.forEach((id) => claimed.add(id));
    out.push({ entityName: text(entity.name), memberIds });
  }
  return out;
}

/** M1-8: one entry of the Step 3 list: a single card, or the cards of one person under the person's name. */
export type Rc3LibraryEntry =
  | { kind: 'card'; row: Rc3SheetRow }
  | { kind: 'person'; name: string; rows: Rc3SheetRow[] };

/**
 * Step 3 M1-8 (S3-103 part a): the list of `rows` with the versions of one person together. A group is a
 * `sameEntitySuggestions` group (one glossary person record, from its own version list, never from names) with two or
 * more character cards here. It stands where its first card stands today, and its cards keep today's order, so with no
 * group the list is `rows` unchanged and the first entry is always `rows[0]`. Only character cards are grouped.
 */
export function libraryEntries(rows: Rc3SheetRow[], groups: Rc3SameEntitySuggestion[]): Rc3LibraryEntry[] {
  const groupOf = new Map<string, Rc3SameEntitySuggestion>();
  for (const group of groups) {
    // An ID already claimed by an earlier group stays there; a group left with fewer than two cards is not a group.
    const members = rows.filter((row) => row.kind === 'character' && group.memberIds.includes(row.id) && !groupOf.has(row.id));
    if (members.length < 2) continue;
    for (const row of members) groupOf.set(row.id, group);
  }
  const entries: Rc3LibraryEntry[] = [];
  const placed = new Set<Rc3SameEntitySuggestion>();
  for (const row of rows) {
    const group = row.kind === 'character' ? groupOf.get(row.id) : undefined;
    if (!group) {
      entries.push({ kind: 'card', row });
      continue;
    }
    if (placed.has(group)) continue;
    placed.add(group);
    entries.push({
      kind: 'person',
      name: group.entityName,
      rows: rows.filter((r) => r.kind === 'character' && groupOf.get(r.id) === group),
    });
  }
  return entries;
}

/** The group a character row belongs to, if any. */
export function sameEntityFor(suggestions: Rc3SameEntitySuggestion[], rowId: string): Rc3SameEntitySuggestion | null {
  return suggestions.find((s) => s.memberIds.includes(rowId)) ?? null;
}

/**
 * Names that tell character cards apart: each card's display name, with " · ID" added where two cards would still
 * read the same (versions of one person share their glossary name). The IDs are the script's own.
 */
export function distinctNames(cards: Array<{ id: string; label: string }>): Record<string, string> {
  const count = new Map<string, number>();
  for (const { label } of cards) count.set(label, (count.get(label) ?? 0) + 1);
  return Object.fromEntries(cards.map(({ id, label }) => [id, (count.get(label) ?? 0) > 1 ? `${label} · ${id}` : label]));
}
