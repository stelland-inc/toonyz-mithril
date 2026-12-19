import fs from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { Rc3Direction } from '../../services/firestore/types';
import { adviceGroup, canOverride, checkItems, readiness, stagingWarnings } from './directionReview';

const direction = (extra: Partial<Rc3Direction> = {}) =>
  ({
    status: 'ready',
    direction: { shots: [{ shot_id: 'S01_SH01', scene_id: 'S01_DOOR' }] },
    checkErrors: [],
    directionDigest: 'dd',
    sceneGraphDigest: 'dd',
    ...extra,
  }) as unknown as Rc3Direction;

describe('what stands in the way of approval', () => {
  it('agrees with the backend about which codes a written reason can clear', () => {
    const source = fs.readFileSync(path.join(process.cwd(), 'mithril-backend/app/core/rc3_workflow.py'), 'utf8');
    const table = source.slice(source.indexOf('REPAIRS'), source.indexOf('MIN_REASON'));
    const part = table.slice(table.indexOf('# --- check_direction ---'));
    const rows = [...part.matchAll(/"([A-Z_]+)":\s*\(([^)]*)\)/g)].map((m) => [m[1], m[2].includes('OVERRIDE')] as const);
    expect(rows.length).toBeGreaterThan(20);
    for (const [code, override] of rows) expect([code, canOverride(`${code}:X`)]).toEqual([code, override]);
  });

  it('says what, why and what to do for every code, and finds the shot or scene it names', () => {
    const items = checkItems(direction({ checkErrors: ['BEAT_COVERAGE_OR_ORDER', 'SHOT_TEXT_POLICY:S01_SH01', 'STATE_REVIEW:S01_DOOR:R1', 'SOMETHING_NEW'] }));
    expect(items.map((i) => [i.kind, i.severity, i.shotId, i.sceneId])).toEqual([
      ['BEAT_COVERAGE_OR_ORDER', 'blocker', null, null],
      ['SHOT_TEXT_POLICY', 'override', 'S01_SH01', 'S01_DOOR'],
      ['STATE_REVIEW', 'override', null, 'S01_DOOR'],
      ['SOMETHING_NEW', 'blocker', null, null],
    ]);
    for (const item of items)
      for (const key of [item.words.title, item.words.why, item.words.action] as TranslationKey[])
        for (const language of ['ko', 'en'] as const) expect(translate(key, language)).not.toMatch(/^rc3_|^$/);
  });
});

describe('one truth per shot', () => {
  it('has words in both languages for every code of the server, each asking for a written reason', () => {
    const codes = ['rc4_shot_agreement', 'rc4_card_needed'].flatMap((file) =>
      [...fs.readFileSync(path.join(process.cwd(), `mithril-backend/app/core/${file}.py`), 'utf8').matchAll(/^([A-Z_]+) = "\1"/gm)].map((m) => m[1])
    );
    expect(codes).toHaveLength(5);
    const items = checkItems(direction({ checkErrors: codes.map((c) => `AGREE:${c}:S01_SH01`) }));
    expect(items.map((i) => [i.severity, i.shotId])).toEqual(codes.map(() => ['override', 'S01_SH01']));
    expect(new Set(items.map((i) => i.words.title)).size).toBe(codes.length);
    for (const item of items)
      for (const key of [item.words.title, item.words.why, item.words.action] as TranslationKey[])
        for (const language of ['ko', 'en'] as const) expect(translate(key, language)).not.toMatch(/^rc[34]_|^$/);
  });
});

describe('readiness', () => {
  const state = (extra: Partial<Rc3Direction> = {}, rest: Partial<Parameters<typeof readiness>[0]> = {}) =>
    readiness({ direction: direction(extra), approved: false, current: true, warnings: 0, strict: true, ...rest });

  it('is one of: ready, with warnings, with a reason, fix first, out of date, approved, not ready', () => {
    expect(state()).toBe('ready');
    expect(state({}, { warnings: 2 })).toBe('ready_warnings');
    expect(state({ checkErrors: ['SHOT_BUDGET'] })).toBe('needs_reason');
    expect(state({ checkErrors: ['SHOT_BUDGET', 'DUPLICATE_SHOT'] })).toBe('needs_fix');
    expect(state({}, { current: false })).toBe('outdated');
    expect(state({}, { approved: true })).toBe('approved');
    expect(state({}, { approved: true, current: false })).toBe('outdated'); // approved, then something changed
    expect(state({ status: 'review' })).toBe('not_ready');
    expect(state({ direction: null })).toBe('not_ready');
  });

  it('says check errors are only warnings where the server does not stop an approval for them', () => {
    expect(state({ checkErrors: ['DUPLICATE_SHOT'] }, { strict: false })).toBe('ready_warnings');
  });
});

describe('the rest', () => {
  it('counts staging findings worth a look, never on a staging of other shots or a v4 scene answered elsewhere', () => {
    const violation = { level: 'warning', code: 'X', shot_id: null, message: '' };
    const graphs = { A: { violations: [violation, violation] }, B: { violations: [violation], stateValidation: {} } } as unknown as Rc3Direction['sceneGraphs'];
    const checks = { worldChecks: [{ code: 'X' }] } as unknown as Partial<Rc3Direction>;
    expect(stagingWarnings(direction({ sceneGraphs: graphs, ...checks }))).toBe(3);
    expect(stagingWarnings(direction({ sceneGraphs: graphs, sceneGraphDigest: 'old' }))).toBe(0);
  });

  it('groups advice by what it is about', () => {
    expect(adviceGroup('REACTION_UNSEEN')).toBe('staging');
    expect(adviceGroup('FRAMING_MAY_BREAK')).toBe('camera');
    expect(adviceGroup('SHOT_LINES_TOO_LONG')).toBe('duration');
    expect(adviceGroup('NEW_ADVICE')).toBe('story');
  });
});
