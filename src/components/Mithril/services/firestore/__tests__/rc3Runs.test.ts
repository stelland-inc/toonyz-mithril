import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it, vi, beforeEach } from 'vitest';

const mockSetDoc = vi.fn();
const mockOnSnapshot = vi.fn();

vi.mock('firebase/firestore', () => ({
  collection: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  doc: vi.fn((_db: unknown, ...path: string[]) => ({ path: path.join('/') })),
  onSnapshot: (...args: unknown[]) => mockOnSnapshot(...args),
  orderBy: vi.fn((field: string) => ({ orderBy: field })),
  query: vi.fn((ref: { path: string }, ...constraints: unknown[]) => ({ ...ref, constraints })),
  setDoc: (...args: unknown[]) => mockSetDoc(...args),
  Timestamp: { now: vi.fn(() => ({ seconds: 1000, marker: 'now' })) },
}));
vi.mock('@/lib/firestore', () => ({ db: {} }));

import {
  isRc3ClipCurrent,
  isRc3ClipPromptCurrent,
  rc3CurrentPrompt,
  isRc3DirectionApproved,
  isRc3DirectionApprovedEarlier,
  isRc3StoryboardCurrent,
  isRc3DirectionCurrent,
  rc3DirectionSheetChanges,
  rc3BeatsChanged,
  rc3BeatsText,
  rc3DirectionChangedShots,
  rc3LiveAssetSources,
  rc3ShotBeats,
  rc3ShotContexts,
  rc3ShotDirections,
  rc3ShotInputChanged,
  rc3SpokenLine,
  normalizeImageAddress,
  IMAGE_ADDRESS_SPACE,
  rc3MissingSheets,
  rc3UnlinkedBackgrounds,
  isRc3DirectionSheetsCurrent,
  isRc3ScriptApprovedEarlier,
  isRc3FrameApproved,
  isRc3FrameEntryRestorable,
  isRc3FrameImageCurrent,
  rc3FrameDraws,
  rc3FramePrompt,
  isRc3StoryboardApproved,
  isRc3VideoPlanCurrent,
  rc3FrameTextChanged,
  markRc3ClipDraw,
  markRc3FrameApproved,
  rc3ChosenDraw,
  sortRc3Storyboards,
  subscribeToRc3Clips,
  subscribeToRc3Cuts,
  sortRc3Cuts,
  sortRc3MusicTracks,
  setRc3PlanMusic,
  subscribeToRc3MusicTracks,
  toRc3MusicTrack,
  toRc3Cut,
  subscribeToRc3Frames,
  subscribeToRc3Storyboards,
  subscribeToRc3VideoPlans,
  toRc3Clip,
  toRc3Frame,
  toRc3Storyboard,
  toRc3VideoPlan,
  isRc3ScriptApproved,
  markRc3ClipVoiceChecked,
  markRc3DirectionApproved,
  markRc3ScriptApproved,
  Rc3ApprovalError,
  saveRc3SceneText,
  sortRc3Directions,
  sortRc3Runs,
  subscribeToRc3Directions,
  subscribeToRc3Runs,
  toRc3Direction,
  toRc3Run,
} from '../rc3Runs';
import { restorePatch, restoreStamp } from '../../../Rc3Script/utils/sheetHistory';
import type {
  BackgroundDocument,
  PropDocument,
  Rc3Direction,
  Rc3Frame,
  Rc3Run,
  Rc3SheetDraw,
  Rc3Storyboard,
} from '../types';

/** Stage 2F: the cases the backend's own test reads (`test_rc4_staging_versions.py`). */
const stagingApprovalCases = JSON.parse(
  readFileSync(path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc4_staging_approval_cases.json'), 'utf8')
) as {
  name: string;
  record: { schema: string; digest: string; changedAt?: string } | null;
  approval: { approvedAt: string | null; stagingDigest?: string };
  stands: boolean;
}[];

/** Stage 4A: the cases the backend's own test reads (`test_rc4_position_review.py`). */
const positionApprovalCases = JSON.parse(
  readFileSync(path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc4_position_approval_cases.json'), 'utf8')
) as { name: string; review: Rc3Direction['positionReview']; positionsDigest: string | null; stands: boolean }[];

const ts = (seconds: number) => ({ seconds }) as unknown as Rc3Run['createdAt'];

describe('markRc3ClipVoiceChecked (CC-13, owner 2026-12-16: through the server)', () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    mockSetDoc.mockReset();
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  it('asks the server to record the check, never writing the clip itself', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ voiceChecked: {} }) });
    await markRc3ClipVoiceChecked('p1', 'r1', 'd1', 's1', 'pl1', 'SH1', 'v1', { id: 'u1', name: 'Owner' });
    expect(mockSetDoc).not.toHaveBeenCalled();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-approvals/clip-voice-check');
    expect(JSON.parse(init.body)).toEqual({
      projectId: 'p1', runId: 'r1', directionId: 'd1', storyboardId: 's1', planId: 'pl1', shotId: 'SH1', videoKey: 'v1',
      approverName: 'Owner',
    });
  });

  it('throws the server refusal with its code', async () => {
    fetchMock.mockResolvedValue({ ok: false, json: async () => ({ error: 'not yours', code: 'forbidden' }) });
    await expect(
      markRc3ClipVoiceChecked('p1', 'r1', 'd1', 's1', 'pl1', 'SH1', 'v1', { id: 'u1', name: 'Owner' })
    ).rejects.toMatchObject({ message: 'not yours', code: 'forbidden' });
  });
});

describe('markRc3ScriptApproved (audit P0.3: through the server)', () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    mockSetDoc.mockReset();
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  it('asks the server to approve, never writing the run itself', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ approval: {} }) });
    await markRc3ScriptApproved('p1', 'run1', 'abc', { id: 'u1', name: 'PD' });

    expect(mockSetDoc).not.toHaveBeenCalled();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-approvals/script');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'run1', scriptDigest: 'abc', approverName: 'PD' });
  });

  it('sends a reason, and throws the server refusal with its code', async () => {
    fetchMock.mockResolvedValue({
      ok: false,
      json: async () => ({ error: 'Fix 1 check error(s) first', code: 'check_errors', errors: ['DUPLICATE_BEAT'], repairs: { DUPLICATE_BEAT: ['rerun'] } }),
    });
    const refused = await markRc3ScriptApproved('p1', 'run1', 'abc', { id: 'u1', name: 'PD' }, 'checked by hand').catch((e) => e);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).reason).toBe('checked by hand');
    expect(refused).toBeInstanceOf(Rc3ApprovalError);
    expect(refused.code).toBe('check_errors');
    expect(refused.repairs).toEqual({ DUPLICATE_BEAT: ['rerun'] });
  });
});

describe('toRc3Run', () => {
  it('a new run has no approval and empty lists', () => {
    const run = toRc3Run('r1', { status: 'running' });
    expect(run.approval).toBeNull();
    expect(run.calls).toEqual([]);
    expect(run.checkErrors).toEqual([]);
    expect(run.views).toBeNull();
    expect(run.id).toBe('r1');
  });

  it('keeps stored fields over defaults', () => {
    const run = toRc3Run('r1', { status: 'ready', checkErrors: ['UNKNOWN_ACTOR'] });
    expect(run.status).toBe('ready');
    expect(run.checkErrors).toEqual(['UNKNOWN_ACTOR']);
  });
});

