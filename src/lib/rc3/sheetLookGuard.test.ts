/**
 * S3-004b CP4.1 and CP4.3: the prompt guard's acceptance cases and invariants.
 *
 * The exact cases are copied from the CP0 decision register, section 7 ("S3-004b: prompt guard"), as the owner's
 * brief lists them; none was produced by running the guard. The invariants are checked on descriptions generated from
 * a vocabulary written for this file (held out: most of its words are in none of the guard's lists), with every
 * separator the guard reads, quotes, brackets, measurements and both line-break styles. A deterministic seed makes
 * every run the same.
 */
import { describe, expect, it } from 'vitest';

import terms from '../../../mithril-backend/app/core/rc3_step3_look_terms.json';
import { categoryEntries, LOOK_CATEGORIES, lookOf, sheetLookText, statesHiddenFace } from './sheetLook';

const unchanged = (input: string) => ({ text: input, leftOut: [] });

describe('S3-004b CP4.1: the CP0 section 7 acceptance cases (exact)', () => {
  it.each([
    '평소에는 흑발, 꿈속의 모습, 은발에 날개',
    'In a dream, she has white wings',
    '꿈속의 모습, 은발에 날개',
    '흑발. 꿈속의 모습. 은발에 날개.',
    '회상 속, 교복 차림',
    'In this scene, wearing a hospital gown',
    'In the dream, his face is hidden, black hair',
  ])('H1: %j stays unchanged, with no suggestion to remove the scope', (input) => {
    expect(sheetLookText(input)).toEqual(unchanged(input));
    // Confirming a hidden face changes nothing here either: the scope governs what follows it.
    expect(sheetLookText(input, { faceHidden: true })).toEqual(unchanged(input));
  });

  it('H1 control, revised by the owner (OD-1, 2026-11-24): only the personality clause goes; the dream setting stays', () => {
    // Was "검은 머리." in CP0 section 7; OD-1 (option b) keeps a setting written after a kept clause on its line.
    expect(sheetLookText('검은 머리, 소심한 성격, 꿈속의 모습.')).toEqual({
      text: '검은 머리, 꿈속의 모습.',
      leftOut: [{ part: '소심한 성격', reason: 'personality', kept: null }],
    });
  });

  it.each([
    'a lazy, drooping left eye',
    'an honest, open face',
    'curious, wide eyes',
    'tall, a lazy, drooping left eye',
    'a shy, freckled girl with red hair',
    'a stubborn, square jaw',
  ])('H2: %j stays unchanged', (input) => {
    expect(sheetLookText(input)).toEqual(unchanged(input));
  });

  it.each([
    ['black hair, shy', 'black hair'],
    ['Black hair, shy, with a scar', 'Black hair, with a scar'],
  ])('H2 positive control: %j → %j', (input, output) => {
    expect(sheetLookText(input).text).toBe(output);
  });

  it.each(['외모와 달리, 소심한 성격', '금발, 외모와 달리, 소심한 성격'])('Medium: %j stays unchanged', (input) => {
    expect(sheetLookText(input)).toEqual(unchanged(input));
  });

  it.each([
    ['별명은"바보, 착한 성격, 곰"', '별명은"바보, 착한 성격, 곰"'],
    ['검은 머리, 소심한 성격\r\n큰 눈', '검은 머리\r\n큰 눈'],
    ['검은 머리. 소심한 성격\n큰 눈', '검은 머리.\n큰 눈'],
    ['검은 머리. 소심한 성격', '검은 머리.'],
  ])('Low: %j → %j', (input, output) => {
    expect(sheetLookText(input).text).toBe(output);
  });

  it.each(['왼쪽 뺨에 긴 상처', '이마에 상처 자국'])('must keep: %j is never suggested', (input) => {
    for (const around of [input, `소심한 성격, ${input}`, `${input}, 소심한 성격`, `${input}\n꿈속의 모습`]) {
      expect(sheetLookText(around).leftOut.map((p) => p.part), around).not.toContain(input);
    }
  });
});

