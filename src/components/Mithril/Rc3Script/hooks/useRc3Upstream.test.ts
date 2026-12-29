// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { toRc3Direction, toRc3Frame, toRc3Run, toRc3Storyboard } from '../../services/firestore/rc3Runs';
import type { Rc3Direction, Rc3Frame, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

let runs: Rc3Run[] = [];
let directions: Rc3Direction[] = [];
let holdDirections = false;
let heldDirections: ((d: Rc3Direction[]) => void) | null = null;
let storyboards: Rc3Storyboard[] = [];
let framesByStoryboard: Record<string, Rc3Frame[]> = {};
let sheetDocs: { props: unknown[]; backgrounds: unknown[]; loaded: boolean } = {
  props: [],
  backgrounds: [],
  loaded: false,
};
vi.mock('./useRc3SheetDocs', () => ({ useRc3SheetDocs: () => sheetDocs }));

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3Runs: (_p: string, cb: (r: Rc3Run[]) => void) => {
      cb(runs);
      return () => {};
    },
    subscribeToRc3Directions: (_p: string, _r: string, cb: (d: Rc3Direction[]) => void) => {
      if (holdDirections) {
        heldDirections = cb;
        return () => {};
      }
      cb(directions);
      return () => {};
    },
    subscribeToRc3Storyboards: (_p: string, _r: string, _d: string, cb: (s: Rc3Storyboard[]) => void) => {
      cb(storyboards);
      return () => {};
    },
    subscribeToRc3Frames: (_p: string, _r: string, _d: string, sb: string, cb: (f: Rc3Frame[]) => void) => {
      cb(framesByStoryboard[sb] ?? []);
      return () => {};
    },
  };
});

import { useRc3Upstream } from './useRc3Upstream';

const ts = (seconds: number) => ({ seconds }) as never;
const selection = { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null };

const approvedRun = (scriptDigest: string) =>
  toRc3Run('r1', {
    status: 'ready',
    views: { story: '', screenplay: '', scriptDigest },
    approval: { scriptDigest, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
  });

const approvedDirection = (id: string, scriptDigest: string, createdAt: number) =>
  toRc3Direction(id, 'r1', {
    status: 'ready',
    scriptDigest,
    directionDigest: `dd-${id}`,
    createdAt: ts(createdAt),
    approval: { directionDigest: `dd-${id}`, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
  });

beforeEach(() => {
  runs = [approvedRun('d2')];
  directions = [];
  holdDirections = false;
  heldDirections = null;
  storyboards = [];
  framesByStoryboard = {};
  sheetDocs = { props: [], backgrounds: [], loaded: false };
});
afterEach(cleanup);

describe('useRc3Upstream directions (#995 D5)', () => {
  it('drops an approved direction made on an older script from the pickers', () => {
    directions = [approvedDirection('stale', 'd1', 5), approvedDirection('fresh', 'd2', 1)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['fresh']);
    // Stale one is newer, but the current one is chosen.
    expect(result.current.direction?.id).toBe('fresh');
  });

  it('has no direction while only stale ones exist', () => {
    directions = [approvedDirection('stale', 'd1', 5)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions).toEqual([]);
    expect(result.current.direction).toBeNull();
  });

  it('ignores a stale direction even when the user had picked it', () => {
    directions = [approvedDirection('stale', 'd1', 5), approvedDirection('fresh', 'd2', 1)];

    const { result } = renderHook(() =>
      useRc3Upstream('p1', true, 2, { ...selection, directionId: 'stale' })
    );

    expect(result.current.direction?.id).toBe('fresh');
  });

  it('keeps a legacy direction with no pinned digest', () => {
    directions = [approvedDirection('legacy', '', 1)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['legacy']);
  });
});

describe('useRc3Upstream directions, sheets (#1000 D10)', () => {
  const pinned = (id: string, createdAt: number) =>
    toRc3Direction(id, 'r1', {
      ...approvedDirection(id, 'd2', createdAt),
      assetSources: { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'x' } },
      sheetPin: { 'CHAR:A': { description: 'tall', drawnAt: null } },
    });
  const docs = (description: string, loaded = true) => ({
    props: [{ id: 'p1', description }],
    backgrounds: [],
    loaded,
  });

  it('drops an approved direction whose pinned sheet changed from the pickers', () => {
    directions = [pinned('redrawn', 5), approvedDirection('unpinned', 'd2', 1)];
    sheetDocs = docs('short');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['unpinned']);
    expect(result.current.direction?.id).toBe('unpinned');
  });

  it('keeps it while the sheet docs are still loading', () => {
    directions = [pinned('redrawn', 5)];
    sheetDocs = docs('short', false);

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['redrawn']);
  });

  it('keeps it while the pinned sheet is unchanged', () => {
    directions = [pinned('same', 5)];
    sheetDocs = docs('tall');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['same']);
  });
});

