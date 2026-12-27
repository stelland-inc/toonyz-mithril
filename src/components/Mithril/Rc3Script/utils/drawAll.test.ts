import { describe, expect, it } from 'vitest';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import { nextDrawAll, planDrawAll, type DrawAllView } from './drawAll';

type Row = DrawAllView['rows'][number];
const row = (kind: Row['kind'], id: string, extra: Partial<Row> = {}): Row => ({ kind, id, docId: `doc-${id}`, imageRef: null, ...extra });
const links = (map: Record<string, string>): Rc3IdentityList => ({
  rows: [],
  findings: [],
  records: Object.fromEntries(Object.entries(map).map(([id, inheritsFrom]) => [id, { inheritsFrom, ageNote: '', constraints: [] }])),
});
const view = (rows: Row[], list: Rc3IdentityList | null = null, drawing: string[] = []): DrawAllView => ({
  rows, list, drawing: (key) => drawing.includes(key),
});
const ids = (rows: readonly Row[]) => rows.map((r) => r.id);
const none = () => null;

describe('planDrawAll (#1158)', () => {
  it('takes every kind without a picture, and nothing drawn, drawing or unprepared', () => {
    const rows = [
      row('character', 'A'), row('background', 'B'), row('item', 'C'),
      row('character', 'DONE', { imageRef: 'x' }), row('item', 'BUSY'), row('item', 'NEW', { docId: null }),
    ];
    expect(ids(planDrawAll(view(rows, null, ['item:BUSY']), none).draw)).toEqual(['A', 'B', 'C']);
  });

  it('leaves out a reusable sheet, and a character linked to it', () => {
    const plan = planDrawAll(view([row('character', 'ADULT'), row('character', 'CHILD')], links({ CHILD: 'ADULT' })), (r) => (r.id === 'ADULT' ? 'reuse' : null));
    // The reused base is coming (spec D8), so the linked character is drawn, not blocked.
    expect([ids(plan.draw), ids(plan.reuse), ids(plan.blocked)]).toEqual([['CHILD'], ['ADULT'], []]);
  });

  it('puts each entry in one group: outside first, then reuse, unapproved, reference, draw (R7)', () => {
    const rows = [
      row('character', 'LEON'), row('character', 'ELISA'), row('character', 'WILLIAM', { inScript: false }),
      row('character', 'STORYONLY', { inScript: false }), row('item', 'IDLE', { reached: false }), row('background', 'PALACE'),
      row('character', 'NEWCOMER'),
    ];
    const kind = (r: Row) => (['LEON', 'ELISA', 'STORYONLY'].includes(r.id) ? 'reuse' : r.id === 'WILLIAM' ? 'reference' : null);
    const plan = planDrawAll(view(rows), kind);
    expect([ids(plan.reuse), ids(plan.outside), ids(plan.reference), ids(plan.draw)]).toEqual([
      ['LEON', 'ELISA'], ['WILLIAM', 'STORYONLY', 'IDLE'], [], ['PALACE', 'NEWCOMER'],
    ]);
  });

  it('draws a reference entry with the paid ones, and keeps a linked one after its base', () => {
    const rows = [row('character', 'OLD'), row('character', 'YOUNG')];
    const plan = planDrawAll(view(rows, links({ YOUNG: 'OLD' })), (r) => (r.id === 'OLD' ? 'reference' : null));
    expect([ids(plan.reference), ids(plan.draw), ids(plan.blocked)]).toEqual([['OLD'], ['YOUNG'], []]);
  });

  it('follows a chain of links, and never takes a loop or a base that gets no sheet', () => {
    const rows = ['C', 'B', 'A', 'X', 'Y', 'Z'].map((id) => row('character', id));
    const plan = planDrawAll(view(rows, links({ C: 'B', B: 'A', X: 'Y', Y: 'X', Z: 'ELSEWHERE' })), none);
    expect(ids(plan.draw)).toEqual(['C', 'B', 'A']);
    expect(ids(plan.blocked)).toEqual(['X', 'Y', 'Z']);
  });

  it('with the age switch, leaves out a character whose base face is not approved', () => {
    const base = { baseId: 'ADULT', recordKey: 'k', stateKey: 's', baseState: 'b', sharedAnchors: [] };
    const list = { ...links({ TEEN: 'GONE' }), variantBases: { CHILD: { ...base, faceUrl: null }, ELDER: { ...base, faceUrl: 'f' } } };
    const plan = planDrawAll(view(['CHILD', 'ELDER', 'TEEN'].map((id) => row('character', id)), list), none);
    expect([ids(plan.draw), ids(plan.unapproved)]).toEqual([['ELDER', 'TEEN'], ['CHILD']]);
  });
});

describe('nextDrawAll (#1158)', () => {
  const rows = ['A', 'B', 'C', 'D', 'E'].map((id) => row('item', id));
  const keys = rows.map((r) => `item:${r.id}`);

  it('keeps to 3 at once', () => {
    expect(nextDrawAll(keys, 0, view(rows)).start).toEqual(keys.slice(0, 3));
    expect(nextDrawAll(keys, 2, view(rows)).start).toEqual(keys.slice(0, 1));
    expect(nextDrawAll(keys, 3, view(rows)).start).toEqual([]);
  });

  it('holds a linked character until its base has a picture, and skips it when the base fails', () => {
    const list = links({ CHILD: 'ADULT' });
    const child = row('character', 'CHILD');
    const at = (adult: Partial<Row>, drawing: string[]) =>
      nextDrawAll(['character:CHILD'], 0, view([child, row('character', 'ADULT', adult)], list, drawing));
    expect(at({}, ['character:ADULT'])).toEqual({ start: [], skip: [], drop: [] });
    expect(at({ imageRef: 'x' }, []).start).toEqual(['character:CHILD']);
    expect(at({}, []).skip).toEqual(['character:CHILD']);
  });

  it('never starts an entry drawn or started by its own button meanwhile', () => {
    const next = nextDrawAll(['item:A', 'item:B'], 0, view([row('item', 'A', { imageRef: 'x' }), row('item', 'B')], null, ['item:B']));
    expect(next).toEqual({ start: [], skip: [], drop: ['item:A', 'item:B'] });
  });
});