describe('S3-004b CP4.3: a hidden-face rule is suggested only once the constraint is confirmed (O-12)', () => {
  const rules = ['얼굴이 보이지 않음', '얼굴이 가려짐', 'face hidden', 'face never shown', 'hidden face'];

  it.each(rules)('%j is detected as a hidden face, and never suggested unconfirmed', (rule) => {
    expect(statesHiddenFace(rule)).toBe(true);
    for (const input of [`흑발, ${rule}`, `${rule}, 큰 키`, `black hair; ${rule}.`]) {
      expect(sheetLookText(input).leftOut.map((p) => p.part), input).toEqual([]);
    }
  });

  it.each(rules)('%j confirmed: suggested as a hidden-face rule, whole', (rule) => {
    const out = sheetLookText(`흑발, ${rule}`, { faceHidden: true });
    expect(out.leftOut).toEqual([{ part: rule, reason: 'hiddenFace', kept: null }]);
    expect(out.text).toBe('흑발');
  });

  it('a face that is only shaded or a mask worn in one clause is not a hidden-face rule to remove', () => {
    for (const input of ['가면으로 얼굴을 가린 남자', '얼굴을 반쯤 가린 긴 앞머리', '잘생긴 얼굴을 가린 남자']) {
      expect(sheetLookText(`흑발, ${input}`, { faceHidden: true }).leftOut, input).toEqual([]);
    }
  });

  it('reads nothing else as a hidden face', () => {
    for (const text of ['', '흑발, 큰 키', 'round face', '얼굴형이 둥글다', 'a face like the moon', undefined, 42]) {
      expect(statesHiddenFace(text), String(text)).toBe(false);
    }
  });
});

describe('S3-004b CP4.1: a look term split across a separator touches both halves (never suggested)', () => {
  // With today's lists no multi-word look term has a half the guard would suggest on its own, so this holds by the
  // other rules too; it is here so that a list change that makes the case reachable is tested the day it lands.
  it('for every multi-word look term, no half is suggested when a line break splits it', () => {
    const look = (terms as unknown as { look: Record<string, Parameters<typeof categoryEntries>[0]> }).look;
    let checked = 0;
    const failures: string[] = [];
    for (const name of LOOK_CATEGORIES) {
      for (const entry of categoryEntries(look[name])) {
        const term = entry.ko ?? entry.en;
        if (typeof term !== 'string' || !term.includes(' ')) continue;
        const words = term.split(' ');
        for (let k = 1; k < words.length; k += 1) {
          const [left, right] = [words.slice(0, k).join(' '), words.slice(k).join(' ')];
          for (const input of [`검은 머리, ${left}\n${right}`, `black hair, ${left}\n${right}`, `${left}\n${right}, 큰 키`]) {
            checked += 1;
            const parts = sheetLookText(input).leftOut.map((p) => p.part);
            if (parts.includes(left) || parts.includes(right)) failures.push(input);
          }
        }
      }
    }
    // 21 inputs today (7 multi-word terms); only that the scan is not empty is pinned, so the lists may change.
    expect(checked).toBeGreaterThan(0);
    expect(failures).toEqual([]);
  });
});

/** The parts a description would lose, and the text it keeps (each case asserts both). */
const outcome = (input: string, faceHidden = false) => {
  const out = sheetLookText(input, { faceHidden });
  return { kept: out.text, suggested: out.leftOut.map((p) => p.part) };
};

