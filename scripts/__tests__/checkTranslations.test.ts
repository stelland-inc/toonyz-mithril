import { describe, expect, it } from 'vitest';
import {
  checkTranslations,
  checkTranslationsFile,
  findUnreferencedKeys,
  requiredMithrilKeys,
} from '../lib/checkTranslations';
import { buildDictionary, parseCsv } from '@/utils/phrases';
import fs from 'fs';
import { TRANSLATIONS_CSV } from '../lib/checkTranslations';

const HEADER = 'tsx,ko,ja,en,zh-TW,zh-CN,th,id,vi,ar';

describe('parseCsv (RFC 4180)', () => {
  it('keeps commas inside quoted fields', () => {
    const rows = parseCsv(`${HEADER}\nk,"가, 나",,"a, b"\n`);
    expect(rows[1]).toEqual(['k', '가, 나', '', 'a, b']);
  });

  it('unescapes doubled quotes', () => {
    const rows = parseCsv(`${HEADER}\nk,"그는 ""안녕"" 이라 했다",,he said ""\n`);
    expect(rows[1][1]).toBe('그는 "안녕" 이라 했다');
  });

  it('handles CRLF line endings and a trailing newline', () => {
    const rows = parseCsv(`${HEADER}\r\na,b,c,d\r\n`);
    expect(rows).toHaveLength(2);
    expect(rows[1]).toEqual(['a', 'b', 'c', 'd']);
  });

  it('maps short rows onto the header without shifting en', () => {
    const dictionary = buildDictionary(`${HEADER}\nk,코,,English\n`);
    expect(dictionary.k.ko).toBe('코');
    expect(dictionary.k.en).toBe('English');
    expect(dictionary.k.ar).toBe('');
  });
});

describe('checkTranslations', () => {
  it('reports duplicate keys', () => {
    const errors = checkTranslations(`${HEADER}\ndup,코,,En\ndup,코2,,En2\n`);
    expect(errors.some((e) => e.includes('duplicate key "dup"'))).toBe(true);
  });

  it('reports an empty en value', () => {
    const errors = checkTranslations(`${HEADER}\nk,코,,\n`);
    expect(errors.some((e) => e.includes('empty "en" value'))).toBe(true);
  });

  it('reports a row with more fields than the header', () => {
    const wide = `${HEADER}\nk,${Array(11).fill('x').join(',')}\n`;
    expect(checkTranslations(wide).some((e) => e.includes('shifting columns'))).toBe(true);
  });
});

describe('findUnreferencedKeys', () => {
  const csv = `${HEADER}\nused,코,,Used\ndead,코,,Dead\nromancefantasy,로판,,Romance Fantasy\ngl,GL,,GL\n`;

  it('reports a key nothing in src refers to', () => {
    expect(findUnreferencedKeys(csv, new Set(['used']))).toEqual(['dead', 'romancefantasy']);
  });

  it('treats a lowercase twin of a referenced key as used', () => {
    // The consumer site looks genres up as `webnovel.genre.toLowerCase()`.
    expect(findUnreferencedKeys(csv, new Set(['used', 'romanceFantasy']))).toEqual(['dead']);
  });

  it('never reports a key that is only reachable at runtime', () => {
    expect(findUnreferencedKeys(csv, new Set())).not.toContain('gl');
  });
});

describe('public/translations.csv', () => {
  it('has no defects', () => {
    expect(checkTranslationsFile().errors).toEqual([]);
  });

  it('resolves a real ko and en name for every project type and stage', () => {
    const dictionary = buildDictionary(fs.readFileSync(TRANSLATIONS_CSV, 'utf8'));
    for (const key of requiredMithrilKeys()) {
      expect(dictionary[key]?.ko, `ko for ${key}`).toBeTruthy();
      expect(dictionary[key]?.en, `en for ${key}`).toBeTruthy();
    }
  });
});