describe('useRc3Upstream directions, new sheets (#1024)', () => {
  const unpinned = (id: string) =>
    toRc3Direction(id, 'r1', {
      ...approvedDirection(id, 'd2', 5),
      assetSources: {},
      sheetPin: {},
      missing: { characters: ['C_NEW'], locations: [], items: [] },
    });
  const docs = (loaded = true) => ({
    props: [{ id: 'p9', category: 'character', name: 'C_NEW', designSheetImageRef: 'https://cdn/c.png' }],
    backgrounds: [],
    loaded,
  });

  it('drops an approved direction when a sheet appeared for a missing entity', () => {
    directions = [unpinned('stale'), approvedDirection('other', 'd2', 1)];
    sheetDocs = docs();

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['other']);
  });

  it('keeps it while the sheet docs are still loading', () => {
    directions = [unpinned('stale')];
    sheetDocs = docs(false);

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['stale']);
  });
});

describe('useRc3Upstream part default', () => {
  const partRun = (id: string, partIndex: number, createdAt: number) =>
    toRc3Run(id, {
      status: 'ready',
      source: { partIndex, textDigest: '', paragraphCount: null },
      views: { story: '', screenplay: '', scriptDigest: 'd' },
      createdAt: ts(createdAt),
      approval: { scriptDigest: 'd', approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
    });

  beforeEach(() => {
    // newest first
    runs = [partRun('p2-new', 1, 3), partRun('p1-new', 0, 2), partRun('p1-old', 0, 1)];
  });

  it('defaults to the newest approved run of the picked part', () => {
    const { result } = renderHook(() => useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0 }));
    expect(result.current.run?.id).toBe('p1-new');
    expect(result.current.runs.map((r) => r.id)).toEqual(['p2-new', 'p1-new', 'p1-old']);
  });

  it('falls back to the newest approved run of any part', () => {
    const { result } = renderHook(() => useRc3Upstream('p1', true, 1, { ...selection, partIndex: 4 }));
    expect(result.current.run?.id).toBe('p2-new');
  });

  it('keeps the user pick from another part', () => {
    const { result } = renderHook(() =>
      useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0, runId: 'p2-new' })
    );
    expect(result.current.run?.id).toBe('p2-new');
  });

  it('leaves out a run of an earlier story even while no split is loaded (audit RC3-03)', () => {
    runs = [
      toRc3Run('older-story', { ...partRun('older-story', 0, 3), source: { partIndex: 0, textDigest: 'x', paragraphCount: null, sourceRevision: 'before' } }),
      toRc3Run('this-story', { ...partRun('this-story', 0, 2), source: { partIndex: 0, textDigest: 'y', paragraphCount: null, sourceRevision: 'now' } }),
    ];
    const state = { digests: null, revision: 'now', appliedAt: null };
    const { result } = renderHook(() => useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0 }, state));
    expect(result.current.runs.map((r) => r.id)).toEqual(['this-story']);
    expect(result.current.run?.id).toBe('this-story');
  });

  it('takes a verified script over a newer one it cannot check, unless the user picked that one', () => {
    runs = [
      toRc3Run('unchecked', { ...partRun('unchecked', 0, 3), source: { partIndex: 0, textDigest: '', paragraphCount: null } }),
      toRc3Run('verified', { ...partRun('verified', 0, 2), source: { partIndex: 0, textDigest: 'aaa', paragraphCount: null } }),
    ];
    const state = { digests: ['aaa'], revision: null, appliedAt: null };
    const byDefault = renderHook(() => useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0 }, state));
    expect(byDefault.result.current.run?.id).toBe('verified');
    const picked = renderHook(() => useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0, runId: 'unchecked' }, state));
    expect(picked.result.current.run?.id).toBe('unchecked');
  });

  it('labels runs by part, oldest first', () => {
    const { result } = renderHook(() => useRc3Upstream('p1', true, 1, selection));
    expect(result.current.runTags['p1-old']).toEqual({ part: 1, seq: 1 });
    expect(result.current.runTags['p1-new']).toEqual({ part: 1, seq: 2 });
    expect(result.current.runTags['p2-new']).toEqual({ part: 2, seq: 1 });
  });
});

