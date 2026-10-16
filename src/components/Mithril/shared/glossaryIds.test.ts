import { describe, it, expect } from 'vitest';
import { findGlossaryIds, splitGlossaryIds } from './glossaryIds';

describe('findGlossaryIds', () => {
  it('finds an ID followed by a title', () => {
    expect(findGlossaryIds('C_FINELIA_PRESENT 님')).toEqual(['C_FINELIA_PRESENT']);
  });
  it('finds IDs glued to Korean particles', () => {
    expect(findGlossaryIds('C_AREL_YOUNG_CHILD가')).toEqual(['C_AREL_YOUNG_CHILD']);
    expect(findGlossaryIds('L_HOSPITAL에')).toEqual(['L_HOSPITAL']);
  });
  it('ignores clean text and ordinary capitals', () => {
    expect(findGlossaryIds('신경 쓰지 마.')).toEqual([]);
    expect(findGlossaryIds('OK, tell the CEO')).toEqual([]);
    expect(findGlossaryIds('')).toEqual([]);
    expect(findGlossaryIds(undefined)).toEqual([]);
  });
  it('ignores IDs inside a longer word and dedupes', () => {
    expect(findGlossaryIds('XC_FOO')).toEqual([]);
    expect(findGlossaryIds('C_A 와 C_A 와 I_B')).toEqual(['C_A', 'I_B']);
  });
  it('clears once the ID is edited out', () => {
    expect(findGlossaryIds('피넬리아 님')).toEqual([]);
  });
});

describe('splitGlossaryIds', () => {
  it('marks ID segments', () => {
    expect(splitGlossaryIds('a C_X b')).toEqual([
      { text: 'a ', isId: false },
      { text: 'C_X', isId: true },
      { text: ' b', isId: false },
    ]);
  });
});
