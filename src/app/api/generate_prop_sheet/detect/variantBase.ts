// #840 — deterministic post-pass guaranteeing every character family has one base.

export interface VariantFlaggedCharacter {
  name: string;
  isVariant?: boolean;
  [key: string]: unknown;
}

const BASE_SUFFIX_PATTERN = /_(PRESENT|CURRENT|MAIN|DEFAULT)$/i;

/**
 * Drops the IdConverter character prefix so the character name always lands in
 * the first segment. Both conventions are live in production — the converter
 * emits `C_ELISA_PRESENT` today, but 57 of 92 projects predate that and carry
 * bare `ELISA_PRESENT` — and without this the two group under different rules.
 * Same normalization `matchBaseCharacter` uses (`PropListView.tsx:58`), so the
 * post-pass and the identity-anchor resolver agree on what a family is.
 */
function stripCharPrefix(name: string): string {
  return name.toUpperCase().replace(/^C_/, "");
}

/** Number of leading "_"-delimited segments two IDs share, ignoring the prefix. */
function commonPrefixSegmentCount(a: string, b: string): number {
  const aSegs = stripCharPrefix(a).split("_");
  const bSegs = stripCharPrefix(b).split("_");
  let count = 0;
  while (count < aSegs.length && count < bSegs.length && aSegs[count] === bSegs[count]) {
    count += 1;
  }
  return count;
}

/**
 * Groups character IDs into families sharing their first prefix-stripped
 * segment — the character name itself (`C_ELISA_PRESENT` and `ELISA_PAST_ADULT`
 * both reduce to `ELISA`).
 */
function groupByIdPrefix(characters: VariantFlaggedCharacter[]): VariantFlaggedCharacter[][] {
  const parent = characters.map((_, i) => i);

  function find(i: number): number {
    while (parent[i] !== i) {
      parent[i] = parent[parent[i]];
      i = parent[i];
    }
    return i;
  }

  function union(i: number, j: number): void {
    const ri = find(i);
    const rj = find(j);
    if (ri !== rj) parent[ri] = rj;
  }

  for (let i = 0; i < characters.length; i += 1) {
    for (let j = i + 1; j < characters.length; j += 1) {
      if (commonPrefixSegmentCount(characters[i].name, characters[j].name) >= 1) {
        union(i, j);
      }
    }
  }

  const groups = new Map<number, VariantFlaggedCharacter[]>();
  characters.forEach((char, i) => {
    const root = find(i);
    const group = groups.get(root) ?? [];
    group.push(char);
    groups.set(root, group);
  });

  return Array.from(groups.values());
}

function pickBase(group: VariantFlaggedCharacter[]): VariantFlaggedCharacter {
  const bySuffix = group.find((c) => BASE_SUFFIX_PATTERN.test(c.name));
  if (bySuffix) return bySuffix;

  // Length is compared prefix-stripped so a mixed-convention family (one project
  // half re-converted) doesn't pick a base just for lacking the "C_".
  return [...group].sort((a, b) => {
    const aName = stripCharPrefix(a.name);
    const bName = stripCharPrefix(b.name);
    if (aName.length !== bName.length) return aName.length - bName.length;
    return aName.localeCompare(bName);
  })[0];
}

/**
 * Guarantees every multi-member family has exactly one non-variant base.
 * Families that already have a base, or that have no shared-prefix sibling, are untouched.
 */
export function ensureFamilyHasBase<T extends VariantFlaggedCharacter>(characters: T[]): T[] {
  const groups = groupByIdPrefix(characters);

  for (const group of groups) {
    if (group.length < 2) continue;
    const hasBase = group.some((c) => !c.isVariant);
    if (hasBase) continue;

    const base = pickBase(group);
    base.isVariant = false;
  }

  return characters;
}