describe('useRc3Upstream storyboards (#996 D7)', () => {
  const approvedStoryboard = (id: string, directionDigest: string, startState = 's') => {
    const storyboard = toRc3Storyboard(id, 'r1', 'dir', {
      status: 'ready',
      directionDigest,
      storyboardDigest: `sd-${id}`,
      storyboard: {
        frames: [{ shot_id: 'SH1', asset_ids: [], start_state: startState, visual_instruction: 'v' }],
      },
      createdAt: ts(1),
    });
    framesByStoryboard[id] = [
      toRc3Frame('SH1', {
        status: 'done',
        imageKey: 'k1',
        prompt: 's\n\nv',
        approval: { imageKey: 'k1', storyboardDigest: `sd-${id}`, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
      } as never),
    ];
    return storyboard;
  };

  beforeEach(() => {
    directions = [approvedDirection('dir', 'd2', 1)];
  });

  it('drops an approved storyboard made on an older direction digest from the pickers', () => {
    storyboards = [approvedStoryboard('old', 'dd-before-edit')];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 3, selection));

    expect(result.current.storyboards).toEqual([]);
    expect(result.current.storyboard).toBeNull();
  });

  it('keeps an approved storyboard that pins the current direction digest', () => {
    storyboards = [approvedStoryboard('old', 'dd-before-edit'), approvedStoryboard('fresh', 'dd-dir')];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 3, selection));

    expect(result.current.storyboards.map((s) => s.id)).toEqual(['fresh']);
    expect(result.current.storyboard?.id).toBe('fresh');
  });

  it('drops a storyboard whose frame text was edited until that frame is redrawn and approved again (#997 D9)', () => {
    // The frame was drawn from "s" and approved; the PD then edited the start state.
    storyboards = [approvedStoryboard('edited', 'dd-dir', 'edited start')];

    const first = renderHook(() => useRc3Upstream('p1', true, 3, selection));
    expect(first.result.current.storyboards).toEqual([]);
    expect(first.result.current.storyboard).toBeNull();
    first.unmount();

    // Redrawn from the new text and approved on the new image.
    framesByStoryboard['edited'] = [
      toRc3Frame('SH1', {
        status: 'done',
        imageKey: 'k2',
        prompt: 'edited start\n\nv',
        approval: { imageKey: 'k2', storyboardDigest: 'sd-edited', approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
      } as never),
    ];
    const second = renderHook(() => useRc3Upstream('p1', true, 3, selection));
    expect(second.result.current.storyboards.map((s) => s.id)).toEqual(['edited']);
  });
});

describe('useRc3Upstream scripts from an earlier story', () => {
  const sourcedRun = (id: string, textDigest: string, createdAt: number) =>
    toRc3Run(id, {
      status: 'ready',
      createdAt: ts(createdAt),
      source: { partIndex: 0, textDigest, paragraphCount: null },
      views: { story: '', screenplay: '', scriptDigest: `s-${id}` },
      approval: { scriptDigest: `s-${id}`, approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) },
    });

  it('never picks an approved script whose source text is not the current story', () => {
    runs = [sourcedRun('old', 'old-text', 9), sourcedRun('now', 'current-text', 1)];

    const { result } = renderHook(() =>
      useRc3Upstream('p1', true, 1, { ...selection, partIndex: 0, runId: 'old' }, ['current-text'])
    );

    expect(result.current.runs.map((r) => r.id)).toEqual(['now']);
    expect(result.current.run?.id).toBe('now');
  });

  it('keeps every approved script while the current digests are unknown', () => {
    runs = [sourcedRun('old', 'old-text', 9), sourcedRun('now', 'current-text', 1)];

    const { result } = renderHook(() => useRc3Upstream('p1', true, 1, selection, null));

    expect(result.current.runs.map((r) => r.id).sort()).toEqual(['now', 'old']);
  });
});


