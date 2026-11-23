import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import terms from '../../../mithril-backend/app/core/rc3_step3_look_terms.json';
import {
  LOOK_CATEGORIES,
  categoryEntries,
  entryPattern,
  lookOf,
  sceneStateTerms,
  sheetLookText,
  withoutNotLook,
  type LookTermEntry,
} from './sheetLook';

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures');
const read = (name: string) => JSON.parse(fs.readFileSync(path.join(FIX, name), 'utf8'));

type Expected = { text: string; look: boolean | 'ambiguous'; kind?: string; reason: string };
/** Answers written from each phrase's meaning before the classifier was run (correctness). */
const expected = read('rc3_step3_look_expected.json') as {
  kindToCategory: Record<string, string>;
  cases: Expected[];
  heldOut: Expected[];
  knownLimitations: Array<{ text: string; expected: boolean }>;
};
/** A snapshot the backend copy generated (parity only: the page must give the same answers). */
const snapshot = read('rc3_step3_look_cases.json') as {
  patterns: { count: number; sha256: string };
  cases: Array<{ text: string; stated: boolean; categories: string[]; sceneStates: string[] }>;
};
/** What the guard must return, written from its rules before the guard was run (correctness). */
const guard = read('rc3_step3_guard_expected.json') as {
  cases: Array<{ input: string; output: string; leftOut: string[]; why: string }>;
};
const recorded = read('rc3_step3_regression/recorded_2026-11-20.json');
const liveLine = (id: string): string => recorded.cards.find((c: { id: string }) => c.id === id).description;

const TERMS = terms as unknown as {
  modifiers: Record<string, string[]>;
  particles: string[];
  look: Record<string, { ko?: string[]; en?: string[]; entries?: LookTermEntry[] }>;
  notLook: { hiddenFace: LookTermEntry[]; sceneSetting: LookTermEntry[] };
  sceneStates: { labels: Array<{ label: string; entries: LookTermEntry[] }> };
};
const known = new Set(expected.knownLimitations.map((k) => k.text));
const checked = (cases: Expected[]) => cases.filter((c) => c.look !== 'ambiguous' && !known.has(c.text));

/** The same probes as test_rc3_step3_look.py `_probes`. */
function probes(): Array<['look' | 'scene', string, string]> {
  const out: Array<['look' | 'scene', string, string]> = [];
  for (const name of LOOK_CATEGORIES) {
    for (const entry of categoryEntries(TERMS.look[name])) {
      if (entry.pattern !== undefined) {
        out.push(['look', name, entry.probe ?? '']);
        continue;
      }
      const term = entry.ko ?? entry.en ?? '';
      const words = [...(entry.beforeSets ?? []).flatMap((s) => TERMS.modifiers[s]), ...(entry.before ?? [])];
      if (words.length > 0) for (const w of words) out.push(['look', name, `${w} ${term}`]);
      else if (entry.afterWords?.length) {
        const particle = entry.afterParticles?.[0] ?? '';
        for (const w of entry.afterWords) out.push(['look', name, `${term}${particle} ${w}`]);
      } else out.push(['look', name, term]);
    }
  }
  for (const state of TERMS.sceneStates.labels) {
    for (const entry of state.entries) out.push(['scene', state.label, entry.probe ?? entry.ko ?? entry.en ?? '']);
  }
  return out;
}
const PROBES = probes();

describe('S3-004 a: answers written from meaning (correctness)', () => {
  it('loads the evidence', () => {
    expect(checked(expected.cases).length).toBeGreaterThanOrEqual(180);
    expect(expected.heldOut.length).toBeGreaterThanOrEqual(45);
    expect(PROBES.length).toBeGreaterThanOrEqual(500);
  });

  it.each(checked(expected.cases).map((c) => [`${c.look}: ${c.text}`, c] as const))('%s', (_name, c) => {
    const got = lookOf(c.text);
    expect(got.stated, c.reason).toBe(c.look);
    if (c.look === true) expect(got.categories, c.reason).toContain(expected.kindToCategory[c.kind ?? '']);
  });

  it.each(checked(expected.heldOut).map((c) => [`held out, ${c.look}: ${c.text}`, c] as const))('%s', (_name, c) => {
    const got = lookOf(c.text);
    expect(got.stated, c.reason).toBe(c.look);
    if (c.look === true) expect(got.categories, c.reason).toContain(expected.kindToCategory[c.kind ?? '']);
  });

  it('reads the review cases the owner named', () => {
    for (const text of ['청자켓', '롱코트', '머리가 긴 여자', '눈이 큰 소녀', '대머리', 'sunglasses', 'handsome']) {
      expect(lookOf(text).stated, text).toBe(true);
    }
    for (const text of ['반지하에 사는', '동네 반점 사장', '구두로 계약한', '피부과 전문의', '100m 달리기 선수', '경찰 조직 안의 mole', 'Cape Town']) {
      expect(lookOf(text).stated, text).toBe(false);
    }
    expect(lookOf('잘생긴 얼굴을 가린 남자')).toEqual({ stated: true, categories: ['face'] });
  });
});

