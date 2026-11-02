import { describe, expect, it } from 'vitest';
import { buildReferenceList, selectReferenceSheets } from './referenceSelection';

const sheet = (id: string, imageUrl = `https://cdn/${id}.png`) => ({ id, name: id, imageUrl });

const HERO = sheet('C_HERO_ADULT');
const VILLAIN = sheet('C_VILLAIN_ADULT');
const SWORD = sheet('I_SWORD');
const SHEETS = [HERO, VILLAIN, SWORD];

describe('selectReferenceSheets', () => {
  it('puts the focus character first, then the rest of charactersFeatured', () => {
    const picked = selectReferenceSheets('', SHEETS, {
      focusCharacter: 'C_VILLAIN_ADULT',
      charactersFeatured: ['C_HERO_ADULT', 'C_VILLAIN_ADULT'],
    });
    expect(picked.map((p) => p.id)).toEqual(['C_VILLAIN_ADULT', 'C_HERO_ADULT']);
  });

  it('does not need the character to appear in the prompt text', () => {
    const picked = selectReferenceSheets('a figure turns', SHEETS, { charactersFeatured: ['C_HERO_ADULT'] });
    expect(picked.map((p) => p.sheet)).toEqual([HERO]);
  });

  it('adds items named in the prompt after the featured characters', () => {
    const picked = selectReferenceSheets('draws I_SWORD', SHEETS, { charactersFeatured: ['C_HERO_ADULT'] });
    expect(picked.map((p) => p.id)).toEqual(['C_HERO_ADULT', 'I_SWORD']);
  });

  it('binds the featured ID when the sheet differs only by state tag', () => {
    const picked = selectReferenceSheets('', [HERO], { charactersFeatured: ['C_HERO_CHILD'] });
    expect(picked).toEqual([{ sheet: HERO, id: 'C_HERO_CHILD' }]);
  });

  it('skips a featured ID with no sheet', () => {
    expect(selectReferenceSheets('', SHEETS, { charactersFeatured: ['C_NOBODY'] })).toEqual([]);
  });

  it('ignores plain-name entries and lets the prompt text decide', () => {
    const child = sheet('C_HERO_CHILD');
    const named = [{ ...child, name: '영웅' }, { ...HERO, name: '영웅' }];
    const picked = selectReferenceSheets('C_HERO_ADULT walks', named, { focusCharacter: '영웅', charactersFeatured: ['영웅'] });
    expect(picked.map((p) => p.id)).toEqual(['C_HERO_ADULT']);
  });

  it('falls back to the prompt text when there is no clip', () => {
    const picked = selectReferenceSheets('C_VILLAIN_ADULT and I_SWORD', SHEETS, null);
    expect(picked.map((p) => p.id)).toEqual(['C_VILLAIN_ADULT', 'I_SWORD']);
  });

  it('does not list a sheet twice when the prompt repeats a featured character', () => {
    const picked = selectReferenceSheets('C_HERO_ADULT', SHEETS, { charactersFeatured: ['C_HERO_ADULT'] });
    expect(picked).toHaveLength(1);
  });
});

describe('buildReferenceList', () => {
  const pick = (...sheets: typeof HERO[]) => sheets.map((s) => ({ sheet: s, id: s.id }));

  it('aligns ids with urls: null for start and uploads', () => {
    const list = buildReferenceList('https://cdn/start.png', pick(HERO), ['https://cdn/up.png'], '');
    expect(list.urls).toEqual(['https://cdn/start.png', HERO.imageUrl, 'https://cdn/up.png']);
    expect(list.ids).toEqual([null, 'C_HERO_ADULT', null]);
  });

  it('keeps ids aligned after dropping a duplicate url', () => {
    const list = buildReferenceList('https://cdn/start.png', pick(HERO), ['https://cdn/start.png', HERO.imageUrl, 'https://cdn/up.png'], '');
    expect(list.urls).toEqual(['https://cdn/start.png', HERO.imageUrl, 'https://cdn/up.png']);
    expect(list.ids).toEqual([null, 'C_HERO_ADULT', null]);
  });

  it('gives a sheet ID to the start frame when they share a url', () => {
    const list = buildReferenceList(HERO.imageUrl, pick(HERO), [], '');
    expect(list).toEqual({ urls: [HERO.imageUrl], ids: ['C_HERO_ADULT'] });
  });

  it('puts sheets bound by a placeholder ahead of unbound ones', () => {
    const list = buildReferenceList('https://cdn/start.png', pick(HERO, VILLAIN), [], 'the man from {C_VILLAIN_ADULT} runs');
    expect(list.ids).toEqual([null, 'C_VILLAIN_ADULT', 'C_HERO_ADULT']);
  });

  it('caps at 9 and drops uploads before sheets', () => {
    const uploads = Array.from({ length: 9 }, (_, i) => `https://cdn/up${i}.png`);
    const list = buildReferenceList('https://cdn/start.png', pick(HERO, VILLAIN), uploads, '');
    expect(list.urls).toHaveLength(9);
    expect(list.ids.slice(0, 3)).toEqual([null, 'C_HERO_ADULT', 'C_VILLAIN_ADULT']);
    expect(list.urls).not.toContain('https://cdn/up7.png');
  });
});
