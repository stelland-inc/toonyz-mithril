// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate } from '@/lib/i18n';
import type {
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3ExportManifest,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const state = vi.hoisted(() => ({
  upstream: {} as Record<string, unknown>,
  plansRead: 'ready' as 'loading' | 'ready' | 'error',
  clipsRead: 'ready' as 'loading' | 'ready' | 'error',
  selection: { partIndex: null, runId: null, directionId: null, storyboardId: null, planId: null } as Record<string, unknown>,
  plans: [] as unknown[],
  clips: [] as unknown[],
  cuts: [] as unknown[],
  running: false,
  submitJob: vi.fn(async (_input: unknown) => ({ success: true, jobId: 'j1' })),
  acceptCut: vi.fn(async (_jobId: string, _reason: string) => ({ success: true })),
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
  // What the editor reports instead of its seed (a split, a copy, a trim): same reference per test.
  emitClips: null as unknown[] | null,
  saveTimeline: vi.fn(async (..._args: unknown[]) => {}),
  saveCaptions: vi.fn(async (..._args: unknown[]) => {}),
  cancelCut: vi.fn(async (_jobId: string) => ({ success: true }) as { success: boolean; error?: string }),
  cancelMusic: vi.fn(async (_jobId: string) => ({ success: true }) as { success: boolean; error?: string }),
  toast: vi.fn(),
  finalVideoUrl: null as string | null,
  // The page's completion handler, as the orchestrator receives it (P4-C-4 drives it directly).
  onCutUpdate: null as ((cut: Rc3Cut) => void) | null,
  // Owner decision R3: the Voice Bible as it is now.
  voiceProfiles: [] as unknown[],
  // #1105: the final-approval heads the subscription delivers.
  heads: [] as unknown[],
  finalState: 'approved' as 'approved' | 'out_of_date',
  // Step 6 story audit, parts 3 and 4: what the server's config says is on.
  config: null as null | Record<string, unknown>,
  askFirstViewer: vi.fn(async (_jobId: string, _sec: number | null) => ({ success: true })),
}));

vi.mock('@/lib/rc3/useRc3Config', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/rc3/useRc3Config')>()),
  useRc3Config: () => state.config,
}));

vi.mock('../../services/firestore/rc3VoiceBible', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3VoiceBible')>()),
  subscribeToRc3VoiceBible: (_p: string, _s: string | null, cb: (x: unknown[]) => void) => {
    cb(state.voiceProfiles);
    return () => {};
  },
}));