describe('S3-004 a: the page agrees with the backend copy (parity, not correctness)', () => {
  it.each(snapshot.cases.map((c) => [JSON.stringify(c.text), c] as const))('%s', (_name, c) => {
    expect(lookOf(c.text)).toEqual({ stated: c.stated, categories: c.categories });
    expect(sceneStateTerms(c.text)).toEqual(c.sceneStates);
  });

  it('builds byte-identical patterns (hash of every pattern, in list order)', () => {
    const sources = [
      ...LOOK_CATEGORIES.flatMap((n) => categoryEntries(TERMS.look[n]).map(entryPattern)),
      ...[...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting].map(entryPattern),
      ...TERMS.sceneStates.labels.flatMap((s) => s.entries.map(entryPattern)),
    ];
    expect({
      count: sources.length,
      sha256: crypto.createHash('sha256').update(sources.join('\n'), 'utf8').digest('hex'),
    }).toEqual(snapshot.patterns);
  });

  it('builds the patterns as the backend builds them (test_rc3_step3_look.py asserts the same strings)', () => {
    const sp = '[ \\t\\n\\r\\f\\v\\u00a0\\u3000]';
    expect(entryPattern({ ko: '키', end: true })).toBe(`(?<![가-힣])키(?:${TERMS.particles.join('|')})?(?![가-힣])`);
    expect(entryPattern({ ko: '안경', notAfter: ['점'] })).toBe(`(?<![가-힣])안경(?!${sp}*(?:점))`);
    expect(entryPattern({ en: 't-shirt' })).toBe('(?<![A-Za-z])t-shirt(?![A-Za-z])');
  });
});

describe('S3-004 a: every list term finds itself (a self-check of the list, not of meaning)', () => {
  it.each(PROBES)('%s %s: %j', (kind, want, text) => {
    if (kind === 'look') expect(lookOf(text).categories).toContain(want);
    else expect(sceneStateTerms(text)).toContain(want);
  });

  it.each([...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting].map((e) => [e.probe ?? ''] as const))(
    'takes out the hidden-face or setting phrase %j',
    (probe) => {
      expect(withoutNotLook(probe, false)).not.toContain(probe);
    }
  );
});

describe('S3-004 a: the recorded character lines', () => {
  it('marks adult Narin, not adult Eunho; child Eunho is marked (a hidden face is not a look)', () => {
    expect(lookOf(liveLine('C_NARIN_PRESENT'))).toEqual({ stated: false, categories: [] });
    expect(lookOf(liveLine('C_EUNHO_PRESENT'))).toEqual({ stated: true, categories: ['identity', 'build'] });
    expect(lookOf(liveLine('C_EUNHO_CHILD')).stated).toBe(false);
    expect(lookOf(liveLine('C_NARIN_CHILD'))).toEqual({ stated: true, categories: ['outfit'] });
  });

  it('treats an empty or missing description as stating nothing', () => {
    expect(lookOf('')).toEqual({ stated: false, categories: [] });
    expect(lookOf(undefined)).toEqual({ stated: false, categories: [] });
  });
});

describe('S3-004 b: the guard, against outputs written from its rules (correctness)', () => {
  it.each(guard.cases.map((c) => [JSON.stringify(c.input), c] as const))('%s', (_name, c) => {
    const out = sheetLookText(c.input);
    expect(out.text, c.why).toBe(c.output);
    expect(out.leftOut.map((p) => p.part), c.why).toEqual(c.leftOut);
  });

  it('never shortens a clause: every left-out part is a whole clause, as written, and the rest is untouched', () => {
    for (const c of guard.cases) {
      const out = sheetLookText(c.input);
      for (const part of out.leftOut) {
        expect(c.input).toContain(part.part);
        expect(part.kept).toBeNull();
      }
      if (out.leftOut.length === 0) expect(out.text).toBe(c.input);
    }
  });

  it('only ever deletes: the output is the input with characters taken out, never added or changed', () => {
    const isSubsequence = (short: string, long: string) => {
      let k = 0;
      for (const ch of long) if (ch === short[k]) k += 1;
      return k === short.length;
    };
    for (const c of guard.cases) {
      const out = sheetLookText(c.input);
      expect(isSubsequence(out.text, c.input), c.input).toBe(true);
      const removed = c.input.length - out.text.length;
      expect(removed, c.input).toBeGreaterThanOrEqual(out.leftOut.reduce((n, p) => n + p.part.length, 0));
    }
  });

  it('never ends the kept text with a separator before the description\'s own ending', () => {
    for (const c of guard.cases) {
      const out = sheetLookText(c.input).text;
      if (out !== c.input) expect(out, c.input).not.toMatch(/[,;，；]\s*[.。]?\s*$/);
    }
  });

  it('never leaves a description empty, and never removes a clause holding a look', () => {
    for (const c of guard.cases) {
      const out = sheetLookText(c.input);
      if (c.input.trim() !== '') expect(out.text.trim()).not.toBe('');
      for (const part of out.leftOut) expect(lookOf(part.part).stated).toBe(false);
    }
  });

  it('loses nothing silently: apart from separators and spaces, every character removed is in a listed left-out part', () => {
    const SEP = /[ \t\n\r\f\v 　,;，；.。]/g;
    for (const c of guard.cases) {
      const out = sheetLookText(c.input);
      let rest = c.input;
      let from = 0;
      for (const part of out.leftOut) {
        const at = rest.indexOf(part.part, from);
        expect(at, `${c.input}: ${part.part}`).toBeGreaterThanOrEqual(0);
        rest = rest.slice(0, at) + rest.slice(at + part.part.length);
        from = at;
      }
      expect(rest.replace(SEP, ''), c.input).toBe(out.text.replace(SEP, ''));
    }
  });
});

