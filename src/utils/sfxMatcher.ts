import type { SfxEntry } from '@/components/Mithril/services/firestore/types';

/**
 * Match a free-text SFX cue string against the catalog.
 * Returns the best-matching entry, or null if no tags match.
 */
export function matchSfx(cue: string, catalog: SfxEntry[]): SfxEntry | null {
  if (!cue.trim()) return null;

  const tokens = cue
    .toLowerCase()
    .replace(/[^a-z0-9 ]/g, ' ')
    .split(/\s+/)
    .filter(Boolean);

  let bestEntry: SfxEntry | null = null;
  let bestScore = 0;

  for (const entry of catalog) {
    const score = tokens.reduce(
      (acc, token) =>
        acc +
        (entry.tags.some((tag) => tag.includes(token) || token.includes(tag))
          ? 1
          : 0),
      0
    );
    if (score > bestScore) {
      bestScore = score;
      bestEntry = entry;
    }
  }

  return bestScore > 0 ? bestEntry : null;
}