vi.mock('./useRc3Step', () => ({
  useRc3Step: () => ({
    projectId: 'proj1',
    enabled: true,
    approver: null,
    finalVideoUrl: state.finalVideoUrl,
    stageIdOf: () => 44,
    goToStage: vi.fn(),
    rc3Selection: state.selection,
    setRc3Selection: vi.fn(),
  }),
}));
// The hook's own reads are tested in useRc3FinalApproval; the step is tested against what it answers.
vi.mock('../hooks/useRc3FinalApproval', () => ({
  useRc3FinalApproval: () => ({
    heads: [],
    visible: state.heads,
    loading: false,
    ofPart: (i: number) => {
      const h = (state.heads as { partIndex: number; current: unknown }[]).find((x) => x.partIndex === i);
      return h
        ? { head: h, approval: h.current, state: state.finalState, changes: state.finalState === 'approved' ? [] : [{ kind: 'script' }], chain: null }
        : { head: null, approval: null, state: 'not_approved', changes: [], chain: null };
    },
  }),
}));
vi.mock('../hooks/useRc3Upstream', () => ({ useRc3Upstream: () => state.upstream }));
vi.mock('../components/LedgerPanel', () => ({ LedgerPanel: () => null }));
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast: state.toast }) }));
vi.mock('../../services/firestore/rc3Runs', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/firestore/rc3Runs')>()),
  subscribeToRc3VideoPlans: (
    _p: string, _r: string, _d: string, _s: string, cb: (x: unknown[], answered?: boolean) => void, onError: () => void
  ) => {
    if (state.plansRead === 'error') onError();
    else cb(state.plans, state.plansRead === 'ready');
    return () => {};
  },
  subscribeToRc3FinalApprovals: (_p: string, cb: (x: unknown[]) => void) => {
    cb(state.heads);
    return () => {};
  },
  setRc3PlanMusic: (...args: unknown[]) => state.setPlanMusic(...args),
  saveRc3TimelineEdit: (...args: unknown[]) => state.saveTimeline(...args),
  saveRc3Captions: (...args: unknown[]) => state.saveCaptions(...args),
  subscribeToRc3Clips: (_p: string, _r: string, _d: string, _s: string, planId: string, cb: (x: unknown[], answered?: boolean) => void, onError: () => void) => {
    state.clipsSubscribedWith(planId);
    if (state.clipsRead === 'error') onError();
    else cb(state.clips, state.clipsRead === 'ready');
    return () => {};
  },
}));
vi.mock('../hooks/useRc3CutOrchestrator', () => ({
  useRc3CutOrchestrator: (options: { onCutUpdate?: (cut: Rc3Cut) => void }) => {
    state.onCutUpdate = options.onCutUpdate ?? null;
    return {
      cuts: state.cuts,
      running: state.running,
      submitJob: state.submitJob,
      acceptCut: state.acceptCut,
      askFirstViewer: state.askFirstViewer,
      cancelJob: state.cancelCut,
      pendingCompletedUpdates: [],
      clearPendingUpdates: vi.fn(),
    };
  },
}));
vi.mock('../hooks/useRc3MusicOrchestrator', () => ({
  useRc3MusicOrchestrator: (o: { onTrackUpdate: (t: unknown) => void; enabled: boolean }) => {
    state.onTrackUpdate = o.onTrackUpdate;
    state.musicOrchEnabled = o.enabled;
    return {
      tracks: state.musicTracks,
      running: state.musicRunning,
      submitJob: state.submitMusic,
      cancelJob: state.cancelMusic,
      pendingCompletedUpdates: [],
      clearPendingUpdates: vi.fn(),
    };
  },
}));
vi.mock('../../VideoTimeline/VideoTimelineEditor', () => ({
  default: (p: { initialClips: { id: string; musicMuted?: boolean }[]; onClipsChange?: (c: unknown[]) => void }) => {
    state.editorProps = p as unknown as Record<string, unknown>;
    if (state.emitClips) {
      p.onClipsChange?.(state.emitClips);
      return <div data-testid="editor">{p.initialClips.map((c) => c.id).join(',')}</div>;
    }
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

import Rc3FinalCutStep, { isRc3CutDeliverable } from './Rc3FinalCutStep';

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
  state.plansRead = 'ready';
  state.clipsRead = 'ready';
  state.cuts = [];
  state.config = null;
  state.running = false;
  state.finalVideoUrl = null;
  state.musicTracks = [];
  state.musicRunning = false;
  state.mutedByEditor = [];
  state.emitClips = null;
  state.saveTimeline.mockReset();
  state.saveTimeline.mockImplementation(async () => {});
  state.cancelCut.mockClear();
  state.cancelMusic.mockClear();
  state.editedFor = null;
  state.editorProps = {};
  state.setPlanMusic.mockClear();
  state.submitMusic.mockClear();
  vi.unstubAllEnvs();
  state.submitJob.mockClear();
  state.clipsSubscribedWith.mockClear();
  state.toast.mockClear();
  state.onCutUpdate = null;
  state.voiceProfiles = [];
  state.heads = [];
  state.finalState = 'approved';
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

  it('video plans still loading or unreadable never ask to make one', () => {
    state.plans = [];
    for (const [read, testId] of [['loading', 'rc3-picker-loading'], ['error', 'rc3-picker-failed']] as const) {
      state.plansRead = read;
      wrap();
      expect(screen.getByTestId(testId)).toBeTruthy();
      expect(screen.queryByText(t('rc3_step_make_video_first'))).toBeNull();
      cleanup();
    }
  });

  it.each(['runsState', 'directionsState', 'storyboardsState'])('%s loading or unreadable: no "approve first"', (key) => {
    const chain = { runs: [run], run, directions: [direction], direction };
    const missing = { runsState: {}, directionsState: { runs: [run], run }, storyboardsState: chain }[key];
    for (const [read, testId] of [['loading', 'rc3-picker-loading'], ['error', 'rc3-picker-failed']] as const) {
      state.upstream = { ...empty, ...missing, [key]: read };
      wrap();
      expect(screen.getByTestId(testId)).toBeTruthy();
      for (const ask of ['rc3_step_approve_script_first', 'rc3_step_approve_direction_first', 'rc3_step_approve_storyboard_first'] as const) {
        expect(screen.queryByText(t(ask))).toBeNull();
      }
      cleanup();
    }
  });

  it('clips not answered yet say loading, and unreadable clips say so, never "no ready clips"', () => {
    state.clips = [];
    for (const [read, text] of [['loading', 'rc3_read_loading'], ['error', 'rc3_read_failed']] as const) {
      state.clipsRead = read;
      wrap();
      expect(screen.getByTestId('read-state').textContent).toBe(t(text));
      expect(screen.queryByText(t('rc3_cut_no_ready_clips'))).toBeNull();
      cleanup();
    }
  });

  it('puts ready clips in the editor and names a failed shot in the amber note (R5)', () => {
    state.clips = [clip('SH1'), clip('SH2', { status: 'failed' })];
    wrap();
    expect(screen.getByTestId('editor').textContent).toBe('SH1');
    expect(screen.getByTestId('cut-notes').textContent).toContain(interpolate(t('rc3_cut_left_out'), { shots: '#2' }));
  });

  it('owner decision R3: names a shot whose line was spoken with an older voice, and still uses it', () => {
    state.voiceProfiles = [{ docId: 'vb1', characterKey: 'master:C_A', displayName: 'Narin', status: 'approved', version: 2 }];
    state.clips = [
      clip('SH1', { dialogueAudio: 'voice', lipsyncVoice: { speaker: 'C_A', profile: { docId: 'vb1', version: 1 } } }),
      clip('SH2', { dialogueAudio: 'voice', lipsyncVoice: { speaker: 'C_A', profile: { docId: 'vb1', version: 2 } } }),
    ];
    wrap();
    const notes = screen.getByTestId('cut-notes').textContent;
    expect(notes).toContain(interpolate(t('rc3_cut_note_old_voice'), { n: '1', name: 'Narin' }));
    expect(notes).not.toContain(interpolate(t('rc3_cut_note_old_voice'), { n: '2', name: 'Narin' }));
    expect(screen.getByTestId('editor').textContent).toBe('SH1,SH2');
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

  it('captions are on by default and the export says so', async () => {
    wrap();
    expect(screen.getByRole('switch', { name: t('rc3_cut_captions_switch') }).getAttribute('aria-checked')).toBe('true');
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    expect((state.submitJob.mock.calls[0][0] as { captionsEnabled: boolean }).captionsEnabled).toBe(true);
  });

  it('turning captions off saves the choice on the plan and exports without them', async () => {
    state.saveCaptions.mockClear();
    wrap();
    fireEvent.click(screen.getByRole('switch', { name: t('rc3_cut_captions_switch') }));
    expect(state.saveCaptions).toHaveBeenCalledWith('proj1', expect.any(String), expect.any(String), expect.any(String), 'newest', false);
    expect(screen.getByText(t('rc3_cut_captions_off_note'))).toBeTruthy();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    expect((state.submitJob.mock.calls[0][0] as { captionsEnabled: boolean }).captionsEnabled).toBe(false);
  });

  it('a plan saved with captions off opens with them off', () => {
    state.plans = [{ ...plan('newest'), captionsEnabled: false } as never, plan('older')];
    wrap();
    expect(screen.getByRole('switch', { name: t('rc3_cut_captions_switch') }).getAttribute('aria-checked')).toBe('false');
  });

  it('a caption choice that was not saved goes back and says so', async () => {
    state.saveCaptions.mockRejectedValueOnce(new Error('offline'));
    state.toast.mockClear();
    wrap();
    fireEvent.click(screen.getByRole('switch', { name: t('rc3_cut_captions_switch') }));
    await waitFor(() =>
      expect(screen.getByRole('switch', { name: t('rc3_cut_captions_switch') }).getAttribute('aria-checked')).toBe('true')
    );
    expect(state.toast).toHaveBeenCalledWith(expect.objectContaining({ title: t('rc3_cut_captions_save_failed') }));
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

  it('names the joins where the picture may jump', () => {
    const seam = { after: 'SH1', before: 'SH2', kind: 'continuous', similarity: 0.31, weak: true };
    state.cuts = [
      cutDoc('c1', { seams: [seam, { ...seam, after: 'SH2', before: 'SH3', similarity: 0.9, weak: false }] }),
      cutDoc('c2', { seams: [{ ...seam, similarity: null, weak: false }] }),
    ];
    wrap();
    expect(screen.getByTestId('cut-seams-c1').textContent).toBe(interpolate(t('rc3_cut_seams_weak'), { shots: 'SH1 → SH2' }));
    expect(screen.queryByTestId('cut-seams-c2')).toBeNull();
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

// RC4 SA-P4 P4-C-4: a cut whose verified scene state could not be read is kept, but never handed over as the final
// video. Without the export contract the cut doc's own error carries the runtime's code; with it, the manifest decides.
describe('Rc3FinalCutStep: a cut whose scene state could not be read (P4-C-4)', () => {
  const detail = 'a stamped (v2) graph needs its v2 reader, which is registered in P4';
  const message = `The verified scene state of this episode could not be read, so the sound was not mixed: ${detail}`;
  const unreadable = { code: 'state_unavailable', message };
  const manifestDoc = (extra: Partial<Rc3ExportManifest> = {}): Rc3ExportManifest => ({
    version: 1,
    measured: { durationSec: 10 },
    length: { measuredSec: 10, targetSec: null },
    audioMode: 'voiced',
    lines: [],
    silentLines: [],
    leftOutLines: [],
    checkFinal: [],
    codes: [],
    blocking: [],
    verdict: 'pass',
    override: null,
    ...extra,
  });
  const blockedByState = (extra: Partial<Rc3ExportManifest> = {}) =>
    manifestDoc({ codes: ['state_unavailable'], blocking: ['state_unavailable'], verdict: 'blocked', ...extra });
  const unmixed = { mixed: false, error: message.slice(0, 300) };

  let downloads: ReturnType<typeof vi.spyOn>;
  beforeEach(() => {
    downloads = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });
  afterEach(() => downloads.mockRestore());

  /** The page's completion handler on ``cut``, as the orchestrator calls it once a cut is terminal. */
  const finish = (cut: Rc3Cut) => {
    wrap();
    expect(state.onCutUpdate).toBeTypeOf('function');
    state.onCutUpdate?.(cut);
  };
  const titles = () => state.toast.mock.calls.map(([arg]) => (arg as { title: string }).title);

  it('never downloads it or says the final cut is ready without the export contract', () => {
    finish(cutDoc('c1', { error: unreadable, soundBed: unmixed }));
    expect(downloads).not.toHaveBeenCalled();
    expect(state.toast).toHaveBeenCalledTimes(1);
    expect(state.toast).toHaveBeenCalledWith({ variant: 'destructive', title: t('rc3_cut_state_unavailable_toast') });
    expect(titles()).not.toContain(t('rc3_cut_done_toast'));
    expect(titles()).not.toContain(t('rc3_cut_blocked_toast')); // there is no export check to name
  });

  it('shows it kept but not final, in the amber verdict a blocked cut uses, with no accept form', () => {
    state.cuts = [
      cutDoc('c2', { error: unreadable, soundBed: unmixed }),
      cutDoc('c1', {
        manifest: blockedByState({ codes: ['DIALOGUE_NOT_AUDIBLE'], blocking: ['DIALOGUE_NOT_AUDIBLE'], silentLines: ['B1'] }),
      }),
    ];
    wrap();
    const verdict = screen.getByTestId('cut-verdict-c2');
    expect(verdict.dataset.verdict).toBe('state_unavailable');
    expect(verdict.children[0].textContent).toBe(t('rc3_cut_verdict_state_unavailable'));
    expect(verdict.children[1].textContent).toBe(t('rc3_cut_verdict_state_unavailable_why'));
    expect(verdict.textContent).not.toContain(detail); // the reader detail stays on the sound line, once
    // The same block, label and reason styles as the export check's blocked verdict: no new visual language.
    const blocked = screen.getByTestId('cut-verdict-c1');
    expect(verdict.className).toBe(blocked.className);
    expect(verdict.children[0].className).toBe(blocked.children[0].className);
    expect(verdict.children[0].className).toContain('text-status-draft'); // the warning tone (was text-amber-700 before the token pass)
    expect(verdict.children[1].className).toBe(blocked.children[1].className);
    expect(screen.queryByTestId('cut-accept-c2')).toBeNull();
    expect(screen.queryByTestId('cut-accept-reason-c2')).toBeNull();
    const row = screen.getByTestId('cut-c2');
    expect(row.querySelector('button')?.textContent).toBe(t('rc3_cut_download_not_final'));
    expect(screen.getByTestId('cut-sound-c2').textContent).toBe(interpolate(t('rc3_cut_sound_unmixed'), { error: unmixed.error }));
    expect(row.textContent).not.toContain(t('rc3_cut_status_failed')); // completed, not failed
  });

  it('keeps a finished cut without the contract and without an error final, as before', () => {
    finish(cutDoc('c1'));
    expect(downloads).not.toHaveBeenCalled(); // announced, not downloaded: the row has the button
    expect(state.toast).toHaveBeenCalledWith({ title: t('rc3_cut_done_toast') });
    cleanup();
    state.cuts = [cutDoc('c1')];
    wrap();
    expect(screen.queryByTestId('cut-verdict-c1')).toBeNull();
    expect(screen.getByTestId('cut-c1').querySelector('button')?.textContent).toBe(t('rc3_cut_download'));
  });

  it('still ships a cut whose paid sound failed (the 401 case) as final', () => {
    const failedSound = { mixed: false, error: 'RuntimeError: ElevenLabs /sound-generation answered 401' };
    finish(cutDoc('c1', { soundBed: failedSound }));
    expect(downloads).not.toHaveBeenCalled();
    expect(titles()).toEqual([t('rc3_cut_done_toast')]);
    cleanup();
    state.cuts = [cutDoc('c1', { soundBed: failedSound })];
    wrap();
    expect(screen.queryByTestId('cut-verdict-c1')).toBeNull();
    expect(screen.getByTestId('cut-sound-c1').textContent).toBe(interpolate(t('rc3_cut_sound_unmixed'), { error: failedSound.error }));
    expect(screen.getByTestId('cut-c1').querySelector('button')?.textContent).toBe(t('rc3_cut_download'));
  });

  it('says why the export check blocked it, and the PD can still accept it, with the contract', async () => {
    finish(cutDoc('c1', { manifest: blockedByState() }));
    expect(downloads).not.toHaveBeenCalled();
    expect(titles()).toEqual([t('rc3_cut_blocked_toast')]);
    cleanup();
    state.cuts = [cutDoc('c1', { manifest: blockedByState() })];
    wrap();
    const verdict = screen.getByTestId('cut-verdict-c1');
    expect(verdict.dataset.verdict).toBe('blocked');
    expect(verdict.children[0].textContent).toBe(t('rc3_cut_verdict_blocked'));
    expect(verdict.children[1].textContent).toBe(t('rc3_cut_verdict_state_unavailable_why'));
    fireEvent.change(screen.getByTestId('cut-accept-reason-c1'), { target: { value: 'Sound-free review cut for the client' } });
    fireEvent.click(screen.getByTestId('cut-accept-c1'));
    await waitFor(() => expect(state.acceptCut).toHaveBeenCalledWith('c1', 'Sound-free review cut for the client'));
  });

  it('lets the manifest alone decide when there is one', () => {
    const accepted = blockedByState({ override: { by: 'u1', reason: 'Sound-free review cut', at: 'x', codes: ['state_unavailable'] } });
    finish(cutDoc('c1', { manifest: accepted, error: unreadable }));
    expect(downloads).not.toHaveBeenCalled();
    expect(titles()).toEqual([t('rc3_cut_done_toast')]);
    cleanup();
    state.cuts = [cutDoc('c2', { manifest: manifestDoc(), error: unreadable }), cutDoc('c1', { manifest: accepted, error: unreadable })];
    wrap();
    expect(screen.getByTestId('cut-verdict-c2').dataset.verdict).toBe('pass');
    expect(screen.getByTestId('cut-verdict-c1').children[0].textContent).toBe(t('rc3_cut_verdict_accepted'));
    expect(screen.getByTestId('cut-c2').querySelector('button')?.textContent).toBe(t('rc3_cut_download'));
    expect(screen.getByTestId('cut-c1').querySelector('button')?.textContent).toBe(t('rc3_cut_download'));
  });

  it('keeps any other error on a finished cut final, as before', () => {
    finish(cutDoc('c1', { error: { code: 'lost_worker', message: 'x' } }));
    expect(downloads).not.toHaveBeenCalled();
    expect(titles()).toEqual([t('rc3_cut_done_toast')]);
  });

  it('leaves failed and cancelled cuts as they were', () => {
    finish(cutDoc('c1', { status: 'failed', error: unreadable, videoKey: null }));
    state.onCutUpdate?.(cutDoc('c2', { status: 'cancelled', error: null, videoKey: null }));
    expect(downloads).not.toHaveBeenCalled();
    expect(state.toast).toHaveBeenCalledTimes(1);
    expect(state.toast).toHaveBeenCalledWith({ variant: 'destructive', title: t('rc3_cut_status_failed'), description: message });
    cleanup();
    state.cuts = [cutDoc('c1', { status: 'failed', error: unreadable, videoKey: null })];
    wrap();
    expect(screen.getByTestId('cut-c1').textContent).toContain(`${t('rc3_cut_status_failed')}: ${message}`);
    expect(screen.queryByTestId('cut-verdict-c1')).toBeNull();
  });

  it('decides what is final from the manifest, or else from the cut error code', () => {
    expect(isRc3CutDeliverable(cutDoc('c'))).toBe(true);
    expect(isRc3CutDeliverable(cutDoc('c', { error: unreadable }))).toBe(false);
    expect(isRc3CutDeliverable(cutDoc('c', { error: { code: 'lost_worker', message: 'x' } }))).toBe(true);
    expect(isRc3CutDeliverable(cutDoc('c', { manifest: manifestDoc(), error: unreadable }))).toBe(true);
    expect(isRc3CutDeliverable(cutDoc('c', { manifest: blockedByState() }))).toBe(false);
    expect(isRc3CutDeliverable(cutDoc('c', { manifest: blockedByState({ override: { by: 'u', reason: 'r', at: 'x', codes: [] } }) }))).toBe(true);
    expect(isRc3CutDeliverable(cutDoc('c', { manifest: manifestDoc({ verdict: 'draft', audioMode: 'silent_draft' }) }))).toBe(false);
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
    state.plans = [{ ...plan('newest'), music }];
  };

  it('the switch never starts a paid job: with no finished track it cannot turn on (final-cut fix 2026-12-18)', () => {
    withMusic();
    wrap();
    fireEvent.click(screen.getByRole('switch', { name: t('rc3_music_switch') }));
    expect(state.setPlanMusic).not.toHaveBeenCalled();
    expect(state.submitMusic).not.toHaveBeenCalled();
  });

  it('"Make a music track" asks for one track for the timeline length, and leaves the switch alone', async () => {
    withMusic();
    wrap();
    fireEvent.click(screen.getByTestId('music-make-track'));
    await waitFor(() => expect(state.submitMusic).toHaveBeenCalledTimes(1));
    expect(state.submitMusic).toHaveBeenCalledWith({ lengthSec: 10 });
    expect(state.setPlanMusic).not.toHaveBeenCalled();
  });

  it('a running track can be stopped with the music job\'s own cancel', async () => {
    withMusic();
    state.musicRunning = true;
    state.musicTracks = [{ ...track('t3'), status: 'running', audioKey: null }];
    wrap();
    await act(async () => {
      fireEvent.click(screen.getByText(t('rc3_music_cancel')));
    });
    expect(state.cancelMusic).toHaveBeenCalledWith('t3');
    expect(screen.getByTestId('music-stop').getAttribute('data-state')).toBe('stopping');
  });

  it('sends the timeline with the music request only while the music follows the story', async () => {
    withMusic();
    state.config = { storyMusic: true };
    wrap();
    fireEvent.click(screen.getByTestId('music-make-track'));
    await waitFor(() => expect(state.submitMusic).toHaveBeenCalledTimes(1));
    expect(state.submitMusic).toHaveBeenCalledWith({ lengthSec: 10, shots: [{ shotId: 'SH1', sec: 5 }, { shotId: 'SH2', sec: 5 }] });
  });

  it('offers the first viewer on a finished video, only while the server has it on', async () => {
    state.cuts = [cutDoc('c1')];
    const view = wrap();
    expect(screen.queryByTestId('first-viewer-c1')).toBeNull();
    state.config = { firstViewer: true };
    view.rerender(<LanguageProvider><Rc3FinalCutStep /></LanguageProvider>);
    fireEvent.click(screen.getByTestId('first-viewer-ask-c1'));
    await waitFor(() => expect(state.askFirstViewer).toHaveBeenCalledWith('c1', 10));
  });

  it('switching on with a finished track starts none', () => {
    withMusic();
    state.musicTracks = [track('t1')];
    wrap();
    fireEvent.click(screen.getByRole('switch', { name: t('rc3_music_switch') }));
    expect(state.submitMusic).not.toHaveBeenCalled();
  });

  it('the first track of a film is switched on when it lands (audit gap 10)', async () => {
    withMusic();
    wrap();
    fireEvent.click(screen.getByTestId('music-make-track'));
    await waitFor(() => expect(state.submitMusic).toHaveBeenCalled());
    await act(async () => {});
    act(() => state.onTrackUpdate?.(track('mj1')));
    expect(state.setPlanMusic.mock.calls[0][5]).toEqual({ trackId: 'mj1', enabled: true });
  });

  it('a track this tab asked for is picked when it lands', async () => {
    withMusic({ enabled: true, trackId: 't0', mutedShotIds: [] });
    state.musicTracks = [track('t0')];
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

describe('Rc3FinalCutStep: the direction picker says why an approved direction is not offered (S3-007 R-M3)', () => {
  // eslint-disable-next-line mithril/no-raw-hangul -- story names the test reads back, not UI copy
  const MINA = '미나';
  const storyRun = { ...run, storyPack: { entities: [{ entity_id: 'C_MINA', display_name: MINA }] } } as unknown as Rc3Run;
  const redrawn = { id: 'dir00003' } as Rc3Direction;
  afterEach(() => localStorage.clear());

  for (const lang of ['ko', 'en'] as const) {
    it(`names the left-out direction and the one shown instead, by the Direction step's numbers (${lang})`, () => {
      if (lang === 'en') localStorage.setItem('language_override', 'en');
      const tr = (key: Parameters<typeof translate>[0]) => translate(key, lang);
      state.upstream = {
        ...state.upstream,
        runs: [storyRun],
        run: storyRun,
        directionSeq: { [direction.id]: 2, dir00003: 3 },
        unavailableDirections: [{ direction: redrawn, scriptChanged: false, changedSheets: ['CHAR:C_MINA'] }],
        droppedDirectionId: 'dir00003',
      };
      wrap();
      const lines = [...screen.getByRole('status').querySelectorAll('p')].map((p) => p.textContent);
      expect(lines).toEqual([
        interpolate(tr('rc3_direction_unavailable_sheets'), { label: '#3', sheets: MINA }),
        // The shown direction by the Direction step's number, as its option is labelled (owner decision 2026-11-24).
        interpolate(tr('rc3_direction_unavailable_shown'), { from: '#3', to: '#2' }),
        tr('rc3_direction_unavailable_remedy'),
      ]);
      expect(screen.getByRole('status').textContent).not.toMatch(/CHAR:|C_MINA|dir0000/);
      // The direction picker shows the same number for the direction it offers.
      expect(screen.getByText(tr('rc3_step_pick_direction')).closest('label')?.textContent).toContain('#2');
    });
  }
});

describe('Rc3FinalCutStep final approval (#1105 R11)', () => {
  const head = (cutId: string) => ({
    partIndex: 0,
    currentRecordId: 'rec1',
    current: {
      kind: 'approve',
      partIndex: 0,
      cut: {
        runId: 'run00001',
        directionId: 'dir00001',
        storyboardId: 'sb000001',
        planId: 'newest',
        cutId,
        videoKey: `cuts/${cutId}.mp4`,
        videoUrl: `https://cdn/${cutId}.mp4`,
        durationSec: 10,
      },
      pins: [],
      approvedBy: { id: 'u1', name: 'Mina' },
      approvedAt: null,
      codes: [],
    },
  });

  it('puts "Approved" on the approved cut only and "Approve as final" on the other deliverable one', () => {
    state.cuts = [cutDoc('c2'), cutDoc('c1')];
    state.heads = [head('c1')];
    wrap();
    expect(screen.getByTestId('cut-approved-c1')).toBeTruthy();
    expect(screen.queryByTestId('cut-approved-c2')).toBeNull();
    expect(screen.queryByTestId('cut-approve-c1')).toBeNull();
    expect(screen.getByTestId('cut-approve-c2').textContent).toBe(t('rc3_final_approve'));
  });

  it('an out-of-date approval is not shown as the approved cut', () => {
    state.cuts = [cutDoc('c1')];
    state.heads = [head('c1')];
    state.finalState = 'out_of_date';
    wrap();
    expect(screen.queryByTestId('cut-approved-c1')).toBeNull();
    expect(screen.getByTestId('cut-state-badge').textContent).toBe(t('rc3_final_not_approved'));
  });

  it('offers no approve on a blocked or failed cut', () => {
    state.cuts = [
      cutDoc('c2', { manifest: { verdict: 'blocked', blocking: [], length: {}, silentLines: [], leftOutLines: [], lines: [] } as unknown as Rc3ExportManifest }),
      cutDoc('c1', { status: 'failed', videoKey: null as unknown as string }),
    ];
    wrap();
    expect(screen.queryByTestId('cut-approve-c2')).toBeNull();
    expect(screen.queryByTestId('cut-approve-c1')).toBeNull();
  });

  it('swaps the exported badge for the part\'s approval state', () => {
    state.cuts = [cutDoc('c1')];
    wrap();
    expect(screen.getByTestId('cut-state-badge').textContent).toBe(t('rc3_final_not_approved'));
    cleanup();
    state.heads = [head('c1')];
    wrap();
    expect(screen.getByTestId('cut-state-badge').textContent).toBe(t('rc3_final_approved'));
  });

  it('confirms with a reason when the cut left shots out, then posts the approval', async () => {
    const fetchMock = vi.fn(async () => ({ ok: true, json: async () => ({ record: {} }) }));
    vi.stubGlobal('fetch', fetchMock);
    state.cuts = [cutDoc('c1', { leftOut: [{ number: 2 }] as unknown as Rc3Cut['leftOut'] })];
    wrap();
    fireEvent.click(screen.getByTestId('cut-approve-c1'));
    const confirm = screen.getByTestId('cut-approve-confirm-button-c1') as HTMLButtonElement;
    expect(screen.getByTestId('cut-approve-confirm-c1').textContent).toContain(interpolate(t('rc3_final_code_shots_left_out'), { n: 1 }));
    expect(confirm.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('cut-approve-reason-c1'), { target: { value: 'the missing shot is cut on purpose' } });
    expect(confirm.disabled).toBe(false);
    fireEvent.click(confirm);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, { body: string }];
    expect(url).toBe('/api/rc3-approvals/final');
    expect(JSON.parse(init.body)).toMatchObject({ projectId: 'proj1', cutJobId: 'c1', reason: 'the missing shot is cut on purpose' });
    vi.unstubAllGlobals();
  });

  it('the video set before final approval is approved with the same form: its reason, and the refusal in words', async () => {
    const fetchMock = vi.fn(async () => ({ ok: false, json: async () => ({ error: 'Job 0f0f0f0f-1111 not found', code: 'not_found' }) }));
    vi.stubGlobal('fetch', fetchMock);
    state.finalVideoUrl = 'https://cdn/c1.mp4';
    state.cuts = [cutDoc('c1', { videoUrl: 'https://cdn/c1.mp4', leftOut: [{ number: 2 }] as unknown as Rc3Cut['leftOut'] })];
    wrap();
    fireEvent.click(screen.getByTestId('legacy-approve-c1'));
    expect(fetchMock).not.toHaveBeenCalled(); // it used to post with no reason, be refused, and say nothing
    fireEvent.change(screen.getByTestId('legacy-approve-reason-c1'), { target: { value: 'the missing shot is cut on purpose' } });
    fireEvent.click(screen.getByTestId('legacy-approve-confirm-button-c1'));
    await waitFor(() =>
      expect(screen.getByTestId('legacy-approve-confirm-c1').textContent).toContain(t('error_action_failed_generic'))
    );
    expect(screen.getByTestId('legacy-approve-confirm-c1').textContent).not.toContain('0f0f0f0f');
    vi.unstubAllGlobals();
  });

  it('after a withdrawal the cleared project video is not offered as an earlier one', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => ({}) })));
    vi.stubGlobal('confirm', () => true);
    state.finalVideoUrl = 'https://cdn/c1.mp4';
    state.cuts = [cutDoc('c1', { videoUrl: 'https://cdn/c1.mp4' })];
    state.heads = [head('c1')];
    const view = wrap();
    await act(async () => {
      fireEvent.click(screen.getByText(t('rc3_final_withdraw')));
    });
    state.heads = [{ ...(head('c1') as object), current: null }];
    view.rerender(<LanguageProvider><Rc3FinalCutStep /></LanguageProvider>);
    expect(screen.getByTestId('final-approval-none')).toBeTruthy();
    expect(screen.queryByTestId('final-approval-legacy')).toBeNull();
    vi.unstubAllGlobals();
  });

  it('shows the server refusal in the confirm', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, json: async () => ({ error: 'Source changed', code: 'inputs_changed' }) })));
    state.cuts = [cutDoc('c1')];
    wrap();
    state.clips = [clip('SH1'), clip('SH2')];
    fireEvent.click(screen.getByTestId('cut-approve-c1'));
    const reason = screen.queryByTestId('cut-approve-reason-c1');
    if (reason) fireEvent.change(reason, { target: { value: 'checked by hand, fine' } });
    fireEvent.click(screen.getByTestId('cut-approve-confirm-button-c1'));
    await waitFor(() => expect(screen.getByTestId('cut-approve-confirm-c1').textContent).toContain('Source changed'));
    vi.unstubAllGlobals();
  });
});

describe('Rc3FinalCutStep: the timeline is kept and exported as shown (final-cut fix 2026-12-18)', () => {
  const tc = (id: string, extra: Record<string, unknown> = {}) => ({
    id,
    s3ClipUrl: `https://cdn/${id.split('#')[0]}.mp4`,
    label: `#${id.slice(2, 3)}`,
    accentColor: '#fff',
    sourceDuration: 5,
    trimIn: 0,
    trimOut: 5,
    ...extra,
  });
  // SH1 split at 2 s, SH2 copied (the copy faded), SH2 at half volume.
  const SPLIT = [
    tc('SH1#a', { trimOut: 2, caption: 'Hello' }),
    tc('SH1#b', { trimIn: 2, caption: 'Hello' }),
    tc('SH2', { volume: 0.5 }),
    tc('SH2#copy1', { fadeIn: 0.5, fadeOut: 0.5 }),
  ];
  const savedEdit = {
    version: 1,
    entries: [
      { id: 'SH2', shotId: 'SH2', videoKey: 'k/SH2.mp4', trimIn: 1, trimOut: 4, volume: 0.5 },
      { id: 'SH1#a', shotId: 'SH1', videoKey: 'k/SH1.mp4', trimIn: 0, trimOut: 2 },
      { id: 'SH1#b', shotId: 'SH1', videoKey: 'k/SH1.mp4', trimIn: 2, trimOut: 5 },
    ],
    shots: [
      { shotId: 'SH1', videoKey: 'k/SH1.mp4' },
      { shotId: 'SH2', videoKey: 'k/SH2.mp4' },
    ],
  };

  afterEach(() => vi.useRealTimers());

  it('exports split halves and copies, each with its own trim and its shot\'s draw', async () => {
    state.emitClips = SPLIT;
    wrap();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    const sent = (state.submitJob.mock.calls[0][0] as { clips: Record<string, unknown>[] }).clips;
    expect(sent.map((c) => [c.shotId, c.videoKey, c.trimIn, c.trimOut, c.volume, c.fadeIn])).toEqual([
      ['SH1', 'k/SH1.mp4', 0, 2, undefined, undefined],
      ['SH1', 'k/SH1.mp4', 2, 5, undefined, undefined],
      ['SH2', 'k/SH2.mp4', 0, 5, 0.5, undefined],
      ['SH2', 'k/SH2.mp4', 0, 5, undefined, 0.5],
    ]);
    // The summary counts the timeline as edited.
    expect(screen.getByText(interpolate(t('rc3_cut_count_clips'), { n: '4' }))).toBeTruthy();
  });

  it('saves the timeline on the plan a moment after an edit and says so', async () => {
    vi.useFakeTimers();
    state.emitClips = SPLIT;
    wrap();
    expect(screen.getByTestId('timeline-save-state').getAttribute('data-state')).toBe('saving');
    expect(screen.getByText(t('rc3_cut_timeline_saving'))).toBeTruthy();
    expect(state.saveTimeline).not.toHaveBeenCalled();
    await act(async () => {
      vi.advanceTimersByTime(800);
    });
    expect(state.saveTimeline).toHaveBeenCalledTimes(1);
    const [projectId, runId, directionId, storyboardId, planId, edit] = state.saveTimeline.mock.calls[0] as [
      string, string, string, string, string, { entries: { id: string; shotId: string; videoKey: string }[] },
    ];
    expect([projectId, runId, directionId, storyboardId, planId]).toEqual(['proj1', 'run00001', 'dir00001', 'sb000001', 'newest']);
    expect(edit.entries.map((e) => [e.id, e.shotId, e.videoKey])).toEqual([
      ['SH1#a', 'SH1', 'k/SH1.mp4'],
      ['SH1#b', 'SH1', 'k/SH1.mp4'],
      ['SH2', 'SH2', 'k/SH2.mp4'],
      ['SH2#copy1', 'SH2', 'k/SH2.mp4'],
    ]);
    expect(screen.getByTestId('timeline-save-state').getAttribute('data-state')).toBe('saved');
    expect(screen.getByText(t('rc3_cut_timeline_saved'))).toBeTruthy();
  });

  it('says when the timeline could not be saved, and Try again saves it', async () => {
    vi.useFakeTimers();
    state.saveTimeline.mockRejectedValueOnce(new Error('offline'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    state.emitClips = SPLIT;
    wrap();
    await act(async () => {
      vi.advanceTimersByTime(800);
    });
    expect(screen.getByTestId('timeline-save-state').getAttribute('data-state')).toBe('error');
    expect(screen.getByText(new RegExp(t('rc3_cut_timeline_save_failed')))).toBeTruthy();
    await act(async () => {
      fireEvent.click(screen.getByTestId('timeline-save-retry'));
    });
    expect(state.saveTimeline).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('timeline-save-state').getAttribute('data-state')).toBe('saved');
  });

  it('writes nothing when the page is only opened', async () => {
    vi.useFakeTimers();
    wrap();
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    expect(state.saveTimeline).not.toHaveBeenCalled();
    expect(screen.getByTestId('timeline-save-state').getAttribute('data-state')).toBe('idle');
  });

  it('restores the saved timeline on load, and writes nothing when it is unchanged', async () => {
    vi.useFakeTimers();
    state.plans = [{ ...plan('newest'), timelineEdit: savedEdit }];
    wrap();
    const seeded = state.editorProps.initialClips as { id: string; trimIn: number; trimOut: number; volume?: number }[];
    expect(seeded.map((c) => [c.id, c.trimIn, c.trimOut, c.volume])).toEqual([
      ['SH2', 1, 4, 0.5],
      ['SH1#a', 0, 2, undefined],
      ['SH1#b', 2, 5, undefined],
    ]);
    expect(screen.queryByTestId('timeline-reset-note')).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(2000);
    });
    expect(state.saveTimeline).not.toHaveBeenCalled();
  });

  it('a clip taken out can be put back after a reload, whole and in its place, and that is saved', async () => {
    vi.useFakeTimers();
    const [sh2] = savedEdit.entries;
    state.plans = [{ ...plan('newest'), timelineEdit: { ...savedEdit, entries: [sh2] } }];
    wrap();
    expect(screen.getByTestId('editor').textContent).toBe('SH2');
    expect(screen.getByTestId('timeline-taken-out').textContent).toContain(t('rc3_cut_taken_out'));
    await act(async () => {
      fireEvent.click(screen.getByText(interpolate(t('rc3_cut_put_back'), { shot: '#1' })));
    });
    const seeded = state.editorProps.initialClips as { id: string; trimIn: number; trimOut: number }[];
    // SH2 keeps its trim.
    expect(seeded.map((c) => [c.id, c.trimIn, c.trimOut])).toEqual([['SH1', 0, 5], ['SH2', 1, 4]]);
    expect(screen.queryByTestId('timeline-taken-out')).toBeNull();
    await act(async () => {
      vi.advanceTimersByTime(800);
    });
    const edit = state.saveTimeline.mock.calls[0][5] as { entries: { id: string }[]; shots: { shotId: string }[] };
    expect(edit.entries.map((e) => e.id)).toEqual(['SH1', 'SH2']);
    expect(edit.shots.map((s) => s.shotId)).toEqual(['SH1', 'SH2']);
  });

  it.each([true, undefined])('passes on whether the server says the export is free (%s)', async (exportFree) => {
    state.config = { ...state.config, exportFree } as never;
    wrap();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    fireEvent.click(screen.getByText('confirm-export'));
    await waitFor(() => expect(state.submitJob).toHaveBeenCalledTimes(1));
    expect((state.submitJob.mock.calls[0][0] as { free?: boolean }).free).toBe(exportFree);
  });

  it('"Not now" to the export or the music is no failure', async () => {
    const no = { success: false, error: t('paid_cancelled_notice') };
    state.submitJob.mockResolvedValueOnce(no as never);
    state.submitMusic.mockResolvedValueOnce(no as never);
    wrap();
    fireEvent.click(screen.getByText(t('rc3_cut_export')));
    await act(async () => {
      fireEvent.click(screen.getByText('confirm-export'));
    });
    await act(async () => {
      fireEvent.click(screen.getByText(t('rc3_music_make_track')));
    });
    expect(state.submitJob).toHaveBeenCalledTimes(1);
    expect(state.submitMusic).toHaveBeenCalledTimes(1);
    expect(state.toast).not.toHaveBeenCalled();
  });

  it('keeps the edits of unchanged clips, drops and names those of a redrawn clip, and saves the result', async () => {
    vi.useFakeTimers();
    state.plans = [{ ...plan('newest'), timelineEdit: savedEdit }];
    state.clips = [clip('SH1', { videoKey: 'k/SH1-v2.mp4' }), clip('SH2')];
    wrap();
    const seeded = state.editorProps.initialClips as { id: string; trimIn: number; trimOut: number }[];
    expect(seeded.map((c) => [c.id, c.trimIn, c.trimOut])).toEqual([
      ['SH2', 1, 4],
      ['SH1', 0, 5],
    ]);
    expect(screen.getByTestId('timeline-reset-note').textContent).toBe(
      interpolate(t('rc3_cut_timeline_reset'), { shots: '#1' })
    );
    await act(async () => {
      vi.advanceTimersByTime(800);
    });
    const edit = state.saveTimeline.mock.calls[0][5] as { entries: { id: string; videoKey: string }[] };
    expect(edit.entries.map((e) => [e.id, e.videoKey])).toEqual([
      ['SH2', 'k/SH2.mp4'],
      ['SH1', 'k/SH1-v2.mp4'],
    ]);
  });

  it('a running export can be cancelled; "Stopped" shows only once the cut reads cancelled', async () => {
    state.running = true;
    state.cuts = [cutDoc('c1', { status: 'running', progress: 0.4, videoKey: null } as Partial<Rc3Cut>)];
    const view = wrap();
    await act(async () => {
      fireEvent.click(screen.getByText(t('rc3_cut_cancel')));
    });
    expect(state.cancelCut).toHaveBeenCalledWith('c1');
    expect(screen.getByTestId('cut-stop').getAttribute('data-state')).toBe('stopping');
    state.running = false;
    state.cuts = [cutDoc('c1', { status: 'cancelled', videoKey: null } as Partial<Rc3Cut>)];
    view.rerender(<LanguageProvider><Rc3FinalCutStep /></LanguageProvider>);
    expect(screen.getByTestId('cut-stop').getAttribute('data-state')).toBe('stopped');
    expect(screen.getByTestId('cut-stop').textContent).toBe(t('rc3_job_stopped'));
  });

  it('a refused cancel says why and offers it again', async () => {
    state.cancelCut.mockResolvedValueOnce({ success: false, error: 'already finished' });
    state.running = true;
    state.cuts = [cutDoc('c1', { status: 'running', progress: 0.4, videoKey: null } as Partial<Rc3Cut>)];
    wrap();
    await act(async () => {
      fireEvent.click(screen.getByText(t('rc3_cut_cancel')));
    });
    expect(screen.getByTestId('cut-stop').textContent).toContain(
      interpolate(t('rc3_job_stop_failed'), { error: 'already finished' })
    );
    expect(screen.getByText(t('rc3_cut_cancel'))).toBeTruthy();
  });
});
