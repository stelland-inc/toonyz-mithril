import { describe, expect, it } from 'vitest';
import { scenesOf } from '../../Rc3Script/utils/screenplay';
import { characterCandidates, characterPicks, matchRoster, placeCandidates, placePicks, type RunPanels } from '../comicPanels';
import { panelMeasures, type ComicSourcePanel } from '../comicText';

const panel = (pageId: string, characterIds: string[], fields: Partial<ComicSourcePanel> = {}): ComicSourcePanel => ({
  pageId, pageImageUrl: `${pageId}.png`, box: [0, 0, 100, 100], characterIds, sfx: [], ...fields,
});
const entry = (id: string, name: string) => ({ id, name, description: '', referencePageId: 'p', referenceBox: [] });
const ids = (panels: ComicSourcePanel[]) => panels.map((p) => p.pageId);
const scene = (location_ref: string, ...beats: Array<[string[], number[]]>) => ({
  location_ref,
  beats: beats.map(([actor_refs, at]) => ({ actor_refs, source_refs: at.map((n) => `P${String(n).padStart(4, '0')}`) })),
});

describe('matching a character to the roster (E4)', () => {
  const roster = [entry('R1', '아 론'), entry('R2', 'Via'), entry('R3', 'V ia')];
  it('ignores spaces, and leaves none or two open', () => {
    expect(matchRoster('아론', roster)?.id).toBe('R1');
    expect(matchRoster('Nox', roster)).toBeNull();
    expect(matchRoster('Via', roster)).toBeNull();
  });
  it("keeps a person's choice", () => {
    expect(matchRoster('Via', roster, 'R3')?.id).toBe('R3');
    expect(matchRoster('아론', roster, '')).toBeNull();
  });
});

describe("a character's panels (E5, E6, P4)", () => {
  const panels: RunPanels = [
    panel('kid', ['R']),
    panel('adultWords', ['R'], { words: 5, box: [0, 0, 900, 900] }),
    panel('adultSmall', ['R'], { words: 0 }),
    panel('adultBig', ['R'], { box: [0, 0, 500, 500] }),
    panel('both', ['R', 'S'], { box: [0, 0, 1000, 1000] }),
    panel('other', ['S']),
  ];
  const scenes = scenesOf({ scenes: [scene('L', [['CHILD'], [1]], [['ADULT'], [2, 3, 4]], [['ADULT'], [4, 5, 6, 99]])] });

  it('keeps a child and an adult of one name apart, best first', () => {
    expect(ids(characterCandidates(panels, scenes, 'CHILD', 'R').panels)).toEqual(['kid']);
    const adult = characterCandidates(panels, scenes, 'ADULT', 'R');
    expect(ids(adult.panels)).toEqual(['adultBig', 'adultSmall', 'adultWords', 'both']);
    expect(adult.otherVersion).toBe(false);
    expect(ids(characterPicks(adult.panels, 'R'))).toEqual(['adultBig', 'adultSmall', 'adultWords']);
    expect(ids(characterPicks(adult.panels, 'R', 1))).toEqual(['adultBig']);
    expect(characterPicks(adult.panels, 'R', -1)).toEqual([]);
  });

  it('falls back to every panel showing them, marked', () => {
    const found = characterCandidates(panels, scenes, 'NOBODY', 'R');
    expect(found.panels).toHaveLength(5);
    expect(found.otherVersion).toBe(true);
  });

  it('never picks a panel with other people', () => {
    const found = characterCandidates([panels[4]], scenes, 'CHILD', 'R');
    expect(ids(found.panels)).toEqual(['both']);
    expect(characterPicks(found.panels, 'R')).toEqual([]);
  });

  it('skips a panel whose page is gone, and has none without panels', () => {
    expect(ids(characterCandidates([null, panels[2]], scenes, 'ADULT', 'R').panels)).toEqual(['adultSmall']);
    expect(characterCandidates([], scenes, 'ADULT', 'R')).toEqual({ panels: [], otherVersion: false });
  });
});

describe("a place's panels (E7)", () => {
  const scenes = scenesOf({ scenes: [scene('L1', [[], [1, 2]]), scene('L2', [[], [3]])] });
  it('puts empty panels first and picks only those', () => {
    const found = placeCandidates([panel('a', ['R']), panel('b', []), panel('c', [])], scenes, 'L1');
    expect(ids(found)).toEqual(['b', 'a']);
    expect(ids(placePicks(found))).toEqual(['b']);
  });
  it('offers, but does not pick, panels that all show people', () => {
    const found = placeCandidates([panel('a', ['R']), panel('b', ['S'])], scenes, 'L1');
    expect(found).toHaveLength(2);
    expect(placePicks(found)).toEqual([]);
  });
});

describe('ranking and measures (E6, E7)', () => {
  const scenes = scenesOf({ scenes: [scene('L', [[], [1, 2]])] });
  const wide = panel('wide', [], { box: [0, 0, 100, 1000], size: [100, 10] });
  const tall = panel('tall', [], { box: [0, 0, 200, 200], size: [200, 200] });
  it('uses pixels when every panel has them, else boxes', () => {
    expect(ids(placeCandidates([wide, tall], scenes, 'L'))).toEqual(['tall', 'wide']);
    expect(ids(placeCandidates([{ ...wide, size: undefined }, tall], scenes, 'L'))).toEqual(['wide', 'tall']);
  });
  it('counts letters and pixels, without a size for a page that has none', () => {
    const read = { box: [0, 0, 500, 250], lines: [{ kind: 'speech' as const, text: 'a b', check: false }, { kind: 'sfx' as const, text: 'cd', check: false }] };
    expect(panelMeasures(read, 800, 1000)).toEqual({ words: 4, size: [200, 500] });
    expect(panelMeasures(read)).toEqual({ words: 4, size: undefined });
  });
});
