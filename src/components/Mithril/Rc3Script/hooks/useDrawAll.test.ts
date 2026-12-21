// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Rc3SheetRow } from '../utils/sheets';

vi.mock('./useRc3Sheets', () => ({ rowKey: (r: { kind: string; id: string }) => `${r.kind}:${r.id}` }));

import { askPaidAhead, setPaidConfirmer } from '@/lib/paid/paidGuard';
import { useDrawAll } from './useDrawAll';
import { useRc3Identity, type Rc3DrawIdentity } from './useRc3Identity';
import type { Rc3SheetState } from './useRc3Sheets';

const row = (kind: Rc3SheetRow['kind'], id: string, imageRef: string | null = null) =>
  ({ kind, id, label: id, docId: `doc-${id}`, imageRef }) as Rc3SheetRow;

/** What the server has: the links and the pictures the identity list names. */
const server = { links: {} as Record<string, string>, pictures: {} as Record<string, string>, fail: false };
/** Every draw sent: the picture of the base its identity list gave at that moment. */
const sent: Array<{ id: string; base: string | null; anchor?: string }> = [];
/** Reuses applied, in order. */
const applied: string[] = [];
/** The offers' ids whose Use the server refuses. */
const refused = new Set<string>();

beforeEach(() => {
  Object.assign(server, { links: {}, pictures: {}, fail: false });
  sent.length = 0;
  applied.length = 0;
  refused.clear();
  vi.stubGlobal('fetch', vi.fn(async () => {
    if (server.fail) return { ok: false, json: async () => ({ error: 'down' }) };
    const ids = new Set([...Object.keys(server.links), ...Object.values(server.links)]);
    return {
      ok: true,
      json: async () => ({
        findings: [],
        records: Object.fromEntries(Object.entries(server.links).map(([id, inheritsFrom]) => [id, { inheritsFrom, ageNote: '', constraints: [] }])),
        rows: [...ids].map((id) => ({ entityId: id, name: id, sheetImageRef: server.pictures[id] ?? '', crops: null, usable: false, record: null })),
      }),
    };
  }));
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

/** The step's wiring with the real identity hook. A draw returns at once, as a submitted job does; `land` ends it. */
function setup(start: Rc3SheetRow[], runId = 'r1', give: { reuse?: string[]; reference?: Record<string, string> } = {}) {
  return renderHook(({ run }) => {
    const [rows, setRows] = useState(start);
    const [states, setStates] = useState<Record<string, Rc3SheetState>>({});
    const identity = useRc3Identity('p1', true, rows.map((r) => r.imageRef ?? '').join('|'));
    const draw = async (r: Rc3SheetRow, from?: Rc3DrawIdentity, options?: { seriesAnchor?: { imageUrl: string } }) => {
      setStates((prev) => ({ ...prev, [`${r.kind}:${r.id}`]: { status: 'generating' } }));
      const checked = from ? await from('p1') : null;
      const list = checked?.status === 'current' ? checked.list : null;
      const base = list?.records[r.id]?.inheritsFrom;
      sent.push({ id: r.id, base: list?.rows.find((x) => x.entityId === base)?.sheetImageRef || null, ...(options?.seriesAnchor && { anchor: options.seriesAnchor.imageUrl }) });
    };
    const apply = async (offer: { entityId: string }) => {
      applied.push(offer.entityId);
      if (refused.has(offer.entityId)) return false;
      server.pictures[offer.entityId] = `series-${offer.entityId}`;
      setRows((prev) => prev.map((r) => (r.id === offer.entityId ? { ...r, imageRef: `series-${offer.entityId}` } : r)));
      return true;
    };
    const all = useDrawAll({
      projectId: 'p1',
      runId: run,
      sheets: { rows, states, draw, refresh: async () => undefined },
      identity,
      series: {
        kindOf: (r) => (give.reuse?.includes(r.id) ? 'reuse' : give.reference?.[r.id] ? 'reference' : null),
        offerFor: (r) => (give.reuse?.includes(r.id) ? ({ entityId: r.id } as never) : null),
        referenceFor: (r) => (give.reference?.[r.id] ? ({ entityId: r.id, imageRef: give.reference[r.id] } as never) : null),
        apply,
      },
    });
    const land = (id: string, ok = true) => {
      const target = rows.find((r) => r.id === id)!;
      if (ok) {
        server.pictures[id] = `pic-${id}`;
        setRows((prev) => prev.map((r) => (r.id === id ? { ...r, imageRef: `pic-${id}` } : r)));
      }
      setStates((prev) => ({ ...prev, [`${target.kind}:${id}`]: ok ? { status: 'idle' } : { status: 'failed', error: 'x' } }));
    };
    return { all, land };
  }, { initialProps: { run: runId } });
}
type Hook = ReturnType<typeof setup>;
const begin = async (hook: Hook) => {
  await act(async () => { await hook.result.current.all.ask(); });
  await act(async () => { hook.result.current.all.confirm(); });
};
const land = (hook: Hook, id: string, ok = true) => act(async () => { hook.result.current.land(id, ok); });
const sentIds = () => sent.map((s) => s.id);

describe('useDrawAll (#1158)', () => {
  it('draws nothing before the confirmation, nor after a cancel', async () => {
    const hook = setup([row('item', 'A')]);
    await act(async () => { await hook.result.current.all.ask(); });
    expect(hook.result.current.all.asking?.draw).toHaveLength(1);
    await act(async () => { hook.result.current.all.cancel(); });
    expect(hook.result.current.all.asking).toBeNull();
    expect(sent).toEqual([]);
  });

  it('holds 3 at once until a picture lands, not until the draw call returns, and draws each once', async () => {
    const hook = setup([row('item', 'A'), row('background', 'B'), row('character', 'C'), row('item', 'D'), row('item', 'DONE', 'old')]);
    await begin(hook);
    await waitFor(() => expect(sentIds().sort()).toEqual(['A', 'B', 'C']));
    await land(hook, 'A');
    await waitFor(() => expect(sentIds()).toContain('D'));
    for (const id of ['B', 'C', 'D']) await land(hook, id);
    await waitFor(() => expect(hook.result.current.all.running).toBe(false));
    expect(sentIds().sort()).toEqual(['A', 'B', 'C', 'D']);
  });

  it('draws a linked character after its base, with the base\'s new picture (real identity hook)', async () => {
    server.links = { CHILD: 'TEEN', TEEN: 'ADULT' };
    const hook = setup([row('character', 'CHILD'), row('character', 'TEEN'), row('character', 'ADULT')]);
    await begin(hook);
    await waitFor(() => expect(sentIds()).toEqual(['ADULT']));
    await land(hook, 'ADULT');
    await waitFor(() => expect(sentIds()).toEqual(['ADULT', 'TEEN']));
    await land(hook, 'TEEN');
    await waitFor(() => expect(sent).toEqual([
      { id: 'ADULT', base: null }, { id: 'TEEN', base: 'pic-ADULT' }, { id: 'CHILD', base: 'pic-TEEN' },
    ]));
  });

  it('skips and names a linked character whose base fails, and goes on with the others', async () => {
    server.links = { CHILD: 'ADULT' };
    const hook = setup([row('character', 'CHILD'), row('character', 'ADULT'), row('item', 'A')]);
    await begin(hook);
    await waitFor(() => expect(sentIds().sort()).toEqual(['A', 'ADULT']));
    await land(hook, 'ADULT', false);
    await land(hook, 'A');
    await waitFor(() => expect(hook.result.current.all.running).toBe(false));
    expect(hook.result.current.all.skipped).toEqual(['character:CHILD']);
    expect(sentIds()).not.toContain('CHILD');
  });

  it('does not draw a linked character when the list cannot be read again after its base landed', async () => {
    server.links = { CHILD: 'ADULT' };
    const hook = setup([row('character', 'CHILD'), row('character', 'ADULT')]);
    await begin(hook);
    await waitFor(() => expect(sentIds()).toEqual(['ADULT']));
    server.fail = true;
    await land(hook, 'ADULT');
    await waitFor(() => expect(hook.result.current.all.skipped).toEqual(['character:CHILD']));
    expect(sentIds()).toEqual(['ADULT']);
  });

  it('starts nothing, and says so, when the links cannot be read', async () => {
    server.fail = true;
    const hook = setup([row('item', 'A')]);
    await act(async () => { await hook.result.current.all.ask(); });
    expect(hook.result.current.all.linksFailed).toBe(true);
    expect(hook.result.current.all.asking).toBeNull();
  });

  it('starts nothing new after Stop, and ends when the started ones do', async () => {
    const hook = setup(['A', 'B', 'C', 'D', 'E'].map((id) => row('item', id)));
    await begin(hook);
    await waitFor(() => expect(sent).toHaveLength(3));
    await act(async () => { hook.result.current.all.stop(); });
    expect(hook.result.current.all.finishing).toBe(true);
    for (const id of ['A', 'B', 'C']) await land(hook, id);
    await waitFor(() => expect(hook.result.current.all.running).toBe(false));
    expect(sentIds()).toEqual(['A', 'B', 'C']);
    expect(hook.result.current.all.plan.draw.map((r) => r.id)).toEqual(['D', 'E']);
  });

  it('drops the queue when another script version opens', async () => {
    const hook = setup(['A', 'B', 'C', 'D'].map((id) => row('item', id)));
    await begin(hook);
    await waitFor(() => expect(sent).toHaveLength(3));
    hook.rerender({ run: 'r2' });
    await land(hook, 'A');
    expect(hook.result.current.all.running).toBe(false);
    expect(sentIds()).not.toContain('D');
  });

  it('applies every reuse before any draw, then draws the rest, and never draws a reused entry (R8, R9)', async () => {
    const hook = setup([row('character', 'LEON'), row('character', 'ELISA'), row('item', 'SWORD')], 'r1', { reuse: ['LEON', 'ELISA'] });
    await act(async () => { await hook.result.current.all.ask(); });
    expect(hook.result.current.all.asking?.reuse.map((r) => r.id)).toEqual(['LEON', 'ELISA']);
    expect(applied).toEqual([]);
    await act(async () => { hook.result.current.all.confirm(); });
    await waitFor(() => expect(sentIds()).toEqual(['SWORD']));
    expect(applied).toEqual(['LEON', 'ELISA']);
    await land(hook, 'SWORD');
    await waitFor(() => expect(hook.result.current.all.running).toBe(false));
    expect(sentIds()).toEqual(['SWORD']);
  });

  it('draws a linked character with the picture its reused base just got (R9)', async () => {
    server.links = { CHILD: 'ADULT' };
    const hook = setup([row('character', 'CHILD'), row('character', 'ADULT')], 'r1', { reuse: ['ADULT'] });
    await begin(hook);
    await waitFor(() => expect(sent).toEqual([{ id: 'CHILD', base: 'series-ADULT' }]));
  });

  it('does not draw an entry whose reuse is refused, and goes on with the others (R10)', async () => {
    refused.add('LEON');
    const hook = setup([row('character', 'LEON'), row('character', 'ELISA'), row('item', 'SWORD')], 'r1', { reuse: ['LEON', 'ELISA'] });
    await begin(hook);
    await waitFor(() => expect(sentIds()).toEqual(['SWORD']));
    expect(applied).toEqual(['LEON', 'ELISA']);
    await land(hook, 'SWORD');
    await waitFor(() => expect(hook.result.current.all.running).toBe(false));
    expect(sentIds()).toEqual(['SWORD']);
  });

  it('draws a reference entry with the series sheet as its anchor (R11)', async () => {
    const hook = setup([row('character', 'OLD'), row('item', 'SWORD')], 'r1', { reference: { OLD: 'https://cdn/old.png' } });
    await begin(hook);
    await waitFor(() => expect(sent.map((s) => [s.id, s.anchor]).sort()).toEqual([['OLD', 'https://cdn/old.png'], ['SWORD', undefined]]));
  });

  describe('one paid dialog for the batch (#1182)', () => {
    const confirmer = vi.fn(async () => true);
    beforeEach(() => {
      window.__mithrilPaidGuardInstalled__ = true;
      confirmer.mockReset();
      confirmer.mockImplementation(async () => true);
      setPaidConfirmer(confirmer);
    });
    afterEach(() => {
      window.__mithrilPaidGuardInstalled__ = false;
      setPaidConfirmer(null);
    });
    const submit = '/api/prop-design/orchestrator/submit';

    it('asks once for every paid draw together, never for a reuse, then draws them all', async () => {
      const hook = setup(
        [row('character', 'LEON'), row('item', 'A'), row('background', 'B'), row('character', 'OLD')],
        'r1',
        { reuse: ['LEON'], reference: { OLD: 'https://cdn/old.png' } }
      );
      await begin(hook);
      await waitFor(() => expect(sentIds().sort()).toEqual(['A', 'B', 'OLD']));
      expect(confirmer).toHaveBeenCalledTimes(1);
      expect(confirmer.mock.calls[0]).toMatchObject([{ kind: 'sheet_draw', quantity: 3 }]);
      expect(applied).toEqual(['LEON']);
    });

    it('a no starts nothing: no reuse is applied and nothing is drawn', async () => {
      confirmer.mockImplementation(async () => false);
      const hook = setup([row('character', 'LEON'), row('item', 'A')], 'r1', { reuse: ['LEON'] });
      await begin(hook);
      await waitFor(() => expect(confirmer).toHaveBeenCalledTimes(1));
      expect(hook.result.current.all.running).toBe(false);
      expect(applied).toEqual([]);
      expect(sent).toEqual([]);
    });

    it('does not ask when the batch only reuses', async () => {
      const hook = setup([row('character', 'LEON')], 'r1', { reuse: ['LEON'] });
      await begin(hook);
      await waitFor(() => expect(applied).toEqual(['LEON']));
      expect(confirmer).not.toHaveBeenCalled();
    });

    it('withdraws a yes no draw used, so a later press of that card asks again', async () => {
      const hook = setup([row('item', 'A'), row('item', 'B')]);
      await begin(hook);
      await waitFor(() => expect(sentIds().sort()).toEqual(['A', 'B']));
      await land(hook, 'A');
      await land(hook, 'B');
      await waitFor(() => expect(hook.result.current.all.running).toBe(false));
      // The faked draws never sent their request, so their yes was never used up: the batch's end takes it back.
      (await askPaidAhead(submit, { projectId: 'p1', propId: 'doc-A', category: 'object' }))?.();
      expect(confirmer).toHaveBeenCalledTimes(2);
    });
  });
});
