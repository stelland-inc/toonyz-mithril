// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import { rc3CharacterVoices } from '@/lib/rc3/voices';
import { FakeIntersectionObserver, installFakeIntersectionObserver } from './fakeIntersectionObserver';
import type { Rc3Clip, Rc3Direction, Rc3Frame, Rc3Run, Rc3Storyboard, Rc3VideoPlan } from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockSubscribePlans = vi.fn();
const mockSubscribeClips = vi.fn();
const mockSubmitPlan = vi.fn();
const mockCancelPlan = vi.fn();
const mockSubmitClip = vi.fn();
const mockCancelClip = vi.fn();
const mockPromptEdit = vi.fn();
const mockHookOptions = vi.fn();
const mockSaveDelivery = vi.fn();
const mockMarkDraw = vi.fn();

const editApi = (extra: Record<string, unknown> = {}) => ({
  save: mockPromptEdit,
  reset: vi.fn().mockResolvedValue({ success: true, promptRevision: 2 }),
  keep: vi.fn().mockResolvedValue({ success: true, promptRevision: 2 }),
  pending: false,
  errorCodes: [] as string[],
  errorShotId: null as string | null,
  conflict: false,
  clearError: vi.fn(),
  ...extra,
});
let currentEditApi = editApi();

vi.mock('../hooks/useRc3PromptEdit', () => ({
  useRc3PromptEdit: (options: unknown) => {
    mockHookOptions(options);
    return currentEditApi;
  },
}));