describe('isRc3ScriptApproved', () => {
  const views = { story: 's', screenplay: 'p', scriptDigest: 'd1' };
  const approval = {
    scriptDigest: 'd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };

  it('is true only when the approval digest matches the views digest', () => {
    expect(isRc3ScriptApproved(toRc3Run('r', { views, approval }))).toBe(true);
    expect(
      isRc3ScriptApproved(toRc3Run('r', { views, approval: { ...approval, scriptDigest: 'old' } }))
    ).toBe(false);
  });

  it('is false with no approval or no views', () => {
    expect(isRc3ScriptApproved(toRc3Run('r', { views }))).toBe(false);
    expect(isRc3ScriptApproved(toRc3Run('r', { approval }))).toBe(false);
  });
});

describe('script edit fields (#995)', () => {
  it('an old run without the new fields loads with safe defaults', () => {
    const run = toRc3Run('r1', { status: 'ready' });
    expect(run.modelScript).toBeNull();
    expect(run.edited).toBe(false);
    expect(run.edits).toEqual([]);
  });

  it('keeps stored edit fields over defaults', () => {
    const run = toRc3Run('r1', { edited: true, modelScript: { scenes: [] } });
    expect(run.edited).toBe(true);
    expect(run.modelScript).toEqual({ scenes: [] });
  });
});

describe('isRc3ScriptApprovedEarlier', () => {
  const approval = {
    scriptDigest: 'd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };
  const views = (scriptDigest: string) => ({ story: 's', screenplay: 'p', scriptDigest });

  it('is true when an approval exists but the digest moved', () => {
    expect(isRc3ScriptApprovedEarlier(toRc3Run('r', { views: views('d2'), approval }))).toBe(true);
  });

  it('is false while the approval matches, with no approval, or with no views', () => {
    expect(isRc3ScriptApprovedEarlier(toRc3Run('r', { views: views('d1'), approval }))).toBe(false);
    expect(isRc3ScriptApprovedEarlier(toRc3Run('r', { views: views('d2') }))).toBe(false);
    expect(isRc3ScriptApprovedEarlier(toRc3Run('r', { approval }))).toBe(false);
  });
});

describe('isRc3DirectionCurrent', () => {
  const run = toRc3Run('r', { views: { story: 's', screenplay: 'p', scriptDigest: 'd1' } });

  it('is true on a matching digest and false on a mismatch', () => {
    expect(isRc3DirectionCurrent(toRc3Direction('d', 'r', { scriptDigest: 'd1' }), run)).toBe(true);
    expect(isRc3DirectionCurrent(toRc3Direction('d', 'r', { scriptDigest: 'old' }), run)).toBe(false);
  });

  it('fails open when either digest is missing', () => {
    expect(isRc3DirectionCurrent(toRc3Direction('d', 'r', { scriptDigest: '' }), run)).toBe(true);
    expect(isRc3DirectionCurrent(toRc3Direction('d', 'r', { scriptDigest: 'old' }), toRc3Run('r', {}))).toBe(true);
  });
});

describe('sortRc3Runs / subscribeToRc3Runs', () => {
  it('sorts newest first, pending server timestamp first', () => {
    const runs = [
      toRc3Run('old', { createdAt: ts(1) }),
      toRc3Run('pending', { createdAt: null }),
      toRc3Run('new', { createdAt: ts(5) }),
    ];
    expect(sortRc3Runs(runs).map((r) => r.id)).toEqual(['pending', 'new', 'old']);
  });

  it('maps snapshot docs to runs and returns the unsubscribe', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((_ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      next({
        metadata: { fromCache: false },
        docs: [
          { id: 'a', data: () => ({ status: 'ready', createdAt: ts(1) }) },
          { id: 'b', data: () => ({ status: 'running', createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    const result = subscribeToRc3Runs('p1', callback);

    expect(result).toBe(unsubscribe);
    expect(callback.mock.calls[0][0].map((r: Rc3Run) => r.id)).toEqual(['b', 'a']);
  });
});

describe('markRc3DirectionApproved (audit P0.3: through the server)', () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    mockSetDoc.mockReset();
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  it('asks the server to approve, never writing the direction itself', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ approval: {} }) });
    await markRc3DirectionApproved('p1', 'run1', 'dir1', 'dd', { id: 'u1', name: 'PD' });

    expect(mockSetDoc).not.toHaveBeenCalled();
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/rc3-approvals/direction');
    expect(JSON.parse(init.body)).toEqual({ projectId: 'p1', runId: 'run1', directionId: 'dir1', directionDigest: 'dd', approverName: 'PD' });
  });

  it('stage 2F: sends the Staging the page showed, and only when there is one', async () => {
    fetchMock.mockResolvedValue({ ok: true, json: async () => ({ approval: {} }) });
    await markRc3DirectionApproved('p1', 'run1', 'dir1', 'dd', { id: 'u1', name: 'PD' }, undefined, 'st');
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({
      projectId: 'p1', runId: 'run1', directionId: 'dir1', directionDigest: 'dd', approverName: 'PD', stagingDigest: 'st',
    });
  });

  it.each(positionApprovalCases)('stage 4A: the approval stands or not, as in the backend: $name', ({ review, positionsDigest, stands }) => {
    const direction = toRc3Direction('d', 'r', {
      status: 'ready',
      directionDigest: 'dd',
      positionReview: review,
      approval: { directionDigest: 'dd', approvedBy: { id: 'u', name: 'PD' }, approvedAt: null as never, positionsDigest },
    });
    expect(isRc3DirectionApproved(direction)).toBe(stands);
  });

  it.each(stagingApprovalCases)('stage 2F: the approval stands or not, as in the backend: $name', ({ record, approval, stands }) => {
    const direction = toRc3Direction('d', 'r', {
      status: 'ready',
      directionDigest: 'dd',
      stagingRecord: record as Rc3Direction['stagingRecord'],
      approval: {
        ...approval,
        directionDigest: 'dd',
        approvedBy: { id: 'u', name: 'PD' },
        approvedAt: (approval.approvedAt ? { toMillis: () => Date.parse(approval.approvedAt as string) } : null) as never,
      },
    });
    expect(isRc3DirectionApproved(direction)).toBe(stands);
    expect(isRc3DirectionApprovedEarlier(direction)).toBe(!stands);
  });

  it('S3-007 R-M1: a sheets_changed refusal carries the sheets that changed; any other refusal carries none', async () => {
    const refusal = (body: unknown, status = 409) => ({ ok: false, status, json: async () => body });
    const approve = () => markRc3DirectionApproved('p1', 'run1', 'dir1', 'dd', { id: 'u1', name: 'PD' });

    fetchMock.mockResolvedValueOnce(refusal({ error: 'changed', code: 'sheets_changed', sheets: ['CHAR:C_MINA', 7, 'BG:L_CAFE'] }));
    const changed = await approve().catch((e: unknown) => e);
    expect(changed).toBeInstanceOf(Rc3ApprovalError);
    expect((changed as Rc3ApprovalError).code).toBe('sheets_changed');
    expect((changed as Rc3ApprovalError).sheets).toEqual(['CHAR:C_MINA', 'BG:L_CAFE']);

    for (const body of [{ error: 'x', code: 'direction_changed' }, { error: 'x', code: 'sheets_changed', sheets: 'CHAR:C_MINA' }]) {
      fetchMock.mockResolvedValueOnce(refusal(body));
      const other = await approve().catch((e: unknown) => e);
      expect((other as Rc3ApprovalError).sheets).toEqual([]);
    }
  });
});

describe('toRc3Direction', () => {
  it('a new direction starts unapproved with empty lists and carries its run id', () => {
    const direction = toRc3Direction('d1', 'r1', { status: 'running' });
    expect(direction.approval).toBeNull();
    expect(direction.direction).toBeNull();
    expect(direction.assets).toEqual([]);
    expect(direction.missing).toEqual({ characters: [], locations: [] });
    expect(direction.id).toBe('d1');
    expect(direction.runId).toBe('r1');
  });

  it('keeps stored fields over defaults', () => {
    const direction = toRc3Direction('d1', 'r1', { status: 'ready', checkErrors: ['UNKNOWN_ASSET'] });
    expect(direction.status).toBe('ready');
    expect(direction.checkErrors).toEqual(['UNKNOWN_ASSET']);
  });
});

describe('isRc3DirectionApproved', () => {
  const approval = {
    directionDigest: 'dd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };

  it('is true only when the approval digest matches the direction digest', () => {
    expect(
      isRc3DirectionApproved(toRc3Direction('d', 'r', { directionDigest: 'dd1', approval }))
    ).toBe(true);
    expect(
      isRc3DirectionApproved(
        toRc3Direction('d', 'r', { directionDigest: 'dd1', approval: { ...approval, directionDigest: 'old' } })
      )
    ).toBe(false);
  });

  it('is false with no approval or no digest', () => {
    expect(isRc3DirectionApproved(toRc3Direction('d', 'r', { directionDigest: 'dd1' }))).toBe(false);
    expect(isRc3DirectionApproved(toRc3Direction('d', 'r', { approval }))).toBe(false);
  });
});

describe('sortRc3Directions / subscribeToRc3Directions', () => {
  it('sorts newest first, pending server timestamp first', () => {
    const directions = [
      toRc3Direction('old', 'r', { createdAt: ts(1) }),
      toRc3Direction('pending', 'r', { createdAt: null }),
      toRc3Direction('new', 'r', { createdAt: ts(5) }),
    ];
    expect(sortRc3Directions(directions).map((d) => d.id)).toEqual(['pending', 'new', 'old']);
  });

  it('subscribes to the directions subcollection of the run and maps docs', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({ path: 'projects/p1/rc3Runs/r1/directions' });
      next({
        metadata: { fromCache: false },
        docs: [
          { id: 'a', data: () => ({ status: 'ready', createdAt: ts(1) }) },
          { id: 'b', data: () => ({ status: 'running', createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    const result = subscribeToRc3Directions('p1', 'r1', callback);

    expect(result).toBe(unsubscribe);
    const mapped = callback.mock.calls[0][0] as Rc3Direction[];
    expect(mapped.map((d) => d.id)).toEqual(['b', 'a']);
    expect(mapped.every((d) => d.runId === 'r1')).toBe(true);
  });
});

describe('toRc3Storyboard / toRc3Frame', () => {
  it('a new storyboard is running with empty lists and carries its ids', () => {
    const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {});
    expect(storyboard.status).toBe('running');
    expect(storyboard.storyboard).toBeNull();
    expect(storyboard.checkErrors).toEqual([]);
    expect(storyboard.modelStoryboard).toBeNull();
    expect(storyboard.edited).toBe(false);
    expect(storyboard.edits).toEqual([]);
    expect(storyboard.id).toBe('s1');
    expect(storyboard.runId).toBe('r1');
    expect(storyboard.directionId).toBe('d1');
  });

  it('a queued frame has no image and no approval; the doc id is the shot id', () => {
    const frame = toRc3Frame('SH1', { order: 2 });
    expect(frame).toMatchObject({ id: 'SH1', shotId: 'SH1', order: 2, status: 'queued', imageKey: null, approval: null });
    expect(frame.references).toEqual([]);
    expect(frame.missing).toEqual([]);
  });
});

describe('subscribeToRc3Storyboards / subscribeToRc3Frames', () => {
  it('sorts storyboards newest first', () => {
    const list = [
      toRc3Storyboard('old', 'r', 'd', { createdAt: ts(1) }),
      toRc3Storyboard('new', 'r', 'd', { createdAt: ts(5) }),
    ];
    expect(sortRc3Storyboards(list).map((s) => s.id)).toEqual(['new', 'old']);
  });

  it('subscribes to the storyboards subcollection of the direction', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({ path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards' });
      next({
        metadata: { fromCache: false },
        docs: [
          { id: 'a', data: () => ({ status: 'ready', createdAt: ts(1) }) },
          { id: 'b', data: () => ({ status: 'running', createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    expect(subscribeToRc3Storyboards('p1', 'r1', 'd1', callback)).toBe(unsubscribe);
    expect(callback.mock.calls[0][0].map((s: Rc3Storyboard) => s.id)).toEqual(['b', 'a']);
    expect(callback.mock.calls[0][0][0].directionId).toBe('d1');
  });

  it('subscribes to the frames of one storyboard ordered by order', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({
        path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/frames',
        constraints: [{ orderBy: 'order' }],
      });
      next({ metadata: { fromCache: false }, docs: [{ id: 'SH1', data: () => ({ order: 0, status: 'done' }) }] });
      return unsubscribe;
    });
    const callback = vi.fn();

    expect(subscribeToRc3Frames('p1', 'r1', 'd1', 's1', callback)).toBe(unsubscribe);
    expect(callback.mock.calls[0][0][0]).toMatchObject({ id: 'SH1', shotId: 'SH1', status: 'done' });
  });
});

describe('frame and storyboard approval', () => {
  const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
    storyboardDigest: 'sd1',
    status: 'ready',
    storyboard: { frames: ['A', 'B'].map((shot_id) => ({ shot_id, asset_ids: [], start_state: 's', visual_instruction: 'v' })) },
  });
  const approval = (imageKey: string, storyboardDigest = 'sd1') => ({
    imageKey,
    storyboardDigest,
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  });
  // The frames are drawn from the storyboard's text: "s\n\nv".
  const frame = (shotId: string, imageKey: string | null, approved: Rc3Frame['approval']): Rc3Frame =>
    toRc3Frame(shotId, { status: 'done', imageKey, approval: approved, prompt: 's\n\nv' });
  const withText = (shotId: string, start_state: string): Rc3Storyboard => ({
    ...storyboard,
    storyboard: {
      frames: (storyboard.storyboard?.frames ?? []).map((f) => (f.shot_id === shotId ? { ...f, start_state } : f)),
    },
  });

  beforeEach(() => mockSetDoc.mockReset());

  it('markRc3FrameApproved stores image key, digest, approver and time, merging only approval', async () => {
    await markRc3FrameApproved('p1', 'r1', 'd1', 's1', 'SH1', 'k1', 'sd1', { id: 'u1', name: 'PD' });

    const [ref, data, options] = mockSetDoc.mock.calls[0];
    expect(ref).toEqual({ path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/frames/SH1' });
    expect(Object.keys(data)).toEqual(['approval']);
    expect(data.approval).toEqual({
      imageKey: 'k1',
      storyboardDigest: 'sd1',
      approvedBy: { id: 'u1', name: 'PD' },
      approvedAt: { seconds: 1000, marker: 'now' },
    });
    expect(options).toEqual({ merge: true });
  });

  it('a frame is approved only while the approval names its current image and the image matches the text', () => {
    expect(isRc3FrameApproved(frame('A', 'k1', approval('k1')), storyboard)).toBe(true);
    // Redraw: new image key, old approval no longer counts.
    expect(isRc3FrameApproved(frame('A', 'k2', approval('k1')), storyboard)).toBe(false);
    expect(isRc3FrameApproved(frame('A', 'k1', null), storyboard)).toBe(false);
    expect(isRc3FrameApproved(frame('A', null, approval('k1')), storyboard)).toBe(false);
  });

  it('the approval digest is recorded but no longer compared (#997 D3)', () => {
    expect(isRc3FrameApproved(frame('A', 'k1', approval('k1', 'old')), storyboard)).toBe(true);
  });

  it('rc3FramePrompt joins start state and instruction with a blank line, matching the backend fixture', () => {
    expect(
      rc3FramePrompt({ start_state: 'Anna stands at the door.', visual_instruction: 'Wide, slow push-in.' })
    ).toBe('Anna stands at the door.\n\nWide, slow push-in.');
  });

  it('rc3FramePrompt matches every case in the shared Python fixture', () => {
    const raw = readFileSync(
      path.join(process.cwd(), 'mithril-backend', 'tests', 'fixtures', 'rc3_frame_prompt_cases.json'),
      'utf8'
    );
    const fixture = JSON.parse(raw) as {
      cases: { name: string; frame: { start_state: string; visual_instruction: string }; prompt: string }[];
    };
    expect(fixture.cases.length).toBeGreaterThan(0);
    for (const c of fixture.cases) {
      expect(rc3FramePrompt(c.frame), c.name).toBe(c.prompt);
    }
  });

  it('toRc3Frame defaults imagePrompt to null and loads a pre-ship doc unchanged (#1019 R7)', () => {
    const old = toRc3Frame('A', { status: 'done', imageKey: 'k', history: [{ imageKey: 'h', imageUrl: 'u', drawnAt: 't' }] });
    expect(old.imagePrompt).toBeNull();
    expect(isRc3FrameEntryRestorable(old.history[0], storyboard, 'A')).toBe(false);
  });

  it('rc3FrameDraws lists the current image first, then history newest first, skipping entries with no image (#1019 S8)', () => {
    const f = toRc3Frame('A', {
      status: 'done',
      imageKey: 'cur',
      imageUrl: 'cur-url',
      drawnAt: '2026-11-03',
      costUsd: 0.05,
      history: [
        { imageKey: 'b', imageUrl: 'b-url', drawnAt: '2026-11-01', costUsd: 0.04 },
        { imageKey: 'gone', imageUrl: null, drawnAt: '2026-11-04' },
        { imageKey: 'a', imageUrl: 'a-url', drawnAt: '2026-11-02' },
      ],
    });
    const draws = rc3FrameDraws(f);
    expect(draws.map((d) => d.imageKey)).toEqual(['cur', 'a', 'b']);
    expect(draws.map((d) => d.current)).toEqual([true, false, false]);
    expect(draws.map((d) => d.costUsd)).toEqual([0.05, null, 0.04]);
    expect(rc3FrameDraws(toRc3Frame('A', {}))).toEqual([]);
  });

  it('isRc3FrameEntryRestorable matches every case in the shared Python fixture (#1019 S4)', () => {
    const raw = readFileSync(
      path.join(process.cwd(), 'mithril-backend', 'tests', 'fixtures', 'rc3_frame_restore_cases.json'),
      'utf8'
    );
    const fixture = JSON.parse(raw) as {
      cases: {
        name: string;
        entryPrompt: string | null;
        storyboardFrame: { start_state: string; visual_instruction: string };
        restorable: boolean;
      }[];
    };
    expect(fixture.cases.length).toBeGreaterThan(0);
    for (const c of fixture.cases) {
      const board = toRc3Storyboard('s1', 'r1', 'd1', {
        storyboard: { frames: [{ shot_id: 'A', asset_ids: [], ...c.storyboardFrame }] },
      });
      const entry = { imageKey: 'e', imageUrl: 'u', drawnAt: 't', prompt: c.entryPrompt };
      expect(isRc3FrameEntryRestorable(entry, board, 'A'), c.name).toBe(c.restorable);
    }
    const board = toRc3Storyboard('s1', 'r1', 'd1', {});
    expect(isRc3FrameEntryRestorable({ imageKey: 'e', imageUrl: 'u', drawnAt: 't', prompt: 's\n\nv' }, board, 'A')).toBe(false);
  });

  it('after a restore, an approval pinned to the restored image counts again (#1019 S7)', () => {
    const approved = frame('A', 'k1', approval('k1'));
    const redrawn = { ...approved, imageKey: 'k2' };
    expect(isRc3FrameApproved(redrawn, storyboard)).toBe(false);
    expect(isRc3FrameApproved({ ...redrawn, imageKey: 'k1' }, storyboard)).toBe(true);
    // Another image restored: fresh approval needed.
    expect(isRc3FrameApproved({ ...redrawn, imageKey: 'k3' }, storyboard)).toBe(false);
  });

  it('editing frame A clears A and keeps B; editing A back restores A', () => {
    const a = frame('A', 'k1', approval('k1'));
    const b = frame('B', 'k2', approval('k2'));
    const edited = withText('A', 'changed');
    expect(isRc3FrameApproved(a, edited)).toBe(false);
    expect(isRc3FrameImageCurrent(a, edited)).toBe(false);
    expect(isRc3FrameApproved(b, edited)).toBe(true);
    expect(isRc3StoryboardApproved(edited, [a, b])).toBe(false);
    expect(isRc3FrameApproved(a, withText('A', 's'))).toBe(true);
  });

  it('a redraw from the new text with a new image key does not revive the old approval', () => {
    const edited = withText('A', 'changed');
    const redrawn = toRc3Frame('A', {
      status: 'done',
      imageKey: 'k9',
      prompt: 'changed\n\nv',
      approval: approval('k1'),
    });
    expect(isRc3FrameImageCurrent(redrawn, edited)).toBe(true);
    expect(isRc3FrameApproved(redrawn, edited)).toBe(false);
    expect(isRc3FrameApproved({ ...redrawn, approval: approval('k9') }, edited)).toBe(true);
  });

  it('a frame drawn before the sandbox merge (no inputReferences) is not compared on what it sent (owner rule: rc4 wins)', () => {
    // Such a frame's `references` hold the crops and rooms it sent, never the plain sheet pairs.
    const drawn = toRc3Frame('A', {
      status: 'done', imageKey: 'k1', prompt: 's\n\nv', approval: approval('k1'),
      references: [{ assetId: 'CHAR:C_A', name: 'C_A', role: 'character', imageRef: 'https://cdn/crop.webp' }],
    });
    const sources = { 'CHAR:C_A': { sheetType: 'prop', docId: 'p1', name: 'C_A', imageRef: 'https://cdn/sheet.png' } } as never;
    const named = { ...storyboard, storyboard: { ...storyboard.storyboard!, frames: storyboard.storyboard!.frames.map((f) => ({ ...f, asset_ids: ['CHAR:C_A'] })) } };
    expect(isRc3FrameImageCurrent(drawn, named, sources)).toBe(true);
    expect(isRc3FrameImageCurrent({ ...drawn, inputReferences: [] } as never, named, sources)).toBe(false);
  });

  it('a done frame with no prompt, or a shot the storyboard does not name, is not current (fail closed)', () => {
    expect(isRc3FrameImageCurrent(toRc3Frame('A', { status: 'done', imageKey: 'k1' }), storyboard)).toBe(false);
    expect(isRc3FrameImageCurrent({ ...frame('Z', 'k1', approval('k1')) }, storyboard)).toBe(false);
    expect(isRc3FrameImageCurrent(toRc3Frame('A', { status: 'drawing', prompt: 's\n\nv' }), storyboard)).toBe(false);
  });

  it('an approved frame stops counting while it is redrawn or after the redraw failed', () => {
    for (const status of ['queued', 'drawing', 'failed'] as const) {
      const redrawing = toRc3Frame('A', { status, imageKey: 'k1', approval: approval('k1') });
      expect(isRc3FrameApproved(redrawing, storyboard)).toBe(false);
    }
  });

  it('a storyboard is approved only when it has frames and every one is approved', () => {
    const a = frame('A', 'k1', approval('k1'));
    const b = frame('B', 'k2', approval('k2'));
    expect(isRc3StoryboardApproved(storyboard, [a, b])).toBe(true);
    expect(isRc3StoryboardApproved(storyboard, [a, frame('B', 'k3', approval('k2'))])).toBe(false);
    expect(isRc3StoryboardApproved(storyboard, [a, frame('B', 'k2', null)])).toBe(false);
    expect(isRc3StoryboardApproved(storyboard, [])).toBe(false);
    // A shot with no frame doc is not approved.
    expect(isRc3StoryboardApproved(storyboard, [a])).toBe(false);
  });
});

describe('video plans and clips (#983)', () => {
  const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {
    storyboardDigest: 'sd1',
    status: 'ready',
    storyboard: { frames: [{ shot_id: 'SH1', asset_ids: [], start_state: 's', visual_instruction: 'v' }] },
  });
  const frame = (key: string, imageKey: string, status: Rc3Frame['status'] = 'done') =>
    toRc3Frame('SH1', {
      status,
      imageKey,
      prompt: 's\n\nv',
      approval: { imageKey: key, storyboardDigest: 'sd1', approvedBy: { id: 'u', name: 'n' }, approvedAt: ts(1) as never },
    });

  it('a new plan is running with empty lists and carries its ids; a new clip is queued', () => {
    expect(toRc3VideoPlan('p1', 'r1', 'd1', 's1', {})).toMatchObject({
      id: 'p1',
      runId: 'r1',
      directionId: 'd1',
      storyboardId: 's1',
      status: 'running',
      planChecks: [],
      waived: [],
      generation: null,
    });
    expect(toRc3Clip('SH1', {})).toMatchObject({ id: 'SH1', shotId: 'SH1', status: 'queued', videoUrl: null });
  });

  it('subscribes to the plans of a storyboard, newest first', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({ path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans' });
      next({
        metadata: { fromCache: false },
        docs: [
          { id: 'a', data: () => ({ createdAt: ts(1) }) },
          { id: 'b', data: () => ({ createdAt: ts(2) }) },
        ],
      });
      return unsubscribe;
    });
    const callback = vi.fn();

    expect(subscribeToRc3VideoPlans('p1', 'r1', 'd1', 's1', callback)).toBe(unsubscribe);
    expect(callback.mock.calls[0][0].map((p: { id: string }) => p.id)).toEqual(['b', 'a']);
  });

  it('subscribes to the clips of one plan ordered by order', () => {
    const unsubscribe = vi.fn();
    mockOnSnapshot.mockImplementation((ref: unknown, _options: unknown, next: (s: unknown) => void) => {
      expect(ref).toEqual({
        path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/plan1/clips',
        constraints: [{ orderBy: 'order' }],
      });
      next({ metadata: { fromCache: false }, docs: [{ id: 'SH1', data: () => ({ order: 0, status: 'done' }) }] });
      return unsubscribe;
    });
    const callback = vi.fn();

    expect(subscribeToRc3Clips('p1', 'r1', 'd1', 's1', 'plan1', callback)).toBe(unsubscribe);
    expect(callback.mock.calls[0][0][0]).toMatchObject({ id: 'SH1', shotId: 'SH1', status: 'done' });
  });

  const videoPlan = (prompts: Record<string, string> = { SH1: 'P-SH1', SH2: 'P-SH2' }) =>
    toRc3VideoPlan('p1', 'r1', 'd1', 's1', {
      status: 'ready',
      storyboardDigest: 'sd1',
      plan: {
        script_hash: 'h',
        direction_hash: 'h',
        jobs: Object.keys(prompts).map((s) => ({
          job_id: `J-${s}`,
          shot_ids: [s],
          request_duration_sec: 5,
          reference_ids: [],
        })),
      },
      generation: {
        jobs: Object.entries(prompts).map(([s, p]) => ({
          job_id: `J-${s}`,
          shot_ids: [s],
          provider_prompt: p,
        })),
      },
    });
  const doneClip = (shot = 'SH1') =>
    toRc3Clip(shot, {
      status: 'done',
      frameImageKey: 'k1',
      storyboardDigest: 'sd1',
      providerPrompt: `P-${shot}`,
    });

  it('a clip is current only while its pinned frame and storyboard are the approved ones', () => {
    const clip = doneClip();
    const plan = videoPlan();
    expect(isRc3ClipCurrent(clip, frame('k1', 'k1'), storyboard, plan)).toBe(true);
    // Frame redrawn: new image key.
    expect(isRc3ClipCurrent(clip, frame('k2', 'k2'), storyboard, plan)).toBe(false);
    // Restored earlier image (#1019): the clip pinned to the previous image is stale.
    expect(isRc3ClipCurrent(clip, frame('k0', 'k0'), storyboard, plan)).toBe(false);
    // Redraw in progress or approval lost.
    expect(isRc3ClipCurrent(clip, frame('k1', 'k1', 'drawing'), storyboard, plan)).toBe(false);
    expect(isRc3ClipCurrent(clip, frame('old', 'k1'), storyboard, plan)).toBe(false);
    // New 05 run with no such shot: the frame is no longer approved.
    const other = toRc3Storyboard('s2', 'r1', 'd1', { storyboardDigest: 'sd2', status: 'ready' });
    expect(isRc3ClipCurrent(clip, frame('k1', 'k1'), other, plan)).toBe(false);
    // #1026 S6: a moved digest alone does not stale the clip.
    const moved = { ...storyboard, storyboardDigest: 'sd2' };
    expect(isRc3ClipCurrent(clip, frame('k1', 'k1'), moved, plan)).toBe(true);
  });

  it('an old plan doc loads with promptRevision 0 and no edit fields (#998 O9)', () => {
    const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', {});
    expect(plan.promptRevision).toBe(0);
    expect(plan.modelGeneration).toBeUndefined();
    expect(plan.edits).toBeUndefined();
  });

  it('rc3CurrentPrompt reads the shot generation job, or null (#998 D3)', () => {
    const plan = videoPlan();
    expect(rc3CurrentPrompt(plan, 'SH2')).toBe('P-SH2');
    expect(rc3CurrentPrompt(plan, 'SH9')).toBeNull();
    expect(rc3CurrentPrompt({ ...plan, generation: null }, 'SH1')).toBeNull();
    expect(rc3CurrentPrompt({ ...plan, plan: null }, 'SH1')).toBeNull();
  });

  it('editing a prompt stales only that shot and editing it back restores it (#998 D3)', () => {
    const board = storyboard;
    const edited = videoPlan({ SH1: 'changed', SH2: 'P-SH2' });
    expect(isRc3ClipCurrent(doneClip('SH1'), frame('k1', 'k1'), board, edited)).toBe(false);
    expect(isRc3ClipPromptCurrent(doneClip('SH1'), edited)).toBe(false);
    expect(isRc3ClipCurrent(doneClip('SH2'), frame('k1', 'k1'), board, edited)).toBe(true);
    expect(isRc3ClipCurrent(doneClip('SH1'), frame('k1', 'k1'), board, videoPlan())).toBe(true);
  });

  it('an old clip doc loads with sentPrompt = providerPrompt and no roster (#1005 D9)', () => {
    const old = toRc3Clip('SH1', { providerPrompt: 'P' });
    expect(old.sentPrompt).toBe('P');
    expect(old.imageRoster).toEqual([]);
    expect(old.unboundTags).toEqual([]);
    expect(old.imageBinding).toBeUndefined();
  });

  it('a bound clip stays current: sentPrompt is not part of the clip-current rule (#1005 D10)', () => {
    const bound = { ...doneClip('SH1'), sentPrompt: 'Image 1 is the opening frame.\n\nP-SH1', imageBinding: true };
    expect(isRc3ClipPromptCurrent(bound, videoPlan())).toBe(true);
    expect(isRc3ClipCurrent(bound, frame('k1', 'k1'), storyboard, videoPlan())).toBe(true);
  });

  it('a clip with no recorded prompt is not current (#998 D3)', () => {
    const bare = { ...doneClip(), providerPrompt: '' };
    expect(isRc3ClipPromptCurrent(bare, videoPlan())).toBe(false);
    expect(isRc3ClipCurrent(bare, frame('k1', 'k1'), storyboard, videoPlan())).toBe(false);
  });

  it('a plan is current only on the storyboard digest it was made on', () => {
    const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', { storyboardDigest: 'sd1' });
    expect(isRc3VideoPlanCurrent(plan, storyboard)).toBe(true);
    expect(isRc3VideoPlanCurrent({ ...plan, storyboardDigest: 'old' }, storyboard)).toBe(false);
    expect(isRc3VideoPlanCurrent({ ...plan, storyboardDigest: null }, storyboard)).toBe(false);
  });

  it('a plan loads with framePrompts null (#1026 R8)', () => {
    expect(toRc3VideoPlan('p1', 'r1', 'd1', 's1', {}).framePrompts).toBeNull();
  });

  describe('per-shot plan and clip currency, shared fixture (#1026 R9)', () => {
    type FixtureCase = {
      name: string;
      plan: { storyboardDigest: string; framePrompts: Record<string, string> | null };
      storyboard: {
        storyboardDigest: string;
        frames: { shot_id: string; start_state: string; visual_instruction: string }[];
      };
      frames: {
        shotId: string;
        status: Rc3Frame['status'];
        imageKey: string;
        prompt: string;
        approvedImageKey: string;
      }[];
      clips: { shotId: string; frameImageKey: string; providerPrompt: string }[];
      prompts: Record<string, string>;
      expect: { planCurrent: boolean; note: string[]; clips: Record<string, boolean> };
    };
    const { cases } = JSON.parse(
      readFileSync(
        path.join(process.cwd(), 'mithril-backend', 'tests', 'fixtures', 'rc3_plan_current_cases.json'),
        'utf-8'
      )
    ) as { cases: FixtureCase[] };

    it.each(cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
      const board = toRc3Storyboard('s1', 'r1', 'd1', {
        status: 'ready',
        storyboardDigest: c.storyboard.storyboardDigest,
        storyboard: { frames: c.storyboard.frames.map((f) => ({ ...f, asset_ids: [] })) },
      });
      const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', {
        status: 'ready',
        storyboardDigest: c.plan.storyboardDigest,
        framePrompts: c.plan.framePrompts,
        plan: {
          script_hash: 'h',
          direction_hash: 'h',
          jobs: Object.keys(c.prompts).map((s) => ({
            job_id: `J-${s}`,
            shot_ids: [s],
            request_duration_sec: 5,
            reference_ids: [],
          })),
        },
        generation: {
          jobs: Object.entries(c.prompts).map(([s, p]) => ({
            job_id: `J-${s}`,
            shot_ids: [s],
            provider_prompt: p,
          })),
        },
      });
      expect(isRc3VideoPlanCurrent(plan, board)).toBe(c.expect.planCurrent);
      expect(rc3FrameTextChanged(plan, board)).toEqual(c.expect.note);
      for (const clip of c.clips) {
        const f = c.frames.find((x) => x.shotId === clip.shotId)!;
        const frameDoc = toRc3Frame(f.shotId, {
          status: f.status,
          imageKey: f.imageKey,
          prompt: f.prompt,
          approval: {
            imageKey: f.approvedImageKey,
            storyboardDigest: 'any',
            approvedBy: { id: 'u', name: 'n' },
            approvedAt: ts(1) as never,
          },
        });
        expect(isRc3ClipCurrent(toRc3Clip(clip.shotId, clip), frameDoc, board, plan)).toBe(
          c.expect.clips[clip.shotId]
        );
      }
    });
  });
});

describe('direction edit fields and storyboard currency (#996)', () => {
  const approval = {
    directionDigest: 'd1',
    approvedBy: { id: 'u', name: 'n' },
    approvedAt: ts(1) as never,
  };

  it('toRc3Direction defaults the edit fields so an old direction loads', () => {
    const direction = toRc3Direction('d', 'r', {});
    expect(direction.modelDirection).toBeNull();
    expect(direction.edited).toBe(false);
    expect(direction.edits).toEqual([]);
  });

  it('isRc3DirectionApprovedEarlier is true only when an approval no longer matches', () => {
    expect(
      isRc3DirectionApprovedEarlier(toRc3Direction('d', 'r', { directionDigest: 'd2', approval }))
    ).toBe(true);
    expect(
      isRc3DirectionApprovedEarlier(toRc3Direction('d', 'r', { directionDigest: 'd1', approval }))
    ).toBe(false);
    expect(isRc3DirectionApprovedEarlier(toRc3Direction('d', 'r', { directionDigest: 'd2' }))).toBe(false);
  });

  it('isRc3StoryboardCurrent: match, mismatch, and missing digests fail open', () => {
    const direction = (directionDigest: string | null) => toRc3Direction('d', 'r', { directionDigest });
    const storyboard = (directionDigest: string | undefined) =>
      ({ directionDigest }) as unknown as Rc3Storyboard;
    expect(isRc3StoryboardCurrent(storyboard('a'), direction('a'))).toBe(true);
    expect(isRc3StoryboardCurrent(storyboard('a'), direction('b'))).toBe(false);
    expect(isRc3StoryboardCurrent(storyboard('a'), direction(null))).toBe(true);
    expect(isRc3StoryboardCurrent(storyboard(undefined), direction('b'))).toBe(true);
  });
});


// --- #1000: sheet pin, held to the backend's fixture ---

describe('rc3DirectionSheetChanges', () => {
  type PinCase = {
    name: string;
    direction: Parameters<typeof rc3DirectionSheetChanges>[0];
    props: Parameters<typeof rc3DirectionSheetChanges>[1];
    backgrounds: Parameters<typeof rc3DirectionSheetChanges>[2];
    /** With enforcement off, and for every unmarked direction even with it on (O-8, forward only). */
    expected: string[];
    /** S3-007: the same direction marked `sheetPinImage`, enforcement on; absent only when no source pins an image. */
    expectedPinned?: string[];
    /** The owner decision a formerly pending case follows (O-7, O-9). */
    decision?: string;
  };
  const fixture = JSON.parse(
    readFileSync(
      path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_sheet_pin_cases.json'),
      'utf-8'
    )
  ) as { cases: PinCase[]; pendingDecisions?: unknown };
  const pinsAnImage = (c: PinCase) =>
    Object.values(c.direction.assetSources ?? {}).some((s) => typeof (s as { imageRef?: unknown })?.imageRef === 'string');
  // S3-007 (O-8): the direction as stored when it was made with enforcement on.
  const marked = (c: PinCase) => ({ ...c.direction, sheetPinImage: true });

  it('loads the shared cases; none waits for a decision any more (O-7..O-10)', () => {
    expect(fixture.cases.length).toBeGreaterThanOrEqual(66);
    expect(fixture.pendingDecisions).toBeUndefined();
    const decided = fixture.cases.filter((c) => c.decision !== undefined);
    expect(decided).toHaveLength(4);
    expect(decided.every((c) => (c.expectedPinned ?? ['x']).length === 0)).toBe(true);
  });

  it.each(fixture.cases.map((c) => [c.name, c] as const))('enforcement off: %s', (_name, c) => {
    expect(rc3DirectionSheetChanges(c.direction, c.props, c.backgrounds)).toEqual(c.expected);
    expect(rc3DirectionSheetChanges(marked(c), c.props, c.backgrounds)).toEqual(c.expected);
  });

  // S3-007: every case runs marked and enforced too, none filtered out.
  it.each(fixture.cases.map((c) => [c.name, c] as const))('enforcement on, marked: %s', (_name, c) => {
    if (c.expectedPinned === undefined) expect(pinsAnImage(c)).toBe(false);
    expect(rc3DirectionSheetChanges(marked(c), c.props, c.backgrounds, { pinImage: true })).toEqual(
      c.expectedPinned ?? c.expected
    );
  });

  // S3-007 AT12 (O-8): a direction made before enforcement is never stale because of its image.
  it.each(fixture.cases.map((c) => [c.name, c] as const))('enforcement on, unmarked: %s', (_name, c) => {
    expect(rc3DirectionSheetChanges(c.direction, c.props, c.backgrounds, { pinImage: true })).toEqual(c.expected);
  });

  it('only a marker that is exactly true counts', () => {
    const c = fixture.cases.find((x) => x.name.startsWith('S3-007 realistic: a character image replaced'))!;
    for (const mark of [false, 'true', 1, null]) {
      const direction = { ...c.direction, sheetPinImage: mark as unknown as boolean };
      expect(rc3DirectionSheetChanges(direction, c.props, c.backgrounds, { pinImage: true })).toEqual(c.expected);
    }
    expect(rc3DirectionSheetChanges(marked(c), c.props, c.backgrounds, { pinImage: true })).toEqual(c.expectedPinned);
  });

  it('exercises the image comparison: cases that pin an image, and cases enforcement changes', () => {
    expect(fixture.cases.filter(pinsAnImage).length).toBeGreaterThanOrEqual(12);
    expect(fixture.cases.filter((c) => (c.expectedPinned ?? c.expected).join() !== c.expected.join()).length).toBeGreaterThanOrEqual(6);
  });

  it('passes the docs flag through isRc3DirectionSheetsCurrent (S3-007), for a marked direction only', () => {
    const c = fixture.cases.find((x) => x.name.startsWith('S3-007 realistic: a character image replaced'))!;
    const docs = { props: c.props, backgrounds: c.backgrounds, loaded: true };
    expect(isRc3DirectionSheetsCurrent(marked(c), docs)).toBe(true);
    expect(isRc3DirectionSheetsCurrent(marked(c), { ...docs, pinImage: true })).toBe(false);
    expect(isRc3DirectionSheetsCurrent(c.direction, { ...docs, pinImage: true })).toBe(true);
  });
});

// --- S3-007 (O-7): image address normalization, held to the backend's fixture ---

describe('normalizeImageAddress', () => {
  const fixture = JSON.parse(
    readFileSync(path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_image_address_cases.json'), 'utf-8')
  ) as {
    space: string;
    cases: Array<{ name: string; input: unknown; expected: string }>;
    generated: { count: number; cases: Array<[string, string]> };
  };

  it.each(fixture.cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    expect(normalizeImageAddress(c.input)).toBe(c.expected);
  });

  it('gives the backend answer for every generated case (parity snapshot)', () => {
    expect(fixture.generated.cases).toHaveLength(fixture.generated.count);
    const differing = fixture.generated.cases.filter(([input, answer]) => normalizeImageAddress(input) !== answer);
    expect(differing).toEqual([]);
  });

  it('trims the same characters as the backend: JavaScript trim and Python isspace together', () => {
    expect(IMAGE_ADDRESS_SPACE).toBe(fixture.space);
    const jsTrim: string[] = [];
    for (let code = 0; code < 0x10000; code += 1) {
      const ch = String.fromCharCode(code);
      if ((ch + 'x').trim() === 'x') jsTrim.push(ch);
    }
    expect(jsTrim.every((ch) => IMAGE_ADDRESS_SPACE.includes(ch))).toBe(true);
    // The rest is what Python trims and JavaScript does not.
    const extra = [...IMAGE_ADDRESS_SPACE].filter((ch) => !jsTrim.includes(ch)).map((ch) => ch.charCodeAt(0));
    expect(extra).toEqual([0x1c, 0x1d, 0x1e, 0x1f, 0x85]);
  });
});

describe('a restored sheet makes the direction stale (#1020 R4)', () => {
  const earlier: Rc3SheetDraw = {
    imageRef: 'https://cdn/old.webp',
    prompt: 'old prompt',
    promptSourceKo: null,
    promptBasis: null,
    drawnAt: 1000,
    references: [],
    description: 'Red hair.',
  };
  // The direction was built from the current sheets: its pin holds their stamps.
  const direction = {
    assetSources: {
      C_MINA: { sheetType: 'prop', docId: 'p1' },
      L_CAFE: { sheetType: 'background', docId: 'b1' },
    },
    sheetPin: {
      C_MINA: { description: 'Red hair.', drawnAt: 2000 },
      L_CAFE: { description: 'Cafe.', drawnAt: 2000 },
    },
  } as unknown as Pick<Rc3Direction, 'assetSources' | 'sheetPin'>;
  const prop = {
    id: 'p1',
    description: 'Red hair.',
    designSheetImageRef: 'https://cdn/new.webp',
    sheetDrawnAt: 2000,
    sheetHistory: [earlier],
  } as PropDocument;
  const background = {
    id: 'b1',
    name: 'Cafe',
    description: 'Cafe.',
    angles: [{ angle: 'medium', imageRef: 'https://cdn/bg-new.webp', prompt: 'bg', sheetDrawnAt: 2000 }],
    sheetHistory: [{ ...earlier, imageRef: 'https://cdn/bg-old.webp', description: 'Cafe.' }],
  } as unknown as BackgroundDocument;
  const docs = (props: PropDocument[], backgrounds: BackgroundDocument[]) => ({ props, backgrounds, loaded: true });

  it('is current before the restore', () => {
    expect(isRc3DirectionSheetsCurrent(direction, docs([prop], [background]))).toBe(true);
  });

  it('a restored character sheet changes the pin even though its description did not', () => {
    const stamp = restoreStamp({ now: 1500, sheetDrawnAt: prop.sheetDrawnAt });
    const outcome = restorePatch('prop', prop, { entryImageRef: earlier.imageRef, baseImageRef: 'https://cdn/new.webp', stamp });
    if (!outcome.ok) throw new Error(outcome.code);
    const restored = { ...prop, ...outcome.patch } as PropDocument;
    // The client clock was behind: the stamp still moved past the pinned one.
    expect(restored.sheetDrawnAt).toBe(2001);
    expect(restored.description).toBe('Red hair.');
    expect(isRc3DirectionSheetsCurrent(direction, docs([restored], [background]))).toBe(false);
    expect(rc3DirectionSheetChanges(direction, [restored], [background])).toEqual(['C_MINA']);
    // #1027 S9 (sandbox, kept in the merge): frames and clips still read the restored image live.
    expect(rc3LiveAssetSources(direction, [restored], [background]).C_MINA.imageRef).toBe(
      restored.designSheetImageRef
    );
  });

  it('a restored background changes the pin through its medium angle stamp', () => {
    const stamp = restoreStamp({ now: 5000, sheetDrawnAt: 2000 });
    const outcome = restorePatch('background', background, {
      entryImageRef: 'https://cdn/bg-old.webp',
      baseImageRef: 'https://cdn/bg-new.webp',
      stamp,
    });
    if (!outcome.ok) throw new Error(outcome.code);
    const restored = { ...background, ...outcome.patch } as BackgroundDocument;
    expect(isRc3DirectionSheetsCurrent(direction, docs([prop], [restored]))).toBe(false);
    expect(rc3DirectionSheetChanges(direction, [prop], [restored])).toEqual(['L_CAFE']);
  });
});

describe('language fields on old docs (#1010 D9)', () => {
  it('docs written before #1010 load with the new fields absent, not defaulted', () => {
    const storyboard = toRc3Storyboard('s1', 'r1', 'd1', {});
    const frame = toRc3Frame('SH1', { prompt: '병실. 기사가 선다.' });
    const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', {});
    const clip = toRc3Clip('SH1', { providerPrompt: '병실.' });

    expect(storyboard.textSourceKo).toBeUndefined();
    expect(frame.providerTextCheck).toBeUndefined();
    expect(plan.promptSourceKo).toBeUndefined();
    expect(clip.providerTextCheck).toBeUndefined();
    // Old Korean values pass through untouched.
    expect(frame.prompt).toBe('병실. 기사가 선다.');
  });

  it('new docs keep the fields the backend wrote', () => {
    const check = { hangulShare: 0.9, flagged: true };
    expect(toRc3Frame('SH1', { providerTextCheck: check }).providerTextCheck).toEqual(check);
    expect(toRc3Clip('SH1', { providerTextCheck: check }).providerTextCheck).toEqual(check);
    expect(
      toRc3Storyboard('s1', 'r1', 'd1', { textSourceKo: { SH1: { start_state: '가' } } }).textSourceKo
    ).toEqual({ SH1: { start_state: '가' } });
    expect(toRc3VideoPlan('p1', 'r1', 'd1', 's1', { promptSourceKo: { SH1: '가' } }).promptSourceKo).toEqual({
      SH1: '가',
    });
  });
});

describe('rc3ChosenDraw (#1017 R3, R9)', () => {
  const timing = [{ beatId: 'B1', startSec: 0.5, endSec: 1.5 }];
  const base = () =>
    toRc3Clip('SH1', {
      videoKey: 'new.mp4',
      videoUrl: 'https://cdn/new.mp4',
      lipsyncStatus: 'applied',
      dialogueTiming: timing,
      history: [
        { videoKey: 'old.mp4', videoUrl: 'https://cdn/old.mp4', taskId: null, costUsd: 1, drawnAt: 't0' },
        { videoKey: null, videoUrl: null, taskId: 'x', costUsd: 1, drawnAt: null },
      ],
    });

  it('no pick uses the current draw with its own line data', () => {
    expect(rc3ChosenDraw(base())).toEqual({
      videoKey: 'new.mp4',
      videoUrl: 'https://cdn/new.mp4',
      isCurrent: true,
      lipsyncStatus: 'applied',
      dialogueTiming: timing,
      lipsyncVoice: null,
    });
  });

  it('a pick of the current key, null, or missing field is the current draw', () => {
    expect(rc3ChosenDraw({ ...base(), chosenVideoKey: 'new.mp4' })?.isCurrent).toBe(true);
    expect(rc3ChosenDraw({ ...base(), chosenVideoKey: null })?.isCurrent).toBe(true);
  });

  it('a pick of a history draw uses that draw; an old entry has no line data', () => {
    const draw = rc3ChosenDraw({ ...base(), chosenVideoKey: 'old.mp4' });
    expect(draw).toEqual({
      videoKey: 'old.mp4',
      videoUrl: 'https://cdn/old.mp4',
      isCurrent: false,
      lipsyncStatus: null,
      dialogueTiming: null,
      lipsyncVoice: null,
    });
  });

  it('a history draw keeps the line data it was saved with', () => {
    const clip = base();
    clip.history[0] = { ...clip.history[0], lipsyncStatus: 'fallback', dialogueTiming: timing };
    const draw = rc3ChosenDraw({ ...clip, chosenVideoKey: 'old.mp4' });
    expect(draw?.lipsyncStatus).toBe('fallback');
    expect(draw?.dialogueTiming).toEqual(timing);
  });

  it('owner decision R3: each draw carries the voice it was spoken with', () => {
    const now = { speaker: 'C_A', voiceId: 'v2', profile: { docId: 'p1', version: 2 } };
    const then = { speaker: 'C_A', voiceId: 'v1', profile: { docId: 'p1', version: 1 } };
    const clip = { ...base(), lipsyncVoice: now };
    clip.history[0] = { ...clip.history[0], lipsyncVoice: then };
    expect(rc3ChosenDraw(clip)?.lipsyncVoice).toEqual(now);
    expect(rc3ChosenDraw({ ...clip, chosenVideoKey: 'old.mp4' })?.lipsyncVoice).toEqual(then);
  });

  it('an unknown key falls back to the current draw', () => {
    expect(rc3ChosenDraw({ ...base(), chosenVideoKey: 'other-clip.mp4' })?.videoKey).toBe('new.mp4');
  });

  it('a clip with no video has no draw, even with a pick', () => {
    expect(rc3ChosenDraw(toRc3Clip('SH1', {}))).toBeNull();
    expect(rc3ChosenDraw(toRc3Clip('SH1', { chosenVideoKey: 'old.mp4' }))).toBeNull();
  });
});

describe('markRc3ClipDraw', () => {
  beforeEach(() => mockSetDoc.mockReset());

  it('merge-writes only chosenVideoKey on the clip doc', async () => {
    await markRc3ClipDraw('p1', 'r1', 'd1', 's1', 'plan1', 'SH1', 'old.mp4');
    expect(mockSetDoc).toHaveBeenCalledWith(
      { path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/plan1/clips/SH1' },
      { chosenVideoKey: 'old.mp4' },
      { merge: true }
    );
  });

  it('null returns the shot to its current draw', async () => {
    await markRc3ClipDraw('p1', 'r1', 'd1', 's1', 'plan1', 'SH1', null);
    expect(mockSetDoc.mock.calls[0][1]).toEqual({ chosenVideoKey: null });
  });
});

describe('cut docs (#1017 D17)', () => {
  it('toRc3Cut fills the fields a pending doc does not have yet', () => {
    expect(toRc3Cut('c1', { status: 'pending', clipCount: 3 })).toEqual({
      id: 'c1',
      status: 'pending',
      progress: 0,
      clipCount: 3,
      videoKey: null,
      videoUrl: null,
      downloadFileName: null,
      durationSec: null,
      leftOut: [],
      latencyMs: null,
      renderSec: null,
      error: null,
      createdBy: '',
      createdAt: null,
    });
  });

  it('sortRc3Cuts lists the newest first and a cut without server time first of all', () => {
    const at = (id: string, seconds: number | null) =>
      toRc3Cut(id, { createdAt: seconds === null ? null : ({ seconds } as never) });
    expect(sortRc3Cuts([at('old', 1), at('new', 5), at('just-sent', null)]).map((c) => c.id)).toEqual([
      'just-sent',
      'new',
      'old',
    ]);
  });

  it('subscribeToRc3Cuts reads the plan\'s cuts collection and maps each doc', () => {
    mockOnSnapshot.mockReset();
    const callback = vi.fn();
    subscribeToRc3Cuts('p1', 'r1', 'd1', 's1', 'plan1', callback);

    const [ref, handler] = mockOnSnapshot.mock.calls[0];
    expect(ref.path).toBe('projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/plan1/cuts');
    handler({ docs: [{ id: 'c1', data: () => ({ status: 'completed', videoUrl: 'https://cdn/c1.mp4' }) }] });
    expect(callback.mock.calls[0][0][0]).toMatchObject({ id: 'c1', status: 'completed', leftOut: [] });
  });
});

describe('auto-start fields (#1023)', () => {
  const started = {
    trigger: 'script_approval' as const,
    approvedBy: { id: 'u1', name: 'Kim' },
    approvedAt: null,
  };

  it('old docs load with no cap and no auto-start', () => {
    expect(toRc3Run('r1', {}).lastBudgetUsd).toBeNull();
    expect(toRc3Direction('d1', 'r1', {}).autoStart).toBeNull();
    expect(toRc3Storyboard('s1', 'r1', 'd1', {}).autoStart).toBeNull();
    expect(toRc3VideoPlan('p1', 'r1', 'd1', 's1', {}).autoStart).toBeNull();
  });

  it('keeps what the backend wrote', () => {
    expect(toRc3Run('r1', { lastBudgetUsd: 20 }).lastBudgetUsd).toBe(20);
    expect(toRc3Direction('d1', 'r1', { autoStart: started }).autoStart).toEqual(started);
    expect(toRc3Storyboard('s1', 'r1', 'd1', { autoStart: started }).autoStart).toEqual(started);
    expect(toRc3VideoPlan('p1', 'r1', 'd1', 's1', { autoStart: started }).autoStart).toEqual(
      started
    );
  });
});


// --- #1025: forecast of the sheets Direction needs, held to the backend's fixture ---

describe('rc3MissingSheets', () => {
  const fixture = JSON.parse(
    readFileSync(
      path.join(process.cwd(), 'mithril-backend/tests/fixtures/rc3_missing_sheet_cases.json'),
      'utf-8'
    )
  ) as {
    cases: {
      name: string;
      script: Record<string, unknown>;
      props: Parameters<typeof rc3MissingSheets>[1];
      backgrounds: Parameters<typeof rc3MissingSheets>[2];
      expected: { characters: string[]; locations: string[] };
    }[];
  };

  it('loads the shared cases', () => {
    expect(fixture.cases.length).toBeGreaterThanOrEqual(6);
  });

  it.each(fixture.cases.map((c) => [c.name, c] as const))('%s', (_name, c) => {
    expect(rc3MissingSheets(c.script, c.props, c.backgrounds)).toEqual(c.expected);
  });

  it('an item named as a beat actor is never a missing character (IA F-1, F-2)', () => {
    const script = { scenes: [{ location_ref: '', beats: [{ actor_refs: ['C_A', 'I_PHONE'] }] }] };
    expect(rc3MissingSheets(script, [], [], ['I_PHONE']).characters).toEqual(['C_A']);
    // No item signal: an `I_` ref is still never a character (#1039 D1).
    expect(rc3MissingSheets(script, [], []).characters).toEqual(['C_A']);
    // Named as an item but drawn as a character: missing nowhere.
    const drawn = [{ id: 'p1', name: 'I_PHONE', category: 'character', designSheetImageRef: 'x.png' }];
    expect(rc3MissingSheets(script, drawn as never, [], ['I_PHONE']).characters).toEqual(['C_A']);
  });

  it('a malformed script gives an empty result without throwing', () => {
    const empty = { characters: [], locations: [] };
    expect(rc3MissingSheets({ scenes: 'nope' }, [], [])).toEqual(empty);
    expect(rc3MissingSheets({ scenes: [null, 3, { beats: 'x' }, { beats: [{ actor_refs: 'y' }, null] }] }, [], [])).toEqual(empty);
    expect(rc3MissingSheets(null, [], [])).toEqual(empty);
  });
});

describe('rc3UnlinkedBackgrounds', () => {
  const bg = (id: string, matched: string | undefined, image: string) =>
    ({ id, description: '', matchedLocationId: matched, angles: [{ imageRef: image }] }) as unknown as Parameters<
      typeof rc3UnlinkedBackgrounds
    >[0][number];

  it('keeps backgrounds with an image and no place link', () => {
    const list = [bg('a', undefined, 'a.png'), bg('b', '  ', 'b.png'), bg('c', 'L1', 'c.png'), bg('d', undefined, '')];
    expect(rc3UnlinkedBackgrounds(list).map((b) => b.id)).toEqual(['a', 'b']);
  });
});

describe('dialogue fields (#1030)', () => {
  it('an old plan and an old clip load with null dialogue fields', () => {
    const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', { status: 'ready' });
    expect(plan.dialogueFit).toBeNull();
    expect(plan.dialogueTooLong).toBeNull();
    const clip = toRc3Clip('SH1', { status: 'done', lipsyncStatus: 'applied' });
    expect(clip.lipsyncSpeedup).toBeNull();
    expect(clip.lipsyncVoice).toBeNull();
    expect(clip.lipsyncStatus).toBe('applied');
  });

  it('keeps the stored dialogue fields, a single voice or a list', () => {
    const fit = { SH1: { mode: 'lipsync' as const, lineSec: 6, plannedSec: 5, minSec: 10, lengthSec: 10 } };
    const tooLong = [{ shotId: 'SH2', beatIds: ['B1'], lineSec: 12, limitSec: 11.16 }];
    const plan = toRc3VideoPlan('p1', 'r1', 'd1', 's1', { dialogueFit: fit, dialogueTooLong: tooLong });
    expect(plan.dialogueFit).toEqual(fit);
    expect(plan.dialogueTooLong).toEqual(tooLong);
    const one = toRc3Clip('SH1', { lipsyncVoice: { speaker: 'C_A', voiceId: 'v' } });
    expect(one.lipsyncVoice).toEqual({ speaker: 'C_A', voiceId: 'v' });
    const many = toRc3Clip('SH1', {
      lipsyncVoice: [{ speaker: 'C_A', voiceId: 'v' }, { speaker: null, voiceId: 'n' }],
      lipsyncSpeedup: 1.08,
    });
    expect(Array.isArray(many.lipsyncVoice)).toBe(true);
    expect(many.lipsyncSpeedup).toBe(1.08);
  });
});

// --- #1027: per-shot pins, notes, live sheets; held to the backend's shared fixture (R10) ---

type Case = Record<string, any>;
const shotFixturePath = path.join(
  process.cwd(),
  'mithril-backend/tests/fixtures/rc3_shot_currency_cases.json'
);

describe('per-shot currency, shared fixture (#1027 R10)', () => {
  const fixture = JSON.parse(readFileSync(shotFixturePath, 'utf-8')) as Record<string, any>;

  it('pins the beat and direction text the backend pins', () => {
    const { script, direction, shotBeats, shotDirections } = fixture.pins;
    expect(rc3ShotBeats(direction, script)).toEqual(shotBeats);
    expect(rc3ShotDirections(direction)).toEqual(shotDirections);
    expect(rc3BeatsText(script, direction.shots[0])).toBe(shotBeats.SH1);
  });

  it.each((fixture.currency as Case[]).map((c) => [c.name as string, c] as const))('%s', (_name, c) => {
    const got =
      c.kind === 'direction'
        ? isRc3DirectionCurrent(c.doc, c.run)
        : isRc3StoryboardCurrent(c.doc, c.direction);
    expect(got).toBe(c.expect);
  });

  it.each((fixture.sheets as Case[]).map((c) => [c.name as string, c] as const))('sheets: %s', (_name, c) => {
    expect(rc3DirectionSheetChanges(c.direction, c.props, c.backgrounds)).toEqual(c.expected);
  });

  it.each((fixture.liveSources as Case[]).map((c) => [c.name as string, c] as const))('live: %s', (_name, c) => {
    expect(rc3LiveAssetSources(c.direction, c.props, c.backgrounds)).toEqual(c.expected);
  });

  it('live sources do not change the direction they read', () => {
    const c = fixture.liveSources[0];
    const before = JSON.stringify(c.direction);
    rc3LiveAssetSources(c.direction, c.props, c.backgrounds);
    expect(JSON.stringify(c.direction)).toBe(before);
  });

  it.each((fixture.frameReferences as Case[]).map((c) => [c.name as string, c] as const))(
    'frame: %s',
    (_name, c) => {
      expect(isRc3FrameImageCurrent(c.frame, c.storyboard, c.sources)).toBe(c.expect);
    }
  );

  it('frame currency without sources ignores the references', () => {
    const c = fixture.frameReferences[1];
    expect(isRc3FrameImageCurrent(c.frame, c.storyboard)).toBe(true);
  });

  it('a storyboard is not approved while one frame used a redrawn sheet', () => {
    const c = fixture.frameReferences[1];
    const frame = { ...c.frame, imageKey: 'k', approval: { imageKey: 'k' } };
    expect(isRc3StoryboardApproved(c.storyboard, [frame])).toBe(true);
    expect(isRc3StoryboardApproved(c.storyboard, [frame], c.sources)).toBe(false);
  });

  it.each((fixture.clips as Case[]).map((c) => [c.name as string, c] as const))('clip: %s', (_name, c) => {
    const got = isRc3ClipCurrent(c.clip, c.frame, c.storyboard, c.plan_doc, {
      assetSources: c.sources,
      direction: c.direction,
      script: c.script,
      voices: c.voices,
      picks: c.picks,
      clips: c.clips,
    });
    expect(got).toBe(c.expect);
  });

  it('a clip judged with no live inputs keeps the pre-#1027 rule', () => {
    const c = fixture.clips.find((x: any) => x.name.startsWith('a used sheet was redrawn'));
    expect(isRc3ClipCurrent(c.clip, c.frame, c.storyboard, c.plan_doc)).toBe(true);
  });

  it('spoken line: one speaker<TAB>text per dialogue beat, null when silent', () => {
    const c = fixture.clips[0];
    expect(rc3SpokenLine({ shot_ids: ['A'] }, c.direction, c.script)).toBe(c.clip.spokenLine);
    expect(rc3SpokenLine({ shot_ids: ['Z'] }, c.direction, c.script)).toBeNull();
  });

  describe('plan contexts', () => {
    const ctx = fixture.contexts;

    it('pins the context text the backend pins', () => {
      expect(rc3ShotContexts(ctx.script, ctx.direction, ctx.plan, ctx.brief)).toEqual(ctx.pins);
    });

    it.each((ctx.cases as Case[]).map((c) => [c.name as string, c] as const))('%s', (_name, c) => {
      expect(
        rc3ShotInputChanged(c.planDoc, c.storyboard, { direction: c.direction }, c.script)
      ).toEqual(c.expected);
    });
  });
});

describe('shot notes (#1027 S3, S5)', () => {
  const pins = JSON.parse(readFileSync(shotFixturePath, 'utf-8')).pins as Record<string, any>;
  const script = pins.script as Record<string, unknown>;
  const shotBeats = pins.shotBeats as Record<string, string>;
  const shotDirections = pins.shotDirections as Record<string, string>;
  const dir = pins.direction as NonNullable<Rc3Direction['direction']>;

  const edited = (text: string) => {
    const copy = JSON.parse(JSON.stringify(script));
    copy.scenes[0].beats[1].text = text;
    return copy;
  };

  it('notes exactly the shots whose beats moved, none when nothing moved', () => {
    expect(rc3BeatsChanged({ shotBeats, direction: dir }, script)).toEqual([]);
    expect(rc3BeatsChanged({ shotBeats, direction: dir }, edited('rain stops'))).toEqual(['SH1']);
  });

  it('editing back clears the note', () => {
    expect(rc3BeatsChanged({ shotBeats, direction: dir }, edited('rain falls'))).toEqual([]);
  });

  it('a direction without shotBeats shows no note', () => {
    expect(rc3BeatsChanged({ direction: dir }, edited('rain stops'))).toEqual([]);
    expect(rc3BeatsChanged({ shotBeats: null, direction: dir }, edited('rain stops'))).toEqual([]);
  });

  it('notes the shot whose direction text moved, and only for a storyboard with the pin', () => {
    const moved = JSON.parse(JSON.stringify(dir));
    moved.shots[1].purpose = 'new';
    expect(rc3DirectionChangedShots({ direction: dir }, { shotDirections })).toEqual([]);
    expect(rc3DirectionChangedShots({ direction: moved }, { shotDirections })).toEqual(['SH2']);
    expect(rc3DirectionChangedShots({ direction: moved }, {})).toEqual([]);
  });
});

describe('#1027 mappers keep old docs old (R9)', () => {
  it('a direction, storyboard and plan without pins have none', () => {
    expect(toRc3Direction('d', 'r', {}).shotBeats).toBeUndefined();
    expect(toRc3Storyboard('s', 'r', 'd', {}).shotDirections).toBeUndefined();
    expect(toRc3VideoPlan('p', 'r', 'd', 's', {}).shotContexts).toBeUndefined();
  });

  it('a clip with no spokenLine stays absent, and a recorded null stays null', () => {
    expect(toRc3Clip('A', {}).spokenLine).toBeUndefined();
    expect(toRc3Clip('A', { spokenLine: null }).spokenLine).toBeNull();
    expect(toRc3Clip('A', { carriedFrom: { planId: 'p' } }).carriedFrom).toEqual({ planId: 'p' });
    expect(toRc3Frame('A', { carriedFrom: { storyboardId: 's' } }).carriedFrom).toEqual({
      storyboardId: 's',
    });
  });

  it('a direction without shotBeats keeps the digest rule', () => {
    expect(
      isRc3DirectionCurrent(
        toRc3Direction('d', 'r', { scriptDigest: 'a' }),
        toRc3Run('r', { views: { scriptDigest: 'b' } as Rc3Run['views'] })
      )
    ).toBe(false);
  });
});

describe('on-screen text currency for frames and clips (#1037 D9)', () => {
  const fixture = JSON.parse(readFileSync(shotFixturePath, 'utf-8')) as Record<string, any>;
  const base = fixture.clips.find((x: any) => x.name === 'references and line match: current');
  const shotId = base.clip.shotId as string;
  const live = (sceneTexts?: Record<string, Record<string, string>>) => ({
    assetSources: base.sources,
    direction: base.direction,
    script: base.script,
    sceneTexts,
  });
  const judge = (clip = base.clip, frame = base.frame, sceneTexts?: Record<string, Record<string, string>>) =>
    isRc3ClipCurrent(clip, frame, base.storyboard, base.plan_doc, live(sceneTexts));

  it('no texts passed: nothing is compared (feature off)', () => {
    expect(judge()).toBe(true);
    expect(isRc3FrameImageCurrent(base.frame, base.storyboard, base.sources)).toBe(true);
  });

  it('an old clip and frame (no record) read as {}: current while the shot has no text, stale once it has', () => {
    expect(judge(base.clip, base.frame, { [shotId]: {} })).toBe(true);
    expect(judge(base.clip, base.frame, {})).toBe(true);
    expect(judge(base.clip, base.frame, { [shotId]: { I_NOTE: '가자' } })).toBe(false);
    expect(
      isRc3FrameImageCurrent(base.frame, base.storyboard, base.sources, { [shotId]: { I_NOTE: '가자' } })
    ).toBe(false);
  });

  it('made with the same text: current; text edited: stale; another shot edited: still current', () => {
    const clip = { ...base.clip, sceneText: { I_NOTE: '가자' } };
    const frame = { ...base.frame, sceneText: { I_NOTE: '가자' } };
    expect(judge(clip, frame, { [shotId]: { I_NOTE: '가자' } })).toBe(true);
    expect(judge(clip, frame, { [shotId]: { I_NOTE: '가자!' } })).toBe(false);
    expect(judge(clip, frame, { [shotId]: { I_NOTE: '가자' }, OTHER: { I_NOTE: 'x' } })).toBe(true);
  });

  it('a frame drawn with other text is not approved, so its clip is stale too', () => {
    const frame = { ...base.frame, imageKey: 'k', approval: { imageKey: 'k' }, sceneText: { I_NOTE: 'old' } };
    expect(isRc3FrameApproved(frame, base.storyboard, base.sources, { [shotId]: { I_NOTE: 'old' } })).toBe(true);
    expect(isRc3FrameApproved(frame, base.storyboard, base.sources, { [shotId]: { I_NOTE: 'new' } })).toBe(false);
    expect(isRc3StoryboardApproved(base.storyboard, [frame], base.sources, { [shotId]: { I_NOTE: 'new' } })).toBe(false);
  });
});

describe('saveRc3SceneText (#1037 D4)', () => {
  beforeEach(() => mockSetDoc.mockReset());

  it('merges only the sceneText key onto the run', async () => {
    const list = [{ id: 'ST1', beatId: 'B1', itemId: 'I_NOTE', text: '가자', source: 'pd' as const }];
    await saveRc3SceneText('p1', 'run1', list);
    expect(mockSetDoc).toHaveBeenCalledWith({ path: 'projects/p1/rc3Runs/run1' }, { sceneText: list }, { merge: true });
  });
});

describe('music docs (#1044 D6, D7)', () => {
  beforeEach(() => {
    mockSetDoc.mockReset();
    mockOnSnapshot.mockReset();
  });

  it('toRc3MusicTrack fills the fields a pending doc does not have yet', () => {
    expect(toRc3MusicTrack('t1', { status: 'pending', requestedSec: 34 })).toEqual({
      id: 't1',
      status: 'pending',
      jobId: 't1',
      prompt: null,
      mood: null,
      model: null,
      lengthSec: null,
      requestedSec: 34,
      audioKey: null,
      audioUrl: null,
      costUsd: null,
      error: null,
      createdBy: '',
      createdAt: null,
    });
  });

  it('sortRc3MusicTracks lists the newest first and a track without server time first of all', () => {
    const at = (id: string, seconds: number | null) =>
      toRc3MusicTrack(id, { createdAt: seconds === null ? null : ({ seconds } as never) });
    expect(sortRc3MusicTracks([at('old', 1), at('new', 5), at('just-asked', null)]).map((t) => t.id)).toEqual([
      'just-asked',
      'new',
      'old',
    ]);
  });

  it('subscribeToRc3MusicTracks reads the plan musicTracks collection and maps each doc', () => {
    const callback = vi.fn();
    mockOnSnapshot.mockImplementation((_ref: unknown, next: (s: unknown) => void) => {
      next({ docs: [{ id: 't1', data: () => ({ status: 'completed', lengthSec: 33.6 }) }] });
      return () => {};
    });

    subscribeToRc3MusicTracks('p1', 'r1', 'd1', 's1', 'plan1', callback);

    expect(mockOnSnapshot.mock.calls[0][0]).toEqual({
      path: 'projects/p1/rc3Runs/r1/directions/d1/storyboards/s1/videoPlans/plan1/musicTracks',
    });
    expect(callback.mock.calls[0][0][0]).toMatchObject({ id: 't1', status: 'completed', lengthSec: 33.6 });
  });

  it('setRc3PlanMusic merges the one music key with only the fields given', async () => {
    await setRc3PlanMusic('p1', 'r1', 'd1', 's1', 'plan1', { trackId: 't1' });

    expect(mockSetDoc).toHaveBeenCalledTimes(1);
    expect(mockSetDoc.mock.calls[0][0]).toEqual({
      path: 'plan1',
    });
    expect(mockSetDoc.mock.calls[0][1]).toEqual({ music: { trackId: 't1' } });
    expect(mockSetDoc.mock.calls[0][2]).toEqual({ merge: true });
  });
});
