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
const mockSaveBudget = vi.fn();
const mockCancelClip = vi.fn();
const mockPromptEdit = vi.fn();
const mockHookOptions = vi.fn();
const mockSaveDelivery = vi.fn();
const mockMarkDraw = vi.fn();
const mockVoiceChecked = vi.fn();
const revoiceFlag = { on: false };

vi.mock('@/lib/rc3/rc3Audio', () => ({ isRc3RevoiceEnabled: () => revoiceFlag.on }));

// Owner decision R3: the server's switches (cost rates) and the Voice Bible; null and empty keep every other test.
const mockConfig: { value: Record<string, unknown> | null } = { value: null };
vi.mock('@/lib/rc3/useRc3Config', async () => {
  const actual = await vi.importActual<typeof import('@/lib/rc3/useRc3Config')>('@/lib/rc3/useRc3Config');
  return { ...actual, useRc3Config: () => mockConfig.value };
});
const voiceBible: { profiles: unknown[]; calls: unknown[][] } = { profiles: [], calls: [] };
vi.mock('../../services/firestore/rc3VoiceBible', async () => {
  const actual = await vi.importActual<typeof import('../../services/firestore/rc3VoiceBible')>(
    '../../services/firestore/rc3VoiceBible'
  );
  return {
    ...actual,
    subscribeToRc3VoiceBible: (...args: unknown[]) => {
      voiceBible.calls.push(args);
      (args[2] as (profiles: unknown[]) => void)(voiceBible.profiles);
      return () => {};
    },
  };
});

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
    saveRc3PlanBudget: (...args: unknown[]) => mockSaveBudget(...args),
    markRc3ClipVoiceChecked: (...args: unknown[]) => mockVoiceChecked(...args),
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

import { overallClipProgress, VideoSection } from './VideoSection';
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
  mockSaveBudget.mockReset().mockResolvedValue(undefined);
  mockSubmitClip.mockReset().mockResolvedValue({ success: true, jobId: 'cj' });
  mockCancelClip.mockReset().mockResolvedValue({ success: true });
  mockPromptEdit.mockReset().mockResolvedValue({ success: true, promptRevision: 1 });
  mockHookOptions.mockReset();
  mockSaveDelivery.mockReset().mockResolvedValue(undefined);
  mockMarkDraw.mockReset().mockResolvedValue(undefined);
  mockVoiceChecked.mockReset().mockResolvedValue(undefined);
  currentEditApi = editApi();
  show([]);
});
afterEach(cleanup);

