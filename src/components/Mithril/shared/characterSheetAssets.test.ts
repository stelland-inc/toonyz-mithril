import { describe, it, expect } from 'vitest';
import { withCharacterStageSheets } from './characterSheetAssets';
import { matchSheetsForPrompt, missingCharacterSheets, characterBaseKey } from './sheetMatching';
import { referenceLabel } from './referenceLabels';

const url = (n: string) => `https://cdn.example.com/${n}.png`;

describe('withCharacterStageSheets', () => {
  it('adds character-stage sheets for characters without a design sheet', () => {
    const base = [{ id: 'i1', name: 'I_진홍빛_바위_심장', imageUrl: url('item') }];
    const merged = withCharacterStageSheets(base, [
      { id: 'c1', name: 'C_설용호', masterSheetImageId: url('hero') },
    ]);
    expect(merged.map((a) => a.id)).toEqual(['i1', 'c1']);
    expect(merged[1].imageUrl).toBe(url('hero'));
  });

  it('lets a design sheet of the same character win, across state tags', () => {
    const base = [{ id: 'p1', name: 'C_설용호_PRESENT', imageUrl: url('design') }];
    const merged = withCharacterStageSheets(base, [
      { id: 'c1', name: 'C_설용호_ADULT_BEFORE_REGRESSION', imageId: url('stage') },
    ]);
    expect(merged).toHaveLength(1);
    expect(merged[0].imageUrl).toBe(url('design'));
  });

  it('skips characters without a usable image and prefers the master sheet', () => {
    const merged = withCharacterStageSheets([], [
      { id: 'a', name: 'C_가', masterSheetImageId: '', imageId: '' },
      { id: 'b', name: 'C_나', masterSheetImageId: 'not-an-image', imageId: url('b') },
      { id: 'c', name: 'C_다', masterSheetImageId: url('c-master'), imageId: url('c-other') },
    ]);
    expect(merged.map((a) => [a.id, a.imageUrl])).toEqual([
      ['b', url('b')],
      ['c', url('c-master')],
    ]);
  });
});

describe('names that carry the ID converter description', () => {
  const sheet = { id: 'k1', name: 'C_한세훈_PRESENT: The handsome but incompetent hunter who stole the key' };

  it('keys on the token before the colon', () => {
    expect(characterBaseKey(sheet.name)).toBe('한세훈');
  });
  it('matches a prompt token of the same character in another state', () => {
    expect(matchSheetsForPrompt('C_한세훈_FUTURE smiles', [sheet])).toEqual([sheet]);
  });
  it('is not reported missing', () => {
    expect(missingCharacterSheets(['C_한세훈_PRESENT runs'], [sheet])).toEqual([]);
  });
  it('is labelled by its short name only', () => {
    expect(referenceLabel(sheet.id, sheet.name)).toBe('Character: 한세훈');
  });
});