vi.mock('../../services/firestore/rc3Runs', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3Runs')>(
    '../../services/firestore/rc3Runs'
  );
  return {
    ...actual,
    subscribeToRc3VideoPlans: (...args: unknown[]) => mockSubscribePlans(...args),
    subscribeToRc3Clips: (...args: unknown[]) => mockSubscribeClips(...args),
    saveRc3DialogueDelivery: (...args: unknown[]) => mockSaveDelivery(...args),
    markRc3ClipDraw: (...args: unknown[]) => mockMarkDraw(...args),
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
          { beat_id: 'B2', kind: 'dialogue', actor_refs: ['C_A'], text: 'SECOND BEAT TEXT' },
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

/** Each shot's prompt matches what `clip()` records as sent, so clips start out current. */
const promptJobs = (prompts: Record<string, string> = {}) => ({
  jobs: jobs.map((j) => ({
    job_id: j.job_id,
    shot_ids: j.shot_ids,
    provider_prompt: prompts[j.shot_ids[0]] ?? `PROMPT ${j.shot_ids[0]}`,
  })),
});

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
    generation: promptJobs(),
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

const renderSection = (
  frames: Rc3Frame[] = approvedFrames,
  sb: Rc3Storyboard = storyboard,
  extra: Partial<React.ComponentProps<typeof VideoSection>> = {}
) =>
  render(
    <LanguageProvider>
      <VideoSection projectId="p1" run={run} direction={direction} storyboard={sb} frames={frames} {...extra} />
    </LanguageProvider>
  );

/** The plan id the clip subscription is currently watching. */
const watchedPlanId = () => mockSubscribeClips.mock.calls.at(-1)?.[4];

beforeEach(() => {
  installFakeIntersectionObserver();
  mockSubscribePlans.mockReset();
  mockSubscribeClips.mockReset();
  mockSubmitPlan.mockReset().mockResolvedValue({ success: true, jobId: 'new-plan' });
  mockCancelPlan.mockReset();
  mockSubmitClip.mockReset().mockResolvedValue({ success: true, jobId: 'cj' });
  mockCancelClip.mockReset().mockResolvedValue({ success: true });
  mockPromptEdit.mockReset().mockResolvedValue({ success: true, promptRevision: 1 });
  mockHookOptions.mockReset();
  mockSaveDelivery.mockReset().mockResolvedValue(undefined);
  mockMarkDraw.mockReset().mockResolvedValue(undefined);
  currentEditApi = editApi();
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

  it('says who approved the last frame when the plan was auto-started, and nothing otherwise (#1023)', () => {
    show([plan({ autoStart: { trigger: 'storyboard_approval', approvedBy: { id: 'u2', name: 'PD Lee' }, approvedAt: null } })]);
    renderSection();
    expect(screen.getByTestId('plan-auto-started').textContent).toContain('PD Lee');
    cleanup();

    show([plan()]);
    renderSection();
    expect(screen.queryByTestId('plan-auto-started')).toBeNull();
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

  it('a frame text edit makes an old plan stale and only the edited shot clip stale (#997 D9, #1026 S3, S6)', () => {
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
    // Only SH1's own frame was redrawn; SH2's clip no longer pins the whole digest (#1026 S6).
    expect(screen.getByTestId('clip-stale-SH1')).toBeTruthy();
    expect(screen.queryByTestId('clip-stale-SH2')).toBeNull();
  });

  describe('a new plan after a frame text edit (#1026)', () => {
    const text = (start: string) => [start, 'v'].join(String.fromCharCode(10, 10));
    const pins = { SH1: text('s'), SH2: text('s') };
    const editedBoard: Rc3Storyboard = {
      ...storyboard,
      storyboardDigest: 'sd2',
      storyboard: {
        frames: [
          { shot_id: 'SH1', asset_ids: [], start_state: 'edited', visual_instruction: 'v' },
          { shot_id: 'SH2', asset_ids: [], start_state: 's', visual_instruction: 'v' },
        ],
      },
    };
    const redrawnFrames = [
      { ...frame('SH1', 0), imageKey: 'key-new', prompt: text('edited'), approval: approval('key-new') },
      frame('SH2', 1),
    ];
    const open = () => {
      show([plan({ framePrompts: pins })], [clip('SH1'), clip('SH2')]);
      renderSection(redrawnFrames, editedBoard);
    };

    it('keeps the plan current, marks only the edited shot, and leaves the other clip current', () => {
      open();

      expect(screen.queryByTestId('plan-stale')).toBeNull();
      expect(screen.getByTestId('frame-text-changed-SH1')).toBeTruthy();
      expect(screen.queryByTestId('frame-text-changed-SH2')).toBeNull();
      expect(screen.getByTestId('clip-stale-SH1')).toBeTruthy();
      expect(screen.queryByTestId('clip-stale-SH2')).toBeNull();
    });

    it('blocks the noted shot (S9) but not the other one, and Generate skips it', async () => {
      show([plan({ framePrompts: pins })], [clip('SH2', { status: 'failed', videoUrl: null })]);
      renderSection(redrawnFrames, editedBoard);

      const redo = (id: string) =>
        within(screen.getByTestId(`clip-${id}`)).getByText(t('rc3_video_generate_one')).closest('button') as HTMLButtonElement;
      expect(redo('SH1').disabled).toBe(true);
      expect(redo('SH2').disabled).toBe(false);

      fireEvent.click(screen.getByText(t('rc3_video_generate')));
      await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true));
    });

    it('Keep prompt on the noted shot calls keep with its id', () => {
      open();

      fireEvent.click(within(screen.getByTestId('frame-text-changed-SH1')).getByText(t('rc3_video_prompt_keep')));

      expect(currentEditApi.keep).toHaveBeenCalledWith('SH1');
    });

    it('states how many clips will render and how many are kept (#1027 S16)', () => {
      open();

      // SH1 carries a note and waits; SH2 is current and kept; nothing else is queued.
      expect(screen.getByTestId('render-count').textContent).toBe(
        interpolate(t('rc3_video_render_count'), { count: 0, kept: 1 })
      );
    });

    it('shows a carried chip on a clip copied from an earlier plan (#1027 S15)', () => {
      show([plan({ framePrompts: pins })], [clip('SH1'), clip('SH2', { carriedFrom: { planId: 'plan-0' } })]);
      renderSection(redrawnFrames, editedBoard);

      expect(screen.getByTestId('clip-carried-SH2')).toBeTruthy();
      expect(screen.queryByTestId('clip-carried-SH1')).toBeNull();
    });

    it('the note clears once the pin matches the current frame text', () => {
      show([plan({ framePrompts: { ...pins, SH1: text('edited') } })], [clip('SH1'), clip('SH2')]);
      renderSection(redrawnFrames, editedBoard);

      expect(screen.queryByTestId('frame-text-changed-SH1')).toBeNull();
    });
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

    const redoOne = within(screen.getByTestId('clip-SH1')).getByText(t('rc3_video_regenerate')).closest('button') as HTMLButtonElement;
    const redoTwo = within(screen.getByTestId('clip-SH2')).getByText(t('rc3_video_generate_one')).closest('button') as HTMLButtonElement;
    expect(redoTwo.disabled).toBe(true);

    fireEvent.click(redoOne);
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', false));
  });

  it('shows the redo refusal', async () => {
    mockSubmitClip.mockResolvedValue({ success: false, error: 'already being generated' });
    show([plan()], [clip('SH1')]);
    renderSection();

    fireEvent.click(within(screen.getByTestId('clip-SH1')).getByText(t('rc3_video_regenerate')));

    // #1053 S16: on the shot's own row, not only above the list.
    await waitFor(() => expect(screen.getByTestId('clip-redo-error-SH1').textContent).toBe('already being generated'));
    expect(within(screen.getByTestId('clip-SH1')).getByTestId('clip-redo-error-SH1')).toBeTruthy();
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

describe('VideoSection draws (#1017 R3, D5)', () => {
  const redrawn = (extra: Partial<Rc3Clip> = {}) =>
    clip('SH1', {
      history: [
        { videoKey: 'v-old', videoUrl: 'https://cdn/old.mp4', taskId: 't', costUsd: 0.5, drawnAt: '2026-11-01T00:00:00Z' },
        { videoKey: null, videoUrl: null, taskId: 't2', costUsd: 0.4, drawnAt: null },
      ],
      ...extra,
    });

  it('shows no draw list for a clip that was never redrawn', () => {
    show([plan()], [clip('SH1')]);
    renderSection();
    expect(screen.queryByTestId('draws-SH1')).toBeNull();
  });

  it('counts only earlier draws that kept a file and badges the current one by default', () => {
    show([plan()], [redrawn()]);
    renderSection();
    expect(within(screen.getByTestId('draws-SH1')).getByText(interpolate(t('rc3_video_history'), { n: '1' }))).toBeTruthy();
    expect(screen.getByTestId('draw-used-current')).toBeTruthy();
    expect(screen.queryByTestId('draw-used-v-old')).toBeNull();
  });

  it('Use this draw on an earlier draw writes its key', async () => {
    show([plan()], [redrawn()]);
    renderSection();
    fireEvent.click(screen.getByTestId('draw-use-v-old'));
    await waitFor(() =>
      expect(mockMarkDraw).toHaveBeenCalledWith('p1', 'run-1', 'dir-1', 'sb-1', 'plan-12345678', 'SH1', 'v-old')
    );
  });

  it('badges the chosen earlier draw and Use this draw on the current one writes null', async () => {
    show([plan()], [redrawn({ chosenVideoKey: 'v-old' })]);
    renderSection();
    expect(screen.getByTestId('draw-used-v-old')).toBeTruthy();
    expect(screen.queryByTestId('draw-used-current')).toBeNull();
    fireEvent.click(screen.getByTestId('draw-use-current'));
    await waitFor(() => expect(mockMarkDraw.mock.calls[0][6]).toBeNull());
  });

  it('a pick that names no known draw leaves the badge on the current draw', () => {
    show([plan()], [redrawn({ chosenVideoKey: 'gone' })]);
    renderSection();
    expect(screen.getByTestId('draw-used-current')).toBeTruthy();
  });

  it('says so when the choice could not be saved', async () => {
    mockMarkDraw.mockRejectedValue(new Error('denied'));
    show([plan()], [redrawn()]);
    renderSection();
    fireEvent.click(screen.getByTestId('draw-use-v-old'));
    expect(await screen.findByText(t('rc3_video_draw_save_failed'))).toBeTruthy();
  });
});

describe('VideoSection plan selection (#1017 D2)', () => {
  const twoPlans = () =>
    show([plan({ id: 'newest' } as Partial<Rc3VideoPlan>), toRc3VideoPlan('older', 'run-1', 'dir-1', 'sb-1', { status: 'ready', storyboardDigest: 'sd1', plan: { script_hash: 'a', direction_hash: 'b', jobs }, generation: promptJobs() })]);

  it('shows the newest plan when none was picked', () => {
    twoPlans();
    renderSection();
    expect(watchedPlanId()).toBe('plan-12345678');
  });

  it('opens on the plan picked earlier, and reports a click', () => {
    twoPlans();
    const onSelectPlan = vi.fn();
    renderSection(approvedFrames, storyboard, { selectedPlanId: 'older', onSelectPlan });
    expect(watchedPlanId()).toBe('older');
    expect(onSelectPlan).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText('#1'));
    expect(onSelectPlan).toHaveBeenCalledWith('plan-12345678');
    expect(watchedPlanId()).toBe('plan-12345678');
  });

  it('falls back to the newest plan when the picked one is gone', () => {
    twoPlans();
    renderSection(approvedFrames, storyboard, { selectedPlanId: 'deleted' });
    expect(watchedPlanId()).toBe('plan-12345678');
  });

  it('reports a plan the PD just built', async () => {
    const onSelectPlan = vi.fn();
    renderSection(approvedFrames, storyboard, { onSelectPlan });
    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    fireEvent.click(screen.getByText(t('rc3_video_build')));
    await waitFor(() => expect(onSelectPlan).toHaveBeenCalledWith('new-plan'));
  });
});

describe('VideoSection clip prompts (#998)', () => {
  const edited = (extra: Partial<Rc3VideoPlan> = {}) =>
    plan({
      generation: promptJobs({ SH1: 'EDITED SH1' }),
      modelGeneration: promptJobs(),
      edited: true,
      promptRevision: 3,
      ...extra,
    });
  const row = (shot: string) => screen.getByTestId(`clip-${shot}`);
  const button = (scope: HTMLElement, key: Parameters<typeof t>[0]) =>
    within(scope).getByText(t(key)).closest('button') as HTMLButtonElement;

  it('shows each shot prompt before any clip exists', () => {
    show([plan()]);
    renderSection();

    expect(screen.getByTestId('prompt-SH1').textContent).toBe('PROMPT SH1');
    expect(screen.getByTestId('prompt-SH2').textContent).toBe('PROMPT SH2');
    expect(screen.queryByTestId('prompt-sent-SH1')).toBeNull();
  });

  it('shows "Sent with" only when the clip was sent a different prompt', () => {
    show([edited()], [clip('SH1'), clip('SH2')]);
    renderSection();

    expect(screen.getByTestId('prompt-SH1').textContent).toBe('EDITED SH1');
    expect(screen.getByTestId('prompt-sent-SH1').textContent).toContain('PROMPT SH1');
    expect(screen.queryByTestId('prompt-sent-SH2')).toBeNull();
  });

  it('opens the editor from the row, sends the prompt and reason, and closes on success', async () => {
    show([plan({ promptRevision: 3 })]);
    renderSection();
    expect(mockHookOptions).toHaveBeenLastCalledWith(
      expect.objectContaining({ planId: 'plan-12345678', baseRevision: 3, storyboardId: 'sb-1' })
    );

    fireEvent.click(button(row('SH1'), 'rc3_video_prompt_edit'));
    fireEvent.change(screen.getByLabelText(t('rc3_video_prompt_label')), { target: { value: 'New text' } });
    fireEvent.change(screen.getByLabelText(t('rc3_video_prompt_reason')), { target: { value: 'tone' } });
    fireEvent.click(screen.getByText(t('rc3_video_prompt_save')));

    await waitFor(() => expect(mockPromptEdit).toHaveBeenCalledWith('SH1', 'New text', 'tone'));
    await waitFor(() => expect(screen.queryByLabelText(t('rc3_video_prompt_label'))).toBeNull());
  });

  it('keeps length, references and shot id read-only: only the prompt has an input', () => {
    show([plan()]);
    renderSection();
    fireEvent.click(button(row('SH1'), 'rc3_video_prompt_edit'));

    expect(row('SH1').querySelectorAll('textarea')).toHaveLength(1);
    expect(row('SH1').textContent).toContain('8s');
    expect(row('SH1').textContent).toContain('Narin');
  });

  it('shows the error codes on the shot they belong to, and a notice on a conflict', () => {
    currentEditApi = editApi({ errorCodes: ['empty_text'], errorShotId: 'SH2', conflict: true });
    show([plan()]);
    renderSection();

    expect(within(row('SH2')).getByText(t('rc3_video_prompt_error_empty_text'))).toBeTruthy();
    expect(within(row('SH1')).queryByText(t('rc3_video_prompt_error_empty_text'))).toBeNull();
    expect(screen.getByText(t('rc3_video_prompt_conflict'))).toBeTruthy();
  });

  it('shows the edited badge, the original and Reset prompt only on the shot that differs', () => {
    show([edited()]);
    renderSection();

    expect(screen.getByTestId('prompt-edited-SH1')).toBeTruthy();
    expect(screen.queryByTestId('prompt-edited-SH2')).toBeNull();
    expect(within(row('SH1')).getByText(t('rc3_video_prompt_original'))).toBeTruthy();
    expect(within(row('SH1')).getByText('PROMPT SH1')).toBeTruthy();
    expect(within(row('SH2')).queryByText(t('rc3_video_prompt_original'))).toBeNull();
    expect(within(row('SH2')).queryByText(t('rc3_video_prompt_reset_shot'))).toBeNull();

    fireEvent.click(button(row('SH1'), 'rc3_video_prompt_reset_shot'));
    expect(currentEditApi.reset).toHaveBeenCalledWith('SH1');
  });

  it('Reset all prompts needs a confirm, and Cancel backs out', async () => {
    show([edited()]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_prompt_reset_all')));
    expect(currentEditApi.reset).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText(t('rc3_video_prompt_cancel')));
    expect(screen.getByText(t('rc3_video_prompt_reset_all'))).toBeTruthy();

    fireEvent.click(screen.getByText(t('rc3_video_prompt_reset_all')));
    fireEvent.click(screen.getByText(t('rc3_video_prompt_reset_all_yes')));
    await waitFor(() => expect(currentEditApi.reset).toHaveBeenCalledWith());
  });

  it('lists the edit log, newest first', () => {
    const at = null;
    const by = { id: 'u1', name: 'PD Kim' };
    show([
      edited({
        edits: [
          { kind: 'edit', shotId: 'SH1', jobId: 'VJ-SH1', before: 'a', after: 'b', reason: null, baseRevision: 0, newRevision: 1, by, at },
          { kind: 'reset_shot', shotId: 'SH2', jobId: 'VJ-SH2', before: 'a', after: 'b', reason: 'oops', baseRevision: 1, newRevision: 2, by, at },
        ],
      }),
    ]);
    renderSection();

    const items = screen.getByText(t('rc3_video_prompt_log')).parentElement?.querySelectorAll('li') ?? [];
    expect(items[0].textContent).toContain(interpolate(t('rc3_video_prompt_log_reset_shot'), { name: 'PD Kim', shot: 'SH2' }));
    expect(items[0].textContent).toContain('oops');
    expect(items[1].textContent).toContain(interpolate(t('rc3_video_prompt_log_edit'), { name: 'PD Kim', shot: 'SH1' }));
  });

  it('has no editor on a non-ready plan, a stale plan, or while a clip is queued, submitting or generating', () => {
    for (const [pl, clips] of [
      [plan({ status: 'review' }), []],
      [plan({ storyboardDigest: 'old' }), []],
      [plan(), [clip('SH1', { status: 'queued', videoUrl: null })]],
      [plan(), [clip('SH1', { status: 'submitting', videoUrl: null })]],
      [plan(), [clip('SH1', { status: 'generating', videoUrl: null })]],
    ] as Array<[Rc3VideoPlan, Rc3Clip[]]>) {
      cleanup();
      show([pl], clips);
      renderSection();
      expect(screen.queryByText(t('rc3_video_prompt_edit'))).toBeNull();
      expect(screen.queryByText(t('rc3_video_prompt_reset_all'))).toBeNull();
    }
    // The prompt itself is still readable.
    expect(screen.getByTestId('prompt-SH1')).toBeTruthy();
  });

  it('marks a clip made from an older prompt, keeps Redo on, and skips it in play-all', async () => {
    show([edited()], [clip('SH1'), clip('SH2')]);
    renderSection();

    expect(screen.getByTestId('clip-older-prompt-SH1').textContent).toBe(t('rc3_video_prompt_older'));
    expect(screen.queryByTestId('clip-older-prompt-SH2')).toBeNull();
    // Only the prompt changed: the frame / storyboard label stays off.
    expect(screen.queryByTestId('clip-stale-SH1')).toBeNull();
    expect(button(row('SH1'), 'rc3_video_regenerate').disabled).toBe(false);

    fireEvent.click(screen.getByText(t('rc3_video_play_all')));
    expect(screen.getByTestId('video-now-playing').textContent).toBe('SH2');
    fireEvent.click(button(row('SH1'), 'rc3_video_regenerate'));
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', false));
  });

  it('Generate does not resend a done clip that went stale (D8)', async () => {
    show([edited()], [clip('SH1'), clip('SH2', { status: 'failed', videoUrl: null })]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_generate')));
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true));
  });

  it('shows the sent text, roster and removed tags only for a bound clip whose text differs (#1005)', () => {
    const bound = clip('SH1', {
      imageBinding: true,
      sentPrompt: 'Image 1 is the opening frame.\n\nPROMPT SH1',
      imageRoster: [{ n: 1, role: 'start', assetId: null, name: null, kind: null }],
      unboundTags: ['ITEM:I_GONE'],
    });
    show([plan()], [bound, clip('SH2')]);
    renderSection();

    const panel = screen.getByTestId('binding-SH1');
    expect(panel.textContent).toContain('Image 1 is the opening frame.');
    expect(screen.getByTestId('binding-removed-SH1').textContent).toContain('ITEM:I_GONE');
    expect(screen.queryByTestId('binding-SH2')).toBeNull();
  });

  it('puts the image number on each reference thumbnail from the roster', () => {
    const bound = clip('SH1', {
      imageBinding: true,
      sentPrompt: 'x',
      imageRoster: [
        { n: 1, role: 'start', assetId: null, name: null, kind: null },
        { n: 2, role: 'sheet', assetId: 'CHAR:P1', name: 'P1', kind: 'character' },
      ],
    });
    show([plan()], [bound]);
    renderSection();

    expect(screen.getByTestId('image-number-SH1-CHAR:P1').textContent).toBe(t('rc3_video_binding_image_n').replace('{n}', '2'));
  });
});

/* eslint-disable mithril/no-raw-hangul -- Korean fixtures standing in for PD input and model output, not UI copy */
describe('VideoSection: language (#1010 D5, D8, D9)', () => {
  const fetchMock = vi.fn();
  const row = (shot: string) => screen.getByTestId(`clip-${shot}`);
  const textOf = (id: string) => screen.getByTestId(id).textContent;

  beforeEach(() => {
    fetchMock.mockReset().mockImplementation(async (_url: string, init: { body: string }) => {
      const { texts } = JSON.parse(init.body) as { texts: string[] };
      return {
        ok: true,
        json: async () => ({
          results: texts.map((text) => ({
            text: text === 'PROMPT SH1' ? '프롬프트 읽기' : text,
            cached: false,
            translated: text === 'PROMPT SH1',
          })),
        }),
      };
    });
    vi.stubGlobal('fetch', fetchMock);
  });

  it('in Korean the English prompt reads in Korean, and Show original brings back what is sent', async () => {
    show([plan()]);
    renderSection();
    expect(textOf('prompt-SH1')).toBe('PROMPT SH1');

    act(() => FakeIntersectionObserver.fireAll());

    await waitFor(() => expect(textOf('prompt-SH1')).toBe('프롬프트 읽기'));
    fireEvent.click(screen.getByTestId('rc3-show-original'));
    expect(textOf('prompt-SH1')).toBe('PROMPT SH1');
  });

  it('the Korean the PD wrote (promptSourceKo) is the reading and costs no translation call', async () => {
    show([plan({ promptSourceKo: { SH1: '내가 쓴 프롬프트' } })]);
    renderSection();

    expect(textOf('prompt-SH1')).toBe('내가 쓴 프롬프트');
    act(() => FakeIntersectionObserver.fireAll());
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const sent = fetchMock.mock.calls.flatMap((c) => JSON.parse(c[1].body).texts as string[]);
    expect(sent).not.toContain('PROMPT SH1');
  });

  it('the editor opens on the Korean the PD wrote when there is one, else on the stored prompt', () => {
    show([plan({ promptSourceKo: { SH1: '내가 쓴 프롬프트' } })]);
    renderSection();

    fireEvent.click(within(row('SH1')).getByText(t('rc3_video_prompt_edit')));
    expect((screen.getByLabelText(t('rc3_video_prompt_label')) as HTMLTextAreaElement).value).toBe('내가 쓴 프롬프트');

    cleanup();
    show([plan()]);
    renderSection();
    fireEvent.click(within(row('SH2')).getByText(t('rc3_video_prompt_edit')));
    expect((screen.getByLabelText(t('rc3_video_prompt_label')) as HTMLTextAreaElement).value).toBe('PROMPT SH2');
  });

  it('reads the text sent to Seedance too, and the toggle shows it as sent', async () => {
    const bound = clip('SH1', {
      imageBinding: true,
      sentPrompt: 'PROMPT SH1',
      providerPrompt: 'PROMPT SH1 older',
    });
    // sentPrompt differs from providerPrompt, so the binding panel is drawn.
    show([plan()], [bound, clip('SH2')]);
    renderSection();
    expect(textOf('sent-prompt-SH1')).toBe('PROMPT SH1');

    act(() => FakeIntersectionObserver.fireAll());

    await waitFor(() => expect(textOf('sent-prompt-SH1')).toBe('프롬프트 읽기'));
    fireEvent.click(screen.getByTestId('rc3-show-original'));
    expect(textOf('sent-prompt-SH1')).toBe('PROMPT SH1');
  });

  it('shows the flagged badge on a clip whose sent text had Korean, and nothing on old clips', () => {
    show(
      [plan()],
      [
        clip('SH1', { providerTextCheck: { hangulShare: 0.22, flagged: true } }),
        clip('SH2'),
      ]
    );
    renderSection();

    expect(textOf('lang-flag-SH1')).toBe(interpolate(t('rc3_language_flag'), { percent: '22' }));
    expect(screen.queryByTestId('lang-flag-SH2')).toBeNull();
  });

  it('an old plan with a Korean provider prompt shows it unchanged', () => {
    show([plan({ generation: promptJobs({ SH1: '병실에서 기사가 검을 든다' }) })]);
    renderSection();
    expect(textOf('prompt-SH1')).toBe('병실에서 기사가 검을 든다');
  });
});

describe('on-screen text badge (#1037 D10)', () => {
  const check = (ok: boolean | null) => ({
    expected: ['아빠, 오늘은 다리로 가지 마세요'],
    frames: [{ at: 0.5, seen: ['other words'] }],
    ok,
  });

  it('flags a clip whose writing was different and shows the expected line', () => {
    show([plan()], [clip('SH1', { sceneTextCheck: check(false) })]);
    renderSection();
    expect(screen.getByTestId('clip-scene-text-SH1').textContent).toContain(t('rc3_scene_text_mismatch'));
    expect(screen.getByTestId('clip-scene-text-expected-SH1').textContent).toContain("'아빠, 오늘은 다리로 가지 마세요'");
  });

  it('shows no badge for an exact, unread or unchecked clip', () => {
    show(
      [plan()],
      [clip('SH1', { sceneTextCheck: check(true) }), clip('SH2', { sceneTextCheck: check(null) }), clip('SH3')]
    );
    renderSection();
    for (const id of ['SH1', 'SH2', 'SH3']) expect(screen.queryByTestId(`clip-scene-text-${id}`)).toBeNull();
  });

  it('warns when the text card had no room', () => {
    show([plan()], [clip('SH1', { sceneTextNoRoom: true })]);
    renderSection();
    expect(screen.getByTestId('clip-scene-text-no-room-SH1').textContent).toBe(t('rc3_scene_text_no_room'));
    expect(screen.queryByTestId('clip-scene-text-SH1')).toBeNull();
  });
});
/* eslint-enable mithril/no-raw-hangul */

describe('VideoSection lip-sync (#1009)', () => {
  const row = (shot: string) => screen.getByTestId(`clip-${shot}`);

  it('shows the delivery tag input only on a shot that speaks a dialogue beat', () => {
    show([plan()]);
    renderSection();

    expect(within(row('SH2')).getByTestId('delivery-input-SH2')).toBeTruthy();
    expect(within(row('SH1')).queryByTestId('delivery-input-SH1')).toBeNull();
  });

  it('shows the saved tag, saves a changed one against the job, and clears with an empty one', async () => {
    show([plan({ dialogueDelivery: { 'VJ-SH2': '[angry]' } })]);
    renderSection();

    const input = within(row('SH2')).getByTestId('delivery-input-SH2') as HTMLInputElement;
    expect(input.value).toBe('[angry]');
    const save = within(row('SH2')).getByText(t('rc3_video_delivery_save')).closest('button') as HTMLButtonElement;
    expect(save.disabled).toBe(true);

    fireEvent.change(input, { target: { value: '[tearful]' } });
    await act(async () => fireEvent.click(save));
    expect(mockSaveDelivery).toHaveBeenCalledWith('p1', 'run-1', 'dir-1', 'sb-1', 'plan-12345678', 'VJ-SH2', '[tearful]');

    fireEvent.change(input, { target: { value: '' } });
    await act(async () => fireEvent.click(save));
    expect(mockSaveDelivery).toHaveBeenLastCalledWith('p1', 'run-1', 'dir-1', 'sb-1', 'plan-12345678', 'VJ-SH2', '');
  });

  it('says so when the tag could not be saved', async () => {
    mockSaveDelivery.mockRejectedValue(new Error('denied'));
    show([plan()]);
    renderSection();

    fireEvent.change(within(row('SH2')).getByTestId('delivery-input-SH2'), { target: { value: '[calm]' } });
    await act(async () =>
      fireEvent.click(within(row('SH2')).getByText(t('rc3_video_delivery_save')).closest('button') as HTMLButtonElement)
    );
    expect(within(row('SH2')).getByRole('alert').textContent).toBe(t('rc3_video_delivery_failed'));
  });

  it('offers no delivery tag while the plan is not ready', () => {
    show([plan({ status: 'review' })]);
    renderSection();
    expect(screen.queryByTestId('delivery-input-SH2')).toBeNull();
  });

  it('badges an applied clip, with the render count when it took more than one', () => {
    show(
      [plan()],
      [
        clip('SH1', { lipsyncStatus: 'applied' }),
        clip('SH2', { lipsyncStatus: 'applied', lipsyncAttempts: [{ attempt: 1, reason: 'wrong_line' }] }),
      ]
    );
    renderSection();

    const one = screen.getByTestId('lipsync-SH1');
    expect(one.dataset.status).toBe('applied');
    expect(one.textContent).toBe(t('rc3_video_lipsync_applied'));
    expect(screen.getByTestId('lipsync-SH2').textContent).toContain(
      interpolate(t('rc3_video_lipsync_renders'), { n: '2' })
    );
  });

  it('badges a fallback with its reason and renders, and a skip with its reason', () => {
    show(
      [plan()],
      [
        clip('SH1', {
          lipsyncStatus: 'fallback',
          lipsyncReason: 'budget',
          lipsyncAttempts: [{ attempt: 1, reason: 'sync_over_80ms' }],
        }),
        clip('SH2', { lipsyncStatus: 'skipped', lipsyncReason: 'line_too_long' }),
      ]
    );
    renderSection();

    const fallback = screen.getByTestId('lipsync-SH1');
    expect(fallback.dataset.status).toBe('fallback');
    expect(fallback.textContent).toContain(t('rc3_video_lipsync_reason_budget'));
    const skipped = screen.getByTestId('lipsync-SH2');
    expect(skipped.dataset.status).toBe('skipped');
    expect(skipped.textContent).toContain(t('rc3_video_lipsync_reason_line_too_long'));
    expect(skipped.textContent).not.toContain('×');
  });

  it('shows the measured line and the limit on a line_too_long skip, and not on other reasons', () => {
    show(
      [plan()],
      [
        clip('SH1', {
          lipsyncStatus: 'skipped',
          lipsyncReason: 'line_too_long',
          lipsyncFit: { lineSec: 4.35, limitSec: 4 },
        }),
        clip('SH2', {
          lipsyncStatus: 'skipped',
          lipsyncReason: 'multi_speaker',
          lipsyncFit: { lineSec: 4.35, limitSec: 4 },
        }),
      ]
    );
    renderSection();

    expect(screen.getByTestId('lipsync-SH1-fit').textContent).toContain(
      interpolate(t('rc3_video_lipsync_fit'), { line: '4.3', limit: '4.0' })
    );
    expect(screen.queryByTestId('lipsync-SH2-fit')).toBeNull();
  });

  it('shows an unknown reason code as written, and no badge for an older clip', () => {
    show([plan()], [clip('SH1'), clip('SH2', { lipsyncStatus: 'fallback', lipsyncReason: 'new_reason' })]);
    renderSection();

    expect(screen.queryByTestId('lipsync-SH1')).toBeNull();
    expect(screen.getByTestId('lipsync-SH2').textContent).toContain('new_reason');
  });
});


describe('dialogue fit (#1030 R7, R8)', () => {
  const fit = {
    SH2: { mode: 'lipsync' as const, lineSec: 6.2, plannedSec: 5, minSec: 10, lengthSec: 10 },
    SH1: { mode: 'lipsync' as const, lineSec: 2.0, plannedSec: 8, minSec: 5, lengthSec: 8 },
  };

  it('lists only the shots lengthened for dialogue, with the link to the beat', () => {
    const onShortenLine = vi.fn();
    show([plan({ dialogueFit: fit })]);
    renderSection(approvedFrames, storyboard, { onShortenLine });

    const panel = screen.getByTestId('dialogue-lengthened');
    expect(within(panel).getByText(interpolate(t('rc3_video_dialogue_lengthened'), { n: '1' }))).toBeTruthy();
    expect(
      within(panel).getByText(
        interpolate(t('rc3_video_dialogue_row'), { shot: 'SH2', line: '6.2', planned: '5', length: '10' })
      )
    ).toBeTruthy();
    expect(screen.queryByTestId('dialogue-lengthened-SH1')).toBeNull();
    fireEvent.click(screen.getByTestId('dialogue-shorten-SH2'));
    expect(onShortenLine).toHaveBeenCalledWith('B2');
  });

  it('shows the too-long panel with each shot, its limit and the link', () => {
    const onShortenLine = vi.fn();
    show([
      plan({
        status: 'failed',
        generation: null,
        planChecks: ['DIALOGUE_TOO_LONG'],
        dialogueTooLong: [{ shotId: 'SH2', beatIds: ['B2'], lineSec: 12, limitSec: 11.16 }],
        error: { stage: null, message: 'DIALOGUE_TOO_LONG: SH2' },
      }),
    ]);
    renderSection(approvedFrames, storyboard, { onShortenLine });

    const panel = screen.getByTestId('dialogue-too-long');
    expect(within(panel).getByText(t('rc3_video_dialogue_too_long_title'))).toBeTruthy();
    expect(
      within(panel).getByText(interpolate(t('rc3_video_dialogue_too_long_row'), { shot: 'SH2', line: '12', limit: '11.2' }))
    ).toBeTruthy();
    expect(within(panel).getByText(t('rc3_video_dialogue_or_redirect'))).toBeTruthy();
    fireEvent.click(within(panel).getByText(t('rc3_video_dialogue_shorten')));
    expect(onShortenLine).toHaveBeenCalledWith('B2');
  });

  it('an old plan with no dialogue fields shows neither panel', () => {
    show([plan()]);
    renderSection();
    expect(screen.queryByTestId('dialogue-lengthened')).toBeNull();
    expect(screen.queryByTestId('dialogue-too-long')).toBeNull();
  });

  describe('voice line (#1033 D12)', () => {
    const voice = rc3CharacterVoices('male')[0];
    const speakerVoices = {
      voices: { C_A: voice.id },
      picks: {},
      nameOf: (id: string) => (id === voice.id ? voice.name : null),
    };

    it('names the speaker voice of each listed shot and links to that character', () => {
      const onChangeVoice = vi.fn();
      show([plan({ dialogueFit: fit })]);
      renderSection(approvedFrames, storyboard, { speakerVoices, onChangeVoice });

      const line = screen.getByTestId('dialogue-voice-SH2-C_A');
      expect(line.textContent).toContain(interpolate(t('rc3_video_dialogue_voice'), { speaker: 'C_A', voice: voice.name }));
      fireEvent.click(screen.getByTestId('dialogue-change-voice-SH2-C_A'));
      expect(onChangeVoice).toHaveBeenCalledWith('C_A');
    });

    it('badges a clip whose recorded voice is not the speaker voice now (#1033 R7)', () => {
      const other = rc3CharacterVoices('male').find((v) => v.id !== voice.id) as { id: string };
      const recorded = { lipsyncVoice: { speaker: 'C_A', voiceId: other.id }, voiceList: 'rc3-v1' } as Partial<Rc3Clip>;
      show([plan()], [clip('SH2', recorded)]);
      renderSection(approvedFrames, storyboard, { speakerVoices });
      expect(screen.getByTestId('clip-voice-changed-SH2')).toBeTruthy();
      cleanup();

      show([plan()], [clip('SH2', { ...recorded, lipsyncVoice: { speaker: 'C_A', voiceId: voice.id } } as Partial<Rc3Clip>)]);
      renderSection(approvedFrames, storyboard, { speakerVoices });
      expect(screen.queryByTestId('clip-voice-changed-SH2')).toBeNull();
    });

    it('shows no voice line before the voices have loaded or for a speaker with no voice', () => {
      show([plan({ dialogueFit: fit })]);
      renderSection(approvedFrames, storyboard, { speakerVoices: null, onChangeVoice: vi.fn() });
      expect(screen.queryByTestId('dialogue-voices-SH2')).toBeNull();
      cleanup();
      renderSection(approvedFrames, storyboard, { speakerVoices: { ...speakerVoices, voices: {} } });
      expect(screen.queryByTestId('dialogue-voices-SH2')).toBeNull();
    });

    it('shows the name read only when there is no link handler', () => {
      show([plan({ dialogueFit: fit })]);
      renderSection(approvedFrames, storyboard, { speakerVoices });
      expect(screen.getByTestId('dialogue-voice-SH2-C_A')).toBeTruthy();
      expect(screen.queryByTestId('dialogue-change-voice-SH2-C_A')).toBeNull();
    });
  });

  it('without a link handler the rows show but no button', () => {
    show([plan({ dialogueFit: fit })]);
    renderSection();
    expect(screen.getByTestId('dialogue-lengthened-SH2')).toBeTruthy();
    expect(screen.queryByTestId('dialogue-shorten-SH2')).toBeNull();
  });
});
