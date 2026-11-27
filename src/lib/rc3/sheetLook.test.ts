import crypto from 'crypto';
import fs from 'fs';
import path from 'path';
import { describe, expect, it } from 'vitest';

import terms from '../../../mithril-backend/app/core/rc3_step3_look_terms.json';
import {
  LOOK_CATEGORIES,
  categoryEntries,
  englishForms,
  entryPattern,
  lookChunks,
  lookOf,
  patternSources,
  sceneStateTerms,
  sheetLookText,
  stemEndings,
  withoutExclusions,
  withoutNotLook,
  type LookTermEntry,
} from './sheetLook';

const FIX = path.join(process.cwd(), 'mithril-backend/tests/fixtures');
const read = (name: string) => JSON.parse(fs.readFileSync(path.join(FIX, name), 'utf8'));

type Expected = {
  id?: string;
  text: string;
  look?: boolean | 'ambiguous';
  step3?: boolean;
  kind?: string;
  cat?: string;
  notCategory?: string;
  strictlyNew?: boolean;
  reason?: string;
};
type Limitation = { group?: string; text: string; expected: boolean; classifierGave: unknown };
/** Answers written from each phrase's meaning before the classifier was run (correctness). */
const expected = read('rc3_step3_look_expected.json') as {
  kindToCategory: Record<string, string>;
  cases: Expected[];
  heldOut: Expected[];
  heldOutCp0: Expected[];
  heldOutCp21: Expected[];
  typicalR1: Array<Expected & { tag: string }>;
  knownLimitations: Limitation[];
  resolvedLimitations: Array<{ text: string; expected: boolean; classifierGivesNow: unknown }>;
  baselines: Record<string, number>;
};
/** A snapshot the backend copy generated (parity only: the page must give the same answers). */
const snapshot = read('rc3_step3_look_cases.json') as {
  patterns: { count: number; sha256: string };
  generated: Record<string, { count: number; sha256: string }>;
  cases: Array<{ text: string; stated: boolean; categories: string[]; sceneStates: string[] }>;
};
/** What the guard must return, written from its rules before the guard was run (correctness). */
const guard = read('rc3_step3_guard_expected.json') as {
  // S3-004b CP4.3: `faceHidden` marks a case run with the face-hidden constraint confirmed (O-12).
  cases: Array<{ input: string; output: string; leftOut: string[]; why: string; faceHidden?: boolean }>;
};
/** A fixture case through the guard, with the constraint state it was written for. */
const guarded = (c: { input: string; faceHidden?: boolean }) => sheetLookText(c.input, { faceHidden: c.faceHidden });
const recorded = read('rc3_step3_regression/recorded_2026-11-20.json');
const liveLine = (id: string): string => recorded.cards.find((c: { id: string }) => c.id === id).description;

const TERMS = terms as unknown as {
  modifiers: Record<string, string[]>;
  particles: string[];
  copulas: string[];
  vowelCopulas: string[];
  particleStacks: string[];
  compoundSuffixes: string[];
  stemEndings: string[];
  enVerbContext: string[];
  enVerbBases: string[];
  look: Record<string, { ko?: string[]; en?: string[]; entries?: LookTermEntry[] }>;
  lookExclusions: LookTermEntry[];
  notLook: { hiddenFace: LookTermEntry[]; sceneSetting: LookTermEntry[] };
  sceneStates: { labels: Array<{ label: string; entries: LookTermEntry[] }> };
};
type Group = 'cases' | 'heldOut' | 'heldOutCp0' | 'heldOutCp21';
const known = new Set(expected.knownLimitations.map((k) => `${k.group ?? 'heldOut'}\u0000${k.text}`));
/** `look` (fix pass 2, CP2.1 groups) or `step3` (the CP0 cases, kept as written). */
const want = (c: Expected) => (c.look !== undefined ? c.look : c.step3);
const category = (c: Expected) => (c.kind !== undefined ? expected.kindToCategory[c.kind] : c.cat);
const right = (c: Expected): boolean => {
  const got = lookOf(c.text);
  if (got.stated !== want(c)) return false;
  if (want(c) === true && !got.categories.includes(category(c) as never)) return false;
  return c.notCategory === undefined || !got.categories.includes(c.notCategory as never);
};
const checked = (group: Group) =>
  expected[group].filter((c) => want(c) !== 'ambiguous' && !known.has(`${group}\u0000${c.text}`));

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

type Generated = { category: string; entry: number; text: string; match: boolean };
const NEIGHBOUR = '뷁';
/** Two particles in a row that no list allows (O-5: no arbitrary stacking). */
const UNLISTED_STACK = '도가';
/**
 * The same generated cases as `rc3_step3_look.generated_cases` (S3-004a CP2.2): every vocabulary unit with the forms
 * the O-5 rules allow (positive) and the neighbours they rule out (negative), in list order.
 */
/** A Hangul syllable with no final consonant at the end (as `rc3_step3_look._vowel_final`). */
const vowelFinal = (word: string): boolean => {
  const code = word === '' ? -1 : word.charCodeAt(word.length - 1) - 0xac00;
  return code >= 0 && code < 11172 && code % 28 === 0;
};

function generatedCases(): Generated[] {
  const out: Generated[] = [];
  const blocked = (form: string, entry: LookTermEntry) =>
    (entry.notRightAfter ?? []).some((w) => form.startsWith(w)) ||
    (entry.notAfter ?? []).some((w) => form.replaceAll(' ', '').startsWith(w.replaceAll(' ', '')));
  for (const name of LOOK_CATEGORIES) {
    categoryEntries(TERMS.look[name]).forEach((entry, index) => {
      const add = (text: string, match: boolean) => out.push({ category: name, entry: index, text, match });
      if (entry.pattern !== undefined) {
        add(entry.probe ?? '', true);
        return;
      }
      const term = entry.ko ?? entry.en ?? '';
      const words = [...(entry.beforeSets ?? []).flatMap((s) => TERMS.modifiers[s]), ...(entry.before ?? [])];
      const bases =
        words.length > 0
          ? words.map((w) => `${w} ${term}`)
          : entry.afterWords?.length
            ? (entry.afterParticles?.length ? entry.afterParticles : ['']).flatMap((p) => entry.afterWords!.map((w) => `${term}${p} ${w}`))
            : [term];
      const needs = Boolean(entry.needsForm);
      const vowel = entry.ko !== undefined && !entry.stem && vowelFinal(entry.ko);
      const forms = [...TERMS.particles, ...TERMS.copulas, ...(vowel ? TERMS.vowelCopulas : []), ...TERMS.particleStacks];
      // A needsForm term stands only with a particle form after it (가면을), so the bare term is a negative.
      const first = needs ? forms[0] : '';
      for (const base of bases) {
        add(base, !needs);
        for (const space of ['\u00a0', '\u3000']) if (base.includes(' ')) add(base.replaceAll(' ', space), !needs);
        if (entry.en !== undefined) {
          add(base.toUpperCase(), true);
          add(`${base}의`, true);
          add(`(${base})`, true);
          add(`x${base}`, false);
          add(`${base}x`, false);
          for (const word of entry.notAfter ?? []) add(`${base} ${word}`, false);
          continue;
        }
        if (!entry.afterWords?.length) {
          const joins = entry.stem ? stemEndings(entry) : needs ? [] : TERMS.compoundSuffixes;
          for (const form of [...joins, ...forms]) add(base + form, !blocked(form, entry));
          // The vowel copulas never follow a final consonant or a stem (흑발다, 날씬다).
          if (!vowel) for (const form of TERMS.vowelCopulas) add(base + form, false);
          add(base + NEIGHBOUR, false);
          add(base + UNLISTED_STACK, false);
        }
        if (!entry.inside) add(NEIGHBOUR + base + first, bases.some((b) => b !== base && base.endsWith(` ${b}`)));
        for (const word of entry.notBefore ?? []) add(`${word} ${base}${first}`, false);
      }
    });
  }
  return out;
}
const GENERATED = generatedCases();
/** sha256 of the guard's 136 look-noun words (sorted, one per line) on d49773fa, before CP2.1. */
const LOOK_NOUN_WORDS_SHA256 = 'a3d15e96918935c191d5e4b919db386005dad0867f74d3f1e787c035f1c3df55';

