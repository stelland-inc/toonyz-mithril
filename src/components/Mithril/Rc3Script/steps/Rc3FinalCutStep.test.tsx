// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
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
  clipsSubscribedWith: vi.fn(),
  musicTracks: [] as unknown[],
  musicRunning: false,
  submitMusic: vi.fn(async (_input: unknown) => ({ success: true, jobId: 'mj1' })),
  onTrackUpdate: null as null | ((track: unknown) => void),
  musicOrchEnabled: null as boolean | null,
  setPlanMusic: vi.fn(async (..._args: unknown[]) => {}),
  editorProps: {} as Record<string, unknown>,
  mutedByEditor: [] as string[],
  editedFor: null as unknown,
  edited: [] as unknown[],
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
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast: state.toast }) }));
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3Runs')>()),
  subscribeToRc3VideoPlans: (_p: string, _r: string, _d: string, _s: string, cb: (x: unknown[]) => void) => {
    cb(state.plans);
    return () => {};
  },
  setRc3PlanMusic: (...args: unknown[]) => state.setPlanMusic(...args),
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
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('../hooks/useRc3MusicOrchestrator', () => ({
  useRc3MusicOrchestrator: (o: { onTrackUpdate: (t: unknown) => void; enabled: boolean }) => {
    state.onTrackUpdate = o.onTrackUpdate;
    state.musicOrchEnabled = o.enabled;
    return {
      tracks: state.musicTracks,
      running: state.musicRunning,
      submitJob: state.submitMusic,
      cancelJob: vi.fn(),
      pendingCompletedUpdates: [],
      clearPendingUpdates: vi.fn(),
    };
  },
}));
vi.mock('../../VideoTimeline/VideoTimelineEditor', () => ({
  default: (p: { initialClips: { id: string; musicMuted?: boolean }[]; onClipsChange?: (c: unknown[]) => void }) => {
    state.editorProps = p as unknown as Record<string, unknown>;
    // Same array reference per seed, like the real editor's committed state (a new one per render loops).
    if (state.mutedByEditor.length === 0) p.onClipsChange?.(p.initialClips);
    else if (state.editedFor !== p.initialClips) {
      state.editedFor = p.initialClips;
      state.edited = p.initialClips.map((c) => (state.mutedByEditor.includes(c.id) ? { ...c, musicMuted: true } : c));
    }
    if (state.mutedByEditor.length > 0) p.onClipsChange?.(state.edited);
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
  state.musicTracks = [];
  state.musicRunning = false;
  state.mutedByEditor = [];
  state.editedFor = null;
  state.editorProps = {};
  state.setPlanMusic.mockClear();
  state.submitMusic.mockClear();
  vi.unstubAllEnvs();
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

  it('has no earlier-cuts list for a single cut', () => {
    state.cuts = [cutDoc('c1')];
    wrap();
    expect(screen.queryByTestId('earlier-cuts')).toBeNull();
  });
});

describe('Rc3FinalCutStep music (#1044)', () => {
  const track = (id: string, extra: Record<string, unknown> = {}) => ({
    id,
    status: 'completed',
    audioKey: `k/${id}.mp3`,
    audioUrl: `https://cdn/${id}.mp3`,
    lengthSec: 10,
    error: null,
    createdAt: { seconds: 1 },
    ...extra,
  });
  const withMusic = (music?: Record<string, unknown>) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_MUSIC_ENABLED', 'true');
    state.plans = [{ ...plan('newest'), music }];
  };

  it('flag off: no panel, no music subscription, no music in the export (R1)', async () => {
    state.plans = [{ ...plan('newest'), music: { enabled: true, trackId: 't1', mutedShotIds: [] } }];
    state.musicTracks = [track('t1')];
    wrap();
    expect(screen.queryByTestId('music-panel')).toBeNull();
    expect(state.musicOrchEnabled).toBe(false);
    expect(state.editorProps.musicEnabled).toBe(false);
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    expect((state.submitJob.mock.calls[0][0] as { music?: unknown }).music).toBeUndefined();
  });

  it('switching on with no finished track saves enabled and starts one track for the timeline length (R2)', async () => {
    withMusic();
    wrap();
    fireEvent.click(screen.getByRole('switch'));
    expect(state.setPlanMusic).toHaveBeenCalledWith('proj1', 'run00001', 'dir00001', 'sb000001', 'newest', { enabled: true });
    await waitFor(() => expect(state.submitMusic).toHaveBeenCalledTimes(1));
    expect(state.submitMusic).toHaveBeenCalledWith({ lengthSec: 10 });
  });

  it('switching on with a finished track starts none', () => {
    withMusic();
    state.musicTracks = [track('t1')];
    wrap();
    fireEvent.click(screen.getByRole('switch'));
    expect(state.submitMusic).not.toHaveBeenCalled();
  });

  it('a track this tab asked for is picked when it lands', async () => {
    withMusic({ enabled: true, trackId: 't0', mutedShotIds: [] });
    wrap();
    fireEvent.click(screen.getByText(t('rc3_music_new_track')));
    await waitFor(() => expect(state.submitMusic).toHaveBeenCalled());
    state.setPlanMusic.mockClear();
    act(() => state.onTrackUpdate?.(track('mj1')));
    expect(state.setPlanMusic.mock.calls[0][5]).toEqual({ trackId: 'mj1' });
  });

  it('a track nobody asked for is not picked while another is in use', () => {
    withMusic({ enabled: true, trackId: 't0', mutedShotIds: [] });
    wrap();
    state.setPlanMusic.mockClear();
    act(() => state.onTrackUpdate?.(track('other')));
    expect(state.setPlanMusic).not.toHaveBeenCalled();
  });

  it('Use sets the track id and starts no job (R4)', () => {
    withMusic({ enabled: true, trackId: 't2', mutedShotIds: [] });
    state.musicTracks = [track('t2', { createdAt: { seconds: 2 } }), track('t1')];
    wrap();
    fireEvent.click(within(screen.getByTestId('track-t1')).getByText(t('rc3_music_use')));
    expect(state.setPlanMusic.mock.calls.at(-1)?.[5]).toEqual({ trackId: 't1' });
    expect(state.submitMusic).not.toHaveBeenCalled();
  });

  it('export waits while a track is being made (R2)', () => {
    withMusic({ enabled: true, trackId: null, mutedShotIds: [] });
    state.musicRunning = true;
    state.musicTracks = [{ ...track('t3'), status: 'running', audioKey: null }];
    wrap();
    expect((screen.getByText(t('rc3_cut_export')).closest('button') as HTMLButtonElement).disabled).toBe(true);
  });

  it('exports the picked track id and the muted shots, and re-export makes no track (R8)', async () => {
    withMusic({ enabled: true, trackId: 't1', mutedShotIds: ['SH2'] });
    state.musicTracks = [track('t1')];
    wrap();
    // The plan mutes seed the editor clips.
    expect((state.editorProps.initialClips as { id: string; musicMuted?: boolean }[]).map((c) => c.musicMuted)).toEqual([
      undefined,
      true,
    ]);
    expect(state.editorProps.musicUrl).toBe('https://cdn/t1.mp3');
    for (let i = 0; i < 2; i += 1) {
      fireEvent.click(screen.getByText(t('rc3_cut_export')));
      fireEvent.click(screen.getByText('confirm-export'));
      await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(i + 1));
    }
    for (const call of state.submitJob.mock.calls) {
      expect((call[0] as { music: unknown }).music).toEqual({ trackId: 't1', mutedShotIds: ['SH2'] });
    }
    expect(state.submitMusic).not.toHaveBeenCalled();
  });

  it('a mute made in the editor is saved on the plan', () => {
    withMusic({ enabled: true, trackId: 't1', mutedShotIds: [] });
    state.musicTracks = [track('t1')];
    state.mutedByEditor = ['SH1'];
    wrap();
    expect(state.setPlanMusic.mock.calls.some((c) => JSON.stringify(c[5]) === JSON.stringify({ mutedShotIds: ['SH1'] }))).toBe(true);
  });

  it('music off exports without music even with a track picked', async () => {
    withMusic({ enabled: false, trackId: 't1', mutedShotIds: [] });
    state.musicTracks = [track('t1')];
    wrap();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    expect((state.submitJob.mock.calls[0][0] as { music?: unknown }).music).toBeUndefined();
  });
});
