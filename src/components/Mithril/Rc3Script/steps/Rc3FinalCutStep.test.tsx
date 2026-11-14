// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type {
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const state = vi.hoisted(() => ({
  upstream: {} as Record<string, unknown>,
  selection: { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null } as Record<string, unknown>,
  plans: [] as unknown[],
  clips: [] as unknown[],
  cuts: [] as unknown[],
  running: false,
  submitJob: vi.fn(async (_input: unknown) => ({ success: true, jobId: 'j1' })),
  acceptCut: vi.fn(async (_jobId: string, _reason: string) => ({ success: true })),
  clipsSubscribedWith: vi.fn(),
  toast: vi.fn(),
}));

vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: true,
    approver: null,
    stageIdOf: () => 44,
    goToStage: vi.fn(),
    rc3Selection: state.selection,
    setRc3Selection: vi.fn(),
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => state.upstream }));
vi.mock('../components/LedgerPanel', () => ({ LedgerPanel: () => null }));
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast: state.toast }) }));
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3Runs')>()),
  subscribeToRc3VideoPlans: (_p: string, _r: string, _d: string, _s: string, cb: (x: unknown[]) => void) => {
    cb(state.plans);
    return () => {};
  },
  subscribeToRc3Clips: (_p: string, _r: string, _d: string, _s: string, planId: string, cb: (x: unknown[]) => void) => {
    state.clipsSubscribedWith(planId);
    cb(state.clips);
    return () => {};
  },
}));
vi.mock('../hooks/useRc3CutOrchestrator', () => ({
  useRc3CutOrchestrator: () => ({
    cuts: state.cuts,
    running: state.running,
    submitJob: state.submitJob,
    acceptCut: state.acceptCut,
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('../../VideoTimeline/VideoTimelineEditor', () => ({
  default: (p: { initialClips: { id: string }[]; onClipsChange?: (c: unknown[]) => void }) => {
    p.onClipsChange?.(p.initialClips);
    return <div data-testid="editor">{p.initialClips.map((c) => c.id).join(',')}</div>;
  },
}));
vi.mock('../../VideoTimeline/ExportDialog', () => ({
  default: (p: { open: boolean; onConfirm: (o: unknown) => void }) =>
    p.open ? <button onClick={() => p.onConfirm({ format: 'mp4', aspect: '16:9', resolution: 720 })}>confirm-export</button> : null,
}));

import Rc3FinalCutStep from './Rc3FinalCutStep';

const run = { id: 'run00001', script: { scenes: [{ beats: [{ beat_id: 'B1', kind: 'dialogue', text: 'Hello' }] }] } } as unknown as Rc3Run;
const direction = { id: 'dir00001', direction: { shots: [{ shot_id: 'SH1', primary_beat_ids: ['B1'] }] } } as unknown as Rc3Direction;
const storyboard = { id: 'sb000001' } as Rc3Storyboard;
const empty = { runs: [], run: null, runTags: {}, directions: [], direction: null, storyboards: [], storyboard: null, frames: [] };

const plan = (id: string) =>
  ({
    id,
    plan: {
      jobs: ['SH1', 'SH2'].map((s) => ({ job_id: `J-${s}`, shot_ids: [s], request_duration_sec: 5, reference_ids: [] })),
    },
  }) as unknown as Rc3VideoPlan;

const clip = (shotId: string, extra: Partial<Rc3Clip> = {}) =>
  ({
    id: shotId,
    shotId,
    status: 'done',
    durationSec: 5,
    videoKey: `k/${shotId}.mp4`,
    videoUrl: `https://cdn/${shotId}.mp4`,
    history: [],
    ...extra,
  }) as unknown as Rc3Clip;

const cutDoc = (id: string, extra: Partial<Rc3Cut> = {}) =>
  ({
    id,
    status: 'completed',
    progress: 1,
    videoKey: `cuts/${id}.mp4`,
    downloadFileName: `${id}.mp4`,
    durationSec: 10,
    leftOut: [],
    error: null,
    createdAt: { seconds: 1700000000 },
    ...extra,
  }) as unknown as Rc3Cut;

const wrap = () => render(<LanguageProvider><Rc3FinalCutStep /></LanguageProvider>);

beforeEach(() => {
  state.upstream = { ...empty, runs: [run], run, directions: [direction], direction, storyboards: [storyboard], storyboard };
  state.selection = { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null };
  state.plans = [plan('newest'), plan('older')];
  state.clips = [clip('SH1'), clip('SH2')];
  state.cuts = [];
  state.running = false;
  state.submitJob.mockClear();
  state.clipsSubscribedWith.mockClear();
});
afterEach(cleanup);

describe('Rc3FinalCutStep (#1017)', () => {
  it('opens on the newest plan when none was picked in rc3-video (R2)', () => {
    wrap();
    expect(state.clipsSubscribedWith).toHaveBeenLastCalledWith('newest');
  });

  it('opens on the plan picked in rc3-video (R2)', () => {
    state.selection = { ...state.selection, planId: 'older' };
    wrap();
    expect(state.clipsSubscribedWith).toHaveBeenLastCalledWith('older');
  });

  it('asks for a video plan when the storyboard has none', () => {
    state.plans = [];
    wrap();
    expect(screen.getByText(t('rc3_step_make_video_first'))).toBeTruthy();
    expect(screen.queryByTestId('editor')).toBeNull();
  });

  it('puts ready clips in the editor and names a failed shot in the amber note (R5)', () => {
    state.clips = [clip('SH1'), clip('SH2', { status: 'failed' })];
    wrap();
    expect(screen.getByTestId('editor').textContent).toBe('SH1');
    expect(screen.getByTestId('cut-notes').textContent).toContain(interpolate(t('rc3_cut_left_out'), { shots: '#2' }));
  });

  it('shows the no-ready-clips message and no export when every clip is out', () => {
    state.clips = [];
    wrap();
    expect(screen.getByText(t('rc3_cut_no_ready_clips'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_cut_export'))).toBeNull();
  });

  it('disables export while a cut is running and shows its progress', () => {
    state.running = true;
    state.cuts = [cutDoc('c1', { status: 'running', progress: 0.4, videoKey: null })];
    wrap();
    const button = screen.getByText(interpolate(t('rc3_cut_exporting'), { percent: 40 })).closest('button') as HTMLButtonElement;
    expect(button.disabled).toBe(true);
  });

  it('submits draw keys, not urls, in timeline order', async () => {
    wrap();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    const input = state.submitJob.mock.calls[0][0] as { clips: Record<string, unknown>[] };
    expect(input.clips.map((c) => [c.shotId, c.videoKey])).toEqual([
      ['SH1', 'k/SH1.mp4'],
      ['SH2', 'k/SH2.mp4'],
    ]);
    expect(JSON.stringify(input)).not.toContain('https://');
  });

  it('shows the export verdict and lets the PD accept a blocked cut with a reason (audit P0.4)', async () => {
    const manifest = {
      version: 1,
      measured: { durationSec: 80 },
      length: { measuredSec: 80, targetSec: 60, deltaSec: 20, toleranceSec: 6 },
      audioMode: 'voiced' as const,
      lines: [],
      silentLines: ['B3', 'B7'],
      leftOutLines: [],
      checkFinal: [],
      codes: ['DIALOGUE_NOT_AUDIBLE', 'LENGTH_OUT_OF_TOLERANCE'],
      blocking: ['DIALOGUE_NOT_AUDIBLE', 'LENGTH_OUT_OF_TOLERANCE'],
      verdict: 'blocked' as const,
      override: null,
    };
    state.cuts = [cutDoc('c2', { manifest }), cutDoc('c1', { manifest: { ...manifest, verdict: 'pass' as const, silentLines: [] } })];
    wrap();
    const verdict = screen.getByTestId('cut-verdict-c2');
    expect(verdict.textContent).toContain(t('rc3_cut_verdict_blocked'));
    expect(verdict.textContent).toContain(interpolate(t('rc3_cut_verdict_silent'), { lines: 'B3, B7' }));
    expect(verdict.textContent).toContain(interpolate(t('rc3_cut_verdict_length'), { sec: '80.0', target: '60', delta: '+20.0' }));
    expect(screen.getByTestId('cut-verdict-c1').textContent).toContain(t('rc3_cut_verdict_pass'));

    const accept = screen.getByTestId('cut-accept-c2') as HTMLButtonElement;
    expect(accept.disabled).toBe(true); // a reason is required
    fireEvent.change(screen.getByTestId('cut-accept-reason-c2'), { target: { value: 'Captions-only cut for the client review' } });
    fireEvent.click(accept);
    await waitFor(() => expect(state.acceptCut).toHaveBeenCalledWith('c2', 'Captions-only cut for the client review'));
  });

  it('never offers to accept a silent draft', () => {
    state.cuts = [cutDoc('c1', { manifest: {
      version: 1, measured: { durationSec: 10 }, length: { measuredSec: 10, targetSec: null }, audioMode: 'silent_draft' as const,
      lines: [], silentLines: ['B1'], leftOutLines: [], checkFinal: [], codes: [], blocking: [], verdict: 'draft' as const, override: null,
    } })];
    wrap();
    expect(screen.getByTestId('cut-verdict-c1').textContent).toContain(t('rc3_cut_verdict_draft'));
    expect(screen.queryByTestId('cut-accept-c1')).toBeNull();
  });

  it('lists the latest cut open and earlier cuts collapsed (R8)', () => {
    state.cuts = [cutDoc('c3'), cutDoc('c2'), cutDoc('c1')];
    wrap();
    expect(screen.getByText(t('rc3_cut_latest'))).toBeTruthy();
    const earlier = screen.getByTestId('earlier-cuts') as HTMLDetailsElement;
    expect(earlier.open).toBe(false);
    expect(earlier.textContent).toContain(interpolate(t('rc3_cut_earlier'), { n: 2 }));
    expect(screen.getByTestId('cut-c3')).toBeTruthy();
    expect(earlier.querySelector('[data-testid="cut-c2"]')).toBeTruthy();
  });

  it('says what sound was laid under a cut, or why it shipped without it (batch 7)', () => {
    state.cuts = [
      cutDoc('c2', { soundBed: { mixed: true, beds: 2, music: 1, foley: 3, error: null } }),
      cutDoc('c1', { soundBed: { mixed: false, error: 'no ElevenLabs API key configured' } }),
    ];
    wrap();
    expect(screen.getByTestId('cut-sound-c2').textContent).toBe(
      interpolate(t('rc3_cut_sound_mixed'), { beds: 2, music: 1, foley: 3 })
    );
    expect(screen.getByTestId('cut-sound-c1').textContent).toBe(
      interpolate(t('rc3_cut_sound_unmixed'), { error: 'no ElevenLabs API key configured' })
    );
  });

  it('counts the J and L cuts a cut made (batch 18)', () => {
    state.cuts = [
      cutDoc('c1', {
        jlCuts: {
          overlaps: [
            { after: 'SH1', before: 'SH2', kind: 'L', sec: 1.4 },
            { after: 'SH3', before: 'SH4', kind: 'J', sec: 0.8 },
          ],
          mixed: true,
          error: null,
        },
      }),
    ];
    wrap();
    expect(screen.getByTestId('cut-jl-c1').textContent).toBe(interpolate(t('rc3_cut_jl'), { j: 1, l: 1 }));
  });

  it('shows how many vocal cues the cut laid (audio V7)', () => {
    state.cuts = [
      cutDoc('c2', { vocalLayer: { cues: 3, laid: [{ entityId: 'C_A', kind: 'pain', event: null, startSec: 1, pan: 0 }],
        errors: [{ entityId: 'C_B', kind: 'gasp', error: 'no voice' }], mixed: true, error: null } }),
      cutDoc('c1', { vocalLayer: { cues: 2, laid: [], errors: [], mixed: false, error: 'ffmpeg exited 1' } }),
    ];
    wrap();
    expect(screen.getByTestId('cut-vocal-c2').textContent).toBe(
      `${interpolate(t('rc3_cut_vocal'), { laid: 1, cues: 3 })} ${interpolate(t('rc3_cut_vocal_errors'), { count: 1 })}`
    );
    expect(screen.getByTestId('cut-vocal-c1').textContent).toBe(interpolate(t('rc3_cut_vocal_failed'), { error: 'ffmpeg exited 1' }));
  });

  it('shows how the lines of a cut compare with the dialogue record (audio V6)', () => {
    state.cuts = [
      cutDoc('c2', { dialogueCheck: { lines: 4, issues: [{ lineId: 'B3', code: 'LINE_NOT_VOICED', message: 'm' }] } }),
      cutDoc('c1', { dialogueCheck: { lines: 4, issues: [] } }),
    ];
    wrap();
    expect(screen.getByTestId('cut-dialogue-check-c2').textContent).toBe(
      interpolate(t('rc3_cut_dialogue_issues'), { count: 1, lines: 'B3' })
    );
    expect(screen.getByTestId('cut-dialogue-check-c1').textContent).toBe(interpolate(t('rc3_cut_dialogue_ok'), { lines: 4 }));
  });

  it('shows the measured audio of a finished cut (audio V5)', () => {
    state.cuts = [
      cutDoc('c2', {
        audioQa: {
          level: 'fail', measuredAt: 'x', tool: 'ffmpeg', calibrated: false, error: null,
          checks: [{ kind: 'clipping', level: 'fail', value: 31.4, target: 1, message: 'm' }],
        },
      }),
    ];
    wrap();
    expect(screen.getByTestId('cut-audio-qa-c2').textContent).toBe(
      `${interpolate(t('rc3_audio_qa'), { level: t('rc3_audio_qa_level_fail') })} · ${t('rc3_audio_qa_clipping')}`
    );
  });

  it('shows the measured loudness of a mastered cut, or why it was not set (audio V0)', () => {
    state.cuts = [
      cutDoc('c2', { loudness: { lufs: -16.04, truePeak: -1.62, target: { lufs: -16, truePeak: -1.5, lra: 11 }, error: null } }),
      cutDoc('c1', { loudness: { error: 'ffmpeg exited 1' } }),
    ];
    wrap();
    expect(screen.getByTestId('cut-loudness-c2').textContent).toBe(
      interpolate(t('rc3_cut_loudness'), { lufs: '-16.0', tp: '-1.6', target: '-16' })
    );
    expect(screen.getByTestId('cut-loudness-c1').textContent).toBe(
      interpolate(t('rc3_cut_loudness_failed'), { error: 'ffmpeg exited 1' })
    );
  });

  it('has no earlier-cuts list for a single cut', () => {
    state.cuts = [cutDoc('c1')];
    wrap();
    expect(screen.queryByTestId('earlier-cuts')).toBeNull();
  });
});