describe('S3-004 b: adversarial combinations (Korean and English; modifiers, conjunctions, dependent clauses, punctuation, lines)', () => {
  // Every fragment is tagged with what the guard may do to it; the combinations are generated, not hand-picked.
  const look = ['검은 머리', 'Black hair.', '키 180cm', '긴 흑발', '큰 눈', '안경', 'red hair', '별명은 "곰"', '흉터(왼뺨)'];
  const personality = ['소심한 성격', '착한 성격이다', '성격은 차분함', 'shy', 'shy and timid'];
  const scene = ['꿈속 모습', '얼굴이 보이지 않음', 'face hidden in this scene'];
  const leansOn = ['마음 여린', '날씬한데', '키가 커서', '고집 센', '피부가 하얀', '검은 머리를', '흑발에', '어린 소년', 'tall and', 'black hair with'];
  const continues = ['그렇지만 금발', '그래도 금발', '하지만 금발', 'but tall', 'nevertheless tall', 'who rarely smiles', 'which is why she hides'];
  const seps = [', ', '; ', '\n', ',\n', '，'];
  const removable = new Set([...personality, ...scene]);
  const all = [...look, ...personality, ...scene, ...leansOn, ...continues];
  const BAD = ['. .', '..', ', .', ',,', ',.', ';.', ',\n', ' .', ', ,', '!.', '….', ', -', '\n,'];
  const combos: Array<[string, string, string, string, string]> = [];
  // The fragments of one combination differ, so a left-out part names exactly one of them.
  for (const a of all) for (const b of all) for (const s1 of seps) for (const c of [...look, ...continues, '']) {
    if (a === b || a === c || b === c) continue;
    combos.push([a, s1, b, c === '' ? '' : seps[(a.length + b.length) % seps.length], c]);
  }

  it('covers enough combinations', () => {
    expect(combos.length).toBeGreaterThan(30000);
  });

  it('removes only whole personality or scene fragments, never what a neighbour leans on or what a conjunction continues', () => {
    const failures: string[] = [];
    let removed = 0;
    for (const [a, s1, b, s2, c] of combos) {
      const input = a + s1 + b + s2 + c;
      const out = sheetLookText(input);
      const parts = out.leftOut.map((p) => p.part);
      if (parts.length > 0) removed += 1;
      const fragments = [a, b, c].filter((f) => f !== '');
      // Only a removable fragment, whole and as written, is ever left out.
      if (!parts.every((p) => removable.has(p) && fragments.includes(p))) failures.push(`part: ${JSON.stringify(input)}`);
      // b after a fragment that leans on it (no sentence stop between them) stays.
      if (leansOn.includes(a) && parts.includes(b)) failures.push(`leans: ${JSON.stringify(input)}`);
      // a or b followed by a fragment that continues it stays.
      if (continues.includes(b) && parts.includes(a)) failures.push(`continues: ${JSON.stringify(input)}`);
      if (continues.includes(c) && parts.includes(b)) failures.push(`continues: ${JSON.stringify(input)}`);
      // Nothing is ever added or reordered, and no new doubled or stray punctuation appears.
      let k = 0;
      for (const ch of input) if (ch === out.text[k]) k += 1;
      if (k !== out.text.length) failures.push(`order: ${JSON.stringify(input)}`);
      for (const mark of BAD) {
        if (out.text.split(mark).length > input.split(mark).length) failures.push(`${mark}: ${JSON.stringify(input)}`);
      }
      if (input.trim() !== '' && out.text.trim() === '') failures.push(`empty: ${JSON.stringify(input)}`);
    }
    expect(failures.slice(0, 20)).toEqual([]);
    // The guard still removes something in a fair share of them (it is conservative, not inert).
    expect(removed).toBeGreaterThan(2000);
  });

  it('keeps the description whole when its clauses are uncertain (an unclosed quotation or bracket, a stray closer)', () => {
    for (const [a, s1, b] of combos.filter(([, , , , c]) => c === '').slice(0, 2000)) {
      for (const broken of [`'${a}${s1}${b}`, `(${a}${s1}${b}`, `${a})${s1}${b}`, `“${a}${s1}${b}`, `「${a}${s1}${b}`]) {
        expect(sheetLookText(broken), broken).toEqual({ text: broken, leftOut: [] });
      }
    }
  });
});