describe('VideoSection', () => {
  it('lists out-of-date clips and finished videos of the plan only while fact synchronisation is on (Slice 6)', async () => {
    const fetchMock = vi.fn(async (_url: RequestInfo | URL) => new Response(JSON.stringify({
      status: 'stale',
      direction: { layer: 'direction', id: 'direction', status: 'current', causes: [], offers: [] },
      clips: [{ layer: 'clip', id: 'SH1', status: 'stale', causes: [{ kind: 'voice' }], offers: [{ action: 'revoice_clip', paid: true }] }],
      cuts: [],
    })));
    vi.stubGlobal('fetch', fetchMock);
    try {
      show([plan()], [clip('SH1'), clip('SH2')]);
      const off = renderSection();
      expect(screen.queryByTestId('plan-fact-sync')).toBeNull();
      expect(fetchMock).not.toHaveBeenCalled();
      off.unmount();

      mockConfig.value = { factSync: true };
      renderSection();
      const item = await screen.findByTestId('plan-fact-sync-item');
      expect(item.dataset.layer).toBe('clip');
      expect(String(fetchMock.mock.calls[0][0])).toBe(
        '/api/rc4-fact-sync?projectId=p1&runId=run-1&directionId=dir-1&storyboardId=sb-1&planId=plan-12345678');
      expect(screen.getByTestId('plan-fact-sync-offer').dataset.paid).toBe('true');
    } finally {
      mockConfig.value = null;
      vi.unstubAllGlobals();
    }
  });

  describe('a clip waits for its own picture only (stage 6, the server switch)', () => {
    const open = [frame('SH1', 0), frame('SH2', 1, false)];
    const redo = (id: string) => screen.getByTestId(`clip-redo-${id}`) as HTMLButtonElement;
    const generate = () => screen.getByText(t('rc3_video_generate')).closest('button') as HTMLButtonElement;
    beforeEach(() => {
      mockConfig.value = { clipFromApproved: true };
    });
    afterEach(() => {
      mockConfig.value = null;
    });

    it('off: one open picture holds every clip, and nothing is said about it, as before', () => {
      mockConfig.value = {};
      show([plan({ goingOn: {} })]);
      renderSection(open);
      expect([redo('SH1').disabled, redo('SH2').disabled, generate().disabled]).toEqual([true, true, true]);
      expect(screen.queryByTestId('clip-waits-SH2')).toBeNull();
      expect(screen.queryByTestId('clips-waiting')).toBeNull();
    });

    it('holds the clip of the open picture, says why, and makes the other', async () => {
      const go = vi.fn();
      show([plan({ goingOn: {} })]);
      renderSection(open, storyboard, { onGoStoryboard: go });
      expect([redo('SH1').disabled, redo('SH2').disabled]).toEqual([false, true]);
      expect(screen.queryByTestId('clip-waits-SH1')).toBeNull();
      expect(screen.getByTestId('clip-waits-SH2').textContent).toContain(t('rc4_clip_waits_own'));
      expect(screen.getByTestId('clips-waiting').textContent).toBe(interpolate(t('rc4_clip_waits_count'), { n: 1 }));
      fireEvent.click(within(screen.getByTestId('clip-waits-SH2')).getByRole('button', { hidden: true }));
      expect(go).toHaveBeenCalled();
      fireEvent.click(generate());
      await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', true, undefined, { chainCount: 1 }));
    });

    it('holds also the clip that goes straight on from it; without a record, the next one', () => {
      const first = [frame('SH1', 0, false), frame('SH2', 1)];
      for (const [goingOn, held] of [[{ SH2: 'SH1' }, true], [undefined, true], [{}, false]] as const) {
        show([plan({ goingOn: goingOn as Record<string, string> | undefined })]);
        const view = renderSection(first);
        expect(redo('SH2').disabled).toBe(held);
        expect(Boolean(screen.queryByTestId('clip-waits-SH2'))).toBe(held);
        expect(generate().disabled).toBe(held);
        view.unmount();
      }
    });

    it('holds a picture whose last try to draw it as approved was stopped', () => {
      show([plan({ goingOn: {} })]);
      renderSection([frame('SH1', 0), { ...frame('SH2', 1), approvedPicture: { status: 'held', imageKey: 'key-SH2' } }]);
      expect(redo('SH2').disabled).toBe(true);
    });

    it('holds a picture drawn from other positions than its shot has now', () => {
      const schema = 'rc4.staging_versions.v1';
      const now = { ...direction, stagingRecord: { schema, digest: 'd', shots: { SH1: 'a', SH2: 'new' }, changed: {} } } as Rc3Direction;
      const drawn = (id: string, order: number, digest: string) => ({ ...frame(id, order), stagingShot: { schema, digest, imageKey: `key-${id}` } });
      show([plan({ goingOn: {} })]);
      renderSection([drawn('SH1', 0, 'a'), drawn('SH2', 1, 'old')], storyboard, { direction: now });
      expect([redo('SH1').disabled, redo('SH2').disabled]).toEqual([false, true]);
      expect(screen.getByTestId('clip-waits-SH2')).toBeTruthy();
    });

    it('goes on to the next clip when the server knows of a picture that is not ready', async () => {
      mockSubmitClip.mockResolvedValueOnce({ success: false, error: 'x', code: 'CLIP_WAITS_FOR_PICTURE' });
      show([plan({ goingOn: {} })]);
      renderSection();
      fireEvent.click(generate());
      await waitFor(() => expect(screen.getByTestId('clip-waits-SH1')).toBeTruthy());
      fireEvent.click(generate());
      await waitFor(() => expect(mockSubmitClip).toHaveBeenLastCalledWith('SH2', true, undefined, { chainCount: 1 }));
    });

    it('says nothing of a text compared for another picture', () => {
      const early = [{ code: 'person_too_early', whoName: 'Jun' }];
      show([plan({ goingOn: {}, modelGeneration: promptJobs({ SH1: 'before' }), promptWarnings: { SH1: { imageKey: 'older', found: early } } })], [
        clip('SH2', { approvedClip: { found: [], instruction: early } }),
      ]);
      renderSection();
      expect(screen.queryByTestId('clip-text-warning-SH1')).toBeNull();
      expect(screen.getByTestId('clip-text-warning-SH2').textContent).toContain(t('rc4_clip_text_warning_ai'));
    });

    it('says that planning needs every picture', () => {
      renderSection(open);
      expect(screen.getByTestId('video-plan-needs-pictures').textContent).toContain(t('rc4_clip_plan_needs_all'));
    });

    it('says what stopped a clip and what an edited instruction says otherwise', () => {
      const early = { code: 'person_too_early', hold: true, whoName: 'Jun' };
      show(
        [plan({ goingOn: {}, modelGeneration: promptJobs({ SH1: 'before' }), promptWarnings: { SH1: { imageKey: 'key-SH1', found: [{ code: 'door_state', doorName: 'Front door', approved: 'closed', told: 'open' }] } } })],
        [clip('SH2', { status: 'failed', videoUrl: null, error: { code: 'CLIP_NOT_AS_APPROVED', message: 'CLIP_NOT_AS_APPROVED: x' }, approvedClip: { found: [early] } })]
      );
      renderSection();
      expect(screen.getByTestId('clip-SH2').textContent).toContain(t('rc4_clip_held'));
      expect(screen.getByTestId('clip-approved-found-SH2').textContent).toBe(interpolate(t('rc4_clip_found_too_early'), { who: 'Jun' }));
      expect(screen.getByTestId('clip-text-found-SH1').textContent).toBe(
        interpolate(t('rc4_clip_found_door'), { door: 'Front door', approved: t('rc4_positions_door_closed'), told: t('rc4_positions_door_open') })
      );
    });
  });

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

  it('keeps Build plan off until the plans are answered, and says when they cannot be read', () => {
    let read: (p: Rc3VideoPlan[], answered?: boolean) => void = () => {};
    let fail: (e: Error) => void = () => {};
    mockSubscribePlans.mockImplementation(
      (_p: string, _r: string, _d: string, _s: string, cb: typeof read, onError: typeof fail) => {
        read = cb;
        fail = onError;
        return () => {};
      }
    );
    renderSection();
    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    const build = screen.getByText(t('rc3_video_build')).closest('button') as HTMLButtonElement;
    for (const unanswered of [false, true]) {
      if (unanswered) act(() => read([], false));
      expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_video_loading'));
      expect(screen.queryByText(t('rc3_video_none'))).toBeNull();
      expect(build.disabled).toBe(true);
    }
    act(() => read([], true));
    expect(screen.getByText(t('rc3_video_none'))).toBeTruthy();
    expect(build.disabled).toBe(false);
    act(() => fail(new Error('denied')));
    expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_read_failed'));
    expect(build.disabled).toBe(true);
  });

  it('keeps Generate off, and counts nothing to make, until the clips are answered', () => {
    show([plan()]);
    let read: (c: Rc3Clip[], answered?: boolean) => void = () => {};
    let fail: (e: Error) => void = () => {};
    mockSubscribeClips.mockImplementation(
      (_p: string, _r: string, _d: string, _s: string, _plan: string, cb: typeof read, onError: typeof fail) => {
        read = cb;
        fail = onError;
        return () => {};
      }
    );
    renderSection();
    const generate = () => screen.getByText(t('rc3_video_generate')).closest('button') as HTMLButtonElement;
    expect(generate().disabled).toBe(true);
    expect(screen.queryByTestId('render-count')).toBeNull();
    act(() => read([], true));
    expect(generate().disabled).toBe(false);
    expect(screen.getByTestId('render-count')).toBeTruthy();
    act(() => fail(new Error('denied')));
    expect(generate().disabled).toBe(true);
    expect(screen.getByTestId('clips-unreadable').textContent).toBe(t('rc3_read_failed'));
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
    expect(detail.textContent).not.toContain('AUDIO_MEASUREMENT_MISSING'); // the sentence, never the code
    expect(within(detail).getByText(t('rc3_video_waived_note'))).toBeTruthy();
    expect(within(detail).getByText(t('rc3_video_checks_clean'))).toBeTruthy();
  });

  it("Phase B review M-4: a plan CC-3 refused in the worker reads in the page's words", () => {
    show([plan({ status: 'failed', generation: null, errorCode: 'step3_changed',
                 error: { stage: null, message: 'raw english refusal' } })]);
    renderSection();
    expect(document.body.textContent).toContain(t('rc3_job_refused_step3_changed'));
    expect(screen.queryByText(/raw english refusal/)).toBeNull();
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

    expect(screen.getByText(/NEEDS_LOOK/)).toBeTruthy();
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

  it('shows how a voiced line was directed (audio V2)', () => {
    show([plan()], [
      clip('SH1', { lipsyncDelivery: { spoken: '[calm] Wait. [panicked] Run!', voiceSettings: { speed: 1.1 }, seed: 7 } }),
      clip('SH2'),
    ]);
    renderSection();
    expect(screen.getByTestId('clip-delivery-SH1').textContent).toBe(
      `${t('rc3_video_delivery')}: [calm] Wait. [panicked] Run! (speed 1.1)`
    );
    expect(screen.queryByTestId('clip-delivery-SH2')).toBeNull();
  });

  it('shows how the other speakers of a shot were directed', () => {
    show([plan()], [
      clip('SH1', {
        lipsyncVoices: [
          { speaker: 'P1', voiceId: 'v1' },
          { speaker: 'P2', voiceId: 'v2', directed: { spoken: '[tender][whispers] I missed you.' } },
        ],
      }),
      clip('SH2'),
    ]);
    renderSection();
    expect(screen.queryByTestId('clip-delivery-SH1-0')).toBeNull();
    expect(screen.getByTestId('clip-delivery-SH1-1').textContent).toContain('[tender][whispers] I missed you.');
    expect(screen.queryByTestId('clip-delivery-SH2-1')).toBeNull();
  });

  it('shows the line language and flags romanised Korean (audio V3)', () => {
    show([plan()], [
      clip('SH1', { lipsyncLanguage: { primary: 'en', secondary: ['ko'], flags: { romanisedKorean: ['oppa'] } } }),
      clip('SH2', { lipsyncLanguage: { primary: 'ko', secondary: [] } }),
    ]);
    renderSection();
    expect(screen.getByTestId('clip-language-SH1').textContent).toBe(
      `${t('rc3_video_language')}: en + ko${interpolate(t('rc3_video_romanised_korean'), { words: 'oppa' })}`
    );
    expect(screen.getByTestId('clip-language-SH2').textContent).toBe(`${t('rc3_video_language')}: ko`);
    expect(screen.queryByTestId('clip-romanised-SH2')).toBeNull();
  });

  it('shows where the timing came from, its error, and a closed-mouth fallback (audio V4)', () => {
    show([plan()], [
      clip('SH1', {
        lipsyncTiming: { source: 'alignment', alignmentLoss: 0.123, onsetErrorMs: { medianMs: 30, p95Ms: 84.6, words: 6 } },
      }),
      clip('SH2', {
        lipsyncTiming: { source: 'placed-alignment', alignmentLoss: null, onsetErrorMs: null },
        lipsyncFallback: 'closed_mouth',
      }),
    ]);
    renderSection();
    expect(screen.getByTestId('clip-timing-SH1').textContent).toBe(
      `${interpolate(t('rc3_video_timing'), { source: t('rc3_video_timing_alignment') })} · ${interpolate(
        t('rc3_video_timing_loss'),
        { loss: '0.12' }
      )} · ${interpolate(t('rc3_video_timing_onset'), { median: 30, p95: 85 })}`
    );
    expect(screen.getByTestId('clip-timing-SH2').textContent).toBe(
      `${interpolate(t('rc3_video_timing'), { source: t('rc3_video_timing_placed_alignment') })}${t(
        'rc3_video_fallback_closed_mouth'
      )}`
    );
  });

  it('shows the measured audio of a clip, and why it was not measured (audio V5)', () => {
    show([plan()], [
      clip('SH1', {
        audioQa: {
          level: 'warn', measuredAt: 'x', tool: 'ffmpeg', calibrated: false, error: null,
          checks: [
            { kind: 'true_peak', level: 'ok', value: -3.2, target: -1, message: 'm' },
            { kind: 'truncation', level: 'warn', value: 0.05, target: 0.1, message: 'm' },
          ],
        },
      }),
      clip('SH2', { audioQa: { level: 'warn', measuredAt: 'x', tool: 'ffmpeg', calibrated: false, checks: [], error: 'ffmpeg exited 1' } }),
    ]);
    renderSection();
    expect(screen.getByTestId('clip-audio-qa-SH1').textContent).toBe(
      `${interpolate(t('rc3_audio_qa'), { level: t('rc3_audio_qa_level_warn') })} · ${interpolate(
        t('rc3_audio_qa_truncation'),
        { value: '0.1', target: '0.1' }
      )}`
    );
    expect(screen.getByTestId('clip-audio-qa-SH2').textContent).toBe(
      interpolate(t('rc3_audio_qa_failed'), { error: 'ffmpeg exited 1' })
    );
  });

  it('re-voices a finished clip with a raw render, only with the flag (audio V5)', async () => {
    const withRaw = clip('SH1', { rawVideoKey: 'raw-SH1' });
    show([plan()], [withRaw, clip('SH2')]);
    renderSection();
    expect(screen.queryByTestId('clip-revoice-SH1')).toBeNull();
    cleanup();
    revoiceFlag.on = true;
    try {
      show([plan()], [withRaw, clip('SH2', { revoice: { status: 'failed', error: { code: 'x', message: 'no line' } } })]);
      renderSection();
      expect(screen.queryByTestId('clip-revoice-SH2')).toBeNull(); // no raw render
      fireEvent.click(screen.getByTestId('clip-revoice-SH1'));
      await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', false, { reason: 're-voiced by the PD' }));
      expect(screen.getByTestId('clip-revoice-status-SH2').textContent).toBe(
        interpolate(t('rc3_video_revoice_failed'), { error: 'no line' })
      );
      cleanup();
      show([plan()], [clip('SH1', { rawVideoKey: 'raw-SH1', revoice: { status: 'running' } }), clip('SH2')]);
      renderSection();
      expect((screen.getByTestId('clip-revoice-SH1') as HTMLButtonElement).disabled).toBe(true);
      expect(screen.getByTestId('clip-revoice-status-SH1').textContent).toBe(t('rc3_video_revoice_running'));
      cleanup();
      // Phase B review M-4: a re-voice CC-3 refused in the worker reads in the page's words.
      show([plan()], [withRaw, clip('SH2', { revoice: { status: 'failed',
                                                         error: { code: 'step3_changed', message: 'raw english' } } })]);
      renderSection();
      expect(screen.getByTestId('clip-revoice-status-SH2').textContent).toBe(
        interpolate(t('rc3_video_revoice_failed'), { error: t('rc3_job_refused_step3_changed') })
      );
    } finally {
      revoiceFlag.on = false;
    }
  });

  it('lists the dialogue record and the lines a clip laid (audio V6)', () => {
    const line = (lineId: string, role: string, extra: Record<string, unknown> = {}) => ({
      lineId, beatIds: [lineId], shotId: 'SH1', clipShotId: 'SH1', jobId: 'J1', order: 0, speaker: 'C_A',
      delivery: 'spoken', text: 'Run!', onScreen: true, interrupts: null, pauses: 0, role, language: 'en',
      addressee: 'C_B', listeners: ['C_B'], reactions: [], issues: [], ...extra,
    });
    show(
      [plan({ dialogueRecord: { lines: [line('B1', 'lipsync'), line('B2', 'offscreen', { speaker: 'C_B', interrupts: 'B1', issues: ['SECOND_SPEAKER_ON_SCREEN'] })], issues: 1 } as never })],
      [clip('SH1', {
        dialogueLayers: {
          mode: 'after_lipsync',
          placed: [{ lineId: 'B2', speaker: 'C_B', voiceId: 'v', startSec: 1.7, endSec: 2.7 }],
          overflow: [{ lineId: 'B3', speaker: 'C_A', reason: 'does_not_fit' }],
        },
      })]
    );
    renderSection();
    expect(screen.getByTestId('dialogue-record').querySelector('summary')?.textContent).toBe(
      interpolate(t('rc3_dialogue_record'), { lines: 2, issues: 1 })
    );
    expect(screen.getByTestId('dialogue-role-B1').textContent).toBe(t('rc3_dialogue_role_lipsync'));
    expect(screen.getByTestId('dialogue-line-B2').textContent).toContain(interpolate(t('rc3_dialogue_interrupts'), { line: 'B1' }));
    expect(screen.getByTestId('dialogue-issue-B2').textContent).toBe(t('rc3_dialogue_issue_second_speaker'));
    expect(screen.getByTestId('clip-layers-SH1').textContent).toBe(
      `${interpolate(t('rc3_video_layers'), { lines: 'B2 (C_B) 1.7-2.7s' })}${interpolate(t('rc3_video_layers_overflow'), { lines: 'B3' })}`
    );
  });

  it('Generate starts the chain at the first shot without a finished clip', async () => {
    show([plan()], [clip('SH1')]);
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_generate')));

    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true, undefined, { chainCount: 1 }));
  });

  it('tells the paid dialog how many clips the chain makes: every shot without a clip, a failed one counted again', async () => {
    show([plan()], []);
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_video_generate')));
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH1', true, undefined, { chainCount: 2 }));
  });

  it('offers a silent draft when Generate is refused because the voice provider is not ready (audit P0.1)', async () => {
    show([plan()], [clip('SH1')]);
    mockSubmitClip.mockResolvedValueOnce({
      success: false,
      code: 'AUDIO_PROVIDER_UNAVAILABLE',
      error: 'ElevenLabs rejected the API key (invalid_api_key). Nothing was rendered or charged.',
    });
    renderSection();

    fireEvent.click(screen.getByText(t('rc3_video_generate')));
    await waitFor(() => expect(screen.getByTestId('clip-audio-blocked')).toBeTruthy());

    fireEvent.click(screen.getByTestId('clip-generate-silent-draft'));
    await waitFor(() =>
      expect(mockSubmitClip).toHaveBeenLastCalledWith('SH2', true, undefined, { audioMode: 'silent_draft', chainCount: 1 })
    );
    await waitFor(() => expect(screen.queryByTestId('clip-audio-blocked')).toBeNull());
  });

  it('marks a silent-draft plan', () => {
    show([plan({ audioMode: 'silent_draft' })]);
    renderSection();
    expect(screen.getByTestId('plan-silent-draft').textContent).toBe(t('rc3_video_silent_draft_badge'));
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

  it('warns when the plan runs over the target, and only with that warning (batch 2)', () => {
    show([plan({ totalSec: 140, targetSec: 60, planWarnings: ['OVER_TARGET'] })]);
    renderSection();
    expect(screen.getByTestId('plan-over-target').textContent).toBe(
      interpolate(t('rc3_video_over_target'), { total: 140, target: 60 })
    );
    cleanup();

    show([plan()]);
    renderSection();
    expect(screen.queryByTestId('plan-over-target')).toBeNull();
  });

  it('shows how the frame reached Seedance and the kept last frame (batch 2)', () => {
    show(
      [plan()],
      [
        clip('SH1', {
          imageBinding: true,
          frameMode: 'first_frame',
          frameModeReason: null,
          lastFrameUrl: 'https://cdn/SH1.last.jpg',
        }),
        clip('SH2', { imageBinding: true, frameMode: 'omni_reference', frameModeReason: 'character_not_in_frame' }),
      ]
    );
    renderSection();
    expect(screen.getByTestId('frame-mode-SH1').textContent).toBe(`(${t('rc3_video_first_frame_bound')})`);
    expect(screen.getByTestId('sheets-not-sent-SH1')).toBeTruthy();
    expect(screen.getByTestId('last-frame-SH1').querySelector('img')?.getAttribute('src')).toBe(
      'https://cdn/SH1.last.jpg'
    );
    expect(screen.getByTestId('frame-mode-SH2').textContent).toBe(
      `(${interpolate(t('rc3_video_reference_mode'), { reason: t('rc3_video_mode_reason_character_not_in_frame') })})`
    );
    expect(screen.queryByTestId('sheets-not-sent-SH2')).toBeNull();
    expect(screen.queryByTestId('last-frame-SH2')).toBeNull();
  });

  it('shows how each dialogue shot was timed to its line, and lines that fit nothing (batch 10)', () => {
    show([
      plan({
        speechTiming: { SH1: { lineSec: 6.2, lengthenedFrom: 5 }, SH2: { lineSec: 2.1, lengthenedFrom: null } },
        speechTooLong: ['SH3'],
        planWarnings: ['SPEECH_DOES_NOT_FIT'],
      }),
    ]);
    renderSection();
    expect(screen.getByTestId('speech-fit-SH1').textContent).toBe(
      interpolate(t('rc3_video_speech_lengthened'), { line: 6.2, from: 5 })
    );
    expect(screen.getByTestId('speech-fit-SH2').textContent).toBe(interpolate(t('rc3_video_speech_fits'), { line: 2.1 }));
    expect(screen.getByTestId('plan-speech-too-long').textContent).toBe(
      interpolate(t('rc3_video_speech_too_long'), { shots: 'SH3' })
    );
  });

  it('says when a clip reused an earlier clip with the same inputs (batch 13)', () => {
    show([plan()], [clip('SH1', { reusedFrom: { runId: 'r0', planId: 'p0', shotId: 'SH1', jobId: 'j0' } })]);
    renderSection();
    expect(screen.getByTestId('clip-reused-SH1').textContent).toBe(interpolate(t('rc3_video_reused'), { shot: 'SH1' }));
    expect(screen.queryByTestId('clip-reused-SH2')).toBeNull();
  });

  it('says the chain stopped at a clip the plan check blocked, with the fix (batch 15)', () => {
    show([plan()], [clip('SH1', { redoSuggested: { kinds: ['crowd'], corrections: ['regenerate; nobody else is in the frame'] } })]);
    renderSection();
    expect(screen.getByTestId('clip-redo-suggested-SH1').textContent).toBe(
      interpolate(t('rc3_video_redo_suggested'), { fix: 'regenerate; nobody else is in the frame' })
    );
  });

  it('shows the plan check of a done clip (batch 6)', () => {
    show(
      [plan()],
      [clip('SH1', { visualQa: { media: 'clip', model: 'gemini-2.5-flash', level: 'ok', findings: [], asked: 8, passed: 8, unsure: 0 } })]
    );
    renderSection();
    expect(screen.getByTestId('clip-qa-SH1').textContent).toBe(
      interpolate(t('rc3_visual_qa_ok'), { passed: '8', asked: '8', unsure: '0' })
    );
  });

  it('says when a continued shot went back to its approved picture (Steps 6-7 audit, gap 1)', () => {
    show([plan()], [clip('SH2', { imageBinding: true, frameMode: 'first_frame', frameModeReason: 'chain_drifted' })]);
    renderSection();
    expect(screen.getByTestId('frame-mode-SH2').textContent).toBe(`(${t('rc3_video_chain_drifted')})`);
  });

  it('says which clip a chained clip continues from (batch 5)', () => {
    show([plan()], [clip('SH2', { imageBinding: true, frameMode: 'chain', frameModeReason: null, chainedFrom: 'SH1' })]);
    renderSection();
    expect(screen.getByTestId('frame-mode-SH2').textContent).toBe(
      `(${interpolate(t('rc3_video_chained_from'), { shot: 'SH1' })})`
    );
    expect(screen.getByTestId('sheets-not-sent-SH2')).toBeTruthy();
  });

  it('says when the clip it continues from was made again', () => {
    const chained = { frameMode: 'chain' as const, chainedFrom: 'SH1', chainedFromFrameKey: 'sh1-a.last' };
    show([plan()], [clip('SH1', { lastFrameKey: 'sh1-a.last' }), clip('SH2', chained)]);
    const { unmount } = renderSection();
    expect(screen.queryByTestId('clip-before-changed-SH2')).toBeNull();
    unmount();
    show([plan()], [clip('SH1', { lastFrameKey: 'sh1-b.last' }), clip('SH2', chained)]);
    renderSection();
    expect(screen.getByTestId('clip-before-changed-SH2').textContent).toBe(t('rc3_video_clip_before_changed'));
    expect(screen.queryByTestId('clip-before-changed-SH1')).toBeNull();
  });

  it('lists what the clip checks found, or says they passed (batch 2)', () => {
    show(
      [plan()],
      [
        clip('SH1', {
          clipChecks: {
            cuts: [1.83],
            blackSegments: [[4.6, 5]],
            openingSimilarity: 0.21,
            flags: ['IN_CLIP_CUT', 'FADE_TO_BLACK', 'OPENING_NOT_FRAME'],
          },
        }),
        clip('SH2', { clipChecks: { cuts: [], blackSegments: [], openingSimilarity: 0.854, flags: [] } }),
      ]
    );
    renderSection();
    const items = [...screen.getByTestId('clip-checks-SH1').querySelectorAll('li')].map((li) => li.textContent);
    expect(items).toEqual([
      interpolate(t('rc3_video_check_cut'), { times: '1.83' }),
      interpolate(t('rc3_video_check_fade'), { times: '4.6–5' }),
      interpolate(t('rc3_video_check_opening'), { value: '0.21' }),
    ]);
    expect(screen.getByTestId('clip-checks-SH2').textContent).toBe(
      interpolate(t('rc3_video_check_ok'), { value: '0.85' })
    );
  });

  it('says when the light flickers, and nothing of the light when it was steady or not measured (1-2, 2026-12-20)', () => {
    show(
      [plan()],
      [
        clip('SH1', {
          clipChecks: {
            cuts: [],
            blackSegments: [],
            openingSimilarity: 0.9,
            lightJumps: [[0.38, 0.58, 0.27], [0.75, 1, 0.26]],
            flags: ['LIGHT_JUMP'],
          },
        }),
        clip('SH2', { clipChecks: { cuts: [], blackSegments: [], openingSimilarity: 0.9, lightJumps: [], flags: [] } }),
      ]
    );
    renderSection();
    const items = [...screen.getByTestId('clip-checks-SH1').querySelectorAll('li')].map((li) => li.textContent);
    expect(items).toEqual([interpolate(t('rc4_video_check_light'), { times: '0.38–0.58, 0.75–1' })]);
    const ok = interpolate(t('rc3_video_check_ok'), { value: '0.90' });
    expect(screen.getByTestId('clip-checks-SH2').textContent).toBe(ok);

    // A flag without its times (an older record) says nothing it cannot back.
    cleanup();
    show([plan()], [clip('SH1', { clipChecks: { cuts: [], blackSegments: [], openingSimilarity: 0.9, flags: ['LIGHT_JUMP'] } })]);
    renderSection();
    expect(screen.getByTestId('clip-checks-SH1').textContent).toBe(ok);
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
      await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true, undefined, { chainCount: 1 }));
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

    // Tabs are numbered oldest first (audit UX-09): the newest of two plans is #2.
    fireEvent.click(screen.getByText('#2'));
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
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledWith('SH2', true, undefined, { chainCount: 1 }));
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

  it('says "No audio" when the clip shipped without its line, and names a rejected key', () => {
    show(
      [plan()],
      [
        clip('SH1', { lipsyncStatus: 'skipped', lipsyncReason: 'auth_failed', dialogueAudio: 'none' }),
        clip('SH2', { lipsyncStatus: 'skipped', lipsyncReason: 'prepare_failed', dialogueAudio: 'voice' }),
      ]
    );
    renderSection();

    const silent = screen.getByTestId('lipsync-SH1');
    expect(silent.dataset.silent).toBe('true');
    expect(silent.textContent).toContain(t('rc3_video_lipsync_skipped_silent'));
    expect(silent.textContent).toContain(t('rc3_video_lipsync_reason_auth_failed'));
    const voiced = screen.getByTestId('lipsync-SH2');
    expect(voiced.dataset.silent).toBeUndefined();
    expect(voiced.textContent).toContain(t('rc3_video_lipsync_skipped'));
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

  it('reads a several-speaker fallback as lip-sync failed, and as voiced only on a #1030 clip', () => {
    show(
      [plan()],
      [
        clip('SH1', { lipsyncStatus: 'fallback', lipsyncReason: 'multi_speaker' }),
        clip('SH2', {
          lipsyncStatus: 'fallback',
          lipsyncReason: 'unknown_speaker',
          lipsyncVoice: [{ speaker: null, voiceId: 'v1' }],
          voiceList: 'rc3-v1',
        } as Partial<Rc3Clip>),
      ]
    );
    renderSection();

    const ours = screen.getByTestId('lipsync-SH1');
    expect(ours.dataset.voiced).toBeUndefined();
    expect(ours.textContent).toContain(t('rc3_video_lipsync_fallback'));
    expect(ours.textContent).toContain(t('rc3_video_lipsync_reason_multi_speaker'));
    const voiced = screen.getByTestId('lipsync-SH2');
    expect(voiced.dataset.voiced).toBe('true');
    expect(voiced.textContent).toContain(t('rc3_video_lipsync_voiced'));
    expect(voiced.textContent).toContain(t('rc3_video_lipsync_reason_unknown_speaker_voiced'));
  });
});

// Owner decisions R1 and R3 (2026-11-18): no silent fallback to an older voice model, an older voice is told, and each
// action says what it redoes and what it may cost before it is clicked.
describe('VideoSection: voice and cost (owner decisions R1, R3)', () => {
  const rates = { usdPerSec: 0.1, dialogueRenders: 3, ttsUsdPerChar: 0.001, sttUsdPerHour: 0.36 };
  const profile = (extra: Record<string, unknown> = {}) => ({
    docId: 'vb1', characterKey: 'master:C_A', displayName: 'Narin', status: 'approved', version: 2,
    voice: { expressiveness: 'robust' }, ...extra,
  });
  const spoken = (version: number, extra: Record<string, unknown> = {}) => ({
    speaker: 'C_A', voiceId: 'v1', profile: { key: 'master:C_A', docId: 'vb1', version, expressiveness: 'robust', ...extra },
  });
  const voiced = (version: number, extra: Partial<Rc3Clip> = {}) =>
    clip('SH2', { dialogueAudio: 'voice', lipsyncVoice: spoken(version), ...extra });

  beforeEach(() => {
    voiceBible.profiles = [profile()];
    voiceBible.calls = [];
  });
  afterEach(() => {
    mockConfig.value = null;
    revoiceFlag.on = false;
  });

  it('marks a clip spoken with an older voice and says Make again brings the current one', () => {
    show([plan()], [clip('SH1'), voiced(1)]);
    renderSection(approvedFrames, storyboard, { seriesId: 'series-1' });
    expect(voiceBible.calls[0].slice(0, 2)).toEqual(['p1', 'series-1']);
    expect(screen.getByTestId('clip-old-voice-SH2').textContent).toBe(t('rc3_video_voice_old'));
    expect(screen.getByTestId('clip-old-voice-note-SH2').textContent).toBe(
      `${interpolate(t('rc3_video_voice_old_version'), { name: 'Narin', was: '1', now: '2' })} ${t('rc3_video_voice_old_make_again')}`
    );
    expect(screen.queryByTestId('clip-old-voice-SH1')).toBeNull();
  });

  it('points to Re-voice when it is shown, and to the approval first when the new voice is a draft', () => {
    revoiceFlag.on = true;
    show([plan()], [voiced(1, { rawVideoKey: 'raw-SH2' })]);
    renderSection();
    expect(screen.getByTestId('clip-old-voice-note-SH2').textContent).toContain(t('rc3_video_voice_old_revoice'));
    cleanup();

    voiceBible.profiles = [profile({ status: 'draft' })];
    show([plan()], [voiced(1, { rawVideoKey: 'raw-SH2' })]);
    renderSection();
    expect(screen.getByTestId('clip-old-voice-note-SH2').textContent).toContain(t('rc3_video_voice_old_approve_first'));
  });

  it('tells a changed expressiveness, which changes the sound without a new version', () => {
    voiceBible.profiles = [profile({ voice: { expressiveness: 'creative' } })];
    show([plan()], [voiced(2)]);
    renderSection();
    expect(screen.getByTestId('clip-old-voice-note-SH2').textContent).toContain(
      interpolate(t('rc3_video_voice_old_settings'), { name: 'Narin' })
    );
  });

  it('says nothing for the current voice, a clip without its line, or a clip with no Voice Bible record', () => {
    show([plan()], [clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: spoken(2) }), voiced(1, { dialogueAudio: 'none' })]);
    renderSection();
    expect(screen.queryByTestId('clip-old-voice-SH1')).toBeNull();
    expect(screen.queryByTestId('clip-old-voice-SH2')).toBeNull();
    cleanup();

    voiceBible.calls = [];
    show([plan()], [clip('SH1'), clip('SH2', { dialogueAudio: 'voice' })]);
    renderSection();
    expect(voiceBible.calls).toEqual([]); // no clip carries a record: the Voice Bible is not read
  });

  it('says what making every clip once is estimated at, and warns when that is above the limit (handoff P1-6)', () => {
    mockConfig.value = { clipCost: rates };
    show([plan()], []);
    renderSection();
    // 8 s + 5 s at the server's rate.
    expect(screen.getByTestId('video-planned-cost').textContent).toBe(
      interpolate(t('rc3_video_planned'), { amount: '$1.30', cap: '$20.00' })
    );
    cleanup();

    show([plan({ budgetUsd: 1 })], []);
    renderSection();
    expect(screen.getByTestId('video-planned-cost').textContent).toBe(
      interpolate(t('rc3_video_planned_over'), { amount: '$1.30', cap: '$1.00' })
    );
    cleanup();

    mockConfig.value = {};
    show([plan()], []);
    renderSection();
    expect(screen.queryByTestId('video-planned-cost')).toBeNull(); // no rate from the server: nothing guessed
  });

  it('a plan that cannot finish under its limit says so and raises it in place (step 6 check)', async () => {
    mockConfig.value = { clipCost: rates };
    // SH1 cost $0.90 of $1.00; SH2 (5 s, $0.50) stopped at the limit.
    show([plan({ budgetUsd: 1 })], [
      clip('SH1', { costUsd: 0.9 }),
      clip('SH2', { status: 'failed', videoUrl: null, videoKey: null, costUsd: 0, error: { code: 'BUDGET_REACHED', message: 'Recorded cost $1.00 reached the $1.00 cap' } as never }),
    ]);
    renderSection();
    expect(screen.getByTestId('clip-SH2').textContent).toContain(t('rc3_video_error_budget_reached'));
    expect(screen.getByTestId('clip-SH2').textContent).not.toContain('Recorded cost');
    expect(screen.getByTestId('plan-limit-short').textContent).toBe(
      interpolate(t('rc3_video_limit_short'), { count: 1, need: '$0.50', left: '$0.10' })
    );

    fireEvent.click(screen.getByText(interpolate(t('rc3_video_limit_raise'), { amount: '$1.50' })));
    const input = screen.getByLabelText(t('rc3_video_limit_new')) as HTMLInputElement;
    expect(input.value).toBe('1.5');
    fireEvent.change(input, { target: { value: '0' } });
    expect((screen.getByText(t('rc3_video_limit_save')).closest('button') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.change(input, { target: { value: '3' } });
    fireEvent.click(screen.getByText(t('rc3_video_limit_save')));
    await waitFor(() => expect(mockSaveBudget).toHaveBeenCalledWith('p1', 'run-1', 'dir-1', 'sb-1', 'plan-12345678', 3));
    await waitFor(() => expect(screen.queryByLabelText(t('rc3_video_limit_new'))).toBeNull());
    expect(mockSubmitClip).not.toHaveBeenCalled(); // raising the limit makes nothing
  });

  it('says why the limit could not be saved, and keeps what was typed', async () => {
    mockSaveBudget.mockRejectedValueOnce(new Error('This video plan no longer exists. Reload the page.'));
    show([plan()], [clip('SH1'), clip('SH2')]);
    renderSection();
    expect(screen.queryByTestId('plan-limit-short')).toBeNull(); // nothing left to make
    fireEvent.click(screen.getByText(t('rc3_video_limit_change')));
    fireEvent.change(screen.getByLabelText(t('rc3_video_limit_new')), { target: { value: '30' } });
    fireEvent.click(screen.getByText(t('rc3_video_limit_save')));
    expect((await screen.findByRole('alert')).textContent).toBe('This video plan no longer exists. Reload the page.');
    expect((screen.getByLabelText(t('rc3_video_limit_new')) as HTMLInputElement).value).toBe('30');
  });

  it('sends what the clips may cost with the request, for the confirmation', async () => {
    mockConfig.value = { clipCost: rates };
    show([plan()], []);
    renderSection();
    fireEvent.click(screen.getByText(t('rc3_video_generate')));
    // SH1 8 s once ($0.80); SH2 5 s, a spoken line: $0.50, or three tries.
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledTimes(1));
    const sent = mockSubmitClip.mock.calls[0][3] as { chainCount: number; estimate: { low: number; high: number } };
    expect(sent.chainCount).toBe(2);
    expect(sent.estimate.low).toBeCloseTo(1.3);
    expect(sent.estimate.high).toBeCloseTo(2.3);
  });

  it('a clip started and waiting for its turn cannot be started again, and can be stopped', async () => {
    const waiting = { status: 'queued', videoUrl: null, videoKey: null } as const;
    show([plan()], [clip('SH1'), clip('SH2', { ...waiting, jobId: 'cj' })]);
    renderSection();
    expect((screen.getByTestId('clip-redo-SH2') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByText(t('rc3_video_stop')));
    await waitFor(() => expect(mockCancelClip).toHaveBeenCalledWith('cj'));
    cleanup();

    // Queued with no job of its own (a chain that ended): it can be made.
    show([plan()], [clip('SH1'), clip('SH2', { ...waiting, jobId: null })]);
    renderSection();
    expect((screen.getByTestId('clip-redo-SH2') as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByText(t('rc3_video_stop'))).toBeNull();
  });

  it('"Not now" is no error: nothing is said in red', async () => {
    mockSubmitClip.mockResolvedValue({ success: false, error: t('paid_cancelled_notice') });
    show([plan()], [clip('SH1')]);
    renderSection();
    fireEvent.click(screen.getByTestId('clip-redo-SH1'));
    await waitFor(() => expect(mockSubmitClip).toHaveBeenCalledTimes(1));
    await act(async () => {});
    expect(screen.queryByText(new RegExp(t('paid_cancelled_notice')))).toBeNull();
  });

  it('with a plan already there, an empty limit is a hint and not an error', () => {
    show([plan()], []);
    renderSection();
    expect(screen.getByTestId('video-cap-reason').textContent).toBe(t('rc3_video_cap_required_again'));
    expect(screen.getByTestId('video-cap-input').getAttribute('aria-invalid')).toBeNull();
  });

  it('puts the cost on Make again: one render, or every render a spoken line may take', () => {
    mockConfig.value = { clipCost: rates };
    show([plan()], [clip('SH1'), clip('SH2')]);
    renderSection();
    expect(screen.getByTestId('clip-redo-SH1').textContent).toBe(
      `${t('rc3_video_regenerate')} (${interpolate(t('rc3_video_cost_about'), { usd: '$0.80' })})`
    );
    expect(screen.getByTestId('clip-redo-SH2').textContent).toBe(
      `${t('rc3_video_regenerate')} (${interpolate(t('rc3_video_cost_range'), { low: '$0.50', high: '$1.50' })})`
    );
    expect(screen.getByTestId('clip-redo-hint-SH1').textContent).toBe(t('rc3_video_make_again_hint'));
    expect(screen.getByTestId('clip-redo-hint-SH2').textContent).toBe(
      interpolate(t('rc3_video_make_again_hint_line'), { renders: '3' })
    );
    expect(screen.getByTestId('clip-redo-SH2').getAttribute('aria-describedby')).toBe('clip-redo-hint-SH2');
  });

  it('without the rates the buttons read as before, and the hint still says what Make again does', () => {
    show([plan()], [clip('SH1'), clip('SH2', { videoKey: null, videoUrl: null, status: 'queued' })]);
    renderSection();
    expect(screen.getByTestId('clip-redo-SH1').textContent).toBe(t('rc3_video_regenerate'));
    expect(screen.getByTestId('clip-redo-hint-SH1').textContent).toBe(t('rc3_video_make_again_hint'));
    expect(screen.queryByTestId('clip-redo-hint-SH2')).toBeNull(); // no video yet: nothing is made again
  });

  it('says Re-voice makes no new video and may not match the mouth, with its cost', () => {
    revoiceFlag.on = true;
    mockConfig.value = { clipCost: rates };
    show([plan()], [clip('SH2', { rawVideoKey: 'raw-SH2', lipsyncDelivery: { spoken: '0123456789' } })]);
    renderSection();
    // 10 characters at $0.001 and two 5 s checks at $0.36 an hour: about $0.01.
    expect(screen.getByTestId('clip-revoice-SH2').textContent).toBe(
      `${t('rc3_video_revoice')} (${interpolate(t('rc3_video_cost_about'), { usd: '$0.01' })})`
    );
    expect(screen.getByTestId('clip-revoice-hint-SH2').textContent).toBe(t('rc3_video_revoice_hint'));
  });

  it('says when a re-voice changed nothing', () => {
    revoiceFlag.on = true;
    show([plan()], [clip('SH2', { rawVideoKey: 'raw-SH2', revoice: { status: 'done', unchanged: true } })]);
    renderSection();
    expect(screen.getByTestId('clip-revoice-status-SH2').textContent).toBe(t('rc3_video_revoice_unchanged'));
  });

  it('R1: a line whose voice could not be prepared is said plainly, on the clip and on a re-voice', () => {
    revoiceFlag.on = true;
    const failed = { code: 'VOICE_PREPARE_FAILED', message: 'The line voice could not be prepared' };
    show(
      [plan()],
      [
        clip('SH1', { status: 'failed', videoKey: null, videoUrl: null, error: failed }),
        clip('SH2', { rawVideoKey: 'raw-SH2', revoice: { status: 'failed', error: failed } }),
      ]
    );
    renderSection();
    expect(screen.getByTestId('clip-SH1').textContent).toContain(t('rc3_video_error_voice_prepare_failed'));
    expect(screen.getByTestId('clip-revoice-status-SH2').textContent).toBe(
      interpolate(t('rc3_video_revoice_failed'), { error: t('rc3_video_revoice_error_voice_prepare_failed') })
    );
  });

  it('2026-12-15: a copyright refusal asks to try again, in amber not red, with a hint and the request id', () => {
    const refused = {
      code: 'AUDIO_COPYRIGHT_REFUSED',
      message:
        'Native audio produced no clip (The request failed because the output audio may be related to copyright ' +
        'restrictions. Request id: 02179731798487200000000000000000000ffffc0a8b429b1fe08)',
    };
    show([plan()], [clip('SH1', { status: 'failed', videoKey: null, videoUrl: null, error: refused })]);
    renderSection();
    const notice = screen.getByTestId('clip-try-again-SH1');
    expect(notice.textContent).toContain(`${t('rc3_video_error_try_again')} ${t('rc3_video_error_audio_copyright')}`);
    expect(notice.textContent).toContain(t('rc3_video_error_audio_copyright_hint'));
    expect(notice.className).toContain('text-status-draft');
    expect(screen.getByTestId('clip-SH1').querySelector('.text-status-failed')).toBeNull();
    expect(screen.getByTestId('clip-try-again-SH1-request-id').textContent).toBe(
      interpolate(t('rc3_video_error_request_id'), { id: '02179731798487200000000000000000000ffffc0a8b429b1fe08' })
    );
    // The provider's sentence itself is not shown.
    expect(screen.getByTestId('clip-SH1').textContent).not.toContain('may be related to copyright restrictions');
  });

  it('L-2: a line too long for its shot says how long it is, what the shot can carry, and what to do', () => {
    const stopped = { code: 'LINE_DOES_NOT_FIT', message: 'The line takes 4.0 s, but this 4-second shot …' };
    show(
      [plan()],
      [
        clip('SH1', { status: 'failed', videoKey: null, videoUrl: null, error: stopped,
          lipsyncFit: { lineSec: 3.96, limitSec: 2.59 } }),
        clip('SH2', { status: 'failed', videoKey: null, videoUrl: null, error: stopped }),
      ]
    );
    renderSection();
    const said = interpolate(t('rc3_video_error_line_does_not_fit'), { line: '4.0', limit: '2.6' });
    expect(said).toContain('4.0');
    expect(screen.getByTestId('clip-SH1').textContent).toContain(said);
    expect(screen.getByTestId('clip-SH2').textContent).toContain(t('rc3_video_error_line_does_not_fit_plain'));
    expect(screen.getByTestId('clip-SH1').textContent).not.toContain('LINE_DOES_NOT_FIT');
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

describe('overall progress (#1069)', () => {
  const counts = (extra: Partial<Parameters<typeof overallClipProgress>[0]> = {}) => ({
    done: 0,
    review: 0,
    failed: 0,
    busy: 0,
    waiting: 0,
    ...extra,
  });
  const doneText = (done: number, total: number) => interpolate(t('rc3_video_progress_done'), { done, total });
  const bar = () => screen.getByRole('progressbar', { name: t('rc3_video_progress') });

  it('counts done and to-check cuts, whole cuts only, rounded down', () => {
    expect(overallClipProgress(counts(), 0)).toEqual({ done: 0, total: 0, percent: 0 });
    expect(overallClipProgress(counts({ done: 2, review: 1, failed: 1, busy: 1, waiting: 4 }), 9)).toEqual({
      done: 3,
      total: 9,
      percent: 33,
    });
    expect(overallClipProgress(counts({ done: 8, waiting: 1 }), 9).percent).toBe(88);
    expect(overallClipProgress(counts({ done: 9 }), 9).percent).toBe(100);
  });

  it('steps up live as a clip finishes and turns to the completed colour at 100%', () => {
    show([plan()], [clip('SH1'), clip('SH2', { status: 'generating', videoKey: null, videoUrl: null })]);
    renderSection();

    const row = screen.getByTestId('video-overall-progress');
    expect(row.textContent).toContain('50%');
    expect(row.textContent).toContain(doneText(1, 2));
    expect(bar().getAttribute('aria-valuenow')).toBe('50');
    expect(screen.getByText(interpolate(t('rc3_video_count_done'), { n: '1' }))).toBeTruthy();
    expect((bar().firstElementChild as HTMLElement).className).toContain('bg-brand-gradient');

    // R5: the same subscription pushes SH2 done; no remount.
    const pushClips = mockSubscribeClips.mock.calls.at(-1)?.[5] as (c: Rc3Clip[]) => void;
    act(() => pushClips([clip('SH1'), clip('SH2')]));
    expect(screen.getByTestId('video-overall-progress')).toBe(row);
    expect(row.textContent).toContain(doneText(2, 2));
    expect(bar().getAttribute('aria-valuenow')).toBe('100');
    expect((bar().firstElementChild as HTMLElement).className).toContain('bg-status-completed');
  });

  it('shows 0% before any clip exists', () => {
    show([plan()]);
    renderSection();

    expect(screen.getByTestId('video-overall-progress').textContent).toContain(doneText(0, 2));
    expect(bar().getAttribute('aria-valuenow')).toBe('0');
  });

  it('shows no bar for a plan with no shots', () => {
    show([plan({ plan: { script_hash: 'a', direction_hash: 'b', jobs: [] } })]);
    renderSection();

    expect(screen.getByTestId('video-plan-detail')).toBeTruthy();
    expect(screen.queryByTestId('video-overall-progress')).toBeNull();
  });

  it('leaves the overall bar as the only one: the cost column is text', () => {
    show([plan()], [clip('SH1')]);
    renderSection();

    const cost = screen.getByText(t('rc3_video_cost')).parentElement as HTMLElement;
    expect(cost.querySelector('[role="progressbar"]')).toBeNull();
    expect(cost.querySelector('[style]')).toBeNull();
  });
});

describe('CC-13 voice after the first frame (owner decisions 2026-12-15)', () => {
  const mark = (status: 'needed' | 'failed' | 'unavailable' | 'done', videoKey = 'v-SH1') => ({ status, videoKey });

  it('labels the current render: waiting, held after a failed re-voice, or needing a listen', () => {
    for (const [status, key] of [
      ['needed', 'rc3_video_voice_waiting'],
      ['failed', 'rc3_video_voice_held'],
      ['unavailable', 'rc3_video_voice_listen'],
    ] as const) {
      show([plan()], [clip('SH1', { voiceAfter: mark(status) })]);
      renderSection();
      expect(screen.getByTestId('clip-voice-after-SH1').textContent).toBe(t(key));
      cleanup();
    }
  });

  it('asks the person to start the re-voice when it could not be started', () => {
    show([plan()], [clip('SH1', { voiceAfter: { ...mark('needed'), queued: false } })]);
    renderSection();
    expect(screen.getByTestId('clip-voice-after-SH1').textContent).toBe(t('rc3_video_voice_waiting_retry'));
  });

  it('shows no label once voiced, for an older render, or for any other clip', () => {
    show([plan()], [
      clip('SH1', { voiceAfter: mark('done') }),
      clip('SH2', { voiceAfter: mark('failed', 'older-SH2') }),
    ]);
    renderSection();
    expect(screen.queryByTestId('clip-voice-after-SH1')).toBeNull();
    expect(screen.queryByTestId('clip-voice-after-SH2')).toBeNull();
  });

  it('offers Re-voice on a held clip, to try again', () => {
    revoiceFlag.on = true;
    show([plan()], [clip('SH1', { rawVideoKey: 'v-SH1', voiceAfter: mark('failed') })]);
    renderSection();
    expect(screen.getByTestId('clip-voice-after-SH1').className).toContain('text-status-failed');
    expect(screen.getByTestId('clip-revoice-SH1')).toBeTruthy();
    revoiceFlag.on = false;
  });

  it('says it in Korean and English', () => {
    for (const key of ['rc3_video_voice_waiting', 'rc3_video_voice_waiting_retry', 'rc3_video_voice_held', 'rc3_video_voice_listen', 'rc3_video_voice_check', 'rc3_video_voice_checked'] as const) {
      expect(translate(key, 'ko')).not.toBe(translate(key, 'en'));
      expect(translate(key, 'ko').length).toBeGreaterThan(10);
      expect(translate(key, 'en').length).toBeGreaterThan(10);
    }
    expect(translate('rc3_video_voice_listen', 'en')).toMatch(/^Needs a listen/);
    expect(translate('rc3_video_voice_held', 'en')).toMatch(/^Held/);
    expect(translate('rc3_video_voice_check', 'en')).toBe('Mark voice as checked');
    expect(translate('rc3_video_voice_checked', 'en')).toBe('Voice checked by {name}');
    expect(translate('rc3_video_voice_checked', 'ko')).toContain('{name}');
  });

  // Owner 2026-12-16: a clip that needs a listen waits for its owner to mark the voice checked.
  const approver = { id: 'owner-1', name: 'Owner Kim' };

  it('lets the owner mark the voice of a clip that needs a listen as checked', async () => {
    show([plan()], [clip('SH1', { voiceAfter: mark('unavailable') })]);
    renderSection(approvedFrames, storyboard, { approver });
    fireEvent.click(screen.getByTestId('clip-voice-check-SH1'));
    await waitFor(() => expect(mockVoiceChecked).toHaveBeenCalledTimes(1));
    expect(mockVoiceChecked).toHaveBeenCalledWith('p1', run.id, direction.id, storyboard.id, plan().id, 'SH1', 'v-SH1', approver);
    expect(screen.getByTestId('clip-voice-check-SH1').textContent).toBe(t('rc3_video_voice_check'));
  });

  it('shows who checked the voice and offers no second check', () => {
    show([plan()], [clip('SH1', {
      voiceAfter: mark('unavailable'),
      voiceChecked: { videoKey: 'v-SH1', by: approver, at: '2026-12-16T01:00:00Z' },
    })]);
    renderSection(approvedFrames, storyboard, { approver });
    const chip = screen.getByTestId('clip-voice-after-SH1');
    expect(chip.textContent).toBe(interpolate(t('rc3_video_voice_checked'), { name: 'Owner Kim' }));
    expect(chip.className).toContain('text-status-completed');
    expect(screen.queryByTestId('clip-voice-check-SH1')).toBeNull();
  });

  it('asks for a listen again when the check names an earlier render', () => {
    show([plan()], [clip('SH1', {
      voiceAfter: mark('unavailable'),
      voiceChecked: { videoKey: 'older', by: approver, at: '2026-12-16T01:00:00Z' },
    })]);
    renderSection(approvedFrames, storyboard, { approver });
    expect(screen.getByTestId('clip-voice-after-SH1').textContent).toBe(t('rc3_video_voice_listen'));
    expect(screen.getByTestId('clip-voice-check-SH1')).toBeTruthy();
  });

  it('offers no voice check without an approver or on any other clip', () => {
    show([plan()], [clip('SH1', { voiceAfter: mark('unavailable') }), clip('SH2', { voiceAfter: mark('failed', 'v-SH2') })]);
    renderSection(approvedFrames, storyboard, { approver: null });
    expect(screen.queryByTestId('clip-voice-check-SH1')).toBeNull();
    cleanup();
    show([plan()], [clip('SH1', { voiceAfter: mark('unavailable') }), clip('SH2', { voiceAfter: mark('failed', 'v-SH2') })]);
    renderSection(approvedFrames, storyboard, { approver });
    expect(screen.getByTestId('clip-voice-check-SH1')).toBeTruthy();
    expect(screen.queryByTestId('clip-voice-check-SH2')).toBeNull();
  });

  it('shows why the server refused the check', async () => {
    mockVoiceChecked.mockRejectedValueOnce(new Error('Only the project\'s owner or an admin can make this decision'));
    show([plan()], [clip('SH1', { voiceAfter: mark('unavailable') })]);
    renderSection(approvedFrames, storyboard, { approver });
    fireEvent.click(screen.getByTestId('clip-voice-check-SH1'));
    await waitFor(() => expect(screen.getByText(/SH1: Only the project's owner or an admin/)).toBeTruthy());
  });
});

describe('VideoSection: a refusal for frames that need a look (#1120 R15)', () => {
  const notReady = [
    {
      shotId: 'SH1',
      acceptance: 'review',
      reasons: [{ code: 'VISUAL_QA_HARD_FINDING', detail: 'q1', source: 'visualQa', kind: 'crowd' }],
    },
    { shotId: 'SH2', acceptance: 'failed', reasons: [{ code: 'KEYFRAME_DRAW_ERROR', detail: 'x', source: 'frame' }] },
  ];

  const build = async () => {
    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: t('rc3_video_build') }));
    return screen.findByTestId('video-frames-need-look');
  };

  beforeEach(() => {
    mockSubmitPlan.mockResolvedValue({ success: false, error: '2 frames need a look before video', notReady });
  });

  it('lists sentences, not codes, and accepts only the shots that just need a look', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ frames: [] }) });
    vi.stubGlobal('fetch', fetchMock);
    const goStoryboard = vi.fn();
    renderSection(approvedFrames, storyboard, { approver: { id: 'u1', name: 'PD' }, onGoStoryboard: goStoryboard });

    const list = await build();
    expect(list.textContent).toContain(t('rc3_frame_reason_crowd'));
    expect(list.textContent).toContain(t('rc3_storyboard_frame_status_failed'));
    expect(list.textContent).not.toContain('VISUAL_QA_HARD_FINDING');
    expect(screen.queryByText('2 frames need a look before video')).toBeNull();
    fireEvent.click(within(list).getByText(t('rc3_step_go_storyboard')));
    expect(goStoryboard).toHaveBeenCalled();
    fireEvent.click(within(list).getByText(t('rc3_frames_use_anyway')));

    await waitFor(() => expect(list.textContent).not.toContain(t('rc3_frame_reason_crowd')));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body).frames).toEqual([
      { shotId: 'SH1', imageKey: 'key-SH1', seen: ['VISUAL_QA_HARD_FINDING'] },
    ]);
    vi.unstubAllGlobals();
  });

  it('shows the message alone when the refusal lists no shot, as before', async () => {
    mockSubmitPlan.mockResolvedValue({ success: false, error: 'must be approved' });
    renderSection();
    fireEvent.change(screen.getByTestId('video-cap-input'), { target: { value: '5' } });
    fireEvent.click(screen.getByRole('button', { name: t('rc3_video_build') }));
    await waitFor(() => expect(screen.getByText('must be approved')).toBeTruthy());
    expect(screen.queryByTestId('video-frames-need-look')).toBeNull();
  });
});