describe('S3-004b fix pass B2: English adjective runs, read with the shared classifier (lookOf)', () => {
  it.each([
    // one adjective before a visual noun
    ['curious, wide eyes'],
    // several adjectives before a visual noun, personality-looking ones among them
    ['curious, bright, wide eyes'],
    ['shy, timid, downcast eyes'],
    ['lazy, droopy, half-closed eye'],
    ['stubborn, proud, square jaw'],
    // the head is a look only the shared classifier knows (build)
    ['timid, slender body'],
    // articles: a noun phrase, never a personality clause
    ['a lazy, drooping left eye'],
    ['an honest, open face'],
    ['a stubborn, square jaw'],
  ])('%j stays whole, nothing suggested', (input) => {
    expect(outcome(input)).toEqual({ kept: input, suggested: [] });
  });

  it.each([
    // a personality fragment of its own, after or before the look
    ['black hair, shy', 'black hair', ['shy']],
    ['Black hair, shy, with a scar', 'Black hair, with a scar', ['shy']],
    // a run needs a head: a lone look adjective is another item
    ['shy, tall', 'tall', ['shy']],
    // only commas join a run: a line break or a semicolon ends it
    ['black hair, shy\nwide eyes', 'black hair\nwide eyes', ['shy']],
    ['black hair, shy; wide eyes', 'black hair; wide eyes', ['shy']],
    // a multi-word personality clause before a lone look adjective still goes
    ['shy and timid, tall', 'tall', ['shy and timid']],
    // a noun neither the classifier nor the guard knows: a recorded limitation (owner: no new vocabulary)
    ['honest, open expression', 'open expression', ['honest']],
  ])('%j keeps %j and suggests %j', (input, kept, suggested) => {
    expect(outcome(input)).toEqual({ kept, suggested });
  });

  it('a visual phrase after a separate personality fragment keeps both looks and loses only the fragment', () => {
    expect(outcome('red hair, shy and timid; green eyes')).toEqual({ kept: 'red hair; green eyes', suggested: ['shy and timid'] });
    // Joined to the look phrase by a comma it may describe it, so it stays (as in CP4.1; conservative).
    expect(outcome('red hair, shy and timid, green eyes')).toEqual({ kept: 'red hair, shy and timid, green eyes', suggested: [] });
    expect(outcome('black hair, shy, with a scar, curious, wide eyes')).toEqual({
      kept: 'black hair, with a scar, curious, wide eyes',
      suggested: ['shy'],
    });
  });

  it('every phrase the shared classifier reads as a look counts as a head (no second, narrower list)', () => {
    // A head known only to lookOf (S3-004a): the guard agrees with it.
    expect(lookOf('slender body').stated).toBe(true);
    expect(outcome('timid, slender body')).toEqual({ kept: 'timid, slender body', suggested: [] });
    expect(outcome('curious, bright, slender body')).toEqual({ kept: 'curious, bright, slender body', suggested: [] });
  });
});

describe('S3-004b fix pass OD-1 (owner decision 2026-11-24, option b): a setting after a kept clause on its line stays', () => {
  it.each([
    ['She has white wings, in a dream'],
    ['Black hair, in a flashback'],
    ['은발에 날개, 꿈속의 모습'],
    ['평소에는 흑발, 꿈속의 모습, 은발에 날개'],
    ['In a dream, she has white wings'],
  ])('%j stays whole, nothing suggested', (input) => {
    expect(outcome(input)).toEqual({ kept: input, suggested: [] });
  });

  it.each([
    // a personality clause before a trailing setting: only it goes
    ['Black hair, shy, in a dream', 'Black hair, in a dream', ['shy']],
    ['검은 머리, 소심한 성격, 꿈속의 모습.', '검은 머리, 꿈속의 모습.', ['소심한 성격']],
    // negative controls: nothing kept before the setting on its own line, and nothing after it
    ['검은 머리\n꿈속의 모습', '검은 머리', ['꿈속의 모습']],
    ['검은 머리\n소심한 성격, 꿈속의 모습', '검은 머리', ['소심한 성격', '꿈속의 모습']],
  ])('%j keeps %j and suggests %j', (input, kept, suggested) => {
    expect(outcome(input)).toEqual({ kept, suggested });
  });
});

