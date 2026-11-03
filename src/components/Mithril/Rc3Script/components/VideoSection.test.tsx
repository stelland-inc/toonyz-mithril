// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type { Rc3Clip, Rc3Direction, Rc3Frame, Rc3Run, Rc3Storyboard, Rc3VideoPlan } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockSubscribePlans = vi.fn();
const mockSubscribeClips = vi.fn();
const mockSubmitPlan = vi.fn();
const mockCancelPlan = vi.fn();
const mockSubmitClip = vi.fn();
const mockCancelClip = vi.fn();

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3VideoPlans: (...args: unknown[]) => mockSubscribePlans(...args),
    subscribeToRc3Clips: (...args: unknown[]) => mockSubscribeClips(...args),
  };
});
vi.mock('../hooks/useRc3VideoRequestOrchestrator', () => ({
  useRc3VideoRequestOrchestrator: () => ({
    submitJob: mockSubmitPlan,
    cancelJob: mockCancelPlan,
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('../hooks/useRc3ClipOrchestrator', () => ({
  useRc3ClipOrchestrator: () => ({
    submitJob: mockSubmitClip,
    cancelJob: mockCancelClip,
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));

import { VideoSection } from './VideoSection';
import { toRc3Clip, toRc3Frame, toRc3Storyboard, toRc3VideoPlan } from '../../services/firestore/rc3Runs';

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

const storyboard: Rc3Storyboard = toRc3Storyboard('sb-1', 'run-1', 'dir-1', {
  status: 'ready',
  storyboardDigest: 'sd1',
  storyboard: {
    frames: ['SH1', 'SH2'].map((shot_id) => ({ shot_id, asset_ids: [], start_state: 's', visual_instruction: 'v' })),
  },
});

const approval = (imageKey: string) =>
  ({
    imageKey,
    storyboardDigest: 'sd1',
    approvedBy: { id: 'u1', name: 'PD' },
    approvedAt: { toDate: () => new Date() },
  }) as unknown as Rc3Frame['approval'];

const frame = (shotId: string, order: number, approved = true) =>
  toRc3Frame(shotId, {
    order,
    status: 'done',
    imageKey: `key-${shotId}`,
    imageUrl: `https://cdn/${shotId}.png`,
    prompt: 's\n\nv',
    approval: approved ? approval(`key-${shotId}`) : null,
  });

const approvedFrames = [frame('SH1', 0), frame('SH2', 1)];

const jobs = [
  { job_id: 'VJ-SH1', shot_ids: ['SH1'], request_duration_sec: 8, reference_ids: ['CHAR:P1'] },
  { job_id: 'VJ-SH2', shot_ids: ['SH2'], request_duration_sec: 5, reference_ids: [] },
];

const plan = (extra: Partial<Rc3VideoPlan> = {}) =>
  toRc3VideoPlan('plan-12345678', 'run-1', 'dir-1', 'sb-1', {
    status: 'ready',
    model: { provider: 'gemini', model: 'm1' },
    budgetUsd: 20,
    aspectRatio: '16:9',
    frameAspectRatio: '16:9',
    storyboardDigest: 'sd1',
    plan: { script_hash: 'a', direction_hash: 'b', jobs },
    planChecks: [],
    waived: ['AUDIO_MEASUREMENT_MISSING'],
    totalSec: 13,
    targetSec: 60,
    generation: { jobs: jobs.map((j) => ({ job_id: j.job_id, shot_ids: j.shot_ids, provider_prompt: 'P' })) },
    ...extra,
  });

const clip = (shotId: string, extra: Partial<Rc3Clip> = {}) =>
  toRc3Clip(shotId, {
    order: shotId === 'SH1' ? 0 : 1,
    status: 'done',
    providerPrompt: `PROMPT ${shotId}`,
    frameImageKey: `key-${shotId}`,
    storyboardDigest: 'sd1',
    videoKey: `v-${shotId}`,
    videoUrl: `https://cdn/${shotId}.mp4`,
    costUsd: 0.6,
    ...extra,
  });

const show = (plans: Rc3VideoPlan[], clips: Rc3Clip[] = []) => {
  mockSubscribePlans.mockImplementation(
    (_p: string, _r: string, _d: string, _s: string, cb: (p: Rc3VideoPlan[]) => void) => {
      cb(plans);
      return () => {};
    }
  );
  mockSubscribeClips.mockImplementation(
    (_p: string, _r: string, _d: string, _s: string, _pl: string, cb: (c: Rc3Clip[]) => void) => {
      cb(clips);
      return () => {};
    }
  );
};

const renderSection = (frames: Rc3Frame[] = approvedFrames, sb: Rc3Storyboard = storyboard) =>
  render(
    <LanguageProvider>
      <VideoSection projectId="p1" run={run} direction={direction} storyboard={sb} frames={frames} />
    </LanguageProvider>
  );

beforeEach(() => {
  mockSubscribePlans.mockReset();
  mockSubscribeClips.mockReset();
  mockSubmitPlan.mockReset().mockResolvedValue({ success: true, jobId: 'new-plan' });
  mockCancelPlan.mockReset();
  mockSubmitClip.mockReset().mockResolvedValue({ success: true, jobId: 'cj' });
  mockCancelClip.mockReset().mockResolvedValue({ success: true });
  show([]);
});
afterEach(cleanup);

describe('VideoSection', () => {
  it('is hidden until every frame is approved, and while no plan exists', () => {
    renderSection([frame('SH1', 0), frame('SH2', 1, false)]);
    expect(screen.queryByTestId('video-section')).toBeNull();
  });

  it('stays visible for an existing plan even if approval was lost', () => {
    show([plan()]);
    renderSection([frame('SH1', 0), frame('SH2', 1, false)]);
    expect(screen.getByTestId('video-section')).toBeTruthy();
  });

  it('needs a cap above 0 before Build plan, then submits the cap', async () => {
    renderSection();
    const build = screen.getByText(t('rc3_video_build')).closest('button') as HTMLButtonElement;
    expect(build.disabled).toBe(true);

    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '0' } });
    expect(build.disabled).toBe(true);
    expect(screen.getByText(t('rc3_video_cap_required'))).toBeTruthy();

    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '12.5' } });
    expect(build.disabled).toBe(false);
    fireEvent.click(build);

    await waitFor(() => expect(mockSubmitPlan).toHaveBeenCalledWith(12.5));
  });

  it('shows the Build plan refusal', async () => {
    mockSubmitPlan.mockResolvedValue({ success: false, error: 'must be approved' });
    renderSection();
    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    fireEvent.click(screen.getByText(t('rc3_video_build')));

    await waitFor(() => expect(screen.getByText('must be approved')).toBeTruthy());
  });

  it('shows cap, spent with redo history, aspect, total versus target, waiver and a clean check', () => {
    show([plan()], [clip('SH1', { costUsd: 0.6, history: [{ videoKey: 'o', videoUrl: null, taskId: null, costUsd: 0.4, drawnAt: null }] })]);
    renderSection();

    const detail = screen.getByTestId('video-plan-detail');
    expect(detail.textContent).toContain('$20.00');
    expect(detail.textContent).toContain('$1.00');
    expect(detail.textContent).toContain('16:9');
    expect(detail.textContent).toContain('13s');
    expect(detail.textContent).toContain(`${t('rc3_video_target')} 60s`);
    expect(within(detail).getByText('AUDIO_MEASUREMENT_MISSING')).toBeTruthy();
    expect(within(detail).getByText(t('rc3_video_waived_note'))).toBeTruthy();
    expect(within(detail).getByText(t('rc3_video_checks_clean'))).toBeTruthy();
  });

  it('shows plan errors and offers no Generate', () => {
    show([plan({ status: 'failed', planChecks: ['ASPECT_MISMATCH'], generation: null, error: { stage: null, message: 'stopped' } })]);
    renderSection();

    expect(screen.getByText('ASPECT_MISMATCH')).toBeTruthy();
    expect(screen.queryByText(t('rc3_video_generate'))).toBeNull();
  });

  it('shows 06 issues for a review plan and offers no Generate', () => {
    show([
      plan({
        status: 'review',
        issues: [{ code: 'NEEDS_LOOK', path: 'p', message: 'check this', repair_owner: 'pd' }],
        generation: null,
      }),
    ]);
    renderSection();

    expect(screen.getByText('NEEDS_LOOK')).toBeTruthy();
    expect(screen.queryByText(t('rc3_video_generate'))).toBeNull();
  });

  it('renders each shot row with length, beats, frame, references, status, cost and the prompt', () => {
    show([plan()], [clip('SH1'), clip('SH2', { status: 'generating', videoUrl: null, videoKey: null, costUsd: null })]);
    renderSection();

    const one = screen.getByTestId('clip-SH1');
    expect(one.textContent).toContain('8s');
    expect(one.textContent).toContain('FIRST BEAT TEXT');
    expect(one.textContent).toContain('Narin');
    expect(one.textContent).toContain('PROMPT SH1');
    expect(one.textContent).toContain('$0.60');
    expect(one.querySelector('video')?.getAttribute('src')).toBe('https://cdn/SH1.mp4');
    expect(one.querySelector('img[alt="SH1"]')?.getAttribute('src')).toBe('https://cdn/SH1.png');

    const two = screen.getByTestId('clip-SH2');
    expect(two.querySelector('video')).toBeNull();
    expect(two.textContent).toContain(t('rc3_video_clip_generating'));
  });

  it('shows a failed clip error and lists a skipped sheet', () => {
    show([plan()], [clip('SH1', { status: 'failed', videoUrl: null, error: { code: 'x', message: 'moderation' } as never, skipped: ['CHAR:P1'] })]);
    renderSection();

    const one = screen.getByTestId('clip-SH1');
    expect(one.textContent).toContain('moderation');
    expect(one.textContent).toContain(interpolate(t('rc3_video_no_sheet'), { id: 'CHAR:P1' }));
  });

  it('Generate starts the chain at the first shot without a finished clip', async () => {
    show([plan()], [clip('SH1')]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_generate')));

    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true));
  });

  it('Generate is disabled while a clip is in flight or the plan is stale', () => {
    show([plan()], [clip('SH1', { status: 'generating' })]);
    renderSection();
    expect((screen.getByText(t('rc3_video_generating')).closest('button') as HTMLButtonElement).disabled).toBe(true);

    cleanup();
    show([plan({ storyboardDigest: 'old' })]);
    renderSection();
    expect(screen.getByTestId('plan-stale')).toBeTruthy();
    expect((screen.getByText(t('rc3_video_generate')).closest('button') as HTMLButtonElement).disabled).toBe(true);
  });

  it('a frame text edit makes the plan and its clips stale, and Generate stays off (#997 D9)', () => {
    // The PD edited SH1 (new storyboard digest), redrew it from the new text and approved it again.
    const edited: Rc3Storyboard = {
      ...storyboard,
      storyboardDigest: 'sd2',
      storyboard: {
        frames: [
          { shot_id: 'SH1', asset_ids: [], start_state: 'edited', visual_instruction: 'v' },
          { shot_id: 'SH2', asset_ids: [], start_state: 's', visual_instruction: 'v' },
        ],
      },
    };
    const redrawn = [
      { ...frame('SH1', 0), imageKey: 'key-new', prompt: 'edited\n\nv', approval: approval('key-new') },
      frame('SH2', 1),
    ];
    show([plan()], [clip('SH1'), clip('SH2')]);
    renderSection(redrawn, edited);

    expect(screen.getByTestId('plan-stale')).toBeTruthy();
    expect((screen.getByText(t('rc3_video_generate')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    // Both clips pinned the old storyboard digest.
    expect(screen.getByTestId('clip-stale-SH1')).toBeTruthy();
    expect(screen.getByTestId('clip-stale-SH2')).toBeTruthy();
  });

  it('offers Stop only while a clip is in flight and cancels that clip job', async () => {
    show([plan()], [clip('SH1')]);
    renderSection();
    expect(screen.queryByText(t('rc3_video_stop'))).toBeNull();

    cleanup();
    show([plan()], [clip('SH1'), clip('SH2', { status: 'generating', videoUrl: null, jobId: 'job-2' })]);
    renderSection();
    const stop = screen.getByText(t('rc3_video_stop')).closest('button') as HTMLButtonElement;
    fireEvent.click(stop);

    await waitFor(() => expect(mockCancelClip).toHaveBeenCalledTimes(1));
    expect(mockCancelClip).toHaveBeenCalledWith('job-2');
    await waitFor(() => expect(stop.disabled).toBe(true));
  });

  it('shows why Stop failed and lets the admin try again', async () => {
    mockCancelClip.mockResolvedValue({ success: false, error: 'cannot be cancelled' });
    show([plan()], [clip('SH2', { status: 'submitting', videoUrl: null, jobId: 'job-2' })]);
    renderSection();

    const stop = screen.getByText(t('rc3_video_stop')).closest('button') as HTMLButtonElement;
    fireEvent.click(stop);

    await waitFor(() => expect(screen.getByText(/cannot be cancelled/)).toBeTruthy());
    expect(stop.disabled).toBe(false);
  });

  it('Redo resubmits one shot without chaining and is disabled while that clip is in flight', async () => {
    show([plan()], [clip('SH1'), clip('SH2', { status: 'submitting', videoUrl: null })]);
    renderSection();

    const redoOne = within(screen.getByTestId('clip-SH1')).getByText(t('rc3_video_redo')).closest('button') as HTMLButtonElement;
    const redoTwo = within(screen.getByTestId('clip-SH2')).getByText(t('rc3_video_redo')).closest('button') as HTMLButtonElement;
    expect(redoTwo.disabled).toBe(true);

    fireEvent.click(redoOne);
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', false));
  });

  it('shows the redo refusal', async () => {
    mockSubmitClip.mockResolvedValue({ success: false, error: 'already being generated' });
    show([plan()], [clip('SH1')]);
    renderSection();

    fireEvent.click(within(screen.getByTestId('clip-SH1')).getByText(t('rc3_video_redo')));

    await waitFor(() => expect(screen.getByText(/already being generated/)).toBeTruthy());
  });

  it('marks a clip stale after its frame was redrawn, and skips it when playing in order', () => {
    const redrawn = [{ ...frame('SH1', 0), imageKey: 'key-new', approval: approval('key-new') }, frame('SH2', 1)];
    show([plan()], [clip('SH1'), clip('SH2')]);
    renderSection(redrawn);

    expect(screen.getByTestId('clip-stale-SH1')).toBeTruthy();
    expect(screen.queryByTestId('clip-stale-SH2')).toBeNull();

    fireEvent.click(screen.getByText(t('rc3_video_play_all')));
    expect(screen.getByTestId('video-now-playing').textContent).toBe('SH2');
  });

  it('plays the current clips in direction order, one after the other', () => {
    // Doc order is deliberately reversed: the plan's order wins.
    show([plan()], [clip('SH2'), clip('SH1')]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_play_all')));
    expect(screen.getByTestId('video-now-playing').textContent).toBe('SH1');
    expect(screen.getByTestId('video-player-element').getAttribute('src')).toBe('https://cdn/SH1.mp4');

    fireEvent.ended(screen.getByTestId('video-player-element'));
    expect(screen.getByTestId('video-now-playing').textContent).toBe('SH2');
    expect(screen.getByTestId('video-player-element').getAttribute('src')).toBe('https://cdn/SH2.mp4');

    fireEvent.click(screen.getByText(t('rc3_video_play_close')));
    expect(screen.queryByTestId('video-player')).toBeNull();
  });

  it('says so when no current clip can be played', () => {
    show([plan()], []);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_play_all')));
    expect(screen.getByText(t('rc3_video_play_none'))).toBeTruthy();
  });

  it('lists the plan call with its raw link and disables Build plan while a plan runs', () => {
    vi.stubEnv('NEXT_PUBLIC_VIDEOS_CLOUDFRONT', 'cdn.example');
    show([
      plan({
        status: 'running',
        calls: [{ stage: 'rc3_video_request', s3Key: 'rc3/p/r/video/x/06_video_request.json', promptVersion: 'v1', usage: null, latencyMs: 2000, status: 'ok' }],
      }),
    ]);
    renderSection();

    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    expect((screen.getByText(t('rc3_video_build')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText(t('rc3_video_call'))).toBeTruthy();
    expect(screen.getByText(t('rc3_script_call_open')).closest('a')?.getAttribute('href') ?? '').toContain('06_video_request.json');
    vi.unstubAllEnvs();
  });
});
