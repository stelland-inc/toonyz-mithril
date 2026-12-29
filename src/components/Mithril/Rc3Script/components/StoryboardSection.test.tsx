// @vitest-environment jsdom
import { formatSpendLabel } from '@/lib/credits/format';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { FakeIntersectionObserver, installFakeIntersectionObserver } from './fakeIntersectionObserver';
import type { Rc3Direction, Rc3Frame, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockSubscribeStoryboards = vi.fn();
const mockSubscribeFrames = vi.fn();
const mockSubscribePlans = vi.fn();
const mockEditSave = vi.fn();
const mockEditReset = vi.fn();
const mockEditKeep = vi.fn();
const mockEditRecompile = vi.fn();
const mockEditResync = vi.fn();
const mockRestore = vi.fn();
const mockEditErrors: { codes: string[]; shotId: string | null; conflict: boolean } = {
  codes: [],
  shotId: null,
  conflict: false,
};
const mockMarkFrameApproved = vi.fn();
const mockSubmitStoryboard = vi.fn();
const mockCancelStoryboard = vi.fn();
const mockSubmitFrame = vi.fn();
const fetchMock = vi.fn();
// R-1, R-2: the server's switches for drawing in order and for neighbour redraws.
const mockConfig: { value: Record<string, unknown> | null } = { value: null };

vi.mock('@/lib/rc3/useRc3Config', async () => {
  const actual = await vi.importActual<typeof import('@/lib/rc3/useRc3Config')>('@/lib/rc3/useRc3Config');
  return { ...actual, useRc3Config: () => mockConfig.value };
});

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3Storyboards: (...args: unknown[]) => mockSubscribeStoryboards(...args),
    subscribeToRc3Frames: (...args: unknown[]) => mockSubscribeFrames(...args),
    subscribeToRc3VideoPlans: (...args: unknown[]) => mockSubscribePlans(...args),
    markRc3FrameApproved: (...args: unknown[]) => mockMarkFrameApproved(...args),
  };
});
vi.mock('../hooks/useRc3StoryboardOrchestrator', () => ({
  useRc3StoryboardOrchestrator: () => ({
    submitJob: mockSubmitStoryboard,
    cancelJob: mockCancelStoryboard,
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
const mockAcceptFacts = vi.hoisted(() => vi.fn(async () => null as string | null));
vi.mock('../hooks/useRc3FrameOrchestrator', () => ({
  useRc3FrameOrchestrator: () => ({
    submitJob: mockSubmitFrame,
    acceptFacts: mockAcceptFacts,
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));

vi.mock('../hooks/useRc3FrameRestore', () => ({
  useRc3FrameRestore: () => ({
    restore: mockRestore,
    saving: false,
    errorCode: null,
    errorShotId: null,
    clearError: vi.fn(),
  }),
}));

vi.mock('../hooks/useRc3StoryboardEdit', () => ({
  useRc3StoryboardEdit: () => ({
    save: mockEditSave,
    reset: mockEditReset,
    keep: mockEditKeep,
    recompile: mockEditRecompile,
    resync: mockEditResync,
    pending: false,
    errorCodes: mockEditErrors.codes,
    errorShotId: mockEditErrors.shotId,
    conflict: mockEditErrors.conflict,
    clearError: vi.fn(),
  }),
}));

// #1027 S11: the direction's sheet images as they are now; undefined = the docs are still loading.
const mockLiveSources: { value: Record<string, unknown> | undefined } = { value: undefined };
vi.mock('../hooks/useRc3LiveAssetSources', () => ({
  useRc3LiveAssetSources: () => mockLiveSources.value,
}));

// The keyframes' readiness; the panel and its hook have tests of their own (KeyframeStartPanel.test.tsx).
const mockKeyframes: { readiness: Record<string, unknown> | null; options: Record<string, unknown> | null } = { readiness: null, options: null };
vi.mock('../hooks/useRc3KeyframeStart', () => ({
  useRc3KeyframeStart: (options: Record<string, unknown>) => {
    mockKeyframes.options = options;
    return { readiness: mockKeyframes.readiness, checking: false, checkFailed: false, starting: false, check: vi.fn(), start: vi.fn() };
  },
}));

vi.mock('./VideoSection', () => ({
  VideoSection: (props: { storyboard: { id: string }; frames: unknown[] }) => (
    <div data-testid="video-section-stub">{`${props.storyboard.id}:${props.frames.length}`}</div>
  ),
}));

import { StoryboardSection } from './StoryboardSection';
import { toRc3Frame, toRc3Storyboard } from '../../services/firestore/rc3Runs';
import { shotLabel } from '../utils/shotLabels';

const run = {
  id: 'run-1',
  script: {
    scenes: [
      {
        scene_id: 'SC1',
        location_ref: 'L1',
        beats: [
          { beat_id: 'B1', text: 'FIRST BEAT TEXT' },
          { beat_id: 'B2', text: 'SECOND BEAT TEXT' },
        ],
      },
    ],
  },
} as unknown as Rc3Run;

const direction = {
  id: 'dir-1',
  runId: 'run-1',
  directionDigest: 'dd',
  assetSources: {
    'CHAR:P1': { sheetType: 'prop', docId: 'd1', name: 'Narin', imageRef: 'https://cdn/p1.png' },
  },
  direction: {
    shots: [
      { shot_id: 'SH1', scene_id: 'SC1', primary_beat_ids: ['B1'], asset_ids: ['CHAR:P1'] },
      { shot_id: 'SH2', scene_id: 'SC1', primary_beat_ids: ['B2'], asset_ids: [] },
    ],
  },
} as unknown as Rc3Direction;

const storyboard = (extra: Partial<Rc3Storyboard> = {}) =>
  toRc3Storyboard('sb-12345678', 'run-1', 'dir-1', {
    status: 'ready',
    directionDigest: 'dd',
    model: { provider: 'gemini', model: 'm1' },
    imageSettings: {
      stylePrompt: 'STYLE TEXT',
      stylePromptSource: 'imageGen',
      aspectRatio: '16:9',
      aspectSource: 'project',
    },
    storyboard: {
      frames: [
        { shot_id: 'SH1', asset_ids: ['CHAR:P1'], start_state: 'START ONE', visual_instruction: 'INSTRUCTION ONE' },
        { shot_id: 'SH2', asset_ids: [], start_state: 'START TWO', visual_instruction: 'INSTRUCTION TWO' },
      ],
    },
    storyboardDigest: 'sd1',
    ...extra,
  });

const approvalFor = (imageKey: string) =>
  ({
    imageKey,
    storyboardDigest: 'sd1',
    approvedBy: { id: 'u1', name: 'PD Kim' },
    approvedAt: { toDate: () => new Date('2026-10-29T10:00:00Z') },
  }) as unknown as Rc3Frame['approval'];

const frame = (shotId: string, order: number, extra: Partial<Rc3Frame> = {}) =>
  toRc3Frame(shotId, {
    order,
    status: 'done',
    imageKey: `key-${shotId}`,
    imageUrl: `https://cdn/${shotId}.png`,
    prompt: shotId === 'SH1' ? 'START ONE\n\nINSTRUCTION ONE' : 'START TWO\n\nINSTRUCTION TWO',
    ...extra,
  });

let currentFrames: Rc3Frame[] = [];
let emitFrames: ((frames: Rc3Frame[]) => void) | null = null;

const show = (storyboards: Rc3Storyboard[], frames: Rc3Frame[] = []) => {
  currentFrames = frames;
  mockSubscribeStoryboards.mockImplementation(
    (_p: string, _r: string, _d: string, cb: (s: Rc3Storyboard[]) => void) => {
      cb(storyboards);
      return () => {};
    }
  );
  mockSubscribeFrames.mockImplementation(
    (_p: string, _r: string, _d: string, _s: string, cb: (f: Rc3Frame[]) => void) => {
      emitFrames = cb;
      cb(currentFrames);
      return () => {};
    }
  );
};

const renderSection = (approver: { id: string; name: string } | null = { id: 'u1', name: 'PD Kim' }) =>
  render(
    <LanguageProvider>
      <StoryboardSection projectId="p1" run={run} direction={direction} approver={approver} />
    </LanguageProvider>
  );

beforeEach(() => {
  installFakeIntersectionObserver();
  mockSubscribeStoryboards.mockReset();
  mockSubscribeFrames.mockReset();
  mockMarkFrameApproved.mockReset().mockResolvedValue(undefined);
  mockSubmitStoryboard.mockReset();
  mockCancelStoryboard.mockReset();
  mockSubmitFrame.mockReset().mockResolvedValue({ success: true, jobId: 'fj' });
  mockConfig.value = { sequentialKeyframes: true, neighbourRedraw: false };
  mockLiveSources.value = undefined;
  mockKeyframes.readiness = null;
  mockKeyframes.options = null;
  fetchMock.mockReset().mockResolvedValue({ ok: true, status: 200, json: async () => ({ jobId: 'pj' }) });
  vi.stubGlobal('fetch', fetchMock);
  emitFrames = null;
  mockEditSave.mockReset().mockResolvedValue({ success: true, storyboardDigest: 'sd2' });
  mockEditReset.mockReset().mockResolvedValue({ success: true, storyboardDigest: 'sd3' });
  mockEditKeep.mockReset().mockResolvedValue({ success: true, storyboardDigest: 'sd3' });
  mockRestore.mockReset().mockResolvedValue({ success: true, imageKey: 'old' });
  mockEditErrors.codes = [];
  mockEditErrors.shotId = null;
  mockEditErrors.conflict = false;
  mockSubscribePlans
    .mockReset()
    .mockImplementation((_p: string, _r: string, _d: string, _s: string, cb: (plans: unknown[]) => void) => {
      cb([]);
      return () => {};
    });
  show([]);
});
afterEach(cleanup);

describe('StoryboardSection', () => {
  it('says a frame was redrawn once by the plan check, and why (batch 15)', () => {
    show([storyboard()], [frame('SH1', 0, { redrawnFor: ['redraw the keyframe with nobody else in the frame'] })]);
    renderSection();
    expect(screen.getByTestId('frame-redrawn-SH1').textContent).toBe(
      interpolate(t('rc3_storyboard_auto_redrawn'), { fix: 'redraw the keyframe with nobody else in the frame' })
    );
  });

  it('shows the plan check of a drawn frame (batch 6)', () => {
    show(
      [storyboard()],
      [
        frame('SH1', 0, {
          visualQa: {
            media: 'keyframe', model: 'gemini-2.5-flash', level: 'soft', asked: 9, passed: 8, unsure: 0,
            findings: [
              {
                id: 'q4', kind: 'outfit', severity: 'soft', question: 'Is Mira wearing a grey hoodie?',
                expected: 'yes', seen: 'a cardigan', correction: 'redraw with Mira in a grey hoodie',
              },
            ],
          },
        }),
        frame('SH2', 1, { status: 'queued', imageKey: null, imageUrl: null }),
      ]
    );
    renderSection();
    expect(screen.getByTestId('frame-qa-SH1').textContent).toContain('Is Mira wearing a grey hoodie?');
    expect(screen.queryByTestId('frame-qa-SH2')).toBeNull();
  });

  it('shows the fact check of a drawn frame beside the plan check, and accepts the picture with a reason (Slice 5)', async () => {
    show(
      [storyboard()],
      [
        frame('SH1', 0, {
          visualQa: { media: 'keyframe', model: 'gemini-2.5-flash', level: 'ok', asked: 19, passed: 19, unsure: 0, findings: [] },
          visualFacts: {
            status: 'owner_review',
            findings: [{ id: 'q4', kind: 'fact_hair_colour', severity: 'hard', seen: 'Mira has brown hair', correction: 'black hair' }],
          },
        }),
        frame('SH2', 1, { visualFacts: { status: 'passed', findings: [] } }),
      ]
    );
    renderSection();
    expect(screen.getByTestId('frame-facts-SH1').dataset.status).toBe('owner_review'); // not only "19 of 19 passed"
    expect(screen.getByTestId('frame-facts-SH2').dataset.status).toBe('passed');
    fireEvent.change(screen.getByTestId('frame-facts-SH1-reason'), { target: { value: 'fine for this shot' } });
    fireEvent.click(screen.getByTestId('frame-facts-SH1-accept'));
    await waitFor(() => expect(mockAcceptFacts).toHaveBeenCalledWith('SH1', expect.any(String), 'fine for this shot'));
  });

  it('says a waiting frame is drawn after the previous shot, and which shot a drawn one followed (batch 3)', () => {
    show(
      [storyboard()],
      [
        frame('SH1', 0, { previousShot: { shotId: 'SH0', imageKey: 'k0' } }),
        frame('SH2', 1, { status: 'queued', waitingFor: 'previous_shot', imageKey: null, imageUrl: null }),
      ]
    );
    renderSection();
    expect(screen.getByTestId('frame-after-SH1').textContent).toBe(
      interpolate(t('rc3_storyboard_drawn_after'), { shot: 'SH0' })
    );
    expect(screen.getByTestId('frame-waiting-SH2').textContent).toBe(t('rc3_storyboard_waiting_previous_shot'));
  });

  it('subscribes to the storyboards of the direction and shows the empty state with a Run button', () => {
    renderSection();
    expect(mockSubscribeStoryboards).toHaveBeenCalledWith('p1', 'run-1', 'dir-1', expect.any(Function), expect.any(Function));
    expect(screen.getByText(t('rc3_storyboard_none'))).toBeTruthy();
    expect((screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement).disabled).toBe(false);
  });

  it('says it is still reading and keeps the paid button off until the storyboards are answered', () => {
    let read: (s: Rc3Storyboard[], answered?: boolean) => void = () => {};
    mockSubscribeStoryboards.mockImplementation((_p: string, _r: string, _d: string, cb: typeof read) => {
      read = cb;
      return () => {};
    });
    renderSection();
    const button = screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement;
    const stillReading = () => {
      expect(screen.getByRole('status').textContent).toBe(t('rc3_storyboard_loading'));
      expect(screen.queryByText(t('rc3_storyboard_none'))).toBeNull();
      expect(button.disabled).toBe(true);
    };
    stillReading();
    fireEvent.click(button);
    expect(mockSubmitStoryboard).not.toHaveBeenCalled();
    act(() => read([], false)); // Firestore's own empty list after 10 s without an answer
    stillReading();

    act(() => read([], true));
    expect(screen.getByText(t('rc3_storyboard_none'))).toBeTruthy();
    expect(screen.queryByTestId('read-state')).toBeNull();
    expect(button.disabled).toBe(false);

    act(() => read([storyboard()], true));
    expect(screen.queryByText(t('rc3_storyboard_none'))).toBeNull();
    expect(button.disabled).toBe(false);
  });

  it('says the storyboards cannot be read, with the paid button off, and keeps what was read before', () => {
    let fail: (e: Error) => void = () => {};
    mockSubscribeStoryboards.mockImplementation(
      (_p: string, _r: string, _d: string, cb: (s: Rc3Storyboard[]) => void, onError: typeof fail) => {
        fail = onError;
        cb([storyboard()]);
        return () => {};
      }
    );
    renderSection();
    act(() => fail(new Error('denied')));
    expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_read_failed'));
    expect(screen.getByRole('button', { name: /#1/ })).toBeTruthy();
    expect((screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    cleanup();

    mockSubscribeStoryboards.mockImplementation(
      (_p: string, _r: string, _d: string, _cb: unknown, onError: typeof fail) => {
        onError(new Error('denied'));
        return () => {};
      }
    );
    renderSection();
    expect(screen.getByRole('alert').textContent).toBe(t('rc3_read_failed'));
    expect(screen.queryByText(t('rc3_storyboard_none'))).toBeNull();
    expect((screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement).disabled).toBe(true);
  });

  it('says that making a storyboard draws no pictures, and what the text costs', () => {
    renderSection();
    expect(screen.getByTestId('storyboard-text-only').textContent).toBe(t('rc3_storyboard_text_only'));
    cleanup();
    mockConfig.value = { storyboardUsd: 0.09 };
    renderSection();
    expect(screen.getByTestId('storyboard-text-only').textContent).toBe(interpolate(t('rc3_storyboard_text_only_cost'), { cost: '$0.09' }));
  });

  it('offers the keyframes of a ready storyboard, and reads nothing for one that is not ready or is out of date', () => {
    mockKeyframes.readiness = {
      storyboardDigest: 'sd1', estimateUsd: 0.17, autoRedrawsUsd: 0, counts: { ready: 1, held: 1, drawn: 0, drawing: 0 },
      shots: [
        { shotId: 'SH1', order: 0, state: 'ready', reasons: [] },
        { shotId: 'SH2', order: 1, state: 'held', reasons: [{ step: 'step3', code: 'FACT_PLACE_NOT_APPROVED', level: 'hold', subject: 'z', message: 'm' }] },
      ],
    };
    show([storyboard({ factGate: { status: 'hold', held: ['SH2'], tasks: [
      { step: 'step3', code: 'FACT_PLACE_NOT_APPROVED', level: 'hold', subject: 'z', message: 'm', shots: ['SH2'] }] } })]);
    renderSection();
    expect(mockKeyframes.options).toMatchObject({ projectId: 'p1', runId: 'run-1', directionId: 'dir-1', storyboardId: 'sb-12345678', enabled: true });
    expect(screen.getByTestId('keyframes-start')).toBeTruthy();
    expect(screen.getAllByTestId('fact-gate-task')).toHaveLength(1); // as it is now, not the stored copy as well
    // The held shot is named so on its card, and cannot be drawn from there either.
    expect(screen.getByTestId('frame-on-hold-SH2').textContent).toBe(t('rc3_storyboard_waiting_facts'));
    expect((screen.getByTestId('frame-redraw-SH2') as HTMLButtonElement).disabled).toBe(true);
    expect((screen.getByTestId('frame-redraw-SH1') as HTMLButtonElement).disabled).toBe(false);
    cleanup();
    show([storyboard({ status: 'review' })]);
    renderSection();
    expect(mockKeyframes.options).toMatchObject({ enabled: false });
    expect(screen.queryByTestId('keyframe-start')).toBeNull();
    cleanup();
    show([storyboard({ directionDigest: 'older' })]);
    renderSection();
    expect(mockKeyframes.options).toMatchObject({ enabled: false });
  });

  it('has the image model picker where keyframes can be drawn, and not on an out-of-date storyboard (#1200)', () => {
    mockConfig.value = { imageModels: { default: 'openai', seedream: true, openai: true, frameUsd: {} } };
    show([storyboard()]);
    renderSection();
    expect((screen.getByLabelText(t('rc3_image_model')) as HTMLSelectElement).value).toBe('openai');
    cleanup();
    show([storyboard({ directionDigest: 'older' })]);
    renderSection();
    expect(screen.queryByLabelText(t('rc3_image_model'))).toBeNull();
  });

  it.each([
    ['APPROVED_POSITIONS', 0],
    ['APPROVED_POSITIONS_FAULT', 0],
    [undefined, 1],
  ])('offers another model only where one can help: %s', (errorCode, offered) => {
    mockConfig.value = { imageModels: { default: 'openai', seedream: true, openai: true, frameUsd: {} } };
    show([storyboard()], [frame('SH1', 0, { status: 'failed', imageKey: null, imageUrl: null, error: 'x', errorCode } as never)]);
    renderSection();
    expect(screen.queryAllByTestId('rc3-switch-image-model')).toHaveLength(offered);
  });

  it('a held frame says so from its own record while the readiness is not known', () => {
    show([storyboard()], [frame('SH2', 1, { status: 'queued', waitingFor: 'facts', imageKey: null, imageUrl: null })]);
    renderSection();
    expect(screen.getByTestId('frame-on-hold-SH2')).toBeTruthy();
    expect((screen.getByTestId('frame-redraw-SH2') as HTMLButtonElement).disabled).toBe(true);
  });

  describe('a storyboard held before its text was written', () => {
    const heldBefore = (held: string[]) =>
      storyboard({ status: 'review', storyboard: null, checkErrors: ['FACT_PLACE_NOT_APPROVED'], factGate: { status: 'hold', held, tasks: [] } });

    it('writes the text for the ready shots only when the person asks, with the cost on the button', async () => {
      mockConfig.value = { storyboardUsd: 0.09 };
      mockSubmitStoryboard.mockResolvedValue({ success: true, jobId: 'j2' });
      show([heldBefore(['SH2'])]);
      renderSection();
      const button = screen.getByTestId('storyboard-partial-run');
      expect(button.textContent).toBe(interpolate(t('rc3_storyboard_partial_run'), { n: '1', cost: '$0.09' }));
      expect(mockSubmitStoryboard).not.toHaveBeenCalled();
      await act(async () => fireEvent.click(button));
      expect(mockSubmitStoryboard).toHaveBeenCalledWith({ continueWithHeld: true });
    });

    it('is not offered when every shot is held, or while the cost is not known', () => {
      mockConfig.value = { storyboardUsd: 0.09 };
      show([heldBefore(['SH1', 'SH2'])]);
      renderSection();
      expect(screen.queryByTestId('storyboard-partial')).toBeNull();
      cleanup();
      mockConfig.value = null;
      show([heldBefore(['SH2'])]);
      renderSection();
      expect(screen.queryByTestId('storyboard-partial')).toBeNull();
    });

    it('sends the person to the direction first when a camera choice is open there', () => {
      mockConfig.value = { storyboardUsd: 0.09 };
      show([heldBefore(['SH2'])]);
      const open = { ...direction, checkErrors: ['FACT:FACT_VIEWPOINT_MISSING'] } as Rc3Direction;
      render(
        <LanguageProvider>
          <StoryboardSection projectId="p1" run={run} direction={open} approver={null} />
        </LanguageProvider>
      );
      expect(screen.getByTestId('storyboard-partial-step4').textContent).toBe(t('rc3_storyboard_partial_step4'));
      expect(screen.queryByTestId('storyboard-partial-run')).toBeNull();
    });
  });

  it('Run submits a storyboard job and shows the proxy error', async () => {
    mockSubmitStoryboard.mockResolvedValue({ success: false, error: 'direction not approved' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_storyboard_run')));

    await waitFor(() => expect(screen.getByText('direction not approved')).toBeTruthy());
    expect(mockSubmitStoryboard).toHaveBeenCalledTimes(1);
    expect(mockSubmitStoryboard).toHaveBeenCalledWith(); // never with held shots unless the person chose it
  });

  it('shows issues with their repair owner and check errors, and no grid', () => {
    show([
      storyboard({
        status: 'review',
        issues: [{ code: 'ISSUE_CODE', path: 'frames[0]', message: 'ISSUE MSG', repair_owner: 'owner-x' }],
        checkErrors: ['FRAME_COVERAGE_OR_ORDER'],
      }),
    ]);
    renderSection();

    expect(screen.getByText('ISSUE MSG')).toBeTruthy();
    // The sentence leads; codes, paths and owners are folded under "Technical details".
    expect(screen.getByText(/ISSUE_CODE · frames\[0\] · owner-x/)).toBeTruthy();
    expect(document.body.textContent).toContain(t('rc3_storyboard_check_errors_plain').replace('{n}', '1'));
    expect(screen.getByText('FRAME_COVERAGE_OR_ORDER')).toBeTruthy();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
  });

  it('says which shot stopped a storyboard before its text was written, and why (demo 2026-12-19)', () => {
    const finding = (shot_id: string, code: string, level: 'error' | 'warning') => ({ shot_id, code, level });
    show([
      storyboard({
        status: 'review',
        storyboard: null,
        checkErrors: ['STEP45_DIRECTION_DOOR_STATE'],
        consistency: {
          before: [finding('S01_SH03', 'STEP45_DIRECTION_EMBRACE_APART', 'warning'), finding('S03_SH01', 'STEP45_DIRECTION_DOOR_STATE', 'error')],
          after: [],
        },
      }),
    ]);
    renderSection();
    const list = screen.getByTestId('storyboard-held-findings');
    expect(list.querySelectorAll('li')).toHaveLength(1);
    expect(list.textContent).toContain(t('rc3_storyboard_held_direction_door'));
    expect(list.textContent).toContain(t('rc3_shot_label').replace('{scene}', '3').replace('{shot}', '1'));
    expect(document.body.textContent).toContain(t('rc3_storyboard_held_before_text'));
    expect(document.body.textContent).not.toContain(t('rc3_storyboard_check_errors_plain').replace('{n}', '1'));
  });

  it('a ready storyboard with check errors draws no grid even though it has frames', () => {
    show([storyboard({ checkErrors: ['REFERENCE_LIMIT'] })]);
    renderSection();
    expect(screen.getByText('REFERENCE_LIMIT')).toBeTruthy();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
  });

  it('shows model, image settings with their sources, and the raw call', () => {
    show([
      storyboard({
        calls: [
          {
            stage: 'rc3_storyboard',
            s3Key: 'rc3/p/r/storyboard/s/05_storyboard.json',
            promptVersion: 'v1',
            usage: { inputTokens: 1, outputTokens: 2, totalTokens: 3 },
            latencyMs: 2500,
            status: 'ok',
          },
        ],
      }),
    ]);
    renderSection();

    expect(screen.getByText('gemini / m1')).toBeTruthy();
    expect(screen.getByText('STYLE TEXT')).toBeTruthy();
    expect(screen.getByText('16:9')).toBeTruthy();
    expect(screen.getByText(`(${t('rc3_storyboard_source_project')})`)).toBeTruthy();
    expect(screen.getByText('2.5s')).toBeTruthy();
  });

  it('renders no Video section when nested is false (#991 D5)', () => {
    show([storyboard()], [frame('SH1', 0)]);
    render(
      <LanguageProvider>
        <StoryboardSection projectId="p1" run={run} direction={direction} approver={null} nested={false} />
      </LanguageProvider>
    );
    expect(screen.queryByTestId('video-section-stub')).toBeNull();
  });

  it('renders the Video section under a ready storyboard with its frames, and not otherwise', () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    expect(screen.getByTestId('video-section-stub').textContent).toBe('sb-12345678:2');

    cleanup();
    show([storyboard({ status: 'failed', storyboard: null, storyboardDigest: null })]);
    renderSection();
    expect(screen.queryByTestId('video-section-stub')).toBeNull();
  });

  it("Phase B review M-4: a storyboard or frame CC-3 refused in the worker reads in the page's words", () => {
    show([storyboard({ status: 'failed', storyboard: null, errorCode: 'step3_changed',
                       error: { stage: null, message: 'raw english refusal' } })]);
    renderSection();
    expect(document.body.textContent).toContain(translate('rc3_job_refused_step3_changed', 'ko'));
    expect(screen.queryByText(/raw english refusal/)).toBeNull();
  });

  it("Phase B review M-4: a refused frame reads in the page's words; another failure keeps its own text", () => {
    show([storyboard()], [frame('SH1', 0, { status: 'failed', imageKey: null, imageUrl: null, error: 'raw english refusal',
                                            errorCode: 'step3_changed' }),
                          frame('SH2', 1, { status: 'failed', imageKey: null, imageUrl: null, error: 'IMAGE FAILED',
                                            errorCode: null })]);
    renderSection();
    expect(screen.getByTestId('frame-SH1').textContent).toContain(translate('rc3_job_refused_step3_changed', 'ko'));
    expect(screen.getByTestId('frame-SH1').textContent).not.toContain('raw english refusal');
    expect(screen.getByTestId('frame-SH2').textContent).toContain('IMAGE FAILED');
  });

  it('says a frame was not drawn because the picture before it tells another story', () => {
    show([storyboard()], [frame('SH2', 1, { status: 'failed', imageKey: null, imageUrl: null, error: 'raw english stop',
                                            errorCode: 'previous_shot_wrong' })]);
    renderSection();
    expect(screen.getByTestId('frame-SH2').textContent).toContain(t('rc4_frame_previous_wrong'));
    expect(screen.getByTestId('frame-SH2').textContent).not.toContain('raw english stop');
  });

  it('says the words shown are the words sent, only where they are the approved ones', () => {
    show([storyboard({ frameWords: 'direction' })]);
    const { unmount } = renderSection();
    expect(screen.getByTestId('frame-SH1').textContent).toContain(t('rc4_frame_words_sent'));
    unmount();
    show([storyboard()]);
    renderSection();
    expect(document.body.textContent).not.toContain(t('rc4_frame_words_sent'));
  });

  it('a failed storyboard shows its error and no grid', () => {
    show([storyboard({ status: 'failed', storyboard: null, error: { stage: 'rc3_storyboard', message: 'schema broke' } })]);
    renderSection();
    expect(screen.getByText(/schema broke/)).toBeTruthy();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
  });

  it('shows the text card thumbnail and the no-room note on a frame (#1037 D10)', () => {
    show(
      [storyboard()],
      [
        frame('SH1', 0, {
          sceneText: { I_NOTE: 'words on note' },
          sceneTextRefs: [{ itemId: 'I_NOTE', text: 'words on note', imageRef: 'https://cdn/card.png' }],
        }),
        frame('SH2', 1, { sceneTextNoRoom: true }),
      ]
    );
    renderSection();

    const card = screen.getByTestId('frame-scene-text-SH1');
    expect(card.querySelector('img')?.getAttribute('src')).toBe('https://cdn/card.png');
    expect(card.textContent).toContain('words on note');
    expect(screen.queryByTestId('frame-scene-text-no-room-SH1')).toBeNull();
    expect(screen.getByTestId('frame-scene-text-no-room-SH2').textContent).toBe(t('rc3_scene_text_no_room'));
    expect(screen.queryByTestId('frame-scene-text-SH2')).toBeNull();
  });

  it('a keyframe held by the fact check says so in plain words and lists what it waits for (review M6)', () => {
    const factGate = { status: 'hold', tasks: [{ step: 'step3', code: 'FACT_VIEW_MISSING', level: 'hold', subject: 'room_hall',
      name: 'the corridor', message: 'SH2 sees room_hall from about (1.0, 2.0) m', shots: ['SH2'] }] };
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1, { status: 'failed', imageKey: null, imageUrl: null,
      error: 'FACT_GATE_HOLD: FACT_VIEW_MISSING. Step 3: SH2 sees room_hall', factGate } as never)]);
    renderSection();
    const card = screen.getByTestId('frame-SH2');
    expect(card.textContent).toContain(t('rc3_fact_frame_held'));
    expect(card.textContent).toContain(t('rc3_fact_view_missing'));
    expect(card.textContent).toContain('the corridor');
    const surface = Array.from(card.querySelectorAll('*')).filter((n) => !n.closest('details')).map((n) => n.childNodes)
      .flatMap((nodes) => Array.from(nodes)).filter((n) => n.nodeType === 3).map((n) => n.textContent).join(' ');
    expect(surface).not.toContain('FACT_');
    expect(surface).not.toContain('room_hall');
  });

  it('a frame held for its own storyboard text offers the rewrite; one held for Step 3 does not (Slice 4)', () => {
    mockConfig.value = { renderContract: true };
    const held = (code: string, step: string) => ({ status: 'hold', tasks: [{ step, code, level: 'hold', subject: 'SH2',
      message: 'm', shots: ['SH2'] }] });
    show([storyboard({ providerProfile: { reference_limit: 3 } as never })], [frame('SH1', 0, { status: 'failed', imageKey: null, imageUrl: null, error: 'FACT_GATE_HOLD',
      factGate: held('FACT_VIEW_MISSING', 'step3') } as never), frame('SH2', 1, { status: 'failed', imageKey: null,
      imageUrl: null, error: 'FACT_GATE_HOLD', factGate: held('FACT_FIRST_MOMENT', 'step5') } as never)]);
    renderSection();
    expect(screen.queryByTestId('frame-recompile-held-SH1')).toBeNull();
    fireEvent.click(screen.getByTestId('frame-recompile-held-SH2'));
    expect(mockEditRecompile).toHaveBeenCalledWith('SH2');
  });

  it('says how many storyboard sentences the facts-first request left out, the sentences in the fold (Slice 4)', () => {
    const renderContract = { validation: { removed: [{ code: 'RC_PROSE_NOT_IN_VIEW', sentence: 'The shelf is in the '
      + 'background.', fact: 'the shoe shelf is not in this camera\'s view' }] } };
    show([storyboard()], [frame('SH1', 0, { renderContract } as never), frame('SH2', 1)]);
    renderSection();
    const line = screen.getByTestId('frame-contract-removed-SH1');
    expect(line.textContent).toContain(t('rc3_contract_removed_line').replace('{n}', '1'));
    expect(line.querySelector('details')?.textContent).toContain('The shelf is in the background.');
    expect(screen.queryByTestId('frame-contract-removed-SH2')).toBeNull();
  });

  it('says a failed drawing in plain words, never the server\'s own line', () => {
    show([storyboard()], [frame('SH1', 0, { status: 'failed',
      error: 'RuntimeError: Quota exceeded. Please check your API usage. (prompt length 844)' })]);
    renderSection();
    const card = screen.getByTestId('frame-SH1');
    expect(card.textContent).not.toContain('RuntimeError');
    expect(card.textContent?.split(translate('error_provider_quota', 'ko'))).toHaveLength(2); // once
  });

  it('renders each shot with image, beat text, start state, instruction, sheets and missing sheets', () => {
    show([storyboard()], [frame('SH1', 0, { missing: ['P7', 'L9'] }), frame('SH2', 1, { status: 'failed', imageKey: null, imageUrl: null, error: 'IMAGE FAILED' })]);
    renderSection();

    const card = screen.getByTestId('frame-SH1');
    expect(card.textContent).toContain('SH1');
    expect(card.textContent).toContain('FIRST BEAT TEXT');
    expect(card.textContent).toContain('START ONE');
    expect(card.textContent).toContain('INSTRUCTION ONE');
    expect(card.textContent).toContain('Narin');
    expect(card.textContent).toContain('CHAR:P1');
    expect(card.textContent).toContain('P7');
    expect(card.textContent).toContain('L9');
    expect(card.textContent).toContain(t('rc3_storyboard_frame_no_sheet').replace('{id}', 'P7'));
    // frame image + sheet thumbnail
    expect(card.querySelectorAll('img')).toHaveLength(2);

    const failed = screen.getByTestId('frame-SH2');
    expect(failed.textContent).toContain('IMAGE FAILED');
    expect(failed.textContent).toContain(t('rc3_storyboard_frame_no_sheets'));
    expect(failed.querySelectorAll('img')).toHaveLength(0);
  });

  it('shows the earlier images of a frame that has them, and nothing for one that has none (#1019 R1)', () => {
    const earlier = [
      { imageKey: 'old', imageUrl: 'https://cdn/old.png', drawnAt: '2026-11-01T00:00:00Z', prompt: 'START ONE\n\nINSTRUCTION ONE' },
    ];
    show([storyboard()], [frame('SH1', 0, { history: earlier }), frame('SH2', 1)]);
    renderSection();

    expect(screen.getByTestId('frame-history-SH1')).toBeTruthy();
    expect(screen.queryByTestId('frame-history-SH2')).toBeNull();
  });

  it('Use this image calls restore with the entry and the current image key (#1019 R4)', () => {
    const earlier = [
      { imageKey: 'old', imageUrl: 'https://cdn/old.png', drawnAt: '2026-11-01T00:00:00Z', prompt: 'START ONE\n\nINSTRUCTION ONE' },
    ];
    show([storyboard()], [frame('SH1', 0, { history: earlier })]);
    renderSection();

    fireEvent.click(screen.getByTestId('frame-use-SH1-old'));
    expect(mockRestore).toHaveBeenCalledWith('SH1', 'old', 'key-SH1');
  });

  it('Redraw submits a frame job for that shot and is disabled while queued or drawing', async () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1, { status: 'drawing', imageKey: null, imageUrl: null })]);
    renderSection();

    const redrawOf = (shotId: string) =>
      screen.getByTestId(`frame-${shotId}`).querySelector('button') as HTMLButtonElement;
    expect(redrawOf('SH2').disabled).toBe(true);
    expect(redrawOf('SH1').disabled).toBe(false);

    fireEvent.click(redrawOf('SH1'));
    await waitFor(() => expect(mockSubmitFrame).toHaveBeenCalledWith('SH1'));
  });

  it('Redraw from here redraws the later shots of the scene in order (rc3-redraws-run-out-of-order)', async () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    const following = screen.getByTestId('frame-redraw-following-SH1');
    expect(following.textContent).toContain(interpolate(t('rc3_storyboard_redraw_following'), { last: 'SH2' }));
    expect(screen.queryByTestId('frame-redraw-following-SH2')).toBeNull(); // the last shot of its scene
    fireEvent.click(following);
    await waitFor(() => expect(mockSubmitFrame).toHaveBeenCalledWith('SH1', { redrawFollowing: true }));
  });

  it('a redraw button says how many pictures it draws and their cost, and counts only shots that will be drawn', () => {
    mockConfig.value = { sequentialKeyframes: true, neighbourRedraw: false, frameUsd: 0.17 };
    const cost = (n: number) =>
      interpolate(t('rc3_storyboard_redraw_cost'), { n, cost: formatSpendLabel(0.17 * n, t('credit_unit')) });
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    const { unmount } = renderSection();
    expect(screen.getByTestId('frame-redraw-SH1').textContent).toContain(cost(1));
    expect(screen.getByTestId('frame-redraw-following-SH1').textContent).toContain(cost(2));
    unmount();
    // Nobody started SH2 and it has no picture: the server does not draw it, so the button does not offer it.
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();
    expect(screen.queryByTestId('frame-redraw-following-SH1')).toBeNull();
    expect(screen.getByTestId('frame-SH2').textContent).toContain(t('rc3_storyboard_frame_not_started'));
    expect(screen.getByTestId('frame-SH2').textContent).not.toContain(t('rc3_storyboard_frame_status_queued'));
  });

  it('a shot whose drawing job is gone can be drawn again, and locks neither itself nor its neighbour', () => {
    mockConfig.value = { sequentialKeyframes: false, neighbourRedraw: true, frameUsd: 0.17 };
    const redraw = (shotId: string) => screen.getByTestId(`frame-redraw-${shotId}`) as HTMLButtonElement;
    const shown = [frame('SH1', 0, { status: 'drawing', jobId: 'dead' }), frame('SH2', 1)];
    const readiness = (lostJobId?: string) => ({
      storyboardDigest: 'sd1', estimateUsd: 0, autoRedrawsUsd: 0, counts: { ready: 0, held: 0, drawn: 2, drawing: 0 },
      shots: [{ shotId: 'SH1', order: 0, state: 'drawn', reasons: [], lostJobId }, { shotId: 'SH2', order: 1, state: 'drawn', reasons: [] }],
    });
    for (const [lostJobId, locked] of [[undefined, true], ['an-earlier-job', true], ['dead', false]] as const) {
      mockKeyframes.readiness = readiness(lostJobId);
      show([storyboard()], shown);
      renderSection();
      expect([redraw('SH1').disabled, redraw('SH2').disabled]).toEqual([locked, locked]);
      expect(screen.getByTestId('frame-SH1').textContent?.includes(t('rc3_storyboard_frame_lost'))).toBe(!locked);
      cleanup();
    }
  });

  it('offers redraw-in-order only where the server draws frames in order (R-1)', () => {
    mockConfig.value = { sequentialKeyframes: false, neighbourRedraw: false };
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    expect(screen.queryByTestId('frame-redraw-following-SH1')).toBeNull();
    expect(screen.getByTestId('frame-redraw-SH1')).toBeTruthy();
  });

  it('holds a redraw while a scene neighbour is being drawn, and names it (R-2)', async () => {
    mockConfig.value = { sequentialKeyframes: false, neighbourRedraw: true };
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1, { status: 'queued', jobId: 'j2' })]);
    renderSection();
    const redraw = screen.getByTestId('frame-redraw-SH1') as HTMLButtonElement;
    expect(redraw.disabled).toBe(true);
    expect(screen.getByTestId('frame-held-SH1').textContent).toBe(
      interpolate(t('rc3_storyboard_redraw_waits_for_neighbour'), { shots: shotLabel(t, 'SH2') })
    );
    expect(screen.queryByTestId('frame-held-SH2')).toBeNull(); // its own neighbour is done
    fireEvent.click(redraw);
    expect(mockSubmitFrame).not.toHaveBeenCalled();
  });

  it('never holds a first draw, or a redraw without the setting (R-2)', () => {
    mockConfig.value = { neighbourRedraw: false };
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1, { status: 'drawing' })]);
    renderSection();
    expect((screen.getByTestId('frame-redraw-SH1') as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByTestId('frame-held-SH1')).toBeNull();
    cleanup();

    mockConfig.value = { neighbourRedraw: true };
    show([storyboard()], [frame('SH1', 0, { status: 'failed', imageKey: null, imageUrl: null }), frame('SH2', 1, { status: 'drawing' })]);
    renderSection();
    expect(screen.queryByTestId('frame-held-SH1')).toBeNull();
    expect((screen.getByTestId('frame-redraw-SH1') as HTMLButtonElement).disabled).toBe(false);
  });

  it('shows the frame submit refusal', async () => {
    mockSubmitFrame.mockResolvedValue({ success: false, error: 'already being drawn' });
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();

    fireEvent.click(screen.getByTestId('frame-SH1').querySelector('button') as HTMLButtonElement);

    await waitFor(() => expect(screen.getByText(/already being drawn/)).toBeTruthy());
  });

  it('shows a spend refusal in the top line with its shot, and clears it on the next redraw', async () => {
    mockSubmitFrame.mockResolvedValueOnce({ success: false, error: 'Not enough balance: -$0.87 left. This step needs $0.17.' });
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    const redrawOf = (shotId: string) =>
      screen.getByTestId(`frame-${shotId}`).querySelector('button') as HTMLButtonElement;

    fireEvent.click(redrawOf('SH2'));
    await waitFor(() => expect(screen.getByText('SH2: Not enough balance: -$0.87 left. This step needs $0.17.')).toBeTruthy());
    expect(within(screen.getByTestId('frame-SH2')).queryByText(/Not enough balance/)).toBeNull();

    fireEvent.click(redrawOf('SH2'));
    await waitFor(() => expect(screen.queryByText(/Not enough balance/)).toBeNull());
  });

  it('Approve writes image key and storyboard digest with the session user, only on a done frame', async () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1, { status: 'drawing', imageKey: null, imageUrl: null })]);
    renderSection();

    expect(screen.getAllByText(t('rc3_storyboard_frame_approve'))).toHaveLength(1);
    fireEvent.click(screen.getByText(t('rc3_storyboard_frame_approve')));

    await waitFor(() => expect(mockMarkFrameApproved).toHaveBeenCalledTimes(1));
    expect(mockMarkFrameApproved).toHaveBeenCalledWith(
      'p1', 'run-1', 'dir-1', 'sb-12345678', 'SH1', 'key-SH1', 'sd1', { id: 'u1', name: 'PD Kim' }
    );
  });

  describe('auto-start of the video plan (#1023)', () => {
    const renderWithCap = (cap: number | null) =>
      render(
        <LanguageProvider>
          <StoryboardSection
            projectId="p1"
            run={{ ...run, lastBudgetUsd: cap } as Rc3Run}
            direction={direction}
            approver={{ id: 'u1', name: 'PD Kim' }}
          />
        </LanguageProvider>
      );
    const approved = (shotId: string) => frame(shotId, shotId === 'SH1' ? 0 : 1, { approval: approvalFor(`key-${shotId}`) });

    it('the completing frame keeps the plain label, approves, and sends no plan request (handoff 4.9)', async () => {
      show([storyboard()], [approved('SH1'), frame('SH2', 1)]);
      renderWithCap(7.5);

      expect(screen.queryByText(interpolate(t('rc3_approve_and_build_plan'), { cap: '7.5' }))).toBeNull();
      fireEvent.click(screen.getByText(t('rc3_storyboard_frame_approve')));

      await waitFor(() => expect(mockMarkFrameApproved).toHaveBeenCalledTimes(1));
      expect(fetchMock).not.toHaveBeenCalled();
      expect(mockSubmitFrame).not.toHaveBeenCalled();
    });

    it('a frame that does not complete the storyboard starts nothing either', async () => {
      show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
      renderWithCap(7.5);
      fireEvent.click(screen.getAllByText(t('rc3_storyboard_frame_approve'))[0]);
      await waitFor(() => expect(mockMarkFrameApproved).toHaveBeenCalledTimes(1));
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('starts nothing when the approval is not saved', async () => {
      mockMarkFrameApproved.mockRejectedValue(new Error('denied'));
      vi.spyOn(console, 'error').mockImplementation(() => {});
      show([storyboard()], [approved('SH1'), frame('SH2', 1)]);
      renderWithCap(7.5);
      fireEvent.click(screen.getByText(t('rc3_storyboard_frame_approve')));
      await screen.findByText(t('rc3_storyboard_approve_failed'));
      expect(fetchMock).not.toHaveBeenCalled();
    });

    it('says who approved the direction when the storyboard was auto-started', () => {
      show([storyboard({ autoStart: { trigger: 'direction_approval', approvedBy: { id: 'u2', name: 'PD Lee' }, approvedAt: null } })], []);
      renderWithCap(null);
      expect(screen.getByText(interpolate(t('rc3_auto_started_by'), { name: 'PD Lee' }))).toBeTruthy();
    });
  });

  it('hides Approve once approved, brings it back after a redraw, and shows storyboard approved when all are', () => {
    show(
      [storyboard()],
      [frame('SH1', 0, { approval: approvalFor('key-SH1') }), frame('SH2', 1, { approval: approvalFor('key-SH2') })]
    );
    renderSection();

    expect(screen.queryByText(t('rc3_storyboard_frame_approve'))).toBeNull();
    expect(screen.getAllByText(/PD Kim/)).toHaveLength(2);
    expect(screen.getByText(t('rc3_storyboard_approved'))).toBeTruthy();

    // SH1 is redrawn: new image key, the old approval no longer counts.
    emitFramesNow([
      frame('SH1', 0, { imageKey: 'key-SH1-new', approval: approvalFor('key-SH1') }),
      frame('SH2', 1, { approval: approvalFor('key-SH2') }),
    ]);

    expect(screen.getAllByText(t('rc3_storyboard_frame_approve'))).toHaveLength(1);
    expect(screen.queryByText(t('rc3_storyboard_approved'))).toBeNull();
  });

  it('a frame approved on an older sheet image is not approved in the grid either, and opens first', () => {
    const drawnFrom = [{ assetId: 'CHAR:P1', imageRef: 'https://cdn/p1.png' }];
    mockLiveSources.value = {
      'CHAR:P1': { sheetType: 'prop', docId: 'd1', name: 'Narin', imageRef: 'https://cdn/p1-redrawn.png' },
    };
    show(
      [storyboard()],
      [
        frame('SH1', 0, { inputReferences: drawnFrom, approval: approvalFor('key-SH1') } as Partial<Rc3Frame>),
        frame('SH2', 1, { inputReferences: [], approval: approvalFor('key-SH2') } as Partial<Rc3Frame>),
      ]
    );
    renderSection();

    const one = screen.getByTestId('frame-SH1');
    expect(within(one).getByText(t('rc3_storyboard_edit_approved_earlier'))).toBeTruthy();
    // The grid badge and the counts agree with the card: SH1 needs review, SH2 is approved.
    const grid = screen.getByRole('navigation', { name: t('rc3_storyboard_frames') });
    expect(within(grid).getByRole('button', { name: `${shotLabel(t, 'SH1')}, ${t('rc3_storyboard_state_review')}` })).toBeTruthy();
    expect(within(grid).getByRole('button', { name: `${shotLabel(t, 'SH2')}, ${t('rc3_storyboard_state_approved')}` })).toBeTruthy();
    expect(screen.getByText(interpolate(t('rc3_storyboard_count_review'), { n: '1' }))).toBeTruthy();
    expect(screen.getByText(interpolate(t('rc3_storyboard_count_approved'), { n: '1' }))).toBeTruthy();
    // The frame that needs the PD is the one open.
    expect(one.className).not.toContain('hidden');
    expect(screen.getByTestId('frame-SH2').className).toContain('hidden');
  });

  it('labels a storyboard made on an older direction and hides draw, approve and the video section (#996 D7)', () => {
    show(
      [storyboard({ directionDigest: 'before-edit' })],
      [frame('SH1', 0, { approval: approvalFor('key-SH1') }), frame('SH2', 1)]
    );
    renderSection();

    expect(screen.getByText(t('rc3_direction_edit_storyboard_stale'))).toBeTruthy();
    expect(screen.getByText(t('rc3_direction_edit_storyboard_stale_note'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_storyboard_redraw'))).toBeNull();
    expect(screen.queryByText(t('rc3_storyboard_frame_approve'))).toBeNull();
    expect(screen.queryByTestId('video-section-stub')).toBeNull();
    expect(screen.queryByText(t('rc3_storyboard_approved'))).toBeNull();
    // The frames themselves stay readable.
    expect(screen.getByTestId('frame-SH1')).toBeTruthy();
  });

  it('a storyboard that pins the current direction digest has no stale label', () => {
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();
    expect(screen.queryByText(t('rc3_direction_edit_storyboard_stale'))).toBeNull();
    expect(screen.getAllByText(t('rc3_storyboard_redraw')).length).toBeGreaterThan(0);
  });

  it('does not offer Approve without a session user', () => {
    show([storyboard()], [frame('SH1', 0)]);
    renderSection(null);
    expect(screen.queryByText(t('rc3_storyboard_frame_approve'))).toBeNull();
  });

  it('disables Run and offers Cancel while a storyboard is running', () => {
    show([storyboard({ status: 'running', storyboard: null })]);
    renderSection();

    expect((screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText(t('rc3_storyboard_cancel')));
    expect(mockCancelStoryboard).toHaveBeenCalledWith('sb-12345678');
  });
});

describe('StoryboardSection frame editing (#997)', () => {
  const editable = (extra: Partial<Rc3Storyboard> = {}) =>
    storyboard({ providerProfile: { reference_limit: 3 }, ...extra });
  const editButtonOf = (shotId: string) =>
    within(screen.getByTestId(`frame-${shotId}`)).queryByText(t('rc3_storyboard_edit_button'));

  it('offers Edit on each frame of an editable storyboard and hides it otherwise', () => {
    show([editable()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    expect(editButtonOf('SH1')).toBeTruthy();
    expect(editButtonOf('SH2')).toBeTruthy();

    cleanup();
    // No provider profile: the backend would refuse, so the page offers nothing.
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();
    expect(editButtonOf('SH1')).toBeNull();

    cleanup();
    show([editable({ directionDigest: 'before-edit' })], [frame('SH1', 0)]);
    renderSection();
    expect(editButtonOf('SH1')).toBeNull();

    cleanup();
    show([editable({ checkErrors: ['REFERENCE_LIMIT'] })], [frame('SH1', 0)]);
    renderSection();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
  });

  it('hides Edit while a video plan is running (D7)', () => {
    mockSubscribePlans.mockImplementation(
      (_p: string, _r: string, _d: string, _s: string, cb: (plans: unknown[]) => void) => {
        cb([{ id: 'plan', status: 'running' }]);
        return () => {};
      }
    );
    show([editable()], [frame('SH1', 0)]);
    renderSection();
    expect(editButtonOf('SH1')).toBeNull();
  });

  it('save sends only the changed field with the reason; the editor has no shot id or sheet inputs', async () => {
    show([editable()], [frame('SH1', 0)]);
    renderSection();

    fireEvent.click(editButtonOf('SH1') as HTMLElement);
    expect(screen.getAllByRole('textbox')).toHaveLength(3); // two texts + reason
    fireEvent.change(screen.getByLabelText(t('rc3_storyboard_frame_start_state')), { target: { value: 'NEW START' } });
    fireEvent.change(screen.getByLabelText(t('rc3_storyboard_edit_reason')), { target: { value: 'typo' } });
    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_save')));

    await waitFor(() => expect(mockEditSave).toHaveBeenCalledTimes(1));
    expect(mockEditSave).toHaveBeenCalledWith('SH1', { start_state: 'NEW START' }, 'typo');
    await waitFor(() => expect(screen.queryByText(t('rc3_storyboard_edit_save'))).toBeNull());
  });

  it("shows what happens during the shot and saves only the part that was changed, where the card has the Direction's words", async () => {
    const shots = (direction.direction as { shots: object[] }).shots;
    const moving = { ...direction, direction: { shots: [{ ...shots[0], exit_state: 'SHE SITS', camera_movement: 'STILL',
      acting: [{ actor_ref: 'P1', beat_id: 'B1', instruction: 'GRIPS' }, { actor_ref: 'P1', beat_id: 'B1', instruction: 'LOOKS' }] }, shots[1]] } } as unknown as Rc3Direction;
    show([editable({ frameWords: 'direction' })], [frame('SH1', 0), frame('SH2', 1)]);
    render(
      <LanguageProvider>
        <StoryboardSection projectId="p1" run={run} direction={moving} approver={{ id: 'u1', name: 'PD Kim' }} />
      </LanguageProvider>
    );
    expect(screen.getByTestId('movement-SH1').textContent).toContain('GRIPS');
    expect(screen.queryByTestId('movement-SH2')).toBeNull();
    fireEvent.click(editButtonOf('SH1') as HTMLElement);
    fireEvent.change(screen.getByLabelText(new RegExp(`^${t('rc4_frame_movement_acting')} 1`)), { target: { value: 'REACHES' } });
    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_save')));
    await waitFor(() => expect(mockEditSave).toHaveBeenCalledWith('SH1', { acting: ['REACHES', 'LOOKS'] }, undefined));
  });

  it('shows the check codes under the frame and the conflict notice', () => {
    mockEditErrors.codes = ['empty_text', 'SOME_CHECK_CODE'];
    mockEditErrors.shotId = 'SH1';
    mockEditErrors.conflict = true;
    show([editable()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    const card = screen.getByTestId('frame-SH1');
    expect(within(card).getByText(t('rc3_storyboard_edit_error_empty_text'))).toBeTruthy();
    expect(within(card).getByText('SOME_CHECK_CODE')).toBeTruthy();
    expect(within(screen.getByTestId('frame-SH2')).queryByRole('alert')).toBeNull();
    expect(screen.getByText(t('rc3_storyboard_edit_conflict'))).toBeTruthy();
  });

  it('says a refused rewrite or keep in plain words, never as a code (Slice 4)', () => {
    mockEditErrors.codes = ['recompile_needed', 'recompile_off', 'recompile_unavailable'];
    mockEditErrors.shotId = 'SH1';
    show([editable()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    const card = screen.getByTestId('frame-SH1');
    for (const code of ['recompile_needed', 'recompile_off', 'recompile_unavailable'] as const) {
      expect(within(card).getByText(t(`rc3_storyboard_edit_error_${code}`))).toBeTruthy();
      expect(within(card).queryByText(code)).toBeNull();
    }
  });

  it('shows the edited badge, original and reset only for a frame that differs from the model copy', () => {
    show(
      [
        editable({
          edited: true,
          modelStoryboard: {
            frames: [
              { shot_id: 'SH1', asset_ids: ['CHAR:P1'], start_state: 'ORIGINAL START', visual_instruction: 'INSTRUCTION ONE' },
              { shot_id: 'SH2', asset_ids: [], start_state: 'START TWO', visual_instruction: 'INSTRUCTION TWO' },
            ],
          },
        }),
      ],
      [frame('SH1', 0), frame('SH2', 1)]
    );
    renderSection();

    const one = screen.getByTestId('frame-SH1');
    expect(within(one).getByText(t('rc3_storyboard_edit_badge'))).toBeTruthy();
    expect(within(one).getByText(t('rc3_storyboard_edit_original'))).toBeTruthy();
    expect(within(one).getByText(/ORIGINAL START/)).toBeTruthy();
    fireEvent.click(within(one).getByText(t('rc3_storyboard_edit_reset_frame')));
    expect(mockEditReset).toHaveBeenCalledWith('SH1');

    const two = screen.getByTestId('frame-SH2');
    expect(within(two).queryByText(t('rc3_storyboard_edit_badge'))).toBeNull();
    expect(within(two).queryByText(t('rc3_storyboard_edit_original'))).toBeNull();
    expect(within(two).queryByText(t('rc3_storyboard_edit_reset_frame'))).toBeNull();
  });

  it('Reset whole storyboard needs a confirm, and the edit log is shown newest first', () => {
    show(
      [
        editable({
          edited: true,
          edits: [
            { kind: 'edit', shotId: 'SH1', field: 'start_state', before: 'a', after: 'b', reason: 'first', baseDigest: 'x', newDigest: 'y', by: { id: 'u1', name: 'PD Kim' }, at: null },
            { kind: 'reset_shot', shotId: 'SH2', field: null, before: null, after: null, reason: null, baseDigest: 'y', newDigest: 'z', by: { id: 'u1', name: 'PD Lee' }, at: null },
          ],
        }),
      ],
      [frame('SH1', 0)]
    );
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_reset_all')));
    expect(mockEditReset).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_reset_all_yes')));
    expect(mockEditReset).toHaveBeenCalledWith();

    const items = screen.getByText(t('rc3_storyboard_edit_log')).parentElement?.querySelectorAll('li') ?? [];
    expect(items).toHaveLength(2);
    expect(items[0].textContent).toContain('PD Lee');
    expect(items[1].textContent).toContain('first');
  });

  it('a done frame drawn from older text hides Approve and keeps Redraw', () => {
    show([editable()], [frame('SH1', 0, { prompt: 'OLD START\n\nINSTRUCTION ONE' }), frame('SH2', 1)]);
    renderSection();

    const one = screen.getByTestId('frame-SH1');
    expect(within(one).getByText(t('rc3_storyboard_edit_older_text'))).toBeTruthy();
    expect(within(one).queryByText(t('rc3_storyboard_frame_approve'))).toBeNull();
    expect(within(one).getByText(t('rc3_storyboard_redraw'))).toBeTruthy();
    const two = screen.getByTestId('frame-SH2');
    expect(within(two).getByText(t('rc3_storyboard_frame_approve'))).toBeTruthy();
    expect(within(two).queryByText(t('rc3_storyboard_edit_older_text'))).toBeNull();
  });

  describe('which image is approved (#1104)', () => {
    const hist = (key: string, at: string) => ({ imageKey: key, imageUrl: `https://cdn/${key}.png`, drawnAt: at, prompt: 'START ONE\n\nINSTRUCTION ONE' });
    const fill = (template: string, v: Record<string, string | number>) =>
      Object.entries(v).reduce((acc, [k, x]) => acc.replace(`{${k}}`, String(x)), template);

    it('R12: a frame redrawn after approval names both images and marks the approved row, muted', () => {
      show(
        [editable()],
        [
          frame('SH1', 0, {
            imageKey: 'k3',
            drawnAt: '2026-01-03T00:00:00Z',
            history: [hist('k2', '2026-01-02T00:00:00Z'), hist('k1', '2026-01-01T00:00:00Z')],
            approval: approvalFor('k2'),
          } as Partial<Rc3Frame>),
          frame('SH2', 1),
        ]
      );
      renderSection();

      const one = screen.getByTestId('frame-SH1');
      const box = within(one).getByTestId('frame-approved-earlier-SH1');
      expect(box.textContent).toContain(fill(t('rc3_image_tag'), { n: 2 }));
      expect(box.textContent).toContain(fill(t('rc3_image_tag'), { n: 3 }));
      expect(box.textContent).toContain(t('rc3_image_approve_to_use'));
      expect(within(one).queryByText(t('rc3_storyboard_edit_approved_earlier'))).toBeNull();
      const mark = within(one).getByTestId('frame-approved-SH1-k2');
      expect(mark.textContent).toBe(t('rc3_frame_history_approved'));
      expect(mark.className).toContain('text-ink-subtle');
      expect(within(one).queryByTestId('frame-approved-SH1-k1')).toBeNull();
    });

    it('R13: the same image under older text shows the muted approved line and the older-text sentence', () => {
      show(
        [editable()],
        [
          frame('SH1', 0, {
            drawnAt: '2026-01-01T00:00:00Z',
            prompt: 'OLD START\n\nINSTRUCTION ONE',
            approval: approvalFor('key-SH1'),
          } as Partial<Rc3Frame>),
          frame('SH2', 1),
        ]
      );
      renderSection();

      const one = screen.getByTestId('frame-SH1');
      expect(within(one).getByTestId('frame-approved-muted-SH1').textContent).toContain(fill(t('rc3_image_tag'), { n: 1 }));
      expect(within(one).getByText(t('rc3_storyboard_edit_older_text'))).toBeTruthy();
      expect(within(one).queryByTestId('frame-approved-earlier-SH1')).toBeNull();
    });
  });

  it('shows "approved an earlier version" when the approval no longer counts, and keeps the other frame approved', () => {
    show(
      [editable()],
      [
        frame('SH1', 0, { prompt: 'OLD START\n\nINSTRUCTION ONE', approval: approvalFor('key-SH1') }),
        frame('SH2', 1, { approval: approvalFor('key-SH2') }),
      ]
    );
    renderSection();

    expect(within(screen.getByTestId('frame-SH1')).getByText(t('rc3_storyboard_edit_approved_earlier'))).toBeTruthy();
    const two = screen.getByTestId('frame-SH2');
    expect(within(two).queryByText(t('rc3_storyboard_edit_approved_earlier'))).toBeNull();
    expect(within(two).getByText(/PD Kim/)).toBeTruthy();
    expect(screen.queryByText(t('rc3_storyboard_approved'))).toBeNull();
  });
});

function emitFramesNow(frames: Rc3Frame[]) {
  if (!emitFrames) throw new Error('frames not subscribed');
  const push = emitFrames;
  // Wrapped in act through RTL's own flush: fireEvent-free state update.
  return act(() => push(frames));
}

/* eslint-disable mithril/no-raw-hangul -- Korean fixtures standing in for PD input and model output, not UI copy */
describe('StoryboardSection: language (#1010 D5, D8, D9)', () => {
  const editable = (extra: Partial<Rc3Storyboard> = {}) =>
    storyboard({ providerProfile: { reference_limit: 3 }, ...extra });
  const fetchMock = vi.fn();

  const readings: Record<string, string> = {
    'START ONE': '읽기 시작 하나',
    'INSTRUCTION ONE': '읽기 지시 하나',
  };

  beforeEach(() => {
    fetchMock.mockReset().mockImplementation(async (_url: string, init: { body: string }) => {
      const { texts } = JSON.parse(init.body) as { texts: string[] };
      return {
        ok: true,
        json: async () => ({
          results: texts.map((text) => ({ text: readings[text] ?? text, cached: false, translated: text in readings })),
        }),
      };
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  const textOf = (id: string) => screen.getByTestId(id).textContent;

  it('in Korean the English start state and instruction read in Korean, with the English one click away', async () => {
    show([editable()], [frame('SH1', 0)]);
    renderSection();
    expect(textOf('start-state-SH1')).toBe('START ONE');

    act(() => FakeIntersectionObserver.fireAll());

    await waitFor(() => expect(textOf('start-state-SH1')).toBe('읽기 시작 하나'));
    expect(textOf('visual-instruction-SH1')).toBe('읽기 지시 하나');

    // "Show original" brings back the English that is sent.
    fireEvent.click(screen.getByTestId('rc3-show-original'));
    expect(textOf('start-state-SH1')).toBe('START ONE');
    expect(textOf('visual-instruction-SH1')).toBe('INSTRUCTION ONE');
  });

  it("the PD's own Korean (textSourceKo) is the reading and needs no translation call", async () => {
    show(
      [editable({ textSourceKo: { SH1: { start_state: '내가 쓴 시작' } } })],
      [frame('SH1', 0)]
    );
    renderSection();

    expect(textOf('start-state-SH1')).toBe('내가 쓴 시작');
    act(() => FakeIntersectionObserver.fireAll());
    await waitFor(() => expect(textOf('visual-instruction-SH1')).toBe('읽기 지시 하나'));
    const sent = fetchMock.mock.calls.flatMap((c) => JSON.parse(c[1].body).texts as string[]);
    expect(sent).not.toContain('START ONE');
  });

  it('the editor opens on the Korean the PD wrote when there is one, else on the stored text', () => {
    show(
      [editable({ textSourceKo: { SH1: { start_state: '내가 쓴 시작' } } })],
      [frame('SH1', 0)]
    );
    renderSection();

    fireEvent.click(within(screen.getByTestId('frame-SH1')).getByText(t('rc3_storyboard_edit_button')));

    const start = screen.getByLabelText(t('rc3_storyboard_frame_start_state')) as HTMLTextAreaElement;
    const instruction = screen.getByLabelText(t('rc3_storyboard_frame_instruction')) as HTMLTextAreaElement;
    expect(start.value).toBe('내가 쓴 시작');
    expect(instruction.value).toBe('INSTRUCTION ONE');
  });

  it('saving an unchanged Korean editor sends nothing; changing one field sends only that field', async () => {
    show([editable({ textSourceKo: { SH1: { start_state: '내가 쓴 시작' } } })], [frame('SH1', 0)]);
    renderSection();
    fireEvent.click(within(screen.getByTestId('frame-SH1')).getByText(t('rc3_storyboard_edit_button')));

    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_save')));
    expect(mockEditSave).not.toHaveBeenCalled();

    fireEvent.click(within(screen.getByTestId('frame-SH1')).getByText(t('rc3_storyboard_edit_button')));
    fireEvent.change(screen.getByLabelText(t('rc3_storyboard_frame_instruction')), { target: { value: '새 지시' } });
    fireEvent.click(screen.getByText(t('rc3_storyboard_edit_save')));
    await waitFor(() => expect(mockEditSave).toHaveBeenCalledWith('SH1', { visual_instruction: '새 지시' }, undefined));
  });

  it('shows the flagged badge on a frame whose drawn prompt had Korean, and nothing on old frames', () => {
    show(
      [editable()],
      [frame('SH1', 0, { providerTextCheck: { hangulShare: 0.87, flagged: true } }), frame('SH2', 1)]
    );
    renderSection();

    expect(screen.getByTestId('lang-flag-SH1').textContent).toBe(
      interpolate(t('rc3_language_flag'), { percent: '87' })
    );
    expect(screen.queryByTestId('lang-flag-SH2')).toBeNull();
  });

  it('a check that is not flagged shows no badge', () => {
    show([editable()], [frame('SH1', 0, { providerTextCheck: { hangulShare: 0.01, flagged: false } })]);
    renderSection();
    expect(screen.queryByTestId('lang-flag-SH1')).toBeNull();
  });

  it('an old storyboard with Korean already in its English fields shows it unchanged', () => {
    show(
      [
        storyboard({
          storyboard: {
            frames: [{ shot_id: 'SH1', asset_ids: [], start_state: '병실에 기사가 서 있다', visual_instruction: '클로즈업' }],
          },
        }),
      ],
      [frame('SH1', 0)]
    );
    renderSection();
    expect(textOf('start-state-SH1')).toBe('병실에 기사가 서 있다');
    expect(textOf('visual-instruction-SH1')).toBe('클로즈업');
  });

  it('in English the stored text shows even when a Korean reading copy exists, with no toggle', async () => {
    localStorage.setItem('language_override', 'en');
    try {
      show([editable({ textSourceKo: { SH1: { start_state: '내가 쓴 시작' } } })], [frame('SH1', 0)]);
      renderSection();

      await waitFor(() => expect(screen.queryByTestId('rc3-show-original')).toBeNull());
      expect(textOf('start-state-SH1')).toBe('START ONE');
      expect(fetchMock).not.toHaveBeenCalled();
    } finally {
      localStorage.removeItem('language_override');
    }
  });
});
/* eslint-enable mithril/no-raw-hangul */

describe('per-shot notes (#1027)', () => {
  const pinned = (over: Record<string, string> = {}) => ({
    SH1: 'canonical-sh1',
    SH2: 'canonical-sh2',
    ...over,
  });

  it('notes a frame whose direction shot changed, hides its Redraw and Keep calls keep', () => {
    // Neither pin equals the real shot text, so both frames are noted; the card still renders.
    show([storyboard({ providerProfile: { reference_limit: 3 } as never, shotDirections: pinned() })], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    const note = screen.getByTestId('direction-changed-SH1');
    expect(note.textContent).toContain(t('rc3_storyboard_direction_changed'));
    expect(within(screen.getByTestId('frame-SH1')).queryByText(t('rc3_storyboard_redraw'))).toBeNull();

    fireEvent.click(screen.getByTestId('frame-keep-SH1'));
    expect(mockEditKeep).toHaveBeenCalledWith('SH1');
  });

  it('offers Rewrite from the Direction beside Keep only where the server runs the render contract (Slice 4, S4-5)', () => {
    mockConfig.value = { renderContract: true };
    show([storyboard({ providerProfile: { reference_limit: 3 } as never, shotDirections: pinned() })],
      [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();
    fireEvent.click(screen.getByTestId('frame-recompile-SH1'));
    expect(mockEditRecompile).toHaveBeenCalledWith('SH1');
    expect(screen.getByTestId('frame-recompile-SH1').textContent).toBe(t('rc3_storyboard_recompile'));
  });

  it('lists nothing and reads nothing about out-of-date parts while fact synchronisation is off (Slice 6)', async () => {
    mockConfig.value = { renderContract: true };
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();
    expect(screen.queryByTestId('storyboard-fact-sync')).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => String(url).startsWith('/api/rc4-fact-sync'))).toBe(false);
  });

  it('with fact synchronisation on, lists an out-of-date frame and checks its words again for free (Slice 6)', async () => {
    mockConfig.value = { factSync: true };
    const report = {
      status: 'stale',
      direction: { layer: 'direction', id: 'direction', status: 'current', causes: [], offers: [] },
      frames: [{ layer: 'frame', id: 'SH1', status: 'stale', causes: [{ kind: 'outfit', subject: 'chr_a' }],
        offers: [{ action: 'recompile_frame', paid: false }, { action: 'rewrite_storyboard', paid: true }] }],
      keyframes: [], clips: [], cuts: [],
    };
    fetchMock.mockImplementation(async (url: string) =>
      String(url).startsWith('/api/rc4-fact-sync')
        ? { ok: true, status: 200, json: async () => report }
        : { ok: true, status: 200, json: async () => ({ jobId: 'pj' }) });
    mockEditResync.mockResolvedValue({ success: true, storyboardDigest: 'x' });
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();
    const button = await screen.findByTestId('storyboard-fact-sync-resync-SH1');
    const asked = fetchMock.mock.calls.find(([url]) => String(url).startsWith('/api/rc4-fact-sync'));
    expect(String(asked?.[0])).toBe('/api/rc4-fact-sync?projectId=p1&runId=run-1&directionId=dir-1&storyboardId=sb-12345678');
    fireEvent.click(button);
    await waitFor(() => expect(mockEditResync).toHaveBeenCalledWith('SH1'));
  });

  it('offers no rewrite without the render contract, even with the fact check', () => {
    mockConfig.value = { renderContract: false };
    show([storyboard({ providerProfile: { reference_limit: 3 } as never, shotDirections: pinned(),
      factGate: { status: 'pass', held: [], tasks: [] } } as never)], [frame('SH1', 0)]);
    renderSection();
    expect(screen.queryByTestId('frame-recompile-SH1')).toBeNull();
  });

  it('shows no note for a storyboard without shotDirections', () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    expect(screen.queryByTestId('direction-changed-SH1')).toBeNull();
    expect(within(screen.getByTestId('frame-SH1')).getByText(t('rc3_storyboard_redraw'))).toBeTruthy();
  });

  it('shows the carried chip on a copied frame', () => {
    show([storyboard()], [frame('SH1', 0, { carriedFrom: { storyboardId: 'sb-0' } }), frame('SH2', 1)]);
    renderSection();

    expect(screen.getByTestId('frame-carried-SH1')).toBeTruthy();
    expect(screen.queryByTestId('frame-carried-SH2')).toBeNull();
  });

  it('says frames are drawn only for changed shots once a storyboard exists (#1027 on)', () => {
    mockConfig.value = { ...mockConfig.value, perShotCurrency: true };
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    expect(screen.getByTestId('storyboard-carry-line').textContent).toBe(t('rc3_storyboard_carry_line'));
  });

  it('does not say frames carry over while #1027 is off (merge of integration/rc4-redesign, the default)', () => {
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    expect(screen.queryByTestId('storyboard-carry-line')).toBeNull();
  });
});

describe('StoryboardSection, E-04c later-screen marks', () => {
  const changed = { refused: null, directionPackage: { status: 'changed', changed: ['chr_1'], ids: ['C_MIRA'], reason: null, more: 0 } };
  const overridden = { status: 'STOP', auto: false, override: { at: {}, reason: 'Mira is only seen from behind', ids: ['C_MIRA'] } };
  const renderWith = (dir: Rc3Direction) =>
    render(
      <LanguageProvider>
        <StoryboardSection projectId="p1" run={run} direction={dir} approver={{ id: 'u1', name: 'PD Kim' }} />
      </LanguageProvider>
    );

  it('marks a storyboard whose characters changed since its direction, and the direction started past the check', () => {
    mockConfig.value = { step3Planning: true };
    show([storyboard({ step3Planning: changed } as Partial<Rc3Storyboard>)]);
    renderWith({ ...direction, step3Gate: overridden } as Rc3Direction);
    expect(screen.getByTestId('step3-storyboard-mark')).toBeTruthy();
    expect(screen.getByTestId('step3-storyboard-mark-names').textContent).toContain('Mira');
    expect(screen.getByTestId('step3-direction-mark-reason').textContent).toBe('Mira is only seen from behind');
    expect(screen.queryByText(/C_MIRA|chr_1/)).toBeNull();
  });

  it('marks the direction even before any storyboard exists', () => {
    mockConfig.value = { step3Planning: true };
    show([]);
    renderWith({ ...direction, step3Gate: overridden } as Rc3Direction);
    expect(screen.getByTestId('step3-direction-mark')).toBeTruthy();
    expect(screen.queryByTestId('step3-storyboard-mark')).toBeNull();
  });

  it('says quietly that the characters could not be checked when the comparison failed', () => {
    mockConfig.value = { step3Planning: true };
    show([storyboard({ step3Planning: { refused: null, directionPackage: { status: 'unknown', reason: 'READ_FAILED' } } } as Partial<Rc3Storyboard>)]);
    renderWith(direction);
    expect(screen.getByTestId('step3-storyboard-unchecked').textContent).toBe(t('rc3_step3_mark_unchecked'));
    expect(screen.queryByTestId('step3-storyboard-mark')).toBeNull();
  });

  it('marks nothing with the switch off, or for a current or unknown comparison', () => {
    show([storyboard({ step3Planning: changed } as Partial<Rc3Storyboard>)]);
    renderWith({ ...direction, step3Gate: overridden } as Rc3Direction);
    expect(screen.queryByTestId('step3-storyboard-mark')).toBeNull();
    expect(screen.queryByTestId('step3-direction-mark')).toBeNull();
    cleanup();
    mockConfig.value = { step3Planning: true };
    for (const status of ['current', 'unknown']) {
      show([storyboard({ step3Planning: { directionPackage: { status, ids: ['C_MIRA'] } } } as Partial<Rc3Storyboard>)]);
      renderWith(direction);
      expect(screen.queryByTestId('step3-storyboard-mark')).toBeNull();
      cleanup();
    }
  });
});

describe('StoryboardSection: reasons the director accepts (#1120)', () => {
  const REASONS = '/api/rc3-approvals/frames/reasons';
  const APPROVE = '/api/rc3-approvals/frames';
  const crowd = { code: 'VISUAL_QA_HARD_FINDING', detail: 'q1 crowd: seen 10', source: 'visualQa', kind: 'crowd' };
  const swing = { code: 'DOOR_SWING_UNKNOWN', detail: 'DOOR_SWING_UNKNOWN', source: 'envTrace' };
  const shot = (shotId: string, ...reasons: (typeof crowd | typeof swing)[]) => ({
    shotId,
    imageKey: `key-${shotId}`,
    status: reasons.length ? 'review' : 'passed',
    reasons,
    acknowledged: [],
  });
  const approvedFrame = (shotId: string, order: number) => frame(shotId, order, { approval: approvalFor(`key-${shotId}`) });
  const ok = (body: unknown) => ({ ok: true, status: 200, json: async () => body });

  /** The server: what it says about each shot, and what an approval answers. */
  const serve = (shots: ReturnType<typeof shot>[], approve: unknown = ok({ frames: [] })) => {
    fetchMock.mockImplementation(async (url: string) => (url === REASONS ? ok({ frames: shots }) : approve));
  };
  const sentApprovals = () =>
    fetchMock.mock.calls.filter(([url]) => url === APPROVE).map(([, init]) => JSON.parse(init.body));
  const card = (shotId: string) => within(document.querySelector(`[data-frame-card="${shotId}"]`) as HTMLElement);

  beforeEach(() => {
    mockConfig.value = { keyframeWarn: true };
  });

  it('lists the sentences with Redraw and Approve anyway, and sends the shown codes as seen (R12)', async () => {
    serve([shot('SH1', crowd), shot('SH2')]);
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    await waitFor(() => expect(card('SH1').getByText(t('rc3_frame_reason_crowd'))).toBeTruthy());
    expect(card('SH1').getByTestId('frame-redraw-SH1')).toBeTruthy();
    expect(card('SH2').getByText(t('rc3_storyboard_frame_approve'))).toBeTruthy();
    fireEvent.click(card('SH1').getByText(t('rc3_frame_approve_anyway')));

    await waitFor(() => expect(sentApprovals()).toHaveLength(1));
    expect(sentApprovals()[0]).toEqual({
      projectId: 'p1',
      runId: 'run-1',
      directionId: 'dir-1',
      storyboardId: 'sb-12345678',
      approverName: 'PD Kim',
      frames: [{ shotId: 'SH1', imageKey: 'key-SH1', seen: ['VISUAL_QA_HARD_FINDING'] }],
    });
    expect(mockMarkFrameApproved).not.toHaveBeenCalled();
  });

  it('shows what the check found since, and marks nothing approved (R13)', async () => {
    serve([shot('SH1', crowd), shot('SH2')], {
      ok: false,
      status: 409,
      json: async () => ({ code: 'reasons_changed', frames: [{ shotId: 'SH1', reasons: [crowd, swing] }] }),
    });
    show([storyboard()], [frame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    await waitFor(() => expect(card('SH1').getByText(t('rc3_frame_approve_anyway'))).toBeTruthy());
    fireEvent.click(card('SH1').getByText(t('rc3_frame_approve_anyway')));

    await waitFor(() => expect(card('SH1').getByText(t('rc3_frame_reasons_changed'))).toBeTruthy());
    expect(card('SH1').getByText(t('rc3_frame_reason_door_swing'))).toBeTruthy();
    expect(card('SH1').getByText(t('rc3_frame_approve_anyway'))).toBeTruthy();
    expect(mockMarkFrameApproved).not.toHaveBeenCalled();
  });

  it('marks approved frames with unaccepted reasons, and accepts them all in one call (R14)', async () => {
    serve([shot('SH1', crowd), shot('SH2', swing)]);
    show([storyboard()], [approvedFrame('SH1', 0), approvedFrame('SH2', 1)]);
    renderSection();

    const banner = await screen.findByTestId('frames-need-look');
    expect(within(banner).getByText(interpolate(t('rc3_frames_need_look_banner'), { n: '2' }))).toBeTruthy();
    expect(card('SH1').getByText(t('rc3_frame_needs_look'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_storyboard_approved'))).toBeNull();
    fireEvent.click(within(banner).getByText(t('rc3_frames_use_anyway')));

    await waitFor(() => expect(screen.queryByTestId('frames-need-look')).toBeNull());
    expect(sentApprovals()).toHaveLength(1);
    expect(sentApprovals()[0].frames.map((f: { shotId: string }) => f.shotId)).toEqual(['SH1', 'SH2']);
    expect(screen.getByText(t('rc3_storyboard_approved'))).toBeTruthy();
  });

  it('starts no plan while another frame still has a reason', async () => {
    serve([shot('SH1', crowd), shot('SH2')]);
    show([storyboard()], [approvedFrame('SH1', 0), frame('SH2', 1)]);
    render(
      <LanguageProvider>
        <StoryboardSection
          projectId="p1"
          run={{ ...run, lastBudgetUsd: 7.5 } as Rc3Run}
          direction={direction}
          approver={{ id: 'u1', name: 'PD Kim' }}
        />
      </LanguageProvider>
    );

    await screen.findByTestId('frames-need-look');
    fireEvent.click(card('SH2').getByText(t('rc3_storyboard_frame_approve')));

    await waitFor(() => expect(sentApprovals()).toHaveLength(1));
    expect(fetchMock.mock.calls.map(([url]) => url)).not.toContain('/api/rc3-video-request/orchestrator/submit');
  });

  it('switch off: no reasons are read and approving writes from the browser as before (R17)', async () => {
    mockConfig.value = {};
    show([storyboard()], [approvedFrame('SH1', 0), frame('SH2', 1)]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_storyboard_frame_approve')));

    await waitFor(() => expect(mockMarkFrameApproved).toHaveBeenCalledTimes(1));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(screen.queryByTestId('frames-need-look')).toBeNull();
  });
});