describe('S3-004b fix pass: the hidden-face rule that touches a face look (the surviving mutant)', () => {
  it('confirmed: 계란형 + line break + 얼굴이 보이지 않음 reads 계란형 얼굴 as a face look, so nothing is suggested', () => {
    expect(lookOf('계란형 얼굴').categories).toContain('face');
    expect(outcome('계란형\n얼굴이 보이지 않음', true)).toEqual({ kept: '계란형\n얼굴이 보이지 않음', suggested: [] });
    expect(outcome('흑발, 계란형\n얼굴이 보이지 않음', true)).toEqual({ kept: '흑발, 계란형\n얼굴이 보이지 않음', suggested: [] });
  });

  it('controls: unconfirmed, nothing either; confirmed and not touching a look, the rule is suggested', () => {
    expect(outcome('계란형\n얼굴이 보이지 않음', false)).toEqual({ kept: '계란형\n얼굴이 보이지 않음', suggested: [] });
    expect(outcome('흑발, 얼굴이 보이지 않음', true)).toEqual({ kept: '흑발', suggested: ['얼굴이 보이지 않음'] });
  });
});


// --- invariants on generated descriptions -------------------------------------------------------------------------

/** mulberry32: a small deterministic generator, so a failure names a case that reproduces. */
function rng(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

type Kind = 'look' | 'personality' | 'scope' | 'hidden' | 'other';
interface Fragment {
  text: string;
  kind: Kind;
}

// Held out: written for this file. The look phrases use words the look lists may or may not know; the guard must never
// suggest one that part a recognises. The personality phrases mix list stems with words the lists do not have.
const VOCAB: Fragment[] = [
  ...[
    '은빛 단발', '주근깨 많은 뺨', '왼팔에 붕대', '짙은 쌍꺼풀', '하얀 셔츠 차림', '키 175cm', '눈물점(왼쪽 눈 아래)',
    '"까마귀" 문신', '갈색 곱슬머리', '마른 체형', '안경', '귀에 피어싱', 'yellow raincoat', 'freckles on the nose',
    'a jagged scar (left cheek)', 'crane tattoo on the wrist', 'silver hair', 'round glasses', '1.6m tall', '흉터 자국',
  ].map((text) => ({ text, kind: 'look' as const })),
  ...[
    '소심한 성격', '덜렁대는 성격', '고지식한 성격', '성격은 털털함', '착한 성격이다', 'shy', 'grumpy', 'shy and timid',
    'cheerful and nosy', 'stubborn', '무척 다정한 성격',
  ].map((text) => ({ text, kind: 'personality' as const })),
  ...['꿈속의 모습', '회상 속', '이 장면에서', 'in a dream', 'during the flashback', 'in this scene', '꿈에서'].map(
    (text) => ({ text, kind: 'scope' as const })
  ),
  ...['얼굴이 보이지 않음', 'face hidden', '얼굴이 가려짐'].map((text) => ({ text, kind: 'hidden' as const })),
  ...['20대 초반', '나린의 언니', 'Dr. Han', '외모와 달리', 'unlike his looks', '키에 비해', '그리고 금발', 'but tall'].map(
    (text) => ({ text, kind: 'other' as const })
  ),
];
const SEPARATORS = [', ', ',', '; ', '. ', '\n', '\r\n', '，', ' ,  ', ',\r\n'];

function generate(count: number, seed: number): Array<{ input: string; fragments: Fragment[] }> {
  const next = rng(seed);
  const pick = <T,>(list: T[]) => list[Math.floor(next() * list.length)];
  const out: Array<{ input: string; fragments: Fragment[] }> = [];
  while (out.length < count) {
    const n = 2 + Math.floor(next() * 4);
    const fragments: Fragment[] = [];
    while (fragments.length < n) {
      const f = pick(VOCAB);
      if (!fragments.some((g) => g.text === f.text)) fragments.push(f);
    }
    let input = fragments[0].text;
    for (const f of fragments.slice(1)) {
      // A sentence stop only after Hangul, where the guard reads one; otherwise a comma.
      const sep = pick(SEPARATORS);
      input += (sep === '. ' && !/[가-힣]$/.test(input) ? ', ' : sep) + f.text;
    }
    if (next() < 0.3) input += pick(['.', '\n', '\r\n', '', ',']);
    out.push({ input, fragments });
  }
  return out;
}

const isSubsequence = (short: string, long: string) => {
  let k = 0;
  for (const ch of long) if (ch === short[k]) k += 1;
  return k === short.length;
};

describe('S3-004b CP4.1: invariants on generated descriptions (held-out vocabulary)', () => {
  const cases = generate(4000, 20261124);

  it('covers every kind of fragment and separator, and still suggests something in a fair share', () => {
    const suggested = cases.filter(({ input }) => sheetLookText(input).leftOut.length > 0).length;
    expect(cases.length).toBe(4000);
    for (const kind of ['look', 'personality', 'scope', 'hidden', 'other'] as Kind[]) {
      expect(cases.some((c) => c.fragments.some((f) => f.kind === kind)), kind).toBe(true);
    }
    for (const sep of SEPARATORS) expect(cases.some((c) => c.input.includes(sep)), JSON.stringify(sep)).toBe(true);
    expect(suggested).toBeGreaterThan(200);
  });

  it.each([false, true])('holds every invariant (face hidden confirmed: %s)', (faceHidden) => {
    const failures: string[] = [];
    for (const { input, fragments } of cases) {
      const out = sheetLookText(input, { faceHidden });
      const parts = out.leftOut.map((p) => p.part);
      const where = JSON.stringify(input);
      const removed = (f: Fragment) => parts.includes(f.text);
      // Only whole clauses are suggested: each part is exactly one generated fragment.
      if (!parts.every((p) => fragments.some((f) => f.text === p))) failures.push(`whole: ${where}`);
      // Only what is confidently not a look: personality, scope or (confirmed) hidden face.
      for (const f of fragments.filter(removed)) {
        if (f.kind === 'look' || f.kind === 'other') failures.push(`kind ${f.kind}: ${where}`);
        if (f.kind === 'hidden' && !faceHidden) failures.push(`hidden unconfirmed: ${where}`);
        if (lookOf(f.text).stated) failures.push(`look: ${where}`);
      }
      // Kept clauses are byte-identical and in order; nothing is added: the output only deletes.
      let at = 0;
      for (const f of fragments.filter((g) => !removed(g))) {
        const found = out.text.indexOf(f.text, at);
        if (found < 0) failures.push(`kept ${JSON.stringify(f.text)}: ${where}`);
        else at = found + f.text.length;
      }
      if (!isSubsequence(out.text, input)) failures.push(`order: ${where}`);
      // A description is never emptied.
      if (input.trim() !== '' && out.text.trim() === '') failures.push(`empty: ${where}`);
      // A scope is never removed while anything kept follows it, and a kept scope is never left with nothing after it
      // that followed it before.
      fragments.forEach((f, i) => {
        if (f.kind !== 'scope') return;
        const later = fragments.slice(i + 1);
        if (removed(f) && later.some((g) => !removed(g))) failures.push(`scope removed: ${where}`);
        if (!removed(f) && later.length > 0 && later.every(removed)) failures.push(`scope orphaned: ${where}`);
      });
      // Line breaks keep their style: no CRLF is cut to a bare LF or CR.
      if (out.text !== input) {
        const lone = (s: string) => (s.match(/(?<!\r)\n|\r(?!\n)/g) ?? []).length;
        if (lone(out.text) > lone(input)) failures.push(`line break: ${where}`);
      }
      // No new doubled or stray punctuation.
      for (const mark of ['..', ',.', ';.', ', ,', ',,', '.,', '. .', ',\n', ',\r\n']) {
        if (out.text.split(mark).length > input.split(mark).length) failures.push(`${JSON.stringify(mark)}: ${where}`);
      }
      // leftOut is exact: an unchanged text lists nothing, a changed one lists what went.
      if ((out.text === input) !== (parts.length === 0)) failures.push(`leftOut: ${where}`);
    }
    expect(failures.slice(0, 20)).toEqual([]);
  }, 60_000);
});