describe('S3-004 a: answers written from meaning (correctness)', () => {
  it('loads the evidence', () => {
    expect(checked('cases').length).toBeGreaterThanOrEqual(240);
    expect(expected.heldOut.length).toBeGreaterThanOrEqual(45);
    expect(expected.heldOutCp0).toHaveLength(27);
    expect(expected.heldOutCp21.length).toBeGreaterThanOrEqual(32);
    expect(PROBES.length).toBeGreaterThanOrEqual(500);
    expect(GENERATED.length).toBeGreaterThanOrEqual(25000);
  });

  it.each(checked('cases').map((c) => [`${c.look}: ${c.text}`, c] as const))('%s', (_name, c) => {
    const got = lookOf(c.text);
    expect(got.stated, c.reason).toBe(c.look);
    if (c.look === true) expect(got.categories, c.reason).toContain(category(c));
    if (c.notCategory !== undefined) expect(got.categories, c.reason).not.toContain(c.notCategory);
  });

  it.each((['heldOut', 'heldOutCp0', 'heldOutCp21'] as const).flatMap((g) => checked(g).map((c) => [`${g}: ${c.text}`, c] as const)))(
    'held out, %s',
    (_name, c) => {
      expect(right(c), c.reason ?? c.text).toBe(true);
    }
  );

  const score = (group: Group) => expected[group].filter((c) => want(c) !== 'ambiguous' && right(c)).length;
  it.each(['heldOut', 'heldOutCp0'] as const)('%s does not fall below its baseline', (group) => {
    expect(score(group)).toBeGreaterThanOrEqual(expected.baselines[group]);
  });
  it('the strictly new CP0 cases do not fall below their baseline', () => {
    const fresh = expected.heldOutCp0.filter((c) => c.strictlyNew);
    expect(fresh).toHaveLength(26);
    expect(fresh.filter(right).length).toBeGreaterThanOrEqual(expected.baselines.heldOutCp0StrictlyNew);
  });
  // Owner-accepted on 2026-11-23 (test_rc3_step3_look.py CP21_REGRESSION): heldOutCp21 is 27/32 under O-5, below its
  // pre-CP2.1 baseline of 28 (흉터투성이, 금발에다 주근깨투성이; both in knownLimitations). Strict on purpose: reaching
  // 28 again fails the run, so a score change gets an explicit review. A drop below 27 fails the immutable floor below.
  it.fails('heldOutCp21 stays at the owner-accepted 27/32 (strict sentinel: reaching the old baseline 28 needs review)', () => {
    expect(score('heldOutCp21')).toBeGreaterThanOrEqual(expected.baselines.heldOutCp21);
  });

  it('every known limitation is a current miss of its held-out case, as recorded', () => {
    for (const limit of expected.knownLimitations) {
      const group = (limit.group ?? 'heldOut') as Group;
      const c = expected[group].find((x) => x.text === limit.text)!;
      expect(want(c), limit.text).toBe(limit.expected);
      expect(lookOf(limit.text), limit.text).toEqual(limit.classifierGave);
      expect(right(c), `no longer a miss: ${limit.text}`).toBe(false);
    }
    for (const fixed of expected.resolvedLimitations) {
      expect(lookOf(fixed.text), fixed.text).toEqual(fixed.classifierGivesNow);
      expect(lookOf(fixed.text).stated, fixed.text).toBe(fixed.expected);
    }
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

  it('builds byte-identical patterns (hash of every pattern, the lasting-mark mask and the flags, in list order)', () => {
    const sources = patternSources();
    expect({
      count: sources.length,
      sha256: crypto.createHash('sha256').update(sources.join('\n'), 'utf8').digest('hex'),
    }).toEqual(snapshot.patterns);
  });

  it('gives the backend’s answers on every generated case (digest per category)', () => {
    const lines: Record<string, string[]> = Object.fromEntries(LOOK_CATEGORIES.map((n) => [n, []]));
    for (const c of GENERATED) {
      const got = lookOf(c.text);
      lines[c.category].push(JSON.stringify([c.text, got.stated, got.categories]));
    }
    const digest = Object.fromEntries(
      Object.entries(lines).map(([n, rows]) => [
        n,
        { count: rows.length, sha256: crypto.createHash('sha256').update(rows.map((r) => `${r}\n`).join(''), 'utf8').digest('hex') },
      ])
    );
    expect(digest).toEqual(snapshot.generated);
  });

  it('builds the patterns as the backend builds them (test_rc3_step3_look.py asserts the same strings)', () => {
    const sp = '[ \\t\\n\\r\\f\\v\\u00a0\\u3000]';
    const sorted = (words: string[]) => [...words].sort((a, b) => b.length - a.length).join('|');
    const forms = sorted([...TERMS.particleStacks, ...TERMS.copulas, ...TERMS.particles]);
    const vowel = sorted([...TERMS.particleStacks, ...TERMS.copulas, ...TERMS.vowelCopulas, ...TERMS.particles]);
    // 흑발 ends in a final consonant: no vowel copula after it; after the suffix 머리 (no final consonant) they may follow.
    const joins = `(?:머리)(?:${vowel})?|(?:차림|컷)(?:${forms})?`;
    expect(entryPattern({ ko: '흑발', end: true })).toBe(`(?<![가-힣])흑발(?:${joins}|(?:${forms}))?(?![가-힣])`);
    expect(entryPattern({ ko: '미녀', end: true })).toBe(`(?<![가-힣])미녀(?:${joins}|(?:${vowel}))?(?![가-힣])`);
    expect(entryPattern({ ko: '가면', end: true, needsForm: true })).toBe(`(?<![가-힣])가면(?:${forms})(?![가-힣])`);
    expect(entryPattern({ ko: '날씬', stem: true })).toBe(`(?<![가-힣])날씬(?:${TERMS.stemEndings.join('|')})?(?:${forms})?(?![가-힣])`);
    expect(entryPattern({ ko: '안경', notAfter: ['점'] })).toBe(`(?<![가-힣])안경(?!${sp}*(?:점))`);
    expect(entryPattern({ en: 't-shirt' })).toBe('(?<![A-Za-z])t-shirt(?![A-Za-z])');
    // Generated in order (-s forms, then -ed forms), never repeating a listed term ("dresses" is listed here).
    expect(englishForms({ en: ['dresses'], enForms: { s: ['dress', 'jacket'], ed: ['dimple', 'dress'] } })).toEqual([
      'jackets',
      'dimpled',
      'dressed',
    ]);
  });
});

describe('S3-004 a: every list term finds itself (a self-check of the list, not of meaning)', () => {
  it.each(PROBES)('%s %s: %j', (kind, wanted, text) => {
    if (kind === 'look') expect(lookOf(text).categories).toContain(wanted);
    else expect(sceneStateTerms(text)).toContain(wanted);
  });

  it.each([...TERMS.notLook.hiddenFace, ...TERMS.notLook.sceneSetting].map((e) => [e.probe ?? ''] as const))(
    'takes out the hidden-face or setting phrase %j',
    (probe) => {
      expect(withoutNotLook(probe, false)).not.toContain(probe);
    }
  );
});

describe('S3-004 a CP2.2: every vocabulary unit, generated (O-5 rules)', () => {
  it('every generated case is found or ruled out by its own entry', () => {
    const patterns = new Map<string, RegExp>();
    const wrong: Generated[] = [];
    for (const c of GENERATED) {
      const key = `${c.category}:${c.entry}`;
      if (!patterns.has(key)) patterns.set(key, new RegExp(entryPattern(categoryEntries(TERMS.look[c.category])[c.entry]), 'i'));
      if (patterns.get(key)!.test(c.text) !== c.match) wrong.push(c);
    }
    expect(wrong.slice(0, 20)).toEqual([]);
  });

  it('every generated positive is read as its category', () => {
    const wrong = GENERATED.filter((c) => c.match && !lookOf(c.text).categories.includes(c.category as never));
    expect(wrong.slice(0, 20)).toEqual([]);
  });

  it('every vocabulary unit is generated (0 untested units)', () => {
    const units = new Set(GENERATED.map((c) => `${c.category}:${c.entry}`));
    for (const name of LOOK_CATEGORIES) {
      categoryEntries(TERMS.look[name]).forEach((_, index) => expect(units.has(`${name}:${index}`), `${name}:${index}`).toBe(true));
    }
  });

  it('every Korean look term ends its word (the O-5 default); an afterWords entry is bounded by what it requires next', () => {
    for (const name of LOOK_CATEGORIES) {
      for (const entry of categoryEntries(TERMS.look[name])) {
        if (entry.ko === undefined || entry.pattern !== undefined) continue;
        // Fix pass, B-3: as on 77dfb984 (키가큰, 머리가긴).
        if (entry.afterWords?.length) {
          expect(entry.end, entry.ko).toBeUndefined();
          expect(entryPattern(entry), entry.ko).not.toMatch(/\(\?!\[가-힣\]\)$/);
        } else expect(entryPattern(entry), entry.ko).toMatch(/\(\?!\[가-힣\]\)$/);
      }
    }
  });

  it('every generated English form keeps its base entry’s exclusions; only verb-base forms get the verb context (B-4, F-2)', () => {
    const formsOf = (w: string) => [w + (/(?:s|x|z|ch|sh)$/.test(w) ? 'es' : 's'), w + (w.endsWith('e') ? 'd' : 'ed')];
    const verbForms = new Set(TERMS.enVerbBases.flatMap(formsOf));
    let verb = 0;
    let noun = 0;
    for (const name of LOOK_CATEGORIES) {
      const category = TERMS.look[name] as Parameters<typeof englishForms>[0];
      const generated = categoryEntries(category).filter((e) => e.en !== undefined && englishForms(category).includes(e.en));
      expect(generated).toHaveLength(englishForms(category).length);
      const bases = new Map((category.entries ?? []).filter((e) => e.en !== undefined).map((e) => [e.en!, e] as const));
      for (const entry of generated) {
        if (verbForms.has(entry.en!)) {
          for (const word of TERMS.enVerbContext) expect(entry.notAfter, entry.en).toContain(word);
          verb += 1;
        } else {
          for (const word of TERMS.enVerbContext) expect(entry.notAfter ?? [], entry.en).not.toContain(word);
          noun += 1;
        }
        const base = [...bases.keys()].find((x) => entry.en === `${x}s` || entry.en === `${x}es`);
        for (const word of (base && bases.get(base)?.notAfter) || []) expect(entry.notAfter, entry.en).toContain(word);
      }
    }
    expect(verb).toBeGreaterThanOrEqual(8);
    expect(noun).toBeGreaterThanOrEqual(20);
  });

  it('the guard’s look-noun words are the ones it had before CP2.1 (CP2.3: the guard does not drift with the lists)', () => {
    // sheetLook.ts LOOK_NOUN_END: the one-word Korean terms of the guard's lookNounCategories. A change here changes
    // which clauses the guard may remove (leansOnNext), so it needs its own review: update the hash only with one.
    const guardLists = (terms as unknown as { guard: { lookNounCategories: string[] } }).guard;
    const words = [
      ...new Set(
        guardLists.lookNounCategories
          .flatMap((name) => categoryEntries(TERMS.look[name]))
          .map((entry) => entry.ko)
          .filter((term): term is string => typeof term === 'string' && term !== '' && !term.includes(' '))
      ),
    ].sort();
    expect(words).toHaveLength(136);
    expect(crypto.createHash('sha256').update(words.join('\n'), 'utf8').digest('hex')).toBe(LOOK_NOUN_WORDS_SHA256);
  });

  it('the exclusions are read by the look check only, not by the hidden-face and scene phrases or the guard', () => {
    for (const text of ['머리가 좋은 천재', 'follows suit', '목이 마른 나그네']) {
      expect(withoutExclusions(text)).not.toBe(text);
      expect(withoutNotLook(text)).toBe(text);
      expect(withoutNotLook(text, false)).toBe(text);
    }
    // A clause that is only an exclusion phrase is neither a personality nor a scene clause: the guard keeps it.
    expect(sheetLookText('검은 머리, 머리가 좋은 천재')).toEqual({ text: '검은 머리, 머리가 좋은 천재', leftOut: [] });
  });
});

describe('S3-004 a CP2.1 fix pass: the prompt guard never reads the look exclusions (N-1)', () => {
  const phrases = TERMS.lookExclusions.map((e) => e.ko ?? e.en ?? '');

  it('no exclusion phrase reaches the hidden-face and scene mask (NOT_LOOK), with or without the face kept', () => {
    expect(phrases.length).toBeGreaterThanOrEqual(26);
    for (const text of phrases) {
      expect(withoutExclusions(text), text).not.toBe(text);
      expect(withoutNotLook(text), text).toBe(text);
      expect(withoutNotLook(text, false), text).toBe(text);
    }
  });

  it('the guard keeps every exclusion phrase as a clause, before and after a look clause', () => {
    // If sceneClause read the exclusions, these whole clauses would be left out as scene text (follows suit, 마른하늘).
    for (const text of [...phrases, 'follows suit', '마른하늘']) {
      for (const input of [`검은 머리, ${text}`, `${text}, 검은 머리`, `Black hair, ${text}`]) {
        expect(sheetLookText(input), input).toEqual({ text: input, leftOut: [] });
      }
    }
  });

  it('in the source, only lookOf calls withoutExclusions, and neither NOT_LOOK nor sceneClause names the exclusions', () => {
    const source = fs.readFileSync(path.join(process.cwd(), 'src/lib/rc3/sheetLook.ts'), 'utf8');
    const calls = [...source.matchAll(/withoutExclusions\(/g)].length;
    expect(calls, 'the definition and the one call in lookOf').toBe(2);
    const lookOfBody = source.slice(source.indexOf('export function lookOf('), source.indexOf('export function sceneStateTerms('));
    expect(lookOfBody).toContain('withoutExclusions(');
    const notLookLine = source.split('\n').find((l) => l.startsWith('const NOT_LOOK = '))!;
    expect(notLookLine).not.toMatch(/xclusion/);
    const sceneClause = source.slice(source.indexOf('function sceneClause('), source.indexOf('export type LeftOutReason'));
    expect(sceneClause.length).toBeGreaterThan(50);
    expect(sceneClause).not.toMatch(/xclusion|EXCLUSIONS|lookOf/);
  });
});

describe('S3-004 a CP2.1 fourth correction (H-1): every bare-가면 terminator, alone', () => {
  // Read from the list itself (as test_rc3_step3_look.py `_bare_mask_terminators`): the punctuation may follow horizontal
  // spaces; the quotes count only directly after 가면 (G-2); a line break also ends it (G-1).
  // Parsed inside the test, not while the suite is collected: a pattern that lost a part fails these assertions instead
  // of stopping the whole file from loading (fifth correction, I-3).
  const terminators = () => {
    const pattern = (TERMS.look.outfit.entries ?? []).find((e) => e.probe === '가면')?.pattern ?? '';
    const punctuation = [...(pattern.split('[^ \\t\\n\\r\\f\\v\\u00a0\\u3000')[1]?.split(']))')[0].replace('\\]', ']') ?? '')];
    const quotes = [...(pattern.split('(?=[')[1]?.split('])')[0] ?? '')];
    return { punctuation, quotes };
  };

  // The supported terminators, pinned. Each isolated case below runs on this list, so removing a mark or quote from
  // the implementation fails that mark's own case (and the equality test), not only the pattern hash.
  const supportedPunctuation = [...',.;:!?…)]」』/·。、，．！？：；）】〉》'];
  const supportedQuotes = [...'"\'“”‘’'];

  it('the terminators are the 25 marks and the 6 quotes', () => {
    const { punctuation, quotes } = terminators();
    expect(punctuation).toEqual(supportedPunctuation);
    expect(new Set(supportedPunctuation).size).toBe(25);
    expect(quotes).toEqual(supportedQuotes);
  });

  // No colour word or other look word anywhere: only the mark makes 가면 the noun. Removing a mark fails its case.
  it.each(supportedPunctuation)('the mark %j alone ends a bare 가면 (and not a verbal one)', (mark) => {
    expect(lookOf(`상징은 가면${mark}`).categories).toEqual(['outfit']);
    expect(lookOf(`상징은 가면 ${mark}`).categories).toEqual(['outfit']);
    expect(lookOf(`학교에 가면${mark}`).stated).toBe(false);
  });

  it.each(supportedQuotes)('the quote %j ends a bare 가면 only directly after it', (quote) => {
    expect(lookOf(`상징은 가면${quote}`).categories).toEqual(['outfit']);
    expect(lookOf(`시간이 가면 ${quote}괜찮아${quote}라고 말한다`).stated).toBe(false);
  });

  it.each(['\n', '\r\n', '\r'])('the line break %j alone ends a bare 가면', (brk) => {
    expect(lookOf(`상징은 가면${brk}다음 줄`).categories).toEqual(['outfit']);
    expect(lookOf(`학교에 가면${brk}다음 줄`).stated).toBe(false);
  });
});

describe('S3-004 a CP2.1 fifth correction (I-1 to I-3): the bounded 가면 같은 entry, pinned by correctness cases', () => {
  // As test_rc3_step3_look.py: each branch and each guard of the entry has a case below that fails when it is removed,
  // widened or bypassed; none of these relies on the pattern hash.
  const LINE_ENDINGS: Record<string, string> = { LF: '\n', CR: '\r', CRLF: '\r\n' };
  const LINE_STARTS = ['', '외모:\n', '외모:\r', '외모:\r\n'];
  const INDENTS = ['', ' ', '  '];
  const PARTICLE_WORDS: Record<string, string> = { 에: '집에', 로: '서울로', 에게: '친구에게' };
  const MODIFIERS = ['마치', '흡사', '꼭', '차가운'];
  const BULLETS = ['-', '*', '•', '·'];
  // Decision A: the live glossary's appearance labels (character_canon.APPEARANCE_CATEGORY_PREFIXES) plus 표정.
  const DASH_LABELS = ['머리색', '머리', '눈동자색', '눈동자', '미모', '얼굴형', '얼굴', '키', '손', '외모', '체형', '복장', '의상', '헤어', '표정'];
  const H = '[ \\t\\u00a0\\u3000]';
  const esc = (s: string) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const pattern = (TERMS.look.outfit.entries ?? []).find((e) => e.probe === '마치 가면 같은 얼굴')?.pattern ?? '';
  const outfit = (text: string) => lookOf(text).categories.includes('outfit');
  const guardCases = Object.keys(PARTICLE_WORDS).flatMap((p) =>
    Object.keys(LINE_ENDINGS).flatMap((e) => INDENTS.map((i) => [p, e, i] as const))
  );

  it('the dash labels are the glossary appearance labels and 표정, each only at a line start', () => {
    const found = [...pattern.matchAll(new RegExp(String.raw`\(\?<=(\^|\[\\n\\r\])\(\?:([가-힣|]+)\)` + esc(H) + '-' + esc(H) + String.raw`\)`, 'g'))];
    expect([...new Set(found.map((m) => m[1]))].sort()).toEqual(['[\\n\\r]', '^']);
    for (const lead of ['^', '[\\n\\r]']) {
      const labels = found.filter((m) => m[1] === lead).flatMap((m) => m[2].split('|'));
      expect([...labels].sort()).toEqual([...DASH_LABELS].sort());
    }
    expect(pattern.split('-' + H + ')').length - 1).toBe(found.length);
  });

  it('the approved modifiers are exactly four whole words', () => {
    const found = [...pattern.matchAll(new RegExp(String.raw`\(\?:\(\?<=([가-힣]+)` + esc(H) + String.raw`\)\(\?<!\[가-힣\]\1` + esc(H) + String.raw`\)\)`, 'g'))];
    expect(found.map((m) => m[1])).toEqual(MODIFIERS);
    expect([...pattern.matchAll(new RegExp(String.raw`\(\?<=[가-힣]+` + esc(H) + String.raw`\)`, 'g'))]).toHaveLength(MODIFIERS.length);
  });

  it.each(guardCases)('%s + %s + indent %j rules out a verbal 가면 before 같은 (I-2 / H-3)', (p, e, i) => {
    expect(outfit(`외모:${LINE_ENDINGS[e]}${i}가면 같은 무표정`)).toBe(true);
    expect(lookOf(`${PARTICLE_WORDS[p]}${LINE_ENDINGS[e]}${i}가면 같은 반`).stated).toBe(false);
  });

  it.each(guardCases.flatMap((c) => MODIFIERS.map((m) => [...c, m] as const)))(
    '%s + %s + indent %j also rules out the modifier %s before 가면 (I-2)',
    (p, e, i, m) => {
      expect(outfit(`외모:${LINE_ENDINGS[e]}${i}${m} 가면 같은 얼굴`)).toBe(true);
      expect(lookOf(`${PARTICLE_WORDS[p]}${LINE_ENDINGS[e]}${i}${m} 가면 같은 반`).stated).toBe(false);
    }
  );

  it.each([
    ['마치', '끝마치'],
    ['흡사', '모습이흡사'],
    ['꼭', '꼭꼭'],
    ['차가운', '덜차가운'],
  ])('the modifier %s counts only as a whole word (not inside %s)', (modifier, longer) => {
    for (const before of ['', '그는 ', '외모: ', '외모:\n']) {
      expect(outfit(`${before}${modifier} 가면 같은 얼굴`)).toBe(true);
      expect(lookOf(`${before}${longer} 가면 같은 반`).stated).toBe(false);
    }
  });

  it.each(LINE_STARTS)('one or two spaces of indentation count only at a line start (after %j)', (lead) => {
    for (const ind of [' ', '  ', '\t', '　', '\t ']) expect(outfit(`${lead}${ind}가면 같은 무표정`)).toBe(true);
    expect(lookOf(`${lead}   가면 같은 무표정`).stated).toBe(false); // three spaces: unsupported (I-1)
    expect(lookOf(`${lead}\t\t\t가면 같은 무표정`).stated).toBe(false);
  });

  it.each(['거기 가면 같은 반', '거기  가면 같은 반', '그는   가면 같은 반', '꿈에서 가면 같은 반 친구를 만난다', '이 장면에서 가면 같은 반 애들이 놀린다'])(
    'spaces after a word are not indentation: %j',
    (text) => expect(lookOf(text).stated).toBe(false)
  );

  it.each(BULLETS.flatMap((b) => LINE_STARTS.map((s) => [b, s] as const)))('the bullet %j counts at a line start (after %j)', (bullet, lead) => {
    for (const pre of INDENTS) for (const post of INDENTS) expect(outfit(`${lead}${pre}${bullet}${post}가면 같은 무표정`)).toBe(true);
    expect(lookOf(`${lead}   ${bullet} 가면 같은 무표정`).stated).toBe(false); // three spaces before the bullet
    expect(lookOf(`${lead}${bullet}   가면 같은 무표정`).stated).toBe(false); // three after it
  });

  it.each([
    '학원-가면 같은 반',
    '학원-가면 같은 반 애들이 있다',
    '그러니까 - 가면 같은 반이잖아',
    '학교 * 가면 같은 반',
    '학교 • 가면 같은 반',
    '학교 · 가면 같은 반',
    '학원·가면 같은 반',
    '**거기** 가면 같은 반',
    '집에 가서 -가면 같은 반',
    '집에 - 가면 같은 반',
    '외모: - 가면 같은 반',
  ])('a bullet in mid-line is not a line start: %j', (text) => expect(lookOf(text).stated).toBe(false));

  it.each(DASH_LABELS)('the label–dash–value line "%s - 가면 같은 …" counts (Decision A)', (label) => {
    for (const lead of ['', '성격: 조용함\n', '성격: 조용함\r', '성격: 조용함\r\n']) expect(outfit(`${lead}${label} - 가면 같은 무표정`)).toBe(true);
  });

  it.each([
    '집 - 가면 같은 반',
    '학원 - 가면 같은 반',
    '그래서 - 가면 같은 반',
    '그러니까 - 가면 같은 반이잖아',
    '학교에\n학원 - 가면 같은 반',
    '그는 표정 - 가면 같은 반',
    '무표정 - 가면 같은 반',
    '  표정 - 가면 같은 반',
    '외모:\n 표정 - 가면 같은 반',
    '- 표정 - 가면 같은 반',
    '표정-가면 같은 반',
    '표정 -가면 같은 반',
    '표정- 가면 같은 반',
    '표정  -  가면 같은 반',
    '표정 -  가면 같은 반',
    '표정 – 가면 같은 반',
    '표정 — 가면 같은 반',
  ])('a dash after anything but a label at a line start is not a look: %j', (text) => expect(lookOf(text).stated).toBe(false));

  // 복장 and 의상 are outfit words on their own, so lookOf cannot show that the label rule fired: the entry's own pattern
  // must match the label line, and not the same words without the spaces around the hyphen.
  it.each(DASH_LABELS)('the entry itself reads the label line "%s - 가면 같은 …"', (label) => {
    const entry = new RegExp(pattern, 'i');
    for (const lead of ['', '성격: 조용함\n', '성격: 조용함\r\n']) {
      expect(entry.test(`${lead}${label} - 가면 같은 무표정`)).toBe(true);
      expect(entry.test(`${lead}${label}-가면 같은 반`)).toBe(false);
    }
  });

  // Review of the fifth correction (T-1): the bullet set and the mid-line punctuation set are closed lists, pinned like
  // the labels and modifiers, and each mark has its own case.
  const SAME_PUNCTUATION = [...',.;:!?…()[]「」『』"\'“”‘’。、，．！？：；（）【】〈〉《》/'];

  it('the bullets and the mid-line punctuation are closed lists', () => {
    const found = [...pattern.matchAll(new RegExp(String.raw`\(\?<=(?:\^|\[\\n\\r\])(?:` + esc(H) + String.raw`)*\[([^\]]*)\](?:` + esc(H) + String.raw`)*\)`, 'g'))].map((m) => m[1]);
    const bullets = found.filter((b) => `[${b}]` !== H); // the rest are the four indentation forms
    expect(found).toHaveLength(22);
    expect(bullets).toHaveLength(18);
    expect(new Set(bullets.map((b) => b.replace('\\-', '-')))).toEqual(new Set([BULLETS.join('')]));
    const head = '(?<![^\\n\\r])|(?<=[';
    const start = pattern.indexOf(head) + head.length;
    const marks = pattern.slice(start, pattern.indexOf('])|', start));
    expect([...marks.replace('\\[', '[').replace('\\]', ']')]).toEqual(SAME_PUNCTUATION);
    expect(pattern).toContain(`|(?<=[${marks}]${H})|`);
    expect(new Set(SAME_PUNCTUATION).size).toBe(38);
  });

  it.each(SAME_PUNCTUATION)('the mid-line punctuation mark %j alone counts before 가면 같은', (mark) => {
    expect(outfit(`그는${mark}가면 같은 무표정`)).toBe(true);
    expect(outfit(`그는${mark} 가면 같은 무표정`)).toBe(true);
    expect(lookOf(`그는${mark}  가면 같은 반`).stated).toBe(false); // two spaces: only at a line start
  });

  it.each(['+', '>', 'ㆍ', '—', '○', '▶', '~', '→'])('the mark %j is neither a bullet nor punctuation before 가면 같은', (mark) => {
    expect(lookOf(`${mark} 가면 같은 반`).stated).toBe(false);
    expect(lookOf(`외모:\n${mark} 가면 같은 반`).stated).toBe(false);
    expect(lookOf(`그는${mark}가면 같은 반`).stated).toBe(false);
  });

  // Inline middle dot (owner decision 2026-11-24): a · right after a Hangul syllable, written "·" or " · " (the two
  // formats in project data), counts before 가면 같은 only when one space and a verified appearance head follow. The ·
  // is still not general punctuation, and still a bullet only at a line start.
  const INLINE_DOT_SEPARATORS = ['·', ' · '];
  const INLINE_DOT_HEADS = ['무표정', '미소', '얼굴', '표정'];
  const INLINE_DOT_PARTICLES = ['에', '로', '에게'];

  it('the inline middle-dot context is closed (separators and heads read from the entry)', () => {
    const guard = String.raw`((?:\(\?<![가-힣]+ ?· ?\))*)`;
    const found = [
      ...pattern.matchAll(
        new RegExp(
          String.raw`\(\?:\(\?:\(\?<=\[가-힣\]( ?· ?)\)` + guard + String.raw`\|\(\?<=\[가-힣\]( ?· ?)\)` + guard + String.raw`\)\(\?=가면` + esc(H) + String.raw`\?같은` + esc(H) + String.raw`\(\?:([가-힣|]+)\)\)\)`,
          'g'
        )
      ),
    ];
    expect(found).toHaveLength(1);
    const [, first, firstGuards, second, secondGuards, heads] = found[0];
    expect([first, second]).toEqual(INLINE_DOT_SEPARATORS);
    for (const [sep, guards] of [[first, firstGuards], [second, secondGuards]]) {
      // review R8 (F1): 에, 로, 에게 before the ·
      expect([...guards.matchAll(/\(\?<!([가-힣]+)( ?· ?)\)/g)].map((m) => [m[1], m[2]])).toEqual(INLINE_DOT_PARTICLES.map((w) => [w, sep]));
    }
    expect(heads.split('|')).toEqual(INLINE_DOT_HEADS);
    expect(SAME_PUNCTUATION).not.toContain('·');
    // the two separators, their 3 + 3 particle guards and the 18 line-start bullet forms
    expect(pattern.split('·').length - 1).toBe(2 + 6 + 18);
  });

  it('the entry starts with (?=가면), so its guards are tried only where 가면 starts (performance; same answers)', () => {
    expect(pattern.startsWith('(?=가면)(?<!')).toBe(true);
  });

  it.each(INLINE_DOT_SEPARATORS.flatMap((s) => [...INLINE_DOT_PARTICLES, '으로'].map((p) => [s, p] as const)))(
    'a locative before the inline middle dot %j is the verbal 가면 (%s; review R8 F1)',
    (sep, particle) => {
      const word = ({ 에: '학교에', 로: '서울로', 에게: '친구에게', 으로: '집으로' } as Record<string, string>)[particle];
      for (const head of INLINE_DOT_HEADS) expect(lookOf(`${word}${sep}가면 같은 ${head}`).stated).toBe(false);
      expect(outfit(`${word.slice(0, word.length - particle.length)}${sep}가면 같은 얼굴`)).toBe(true);
    }
  );

  it.each([' ', '\t', ' ', '　'])('the horizontal space %j before the head counts (review R8 F4)', (gap) => {
    for (const sep of INLINE_DOT_SEPARATORS) {
      expect(outfit(`냉정함${sep}가면 같은${gap}미소`)).toBe(true);
      expect(lookOf(`냉정함${sep}가면 같은${gap}${gap}미소`).stated).toBe(false);
    }
  });

  it.each([
    ['', true],
    [' ', true],
    ['\t', true],
    ['  ', false],
    ['      ', false],
  ] as const)('after an inline middle dot, 가면%j같은 counts: %s (review R8 F4)', (gap, counts) => {
    expect(lookOf(`냉정함·가면${gap}같은 미소`).categories.includes('outfit')).toBe(counts);
  });

  it.each(['냉정함·가면 같은 미소', '흑발·가면 같은 무표정'])('the owner example %j is a look', (text) => {
    expect(outfit(text)).toBe(true);
  });

  it.each(['거기·가면 같은 반 친구', '그러니까·가면 같은 반이잖아', '꿈에서·가면 같은 반 친구를 만난다', '학교에 가면·같은 반 친구가 있다'])(
    'the owner verbal example %j is not a look',
    (text) => expect(lookOf(text).stated).toBe(false)
  );

  it.each(INLINE_DOT_SEPARATORS.flatMap((s) => INLINE_DOT_HEADS.map((h) => [s, h] as const)))('the separator %j before 가면 같은 %s counts', (sep, head) => {
    expect(outfit(`냉정함${sep}가면 같은 ${head}`)).toBe(true);
    expect(outfit(`성격: 조용함, 냉정함${sep}가면 같은 ${head}`)).toBe(true);
    expect(lookOf(`냉정함${sep}가면 같은 반`).stated).toBe(false); // the same separator before a verbal phrase
  });

  it.each(['냉정함·가면 같은 미소를 짓는다', '냉정함·가면 같은 무표정한 얼굴', '냉정함·가면 같은 표정이다', '냉정함 · 가면 같은 얼굴로 웃는다', '냉정함·가면같은 미소'])(
    'an inflected head still counts: %j',
    (text) => expect(outfit(text)).toBe(true)
  );

  it.each(['반', '반 친구', '반이잖아', '사람', '얼음', '표지판', '미술관', '건물이 나온다', '시간에 도착한다', '반 친구의 얼굴', '기분이다'])(
    'no other word is appearance evidence after an inline middle dot: 가면 같은 %s',
    (tail) => {
      for (const sep of INLINE_DOT_SEPARATORS) expect(lookOf(`냉정함${sep}가면 같은 ${tail}`).stated).toBe(false);
    }
  );

  it.each(['· ', ' ·', '  ·  ', '  ·', '·  ', '\t·\t', ' · ', '　·　', 'ㆍ', '•', '-', '*', ' - ', ' • '])(
    'the unsupported separator %j before 가면 같은 미소 is not a look',
    (sep) => expect(lookOf(`냉정함${sep}가면 같은 미소`).stated).toBe(false)
  );

  it.each(['냉정함·가면 같은  미소', '냉정함·가면 같은미소', 'abc·가면 같은 미소', '그는 ·가면 같은 미소', '외모:·가면 같은 미소', '그러니까·학교 가면 같은 미소', '학교에 가면·같은 미소'])(
    'an inline middle dot counts only in its exact form: %j',
    (text) => expect(lookOf(text).stated).toBe(false)
  );

  it.each(['', '외모:\n', '외모:\r', '외모:\r\n'])('the middle-dot bullet at a line start is unchanged (after %j)', (lead) => {
    expect(outfit(`${lead}· 가면 같은 무표정`)).toBe(true);
    expect(outfit(`${lead}·가면 같은 무표정`)).toBe(true);
    expect(lookOf(`${lead}   · 가면 같은 무표정`).stated).toBe(false); // three spaces before the bullet
  });
});

/** Canonical JSON (keys sorted, no spaces), as `test_rc3_step3_look.py` `_canonical` hashes it. */
const canonical = (records: object[], keys: string[]): string =>
  crypto.createHash('sha256').update(JSON.stringify(records, [...keys].sort()), 'utf8').digest('hex');

describe('S3-004 a CP2.1 fix pass: immutable floors (owner, 2026-11-23)', () => {
  it('the CP2.1 held-out result stays at least 27 of 32, on the pinned 32 cases, whatever knownLimitations says', () => {
    // Counted over every case: a new entry in knownLimitations cannot lower it. Above 27 the strict sentinel asks
    // for a review; below 27 this fails.
    expect(expected.heldOutCp21).toHaveLength(32);
    expect(canonical(expected.heldOutCp21, ['id', 'text', 'look', 'kind', 'reason'])).toBe(
      'e4e4f9ace0864b2cffb893757e5bad775f7eae33980620df127014856f288ee4'
    );
    expect(expected.heldOutCp21.filter(right).length).toBeGreaterThanOrEqual(27);
  });

  it('the 60 typical review phrases do not fall below their 77dfb984 result (59 of 60)', () => {
    expect(expected.typicalR1).toHaveLength(60);
    expect(canonical(expected.typicalR1, ['id', 'text', 'look', 'cat', 'tag'])).toBe(
      '1e5900ce74beb2f32fd068bc51c349337ba93fe3d9ef98cca9f0c81af80e1d18'
    );
    expect(expected.baselines.typicalR1).toBe(59);
    expect(expected.typicalR1.filter(right).length).toBeGreaterThanOrEqual(59);
  });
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
    const out = guarded(c);
    expect(out.text, c.why).toBe(c.output);
    expect(out.leftOut.map((p) => p.part), c.why).toEqual(c.leftOut);
  });

  it('never shortens a clause: every left-out part is a whole clause, as written, and the rest is untouched', () => {
    for (const c of guard.cases) {
      const out = guarded(c);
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
      const out = guarded(c);
      expect(isSubsequence(out.text, c.input), c.input).toBe(true);
      const removed = c.input.length - out.text.length;
      expect(removed, c.input).toBeGreaterThanOrEqual(out.leftOut.reduce((n, p) => n + p.part.length, 0));
    }
  });

  it('never ends the kept text with a separator before the description\'s own ending', () => {
    for (const c of guard.cases) {
      const out = guarded(c).text;
      if (out !== c.input) expect(out, c.input).not.toMatch(/[,;，；]\s*[.。]?\s*$/);
    }
  });

  it('never leaves a description empty, and never removes a clause holding a look', () => {
    for (const c of guard.cases) {
      const out = guarded(c);
      if (c.input.trim() !== '') expect(out.text.trim()).not.toBe('');
      for (const part of out.leftOut) expect(lookOf(part.part).stated).toBe(false);
    }
  });

  it('loses nothing silently: apart from separators and spaces, every character removed is in a listed left-out part', () => {
    const SEP = /[ \t\n\r\f\v 　,;，；.。]/g;
    for (const c of guard.cases) {
      const out = guarded(c);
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
    // A correctness check over every combination, not a speed check: it has its own timeout (5.3 s in CI after
    // S3-004 a, against the 5 s default).
  }, 30_000);

  it('keeps the description whole when its clauses are uncertain (an unclosed quotation or bracket, a stray closer)', () => {
    for (const [a, s1, b] of combos.filter(([, , , , c]) => c === '').slice(0, 2000)) {
      for (const broken of [`'${a}${s1}${b}`, `(${a}${s1}${b}`, `${a})${s1}${b}`, `“${a}${s1}${b}`, `「${a}${s1}${b}`]) {
        expect(sheetLookText(broken), broken).toEqual({ text: broken, leftOut: [] });
      }
    }
  });
});

describe('S3-004 a audit 2026-11-24: linear-time lookahead and the adversarial dataset', () => {
  it('builds an optional particle without two space runs in a row (test_rc3_step3_look.py asserts the same strings)', () => {
    const sp = '[ \\t\\n\\r\\f\\v\\u00a0\\u3000]';
    expect(entryPattern({ ko: '가면', afterParticles: [''], afterWords: ['쓴'] })).toBe(`(?<![가-힣])가면(?=${sp}*(?:쓴))`);
    expect(entryPattern({ ko: '가면', afterWords: ['쓴'] })).toBe(`(?<![가-힣])가면(?=${sp}*(?:쓴))`);
    expect(entryPattern({ ko: '머리', afterParticles: ['', '가'], afterWords: ['긴'] })).toBe(`(?<![가-힣])머리(?=${sp}*(?:(?:가)${sp}*)?(?:긴))`);
    expect(entryPattern({ ko: '머리', afterParticles: ['가', '는'], afterWords: ['긴'] })).toBe(`(?<![가-힣])머리(?=${sp}*(?:가|는)${sp}*(?:긴))`);
    expect(patternSources().join('\n')).not.toContain(`${sp}*(?:)${sp}*`);
  });

  it('reads 가면 followed by 60,000 spaces in linear time (it was quadratic)', () => {
    const start = performance.now();
    expect(lookOf('가면' + ' '.repeat(60000) + 'x').stated).toBe(false);
    expect(lookOf('가면' + ' '.repeat(60000) + '쓴 남자').categories).toEqual(['outfit']);
    expect(performance.now() - start).toBeLessThan(2000);
  });

  // Separate from the acceptance fixtures. Only items whose answer comes from the owner (an example or an approved
  // rule) are asserted; unreviewed items are reported in the audit, never tested (as test_rc3_step3_look.py).
  type AdversarialItem = { id: string; group: string; text: string; expected: boolean | 'ambiguous'; category?: string; basis: string; source: string; reason: string; control: string };
  const adversarial = (read('rc3_step3_look_adversarial.json') as { items: AdversarialItem[] }).items;
  const asserted = adversarial.filter((x) => x.basis === 'owner-example' || x.basis === 'owner-rule');

  it('the adversarial dataset is well formed', () => {
    expect(new Set(adversarial.map((x) => x.id)).size).toBe(adversarial.length);
    expect(new Set(adversarial.map((x) => x.text)).size).toBe(adversarial.length);
    const byId = new Map(adversarial.map((x) => [x.id, x]));
    expect(new Set(adversarial.map((x) => x.basis))).toEqual(new Set(['owner-example', 'owner-rule', 'meaning-unreviewed', 'real-text-unreviewed']));
    const groups = new Set(adversarial.map((x) => x.group));
    expect(groups.size).toBe(12);
    for (const x of adversarial) {
      expect(x.reason && x.source, x.id).toBeTruthy();
      expect(x.expected === true, x.id).toBe(x.category !== undefined);
      const control = byId.get(x.control)!;
      expect(control, x.id).toBeDefined();
      if (asserted.includes(x)) expect([control.expected, control.category], x.id).not.toEqual([x.expected, x.category]);
    }
    for (const group of groups) {
      expect(new Set(asserted.filter((x) => x.group === group).map((x) => x.expected)), group).toEqual(new Set([true, false]));
    }
  });

  it.each(asserted.map((x) => [x.id, x] as const))('reviewed adversarial item %s', (_id, x) => {
    const got = lookOf(x.text);
    expect(got.stated, x.text).toBe(x.expected);
    if (x.expected === true) expect(got.categories, x.text).toContain(x.category);
  });
});

describe('S3-004 a review R9 (R9-2): every enumerated list word has its own behaviour case', () => {
  // The owner-approved enumerations (O-5, fix pass B-1/B-2, second correction F-2, owner decision R9-1), as test_rc3_step3_look.py.
  const APPROVED_PARTICLES = ['가', '이', '은', '는', '을', '를', '의', '에', '와', '과', '도', '만', '로', '으로', '처럼', '에서', '에게', '까지', '랑', '이랑', '하고', '보다', '마저', '조차', '뿐', '부터', '한테', '밖에', '만큼', '이나', '이든'];
  const APPROVED_COPULAS = ['이다', '이고', '이며', '인', '임', '이었다', '이었고', '이었던', '이었으며', '이지만', '인데', '이라서', '이라', '이라는', '이던', '이면', '이에요', '이야', '이므로', '이니까', '이었지만', '이었는데', '이었음'];
  const APPROVED_VOWEL_COPULAS = ['다', '고', '며', '였다', '였고', '였던', '였으며', '지만', '던', '면', '예요', '야', '므로', '니까', '였지만', '였는데', '였음', '나', '든'];
  const APPROVED_PARTICLE_STACKS = ['까지도', '까지는', '까지만', '에서는', '에서도', '에서만', '에게는', '에게도', '에는', '에도', '에만', '와는', '과는', '와도', '과도', '로는', '으로는', '로도', '으로도', '만은', '만이', '만을', '하고는', '이랑은', '랑은', '이랑도', '랑도', '보다는', '보다도'];
  const APPROVED_COMPOUND_SUFFIXES = ['머리', '차림', '컷'];
  const APPROVED_STEM_ENDINGS = ['한', '하다', '하고', '하며', '하게', '하지만', '한데', '하던', '함', '해', '해서', '했다', '했고', '했던', '하면서', '하면서도', '하여', '해진', '해지고', '해졌다', '해져', '했지만', '했으며', '할', '하지', '하진', '하나', '하니', '하네', '하다고', '하여서', '할까', '해도', '해졌음', '했는데', '했으나', '했음'];
  const APPROVED_EN_VERB_BASES = ['mask', 'coat', 'cap', 'cloak', 'dress', 'hood', 'vest'];
  const APPROVED_EN_VERB_CONTEXT = ['his', 'her', 'their', 'its', 'my', 'your', 'our', 'the', 'a', 'an', 'every', 'each', 'this', 'that', 'these', 'those', 'him', 'them', 'it', 'me', 'us', 'quickly', 'slowly', 'hurriedly', 'carefully'];
  const EXCLUSIONS_THAT_ACT_ALONE = ['콧대가 높', '목이 마른', '체형 교정', 'follow suit', 'follows suit', 'followed suit', 'dress rehearsal', 'dress rehearsals', 'dress code', 'tall tale', 'tall tales', 'pale imitation', 'thin excuse', 'hat trick', 'robin hood', 'wears many hats', 'wear many hats', 'wearing many hats', 'cloaked in mystery', 'cloaked in secrecy'];
  const EXCLUSIONS_THAT_ACT_ONLY_IN_CONTEXT = ['머리가 좋', '머리가 나쁘', '머리가 나쁜', '머리를 굴리', '머리를 굴려', '얼굴이 두껍', '얼굴이 두꺼', '눈이 높', '목이 마르', '마른하늘', 'hair-trigger'];
  const lists = TERMS as unknown as Record<string, unknown>;

  it('the enumerated lists are the approved ones', () => {
    expect(lists.particles).toEqual(APPROVED_PARTICLES);
    expect(lists.copulas).toEqual(APPROVED_COPULAS);
    expect(lists.vowelCopulas).toEqual(APPROVED_VOWEL_COPULAS);
    expect(lists.particleStacks).toEqual(APPROVED_PARTICLE_STACKS);
    expect(lists.compoundSuffixes).toEqual(APPROVED_COMPOUND_SUFFIXES);
    expect(lists.stemEndings).toEqual(APPROVED_STEM_ENDINGS);
    expect(lists.enVerbBases).toEqual(APPROVED_EN_VERB_BASES);
    expect(lists.enVerbContext).toEqual(APPROVED_EN_VERB_CONTEXT);
    const exclusions = (lists.lookExclusions as Array<{ ko?: string; en?: string }>).map((e) => e.ko ?? e.en ?? '');
    expect([...exclusions].sort()).toEqual([...EXCLUSIONS_THAT_ACT_ALONE, ...EXCLUSIONS_THAT_ACT_ONLY_IN_CONTEXT].sort());
  });

  it.each([...APPROVED_PARTICLES, ...APPROVED_PARTICLE_STACKS, ...APPROVED_COPULAS])('the listed form %j ends a look word', (form) => {
    expect(lookOf(`그녀는 흑발${form} 소녀`).categories).toContain('identity');
    expect(lookOf(`그녀는 흑발${form}뷁 소녀`).stated).toBe(false);
  });

  it.each(APPROVED_VOWEL_COPULAS)('the vowel copula %j follows only a vowel', (form) => {
    expect(lookOf(`그는 대머리${form} 소년`).categories).toContain('identity');
    expect(lookOf(`그녀는 흑발${form} 소녀`).stated).toBe(false);
  });

  it.each(APPROVED_STEM_ENDINGS)('the stem ending %j follows a stem', (ending) => {
    expect(lookOf(`그녀는 날씬${ending} 소녀`).categories).toContain('build');
    expect(lookOf(`그녀는 날씬${ending}뷁 소녀`).stated).toBe(false);
  });

  it.each([
    ['단발머리 소녀', 'identity'],
    ['정장차림의 남자', 'outfit'],
    ['단발컷 소녀', 'identity'],
  ])('the compound suffix in %j joins a look word', (text, category) => {
    expect(lookOf(text).categories).toContain(category);
    expect(lookOf('단발성 출연').stated).toBe(false);
  });

  it.each([
    ['mask', 'masks'],
    ['coat', 'coats'],
    ['cap', 'caps'],
    ['cloak', 'cloaks'],
    ['dress', 'dressed'],
    ['hood', 'hoods'],
    ['vest', 'vests'],
  ])('a form of the verb base %s (%s) before a verb-context word is a verb', (_base, form) => {
    expect(lookOf(`he ${form} his`).stated).toBe(false);
    expect(lookOf(`${form} on the hook`).categories).toEqual(['outfit']);
  });

  it.each(APPROVED_EN_VERB_CONTEXT)('the verb-context word %j makes a verb-base form a verb', (word) => {
    expect(lookOf(`she masks ${word}`).stated).toBe(false);
    expect(lookOf('she wears masks').categories).toEqual(['outfit']);
  });

  it.each(EXCLUSIONS_THAT_ACT_ALONE)('the exclusion %j removes its phrase', (phrase) => {
    expect(lookOf(phrase).stated).toBe(false);
    expect(withoutExclusions(phrase)).not.toBe(phrase);
  });

  it('the stem ending 하고 is not only the particle 하고 (R10-1: 날씬하고도 needs the ending)', () => {
    expect(lookOf('그녀는 날씬하고도 우아하다').categories).toEqual(['build']);
  });

  it('the exclusion 목이 마르 acts in a short context (R10-1)', () => {
    expect(lookOf('목이 마르고 배가 고프다').stated).toBe(false);
    expect(withoutExclusions('목이 마르고 배가 고프다')).not.toBe('목이 마르고 배가 고프다');
  });

  it.each(['학교에', '서울로', '친구에게'])('%s and two spaces still rule out a bare 가면 (B-5)', (word) => {
    expect(lookOf(`${word}  가면.`).stated).toBe(false);
    expect(lookOf('상징은  가면.').categories).toEqual(['outfit']);
  });

  it('the mask-like entry needs the whole word 같은 (가면 같이 is "together")', () => {
    expect(lookOf('가면 같이 놀자').stated).toBe(false);
    expect(lookOf('가면 같은 무표정').categories).toEqual(['outfit']);
  });
});

describe('S3-004 a owner decision R9-1 (2026-11-24): the added Korean endings, Option A′ without 했었다', () => {
  // As test_rc3_step3_look.py: each added form is read in a sentence that states a look, and gives no look when the
  // look word is swapped for a word that is not one (the control). The R9-2 cases above add the rule frame.
  const R9_1_PARTICLES = ['마저', '조차', '뿐', '부터', '한테', '밖에', '만큼', '이나', '이든'];
  const R9_1_COPULAS = ['이지만', '인데', '이라서', '이라', '이라는', '이던', '이면', '이에요', '이야', '이므로', '이니까', '이었지만', '이었는데', '이었음'];
  const R9_1_VOWEL_COPULAS = ['지만', '던', '면', '예요', '야', '므로', '니까', '였지만', '였는데', '였음', '나', '든'];
  const R9_1_STEM_ENDINGS = ['하지', '하진', '하나', '하니', '하네', '하다고', '하여서', '할까', '해도', '해졌음', '했는데', '했으나', '했음'];
  const R9_1_JALSAENG_ENDINGS = ['겼음', '겼었다', '기진', '기지', '겼네', '겼다는', '겼으나'];
  // [form, a sentence that states a look, its category, the control sentence]
  const R9_1_PROSE: Array<[string, string, string, string]> = [
    ['마저', '그녀는 흉터마저 아름다웠다', 'identity', '그녀는 목소리마저 아름다웠다'],
    ['조차', '그의 흉터조차 멋있어 보였다', 'identity', '그의 실수조차 멋있어 보였다'],
    ['뿐', '그녀에게 남은 것은 흉터뿐.', 'identity', '그녀에게 남은 것은 추억뿐.'],
    ['부터', '그는 금발부터 시선을 끌었다', 'identity', '그는 목소리부터 시선을 끌었다'],
    ['한테', '그 대머리한테 길을 물었다', 'identity', '그 아저씨한테 길을 물었다'],
    ['밖에', '그의 팔에는 흉터밖에 없었다', 'identity', '그의 방에는 책밖에 없었다'],
    ['만큼', '그녀의 흑발만큼 검은 밤이었다', 'identity', '그녀의 마음만큼 검은 밤이었다'],
    ['이나', '그의 머리는 거의 백발이나 다름없었다', 'identity', '그의 말은 거의 협박이나 다름없었다'],
    ['이든', '그녀는 백발이든 뭐든 개의치 않고 당당했다', 'identity', '그녀는 가난이든 뭐든 개의치 않고 당당했다'],
    ['이지만', '그녀는 흑발이지만 성격은 밝다', 'identity', '그녀는 학생이지만 성격은 밝다'],
    ['인데', '그녀는 금발인데 성격은 차갑다', 'identity', '그녀는 학생인데 성격은 차갑다'],
    ['이라서', '그는 백발이라서 사람들이 자주 쳐다본다', 'identity', '그는 선생이라서 사람들이 자주 쳐다본다'],
    ['이라', '그는 백발이라 사람들이 자주 쳐다본다', 'identity', '그는 선생이라 사람들이 자주 쳐다본다'],
    ['이라는', '그녀가 금발이라는 소문이 돌았다', 'identity', '그녀가 학생이라는 소문이 돌았다'],
    ['이던', '흑발이던 그녀가 회사를 그만두었다', 'identity', '학생이던 그녀가 회사를 그만두었다'],
    ['이면', '백발이면 어때, 그녀는 여전히 당당하다', 'identity', '평민이면 어때, 그녀는 여전히 당당하다'],
    ['이에요', '제 동생은 금발이에요.', 'identity', '제 동생은 학생이에요.'],
    ['이야', '내 동생은 금발이야.', 'identity', '내 동생은 학생이야.'],
    ['이므로', '그는 백발이므로 사람들이 자주 쳐다본다', 'identity', '그는 반장이므로 사람들이 자주 쳐다본다'],
    ['이니까', '그는 백발이니까 금방 찾을 거야', 'identity', '그는 반장이니까 금방 찾을 거야'],
    ['이었지만', '그녀는 원래 흑발이었지만 지금은 아니다', 'identity', '그녀는 원래 학생이었지만 지금은 아니다'],
    ['이었는데', '그는 어릴 때 금발이었는데 지금은 어두워졌다', 'identity', '그는 어릴 때 반장이었는데 지금은 조용해졌다'],
    ['이었음', '그는 그때 이미 백발이었음.', 'identity', '그는 그때 이미 반장이었음.'],
    ['지만', '그녀는 미녀지만 성격이 나쁘다', 'face', '그녀는 의사지만 성격이 나쁘다'],
    ['던', '대머리던 그가 회사를 그만두었다', 'identity', '가수던 그가 회사를 그만두었다'],
    ['면', '대머리면 어때, 그는 여전히 당당하다', 'identity', '외톨이면 어때, 그는 여전히 당당하다'],
    ['예요', '우리 아빠는 대머리예요.', 'identity', '우리 아빠는 의사예요.'],
    ['야', '우리 아빠는 대머리야.', 'identity', '우리 아빠는 의사야.'],
    ['므로', '그는 대머리므로 사람들이 자주 쳐다본다', 'identity', '그는 가수므로 사람들이 자주 쳐다본다'],
    ['니까', '그는 대머리니까 금방 찾을 거야', 'identity', '그는 가수니까 금방 찾을 거야'],
    ['였지만', '그는 한때 대머리였지만 지금은 아니다', 'identity', '그는 한때 가수였지만 지금은 아니다'],
    ['였는데', '그는 대머리였는데 아무도 몰랐다', 'identity', '그는 가수였는데 아무도 몰랐다'],
    ['였음', '그는 그때 이미 대머리였음.', 'identity', '그는 그때 이미 가수였음.'],
    ['나', '그는 거의 대머리나 다름없었다', 'identity', '그는 거의 가수나 다름없었다'],
    ['든', '그는 대머리든 뭐든 개의치 않고 당당했다', 'identity', '그는 외톨이든 뭐든 개의치 않고 당당했다'],
    ['하지', '그녀는 날씬하지 않다', 'build', '그녀는 조용하지 않다'],
    ['하진', '그는 날씬하진 않지만 성실했다', 'build', '그는 조용하진 않지만 성실했다'],
    ['하나', '그녀는 날씬하나 힘이 세다', 'build', '그녀는 조용하나 힘이 세다'],
    ['하니', '그는 창백하니 어디가 아픈 듯했다', 'skin', '그는 조용하니 어디가 아픈 듯했다'],
    ['하네', '너 오늘 창백하네.', 'skin', '너 오늘 조용하네.'],
    ['하다고', '다들 그녀가 날씬하다고 했다', 'build', '다들 그녀가 조용하다고 했다'],
    ['하여서', '그녀는 날씬하여서 옷맵시가 좋았다', 'build', '그녀는 조용하여서 눈치가 빨랐다'],
    ['할까', '누가 그녀만큼 날씬할까.', 'build', '누가 그녀만큼 조용할까.'],
    ['해도', '그는 날씬해도 힘이 셌다', 'build', '그는 조용해도 힘이 셌다'],
    ['해졌음', '그는 갑자기 창백해졌음.', 'skin', '그는 갑자기 조용해졌음.'],
    ['했는데', '그는 원래 날씬했는데 살이 쪘다', 'build', '그는 원래 조용했는데 말이 많아졌다'],
    ['했으나', '그녀는 날씬했으나 힘이 셌다', 'build', '그녀는 조용했으나 힘이 셌다'],
    ['했음', '그는 몹시 창백했음.', 'skin', '그는 몹시 조용했음.'],
    ['겼음', '그는 잘생겼음.', 'face', '그는 문제가 생겼음.'],
    ['겼었다', '그는 젊을 때 잘생겼었다', 'face', '그는 젊을 때 문제가 생겼었다'],
    ['기진', '그는 잘생기진 않았지만 매력이 있었다', 'face', '문제가 생기진 않았지만 걱정이 있었다'],
    ['기지', '그는 잘생기지 않았다', 'face', '문제가 생기지 않았다'],
    ['겼네', '와, 진짜 잘생겼네.', 'face', '와, 진짜 문제가 생겼네.'],
    ['겼다는', '그가 잘생겼다는 소문이 돌았다', 'face', '문제가 생겼다는 소문이 돌았다'],
    ['겼으나', '그는 잘생겼으나 성격이 나빴다', 'face', '문제가 생겼으나 곧 풀렸다'],
  ];
  // Left out by the owner: 했었다 (곱슬했었다 is an R4 probe whose label awaits a separate review) and, after a vowel,
  // 라, 라서 and 라는 (모자라다 is not 모자). Known misses: adding one of the forms makes its case pass, which fails the run.
  const R9_1_LEFT_OUT: Array<[string, string]> = [
    ['곱슬했었다', 'identity'],
    ['그는 원래 날씬했었다', 'build'],
    ['그는 대머리라서 슬펐다', 'identity'],
    ['그녀는 미녀라 인기가 많았다', 'face'],
    ['그가 대머리라는 소문이 돌았다', 'identity'],
  ];
  const lists = TERMS as unknown as {
    particles: string[];
    copulas: string[];
    vowelCopulas: string[];
    stemEndings: string[];
    look: { face: { entries: Array<{ ko?: string; endings?: string[] }> } };
  };

  it('the R9-1 forms are the approved additions, at the end of their lists', () => {
    expect(lists.particles.slice(-9)).toEqual(R9_1_PARTICLES);
    expect(lists.copulas.slice(-14)).toEqual(R9_1_COPULAS);
    expect(lists.vowelCopulas.slice(-12)).toEqual(R9_1_VOWEL_COPULAS);
    expect(lists.stemEndings.slice(-13)).toEqual(R9_1_STEM_ENDINGS);
    const jalsaeng = lists.look.face.entries.filter((e) => e.ko === '잘생');
    expect(jalsaeng).toHaveLength(1);
    expect(jalsaeng[0]?.endings).toEqual(['긴', '겼다', '겼고', '겼던', '겨서', '겼으며', '겼지만', '기고', '겨', '겼는데', '김', '긴데', '겼어', ...R9_1_JALSAENG_ENDINGS]);
    expect(lists.stemEndings).not.toContain('했었다');
    for (const form of ['라', '라서', '라는']) expect(lists.vowelCopulas).not.toContain(form);
    expect(R9_1_PROSE.map((row) => row[0])).toEqual([...R9_1_PARTICLES, ...R9_1_COPULAS, ...R9_1_VOWEL_COPULAS, ...R9_1_STEM_ENDINGS, ...R9_1_JALSAENG_ENDINGS]);
  });

  it.each(R9_1_PROSE)('the form %j reads a look in %j, and none in its control', (form, text, category, control) => {
    expect(text).toContain(form);
    expect(lookOf(text).categories).toEqual([category]);
    expect(lookOf(control).stated).toBe(false);
  });

  it.each(R9_1_JALSAENG_ENDINGS)('the 잘생 ending %j needs the stem and the end of the word', (ending) => {
    expect(lookOf(`그는 잘생${ending} 사람`).categories).toEqual(['face']);
    expect(lookOf(`그는 잘생${ending}뷁 사람`).stated).toBe(false);
    expect(lookOf(`문제가 생${ending} 사람`).stated).toBe(false);
  });

  it.each(R9_1_STEM_ENDINGS)('the stem ending %j follows only a look stem', (ending) => {
    expect(lookOf(`그녀는 조용${ending} 소녀`).stated).toBe(false);
  });

  it.each([...R9_1_PARTICLES, ...R9_1_COPULAS])('the form %j needs a look word before it', (form) => {
    expect(lookOf(`그녀는 학생${form} 소녀`).stated).toBe(false);
  });

  it.each(R9_1_VOWEL_COPULAS)('the vowel copula %j needs a look word before it', (form) => {
    expect(lookOf(`그는 가수${form} 소년`).stated).toBe(false);
  });

  it.each([
    ['금발인데', 'identity'],
    ['흑발이지만', 'identity'],
    ['흉터조차', 'identity'],
    ['날씬하지 않다', 'build'],
    ['잘생겼었다', 'face'],
    ['미녀지만', 'face'],
    ['창백했음', 'skin'],
    ['대머리였지만', 'identity'],
    ['대머리예요', 'identity'],
  ])('the owner example %j reads a look (%s)', (text, category) => {
    expect(lookOf(text).categories).toEqual([category]);
  });

  it.each(['돈이 모자라서 못 샀다', '모자라는 사람', '잠이 모자라 피곤하다', '일손이 모자랐다', '모자라던 잠'])('the verb 모자라다 in %j is not a hat', (text) => {
    expect(lookOf(text).stated).toBe(false);
  });

  it.each(['학교 가면같은 반 친구를 만났다', '시장 가면같은 가게가 많다'])('같은 is not a particle: %j is the verbal 가면', (text) => {
    expect(lookOf(text).stated).toBe(false);
  });

  it('the redundant forms 해도 (해 + 도), 겼다는 (겼다 + 는) and now 하지만 (하지 + 만) read as before', () => {
    expect(lookOf('그는 날씬해도 힘이 셌다').categories).toEqual(['build']);
    expect(lookOf('그가 잘생겼다는 소문').categories).toEqual(['face']);
    expect(lookOf('그녀는 날씬하지만 강하다').categories).toEqual(['build']);
  });

  for (const [text, category] of R9_1_LEFT_OUT) {
    it.fails(`known miss (left out by R9-1): ${text} is not read as ${category}`, () => {
      expect(lookOf(text).categories).toContain(category);
    });
  }
});

describe('P1 (2026-11-24): each look category is compiled as regexps under the Node 22 optimization limit', () => {
  // V8 12.4 (Node 22, the CI runtime) leaves a regexp whose source exceeds about 20 KB unoptimized; the categories ran
  // about 13 times slower there. Each category is cut between whole entries into regexps below 16,000 characters.
  const lists = terms as unknown as { look: Record<string, Parameters<typeof categoryEntries>[0]> };
  const chunks = lookChunks();

  it('every compiled chunk stays below 20,000 characters, with the case-insensitive flag only (no global state)', () => {
    for (const name of LOOK_CATEGORIES) {
      expect(chunks[name].length, name).toBeGreaterThan(0);
      for (const chunk of chunks[name]) {
        expect(chunk.source.length, name).toBeLessThan(20_000);
        expect(chunk.flags, name).toBe('i');
      }
    }
  });

  it.each(LOOK_CATEGORIES)('the %s chunks join to exactly its whole alternation, every entry once and in order', (name) => {
    const whole = new RegExp(categoryEntries(lists.look[name]).map((e) => `(?:${entryPattern(e)})`).join('|'), 'i').source;
    expect(chunks[name].map((c) => c.source).join('|')).toBe(whole);
    // A category the limit does not reach stays one regexp, as before (every chunk source is below 16,000).
    if (whole.length < 16_000) expect(chunks[name]).toHaveLength(1);
  });
});