describe('useRc3Upstream: why an approved direction is left out (S3-007 R-M3)', () => {
  const pinned = (id: string, createdAt: number, scriptDigest = 'd2') =>
    toRc3Direction(id, 'r1', {
      ...approvedDirection(id, scriptDigest, createdAt),
      assetSources: { 'CHAR:A': { sheetType: 'prop', docId: 'p1', name: 'A', imageRef: 'x' } },
      sheetPin: { 'CHAR:A': { description: 'tall', drawnAt: null } },
    });
  const unapproved = (id: string) =>
    toRc3Direction(id, 'r1', { status: 'ready', scriptDigest: 'd2', directionDigest: `dd-${id}`, createdAt: ts(9) });
  const docs = (description: string, loaded = true) => ({ props: [{ id: 'p1', description }], backgrounds: [], loaded });
  const reasons = (list: Array<{ direction: Rc3Direction; scriptChanged: boolean; changedSheets: string[] }> = []) =>
    list.map((u) => [u.direction.id, u.scriptChanged, u.changedSheets]);

  it('lists each approved direction the pickers leave out with its reason; the options and the choice are as before', () => {
    directions = [pinned('redrawn', 5), approvedDirection('stale', 'd1', 4), approvedDirection('fresh', 'd2', 1), unapproved('draft')];
    sheetDocs = docs('short');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['fresh']);
    expect(result.current.direction?.id).toBe('fresh');
    expect(reasons(result.current.unavailableDirections)).toEqual([
      ['redrawn', false, ['CHAR:A']],
      ['stale', true, []],
    ]);
    expect(result.current.droppedDirectionId).toBeNull();
  });

  it('says nothing about sheets while the docs load, when the pickers still offer the direction', () => {
    directions = [pinned('redrawn', 5), approvedDirection('stale', 'd1', 4)];
    sheetDocs = docs('short', false);

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['redrawn']);
    expect(reasons(result.current.unavailableDirections)).toEqual([['stale', true, []]]);
  });

  it('names the picked direction when it is left out, and the step shows another one', () => {
    directions = [pinned('redrawn', 5), approvedDirection('fresh', 'd2', 1)];
    sheetDocs = docs('short');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, { ...selection, directionId: 'redrawn' }));

    expect(result.current.direction?.id).toBe('fresh');
    expect(result.current.droppedDirectionId).toBe('redrawn');
  });

  it('names no dropped pick when the pick is still offered, or was never approved', () => {
    directions = [pinned('redrawn', 5), approvedDirection('fresh', 'd2', 1), unapproved('draft')];
    sheetDocs = docs('short');
    for (const directionId of ['fresh', 'draft', 'gone']) {
      const { result, unmount } = renderHook(() => useRc3Upstream('p1', true, 2, { ...selection, directionId }));
      expect(result.current.droppedDirectionId).toBeNull();
      unmount();
    }
  });

  // Review F4: with enforcement on, a direction whose picture was replaced (no new stamp) is left out AND explained.
  it('enforcement on: a replaced picture drops a marked direction from the pickers, and its reason is listed', () => {
    const pinned = (id: string, createdAt: number, imageRef: string) => ({
      ...approvedDirection(id, 'd2', createdAt),
      sheetPinImage: true,
      sheetPin: { 'CHAR:C_MINA': { description: 'tall', drawnAt: 5 } },
      assetSources: { 'CHAR:C_MINA': { sheetType: 'prop', docId: 'p1', name: 'C_MINA', imageRef } },
    }) as unknown as Rc3Direction;
    directions = [pinned('old', 1, 'https://cdn/before.png'), pinned('new', 2, 'https://cdn/now.png')];
    const props = [{ id: 'p1', category: 'character', name: 'C_MINA', description: 'tall', sheetDrawnAt: 5, designSheetImageRef: 'https://cdn/now.png?t=9' }];
    const at = (pinImage: boolean) => {
      sheetDocs = { props, backgrounds: [], loaded: true, pinImage } as typeof sheetDocs;
      const { result, unmount } = renderHook(() => useRc3Upstream('p1', true, 2, { ...selection, directionId: 'old' }));
      const seen = {
        offered: result.current.directions.map((d) => d.id).sort(),
        left: result.current.unavailableDirections!.map((u) => [u.direction.id, u.scriptChanged, u.changedSheets]),
        dropped: result.current.droppedDirectionId,
      };
      unmount();
      return seen;
    };
    expect(at(true)).toEqual({ offered: ['new'], left: [['old', false, ['CHAR:C_MINA']]], dropped: 'old' });
    expect(at(false)).toEqual({ offered: ['new', 'old'], left: [], dropped: null });
  });

  it('a sheet linked from another ID (rc3Aliases) to a missing character: left out and explained, as the server refuses it (F1)', () => {
    directions = [{ ...approvedDirection('d1', 'd2', 1), sheetPin: {}, assetSources: {}, missing: { characters: ['C_NEW'], locations: [], items: [] } } as unknown as Rc3Direction];
    sheetDocs = { props: [{ id: 'p9', category: 'character', name: 'C_OLD', rc3Aliases: ['C_NEW'], designSheetImageRef: 'https://cdn/x.png' }], backgrounds: [], loaded: true };
    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));
    expect(result.current.directions).toEqual([]);
    expect(result.current.unavailableDirections!.map((u) => [u.direction.id, u.changedSheets])).toEqual([['d1', ['CHAR:C_NEW']]]);
  });

  it('keeps both reasons of a direction made on an earlier script whose sheet also changed', () => {
    directions = [pinned('both', 5, 'd1')];
    sheetDocs = docs('short');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions).toEqual([]);
    expect(reasons(result.current.unavailableDirections)).toEqual([['both', true, ['CHAR:A']]]);
  });

  it('never lists a direction that was not approved, stale or not', () => {
    directions = [toRc3Direction('old-draft', 'r1', { status: 'ready', scriptDigest: 'd1', directionDigest: 'dd-x', createdAt: ts(3) })];
    sheetDocs = docs('short');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.unavailableDirections).toEqual([]);
  });

  it('lists nothing when every approved direction is offered', () => {
    directions = [pinned('same', 5), unapproved('draft')];
    sheetDocs = docs('tall');

    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));

    expect(result.current.directions.map((d) => d.id)).toEqual(['same']);
    expect(result.current.unavailableDirections).toEqual([]);
  });
});

