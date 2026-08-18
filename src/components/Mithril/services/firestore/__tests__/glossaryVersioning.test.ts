import { describe, expect, it, vi } from 'vitest';

vi.mock('firebase/firestore', () => ({
  doc: vi.fn(() => ({})),
  getDoc: vi.fn(),
  setDoc: vi.fn(),
  deleteDoc: vi.fn(),
  Timestamp: { now: vi.fn(() => ({})) },
}));

vi.mock('@/lib/firestore', () => ({ db: {} }));

import { diffLocationGlossary, isBackgroundGlossaryStale } from '../idConverter';
import type { IdConverterEntity } from '../types';

const location = (name: string, ...ids: string[]): IdConverterEntity => ({
  name,
  type: 'LOCATION',
  variants: ids.map((id) => ({ id, description: '', tags: [] })),
});

describe('diffLocationGlossary', () => {
  it('reports pure additions and removals', () => {
    const diff = diffLocationGlossary(
      [location('Cafe', 'L_CAFE')],
      [location('Rooftop', 'L_ROOFTOP')]
    );

    expect(diff).toEqual({
      added: ['L_ROOFTOP'],
      removed: ['L_CAFE'],
      renamed: [],
    });
  });

  it('pairs an id swap under the same entity name as a rename', () => {
    const diff = diffLocationGlossary(
      [location('Cafe', 'L_CAFE')],
      [location('Cafe', 'L_CAFE_INTERIOR')]
    );

    expect(diff).toEqual({
      added: [],
      removed: [],
      renamed: [{ from: 'L_CAFE', to: 'L_CAFE_INTERIOR' }],
    });
  });

  it('leaves the unpaired remainder of a name group as added/removed', () => {
    const diff = diffLocationGlossary(
      [location('Cafe', 'L_A', 'L_B')],
      [location('Cafe', 'L_C')]
    );

    expect(diff.renamed).toEqual([{ from: 'L_A', to: 'L_C' }]);
    expect(diff.removed).toEqual(['L_B']);
    expect(diff.added).toEqual([]);
  });

  it('ignores non-LOCATION entities', () => {
    const character: IdConverterEntity = {
      name: 'Elisa',
      type: 'CHARACTER',
      variants: [{ id: 'ELISA', description: '', tags: [] }],
    };

    expect(diffLocationGlossary([character], [])).toEqual({
      added: [],
      removed: [],
      renamed: [],
    });
  });
});

describe('isBackgroundGlossaryStale', () => {
  const glossaryDoc = {
    glossaryVersion: 3,
    glossaryDiff: { added: [], removed: ['L_CAFE'], renamed: [] },
  };

  it('flags a background stamped before the removal of its location', () => {
    expect(
      isBackgroundGlossaryStale(glossaryDoc, { glossaryVersion: 2, matchedLocationId: 'L_CAFE' })
    ).toBe(true);
  });

  it('treats an unstamped background as predating the current version', () => {
    expect(isBackgroundGlossaryStale(glossaryDoc, { matchedLocationId: 'L_CAFE' })).toBe(true);
  });

  it('does not flag a background already on the current version', () => {
    expect(
      isBackgroundGlossaryStale(glossaryDoc, { glossaryVersion: 3, matchedLocationId: 'L_CAFE' })
    ).toBe(false);
  });

  it('does not flag a location that survived the change', () => {
    expect(
      isBackgroundGlossaryStale(glossaryDoc, { glossaryVersion: 1, matchedLocationId: 'L_ROOFTOP' })
    ).toBe(false);
  });

  it('does not flag when the project has no versioned glossary yet', () => {
    expect(isBackgroundGlossaryStale(null, { matchedLocationId: 'L_CAFE' })).toBe(false);
  });
});
