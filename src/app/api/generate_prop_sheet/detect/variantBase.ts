// #840 — deterministic post-pass guaranteeing every character family has one base.

export interface VariantFlaggedCharacter {
  name: string;
  isVariant?: boolean;
  [key: string]: unknown;
}

const BASE_SUFFIX_PATTERN = /_(PRESENT|CURRENT|MAIN|DEFAULT)$/i;

/** Number of leading "_"-delimited segments two IDs share. */
function commonPrefixSegmentCount(a: string, b: string): number {
  const aSegs = a.split("_");
  const bSegs = b.split("_");
  let count = 0;
  while (count < aSegs.length && count < bSegs.length && aSegs[count] === bSegs[count]) {
    count += 1;
  }
  return count;
}

/** Groups character IDs into families that share at least a 2-segment prefix (e.g. "C_ELISA"). */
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
      if (commonPrefixSegmentCount(characters[i].name, characters[j].name) >= 2) {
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

  return [...group].sort((a, b) => {
    if (a.name.length !== b.name.length) return a.name.length - b.name.length;
    return a.name.localeCompare(b.name);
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