describe('useRc3Upstream directionsLoaded (CC-14 review M-1)', () => {
  it('is false until the run\'s directions are read, then true, even when there are none', () => {
    holdDirections = true;
    const { result } = renderHook(() => useRc3Upstream('p1', true, 2, selection));
    expect(result.current.direction).toBeNull();
    expect(result.current.directionsLoaded).toBe(false);
    act(() => heldDirections?.([]));
    expect(result.current.directionsLoaded).toBe(true);
    expect(result.current.direction).toBeNull();
  });

  it('is false with no run, and below the directions depth', () => {
    runs = [];
    expect(renderHook(() => useRc3Upstream('p1', true, 2, selection)).result.current.directionsLoaded).toBe(false);
    runs = [approvedRun('d2')];
    expect(renderHook(() => useRc3Upstream('p1', true, 1, selection)).result.current.directionsLoaded).toBe(false);
  });
});

describe('useRc3Upstream storyboards with open pictures (stage 6)', () => {
  const board = (id: string, createdAt: number) =>
    toRc3Storyboard(id, 'r1', 'd', {
      status: 'ready',
      directionDigest: 'dd-d',
      createdAt: ts(createdAt),
      storyboard: { frames: ['S1', 'S2'].map((shot_id) => ({ shot_id, asset_ids: [], start_state: 's', visual_instruction: 'v' })) },
    });
  const pictures = (approved: string[]) =>
    ['S1', 'S2'].map((id) =>
      toRc3Frame(id, {
        status: 'done',
        imageKey: `k-${id}`,
        prompt: 's\n\nv',
        approval: approved.includes(id) ? { imageKey: `k-${id}`, storyboardDigest: '', approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) } : null,
      })
    );
  const read = (own?: boolean) => renderHook(() => useRc3Upstream('p1', true, 3, selection, undefined, own)).result.current;

  beforeEach(() => {
    directions = [approvedDirection('d', 'd2', 1)];
  });

  it('lists one with some pictures ready only when each clip waits for its own', () => {
    storyboards = [board('none', 3), board('some', 2)];
    framesByStoryboard = { none: pictures([]), some: pictures(['S1']) };
    expect([read().storyboard, read().storyboardApproved]).toEqual([null, false]);
    const own = read(true);
    expect([own.storyboards.map((s) => s.id), own.storyboard?.id, own.storyboardApproved]).toEqual([['some'], 'some', false]);
  });

  it('takes one with every picture approved over a newer one with some', () => {
    storyboards = [board('some', 3), board('all', 2)];
    framesByStoryboard = { some: pictures(['S1']), all: pictures(['S1', 'S2']) };
    const own = read(true);
    expect([own.storyboard?.id, own.storyboardApproved, own.storyboards.length]).toEqual(['all', true, 2]);
    expect(read().storyboards.map((s) => s.id)).toEqual(['all']);
  });
});
