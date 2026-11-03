// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { Rc3Direction, Rc3Frame, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockSubscribeStoryboards = vi.fn();
const mockSubscribeFrames = vi.fn();
const mockMarkFrameApproved = vi.fn();
const mockSubmitStoryboard = vi.fn();
const mockCancelStoryboard = vi.fn();
const mockSubmitFrame = vi.fn();

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3Storyboards: (...args: unknown[]) => mockSubscribeStoryboards(...args),
    subscribeToRc3Frames: (...args: unknown[]) => mockSubscribeFrames(...args),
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
vi.mock('../hooks/useRc3FrameOrchestrator', () => ({
  useRc3FrameOrchestrator: () => ({
    submitJob: mockSubmitFrame,
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));

vi.mock('./VideoSection', () => ({
  VideoSection: (props: { storyboard: { id: string }; frames: unknown[] }) => (
    <div data-testid="video-section-stub">{`${props.storyboard.id}:${props.frames.length}`}</div>
  ),
}));

import { StoryboardSection } from './StoryboardSection';
import { toRc3Frame, toRc3Storyboard } from '../../services/firestore/rc3Runs';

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
  mockSubscribeStoryboards.mockReset();
  mockSubscribeFrames.mockReset();
  mockMarkFrameApproved.mockReset().mockResolvedValue(undefined);
  mockSubmitStoryboard.mockReset();
  mockCancelStoryboard.mockReset();
  mockSubmitFrame.mockReset().mockResolvedValue({ success: true, jobId: 'fj' });
  emitFrames = null;
  show([]);
});
afterEach(cleanup);

describe('StoryboardSection', () => {
  it('subscribes to the storyboards of the direction and shows the empty state with a Run button', () => {
    renderSection();
    expect(mockSubscribeStoryboards).toHaveBeenCalledWith('p1', 'run-1', 'dir-1', expect.any(Function));
    expect(screen.getByText(t('rc3_storyboard_none'))).toBeTruthy();
    expect((screen.getByText(t('rc3_storyboard_run')).closest('button') as HTMLButtonElement).disabled).toBe(false);
  });

  it('Run submits a storyboard job and shows the proxy error', async () => {
    mockSubmitStoryboard.mockResolvedValue({ success: false, error: 'direction not approved' });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_storyboard_run')));

    await waitFor(() => expect(screen.getByText('direction not approved')).toBeTruthy());
    expect(mockSubmitStoryboard).toHaveBeenCalledTimes(1);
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
    expect(screen.getByText('owner-x')).toBeTruthy();
    expect(screen.getByText('FRAME_COVERAGE_OR_ORDER')).toBeTruthy();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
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

  it('a failed storyboard shows its error and no grid', () => {
    show([storyboard({ status: 'failed', storyboard: null, error: { stage: 'rc3_storyboard', message: 'schema broke' } })]);
    renderSection();
    expect(screen.getByText(/schema broke/)).toBeTruthy();
    expect(screen.queryByTestId('frame-SH1')).toBeNull();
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

  it('shows the frame submit refusal', async () => {
    mockSubmitFrame.mockResolvedValue({ success: false, error: 'already being drawn' });
    show([storyboard()], [frame('SH1', 0)]);
    renderSection();

    fireEvent.click(screen.getByTestId('frame-SH1').querySelector('button') as HTMLButtonElement);

    await waitFor(() => expect(screen.getByText(/already being drawn/)).toBeTruthy());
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

function emitFramesNow(frames: Rc3Frame[]) {
  if (!emitFrames) throw new Error('frames not subscribed');
  const push = emitFrames;
  // Wrapped in act through RTL's own flush: fireEvent-free state update.
  return act(() => push(frames));
}
