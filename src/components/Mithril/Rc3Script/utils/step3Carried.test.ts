/* eslint-disable mithril/no-raw-hangul -- Korean values stand in for record data (QA-S1 synthetic cast), not UI copy */
import { describe, expect, it } from 'vitest';

import { carriesSomething, englishCarried } from './step3Carried';

/**
 * PV12-F1: the page notes an outfit that says something is carried. The English rule is the composer's
 * (`mithril-backend/app/core/rc4_approved_look.carried`), on the same word list (`rc4_carry_words.json`).
 */

describe('an outfit that says something is carried', () => {
  it.fails.each([
    ['black cloak; carries a silver sword', ['carries a silver sword']],
    ['black cloak, carrying a lantern, boots', ['carrying a lantern']],
    ['black cloak; and holds a map', ['and holds a map']],
    ['Carries a staff', ['Carries a staff']],
    ['black cloak;carries a sword;wields an axe', ['carries a sword', 'wields an axe']],
  ])('finds the carrying clauses of %j as the composer does', (text, clauses) => {
    expect(englishCarried(text)).toEqual(clauses);
  });

  it.each(['black cloak', 'a cloak with a carrying strap', 'shareholds a coat', ''])('finds none in %j', (text) => {
    expect(englishCarried(text)).toEqual([]);
  });

  it.fails('reads either language', () => {
    expect(carriesSomething({ en: 'black cloak; carries a silver sword' })).toBe(true);
    expect(carriesSomething({ ko: '검은 망토, 은검을 들고 있다' })).toBe(true);
    expect(carriesSomething({ ko: '검은 망토에 은검을 쥐고' })).toBe(true);
  });

  it('reads a Korean carrying word only as a word, and nothing in an outfit that carries nothing', () => {
    expect(carriesSomething({ ko: '들고양이 무늬 망토' })).toBe(false);
    expect(carriesSomething({ ko: '검은 망토', en: 'black cloak' })).toBe(false);
    expect(carriesSomething(null)).toBe(false);
    expect(carriesSomething(undefined)).toBe(false);
  });
});
