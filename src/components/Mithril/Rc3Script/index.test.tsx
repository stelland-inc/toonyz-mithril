// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockAuth = vi.fn();
const mockSubscribeRuns = vi.fn();
const mockSubmitJob = vi.fn();
const mockCancelJob = vi.fn();
const mockSetRc3Selection = vi.fn();
const mockSetPipelineSettings = vi.fn();
const mockSetCurrentStage = vi.fn();
const mockFetch = vi.fn();
const mockGetStorySplits = vi.fn();
const mockGetChapter = vi.fn();
const mockUnsubscribeSource = vi.fn();
const mockSubscribeSource = vi.fn();
const sourceChanged = { notify: null as null | (() => void) };

// Stable references: the page's parts effect depends on `storySplitter.result`, so a fresh
// object per render would loop forever.
const mithrilState = {
  storySplitter: { result: { parts: [{ text: 'FIRST PART TEXT' }, { text: 'SECOND PART TEXT' }] } },
  isStageSkipped: (() => false) as (stage: number) => boolean,
  rc3Selection: { partIndex: null as number | null, runId: null, directionId: null, storyboardId: null },
  setRc3Selection: (...args: unknown[]) => mockSetRc3Selection(...args),
  projectType: undefined as string | undefined,
  storySourceState: undefined as
    | { digests: string[] | null; revision: string | null; appliedAt: number | null; glossaryDigest?: string | null; loaded?: boolean }
    | undefined,
  storySetupStatus: undefined as { sourceRevision?: string; step?: string; batchJobId?: string } | undefined,
  pipelineSettings: undefined as
    | { targetDuration?: string; customInstruction?: string; genreHint?: string; rc3ArtStyle?: string; rc3Brief?: Record<string, unknown>; rc3BriefLog?: unknown[] }
    | undefined,
  pipelineSettingsLoaded: false,
  setPipelineSettings: (...args: unknown[]) => mockSetPipelineSettings(...args),
  setCurrentStage: (...args: unknown[]) => mockSetCurrentStage(...args),
};
vi.mock('../MithrilContext', () => ({ useMithril: () => mithrilState }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProjectId: 'p1' }) }));
vi.mock('../auth/MithrilAuthContext', () => ({ useMithrilAuth: () => mockAuth() }));
vi.mock('../services/firestore', () => ({
  getChapter: (...args: unknown[]) => mockGetChapter(...args),
  getStorySplits: (...args: unknown[]) => mockGetStorySplits(...args),
  // #1035 loadStoryParts: with the splitter skipped, Single Chapter parts first (none here), then the chapter.
  getStorySplitsDocument: () => Promise.resolve(null),
  subscribeToStorySource: (...args: unknown[]) => mockSubscribeSource(...args),
}));
vi.mock('../services/firestore/idConverter', () => ({ getIdConverter: vi.fn().mockResolvedValue(null) }));
vi.mock('../services/firestore/rc3Runs', () => ({
  subscribeToRc3Runs: (...args: unknown[]) => mockSubscribeRuns(...args),
  subscribeToRc3Directions: vi.fn(() => () => undefined),
  markRc3ScriptApproved: vi.fn(),
  // #1104: follows the run's own approval, as the real helpers do (no approval: neither).
  isRc3ScriptApproved: (run: { approval?: { scriptDigest: string } | null; views?: { scriptDigest: string } | null }) =>
    Boolean(run.approval && run.approval.scriptDigest === run.views?.scriptDigest),
  isRc3ScriptApprovedEarlier: (run: { approval?: { scriptDigest: string } | null; views?: { scriptDigest: string } | null }) =>
    Boolean(run.approval && run.approval.scriptDigest !== run.views?.scriptDigest),
  // The run detail asks which sheets are missing; without it an async render path threw an unhandled error (flaky).
  rc3MissingSheets: () => ({ characters: [], locations: [] }),
}));
// #1100 R8: what the hook reports (jobs that ended while the page was closed) and the options the page passed it.
const orchestrator = vi.hoisted(() => ({
  pending: [] as { jobId: string; status: string; error?: string }[],
  options: null as null | { onJobUpdate?: (update: { jobId: string; status: string; error?: string }) => void },
}));
vi.mock('./hooks/useRc3ScriptOrchestrator', () => ({
  useRc3ScriptOrchestrator: (options: typeof orchestrator.options) => {
    orchestrator.options = options;
    return {
      submitJob: mockSubmitJob,
      cancelJob: mockCancelJob,
      pendingCompletedUpdates: orchestrator.pending,
      clearPendingUpdates: vi.fn(),
    };
  },
}));

import Rc3Script from './index';
import { DEFAULT_BRIEF_FORM } from './utils/brief';

const renderPage = () =>
  render(
    <LanguageProvider>
      <Rc3Script />
    </LanguageProvider>
  );

beforeEach(() => {
  vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
  mockAuth.mockReturnValue({ user: { id: 'u1', displayName: 'PD', email: 'pd@x.y' }, isAdmin: true });
  // Read, and none yet; a test of the reading itself answers when it wants to.
  mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
    callback([]);
    return () => {};
  });
  mockSubmitJob.mockReset();
  mockSetRc3Selection.mockReset();
  mockSetPipelineSettings.mockReset();
  mockSetPipelineSettings.mockResolvedValue(undefined);
  mockSetCurrentStage.mockReset();
  // The model picker asks the backend for its model names; by default the request fails and the labels stay plain.
  mockFetch.mockReset();
  mockFetch.mockResolvedValue({ ok: false, json: async () => ({}) });
  vi.stubGlobal('fetch', mockFetch);
  mockGetStorySplits.mockReset();
  mockGetChapter.mockReset();
  mockSubscribeSource.mockReset();
  sourceChanged.notify = null;
  mockSubscribeSource.mockImplementation((_projectId: string, onChange: () => void) => {
    sourceChanged.notify = onChange;
    return mockUnsubscribeSource;
  });
  mockUnsubscribeSource.mockReset();
  mithrilState.isStageSkipped = () => false;
  mithrilState.rc3Selection.partIndex = null;
  mithrilState.projectType = undefined;
  mithrilState.storySourceState = undefined;
  mithrilState.storySetupStatus = undefined;
  mithrilState.pipelineSettings = undefined;
  mithrilState.pipelineSettingsLoaded = false;
  mockSubscribeRuns.mockClear();
  orchestrator.pending = [];
  orchestrator.options = null;
});
afterEach(cleanup);

describe('Rc3Script page', () => {
  it('shows only the disabled notice when the RC3 kill-switch is off, even to an admin', () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', '');
    renderPage();
    expect(screen.getByText(t('rc3_script_disabled'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_run'))).toBeNull();
    expect(mockSubscribeRuns).not.toHaveBeenCalled();
  });

  it('shows the page to a non-admin when the kill-switch is on (#991 D8)', () => {
    mockAuth.mockReturnValue({ user: { id: 'u2', displayName: 'U', email: 'u@x.y' }, isAdmin: false });
    renderPage();
    expect(screen.getByText(t('rc3_script_run'))).toBeTruthy();
    expect(mockSubscribeRuns).toHaveBeenCalled();
  });

  it('has no back button: the page is reached from the stepper', () => {
    renderPage();
    expect(screen.getByText(t('rc3_script_title'))).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Story Adaptation|각색으로/ })).toBeNull();
  });

  it('submits the selected part with the brief for an admin', async () => {
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();

    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: '1' } });
    fireEvent.click(screen.getByText(t('rc3_script_run')));

    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    const params = mockSubmitJob.mock.calls[0][0];
    expect(params.text).toBe('SECOND PART TEXT');
    expect(params.partIndex).toBe(1);
    expect(params.llmProvider).toBeUndefined();
    expect(params.brief).toMatchObject({ package_version: 'RC3', purpose: 'series_regular', target_duration_sec: 60 });
  });

  it('writes a trailer project as a trailer (audit RC3-02)', async () => {
    mithrilState.projectType = 'webnovel-trailer-rc3';
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();

    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.purpose).toBe('trailer');
  });

  it('has no purpose field: the purpose is always worked out (owner request, Nov 2026)', async () => {
    mithrilState.projectType = 'webnovel-trailer-rc3';
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    expect(document.querySelector('option[value="series_final"], option[value="trailer"]')).toBeNull();
  });

  describe('Apply the brief settings (owner request, Nov 2026)', () => {
    const applyButton = () => screen.queryByTestId('rc3-brief-apply');

    it('shows Apply only once a setting changed, and saves the settings for the project without writing', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { targetDuration: '60s' };
      renderPage();
      await waitFor(() => expect(screen.getByDisplayValue('60')).toBeTruthy());
      expect(applyButton()).toBeNull();

      fireEvent.change(screen.getByDisplayValue('60'), { target: { value: '45' } });
      expect(applyButton()).toBeTruthy();
      fireEvent.click(applyButton() as HTMLElement);

      await waitFor(() => expect(mockSetPipelineSettings).toHaveBeenCalledTimes(1));
      expect(mockSetPipelineSettings.mock.calls[0][0]).toEqual({
        rc3Brief: { targetDurationSec: 45, style: DEFAULT_BRIEF_FORM.style, productionConditions: '', allowVoiceover: false },
      });
      expect(mockSubmitJob).not.toHaveBeenCalled();
    });

    it('hides Apply again when the change is undone', async () => {
      renderPage();
      const length = await screen.findByDisplayValue('60');
      fireEvent.change(length, { target: { value: '45' } });
      expect(applyButton()).toBeTruthy();
      fireEvent.change(screen.getByDisplayValue('45'), { target: { value: '60' } });
      expect(applyButton()).toBeNull();
    });

    it('starts from the applied settings, over Story setup and the last run, and writes with them', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = {
        targetDuration: '60s',
        customInstruction: 'FROM SETUP',
        rc3Brief: { targetDurationSec: 90, style: 'SAVED STYLE', productionConditions: 'SAVED NOTES', allowVoiceover: false },
      };
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
        callback([
          {
            id: 'r1', status: 'ready', source: { partIndex: 0, textDigest: '', paragraphCount: null },
            brief: { purpose: 'series_final', style: 'RUN STYLE' },
            views: { story: 'S', screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [],
            checkErrors: [], calls: [], approval: null, error: null, jobId: 'r1',
          },
        ]);
        return () => {};
      });
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      renderPage();
      await waitFor(() => expect(screen.getByDisplayValue('90')).toBeTruthy());
      expect(screen.getByDisplayValue('SAVED NOTES')).toBeTruthy();
      expect(applyButton()).toBeNull();

      fireEvent.click(screen.getByText(t('rc3_script_run')));
      await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
      const brief = mockSubmitJob.mock.calls[0][0].brief;
      expect(brief).toMatchObject({ target_duration_sec: 90, style: 'SAVED STYLE', production_conditions: 'SAVED NOTES' });
      // Applied settings never stop the last run's purpose, which the page no longer shows.
      expect(brief.purpose).toBe('series_final');
    });

    it('says so when the settings could not be saved', async () => {
      mockSetPipelineSettings.mockRejectedValue(new Error('denied'));
      renderPage();
      fireEvent.change(await screen.findByDisplayValue('60'), { target: { value: '45' } });
      fireEvent.click(applyButton() as HTMLElement);
      expect(await screen.findByText(t('rc3_script_apply_failed'))).toBeTruthy();
      expect(applyButton()).toBeTruthy();
    });
  });

  it('names the default AI model and each choice from the backend', async () => {
    mockFetch.mockResolvedValue({
      ok: true,
      json: async () => ({
        default: { provider: 'gemini', model: 'gemini-3.8-flash' },
        choices: { gemini: 'gemini-3.8-flash', anthropic: 'claude-sonnet-5-5' },
      }),
    });
    renderPage();
    const label = t('rc3_script_provider_default_model').replace('{model}', 'Gemini 3.8 Flash');
    expect(await screen.findByText(label)).toBeTruthy();
    expect(screen.getByText('Claude Sonnet 5.5')).toBeTruthy();
    expect(mockFetch).toHaveBeenCalledWith('/api/rc3-script/orchestrator/models');
  });

  it('keeps plain model labels when the model names cannot be read', async () => {
    renderPage();
    await waitFor(() => expect(mockFetch).toHaveBeenCalled());
    expect(screen.getByText(t('rc3_script_provider_default'))).toBeTruthy();
    expect(screen.getByText('Claude')).toBeTruthy();
  });

  it('shows the proxy error when submit fails', async () => {
    mockSubmitJob.mockResolvedValue({ success: false, error: 'Admin access required' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(screen.getByText('Admin access required')).toBeTruthy());
  });

  it('says in the producer language that a new story is still being prepared (audit N3)', async () => {
    mockSubmitJob.mockResolvedValue({
      success: false,
      error: "The new story is still being prepared. Write the script again when it's ready.",
      code: 'source_preparing',
    });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    expect(await screen.findByText(t('rc3_script_refused_preparing'))).toBeTruthy();
    expect(screen.queryByText(/still being prepared/)).toBeNull();
  });

  it('lists runs and shows the newest one first', async () => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([
        { id: 'newest-run-id', status: 'ready', views: { story: 'NEWEST STORY', screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], approval: null, error: null, jobId: 'newest-run-id' },
        { id: 'older-run-id0', status: 'failed', views: null, model: null, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], approval: null, error: { stage: null, message: 'x' }, jobId: 'older-run-id0' },
      ]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('NEWEST STORY')).toBeTruthy());
    expect(screen.getByText('#1')).toBeTruthy();
    expect(screen.getByText('#2')).toBeTruthy();
  });

  it('R14 (#1104): the run list marks an earlier approval with a muted check naming both versions', async () => {
    const at = (ms: number) => ({ toMillis: () => ms, toDate: () => new Date(ms) });
    const approval = (digest: string) => ({ scriptDigest: digest, approvedBy: { id: 'u1', name: 'PD Kim' }, approvedAt: at(100) });
    const edit = (base: string, next: string, ms: number) => ({ kind: 'edit', baseDigest: base, newDigest: next, at: at(ms) });
    const doc = (id: string, digest: string, extra: Record<string, unknown> = {}) => ({
      id, status: 'ready', source: { partIndex: 0, textDigest: '', paragraphCount: null },
      views: { story: `STORY ${id}`, screenplay: 's', scriptDigest: digest },
      model: null, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], approval: null, error: null, jobId: id, edits: [], ...extra,
    });
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([
        doc('run-c', 'c1'),
        doc('run-b', 'b3', { approval: approval('b1'), edits: [edit('b1', 'b2', 200), edit('b2', 'b3', 300)] }),
        doc('run-a', 'a1', { approval: approval('a1') }),
      ]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('STORY run-c')).toBeTruthy());
    const hint = t('rc3_version_list_approved_earlier').replace('{approved}', '1').replace('{current}', '3');
    expect(screen.getByRole('img', { name: hint })).toBeTruthy();
    expect(screen.getAllByRole('img', { name: hint })).toHaveLength(1);
    expect(screen.getByTestId('run-approved-earlier-run-b')).toBeTruthy();
    expect(screen.queryByTestId('run-approved-earlier-run-a')).toBeNull();
    expect(screen.queryByTestId('run-approved-earlier-run-c')).toBeNull();
  });

  describe('#1100: unfinished runs are never red, and are muted once a later run worked', () => {
    const doc = (id: string, status: string, error: unknown = null) => ({
      id, status, source: { partIndex: 0, textDigest: '', paragraphCount: null },
      views: status === 'ready' ? { story: `STORY ${id}`, screenplay: 's', scriptDigest: 'd' } : null,
      model: null, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], approval: null, error, jobId: id,
    });
    const rowOf = (k: number) =>
      screen.getByText(`${t('rc3_script_source_part').replace('{n}', '1')} · #${k}`).closest('button') as HTMLButtonElement;

    it('R6: no red dot; the older unfinished rows are muted, keep their place and open on click', async () => {
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
        callback([
          doc('ready-run', 'ready'),
          doc('failed-run', 'failed', { stage: 'rc3_adaptation_script', message: 'schema broke' }),
          doc('blocked-run', 'blocked'),
        ]);
        return () => {};
      });
      const { container } = renderPage();
      await waitFor(() => expect(screen.getByText('STORY ready-run')).toBeTruthy());
      expect(container.querySelector('.bg-status-failed')).toBeNull();

      // Newest first; tags count from the oldest run.
      const rows = [rowOf(3), rowOf(2), rowOf(1)];
      const listed = Array.from(rows[0].closest('ul')!.querySelectorAll('button'));
      expect(listed).toEqual(rows);
      expect(rows.map((row) => row.dataset.superseded ?? null)).toEqual([null, 'true', 'true']);
      expect(rows[1].title).toBe(t('rc3_script_run_superseded_hint'));
      expect(rows[0].title).toBe('');
      const mutedDot = rows[1].querySelector('span[aria-hidden]') as HTMLElement;
      expect(mutedDot.className).toContain('bg-transparent');
      expect(mutedDot.className).toContain('ring-ink-subtle');

      fireEvent.click(rows[1]);
      await waitFor(() => expect(screen.getByTestId('rc3-failed-panel')).toBeTruthy());
      expect(rows[1].getAttribute('aria-pressed')).toBe('true');
    });

    it('R5 on the page: a newest failed run keeps full colour and opens first', async () => {
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
        callback([doc('failed-run', 'failed', { stage: null, message: 'boom' }), doc('ready-run', 'ready')]);
        return () => {};
      });
      renderPage();
      await waitFor(() => expect(screen.getByTestId('rc3-failed-panel')).toBeTruthy());
      expect(rowOf(2).dataset.superseded).toBeUndefined();
    });

    it('R8: a job that failed or was stopped puts no red line in the toolbar, live or on reopening', async () => {
      orchestrator.pending = [
        { jobId: 'j1', status: 'cancelled' },
        { jobId: 'j2', status: 'failed', error: 'x' },
      ];
      renderPage();
      await waitFor(() => expect(screen.getByText(t('rc3_script_run'))).toBeTruthy());
      act(() => {
        orchestrator.options?.onJobUpdate?.({ jobId: 'j3', status: 'failed', error: 'live failure' });
        orchestrator.options?.onJobUpdate?.({ jobId: 'j4', status: 'cancelled' });
      });
      expect(screen.queryByText(t('rc3_script_job_failed'), { exact: false })).toBeNull();
      expect(screen.queryByText(/live failure/)).toBeNull();
    });
  });

  const partRun = (id: string, partIndex: number | null, story: string) => ({
    id, status: 'ready', source: { partIndex, textDigest: '', paragraphCount: null },
    views: { story, screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [],
    checkErrors: [], calls: [], approval: null, error: null, jobId: id,
  });
  const partLabel = (n: number, k: number) => `${t('rc3_script_source_part').replace('{n}', String(n))} · #${k}`;

  it('lists only the picked part runs, labelled by part', async () => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([partRun('p2-run', 1, 'PART TWO STORY'), partRun('p1-run', 0, 'PART ONE STORY')]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('PART ONE STORY')).toBeTruthy());
    expect(screen.getByText(partLabel(1, 1))).toBeTruthy();
    expect(screen.queryByText(partLabel(2, 1))).toBeNull();

    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: '1' } });
    await waitFor(() => expect(screen.getByText('PART TWO STORY')).toBeTruthy());
    expect(screen.getByText(partLabel(2, 1))).toBeTruthy();
    expect(screen.queryByText(partLabel(1, 1))).toBeNull();
  });

  it('marks a run by what its source analyzer did, and leaves a run without one unmarked (RLM PoC)', async () => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([
        { ...partRun('rlm-lost', 0, 'A'), sourceAnalyzer: { analyzer: 'rlm', status: 'FAILED', facts: [] } },
        { ...partRun('rlm', 0, 'B'), sourceAnalyzer: { analyzer: 'rlm', status: 'OK', facts: [{}, {}] } },
        { ...partRun('rag', 0, 'C'), sourceAnalyzer: { analyzer: 'rag', status: 'STOPPED', facts: [] } },
        partRun('none', 0, 'D'),
      ]);
      return () => {};
    });
    renderPage();
    const row = (seq: number) => screen.getByText(partLabel(1, seq)).closest('button')?.textContent;
    await waitFor(() => expect(row(4)).toContain(t('rc3_script_analyzer_failed').replace('{name}', 'RLM')));
    expect(row(3)).toContain(t('rc3_script_analyzer_facts').replace('{name}', 'RLM').replace('{n}', '2'));
    expect(row(2)).toContain(t('rc3_script_analyzer_failed').replace('{name}', 'RAG'));
    expect(row(1)).not.toMatch(/RLM|RAG/);
  });

  it('will not approve a script of an earlier story, and says why (audit RC3-03)', async () => {
    mithrilState.storySourceState = { digests: null, revision: 'now', appliedAt: null };
    const run = (id: string, revision: string, story: string) => ({
      ...partRun(id, 0, story),
      source: { partIndex: 0, textDigest: 'x', paragraphCount: null, sourceRevision: revision },
    });
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([run('old-story-run', 'before', 'OLD STORY SCRIPT')]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('OLD STORY SCRIPT')).toBeTruthy());
    expect(screen.getByTestId('script-outdated-no-approve').textContent).toBe(t('rc3_script_outdated_no_approve'));
    expect(screen.getAllByText(t('rc3_script_outdated_badge')).length).toBeGreaterThan(0);

    cleanup();
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([run('this-story-run', 'now', 'THIS STORY SCRIPT')]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('THIS STORY SCRIPT')).toBeTruthy());
    expect(screen.queryByTestId('script-outdated-no-approve')).toBeNull();
  });

  it("sends the applied story's revision with the job (audit RC3-03)", async () => {
    mithrilState.storySetupStatus = { sourceRevision: 'rev-now' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].sourceRevision).toBe('rev-now');
  });

  it("sends the conversion the applied story names at the click, and null when there is none (H-1)", async () => {
    mithrilState.storySetupStatus = { sourceRevision: 'rev-now', batchJobId: 'conv-7' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    const view = renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    const sent = mockSubmitJob.mock.calls[0][0];
    expect(sent).toMatchObject({ sourceRevision: 'rev-now', conversionJobId: 'conv-7' });
    expect(typeof sent.text === 'string' && sent.text.length > 0).toBe(true);
    view.unmount();

    mockSubmitJob.mockClear();
    mithrilState.storySetupStatus = { sourceRevision: 'rev-now' }; // an older story document names no conversion
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].conversionJobId).toBeNull();
  });

  it('reads the parts again when the story changes while the page is open (audit F4)', async () => {
    mithrilState.storySetupStatus = { sourceRevision: 'rev-1', batchJobId: 'conv-1' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    mockGetStorySplits.mockResolvedValue({ parts: [{ text: 'NEW STORY FIRST PART' }] });
    const view = renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    expect(mockGetStorySplits).not.toHaveBeenCalled(); // the first load uses the studio's split

    mithrilState.storySetupStatus = { sourceRevision: 'rev-2', batchJobId: 'conv-2' }; // another story applied elsewhere
    view.rerender(
      <LanguageProvider>
        <Rc3Script />
      </LanguageProvider>
    );
    await waitFor(() => expect(mockGetStorySplits).toHaveBeenCalledWith('p1'));
    await new Promise((resolve) => setTimeout(resolve, 0));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    // H-1: the new story's text goes with the new story's conversion, never the one the page loaded first.
    expect(mockSubmitJob.mock.calls[0][0]).toMatchObject({
      text: 'NEW STORY FIRST PART',
      sourceRevision: 'rev-2',
      conversionJobId: 'conv-2',
    });
  });

  it('follows a Story setup length change made while the page is open (audit F7)', async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    const view = renderPage();
    await waitFor(() => expect(screen.getByDisplayValue('60')).toBeTruthy());
    mithrilState.pipelineSettings = { targetDuration: '30s' }; // changed in Story setup, in another tab
    view.rerender(
      <LanguageProvider>
        <Rc3Script />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByDisplayValue('30')).toBeTruthy());
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.target_duration_sec).toBe(30);
  });

  it('keeps a length the producer typed here over a later Story setup change (audit F7)', async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    const view = renderPage();
    await waitFor(() => expect(screen.getByDisplayValue('60')).toBeTruthy());
    fireEvent.change(screen.getByDisplayValue('60'), { target: { value: '45' } });
    mithrilState.pipelineSettings = { targetDuration: '30s' };
    view.rerender(
      <LanguageProvider>
        <Rc3Script />
      </LanguageProvider>
    );
    await waitFor(() => expect(screen.getByDisplayValue('45')).toBeTruthy());
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.target_duration_sec).toBe(45);
  });

  it('a cleared Length never becomes 1 second: it says a length is needed and Write script waits', async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect(screen.getByDisplayValue('60')).toBeTruthy());
    const length = screen.getByTestId('rc3-script-length') as HTMLInputElement;
    fireEvent.change(length, { target: { value: '' } });
    expect(length.value).toBe('');
    expect(screen.getByText(t('rc3_script_length_required'))).toBeTruthy();
    const run = screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement;
    expect(run.disabled).toBe(true);
    fireEvent.click(run);
    expect(mockSubmitJob).not.toHaveBeenCalled();

    fireEvent.change(length, { target: { value: '40' } });
    expect(screen.queryByText(t('rc3_script_length_required'))).toBeNull();
    expect(run.disabled).toBe(false);
    fireEvent.click(run);
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.target_duration_sec).toBe(40);
  });

  it('a Length cleared and left empty keeps the earlier length for the brief, not 1 second', async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s' };
    renderPage();
    await waitFor(() => expect(screen.getByDisplayValue('60')).toBeTruthy());
    fireEvent.change(screen.getByTestId('rc3-script-length'), { target: { value: '' } });
    // Nothing was written to the brief: no Apply button appears for a change that never happened.
    expect(screen.queryByTestId('rc3-brief-apply')).toBeNull();
  });

  it("starts from the style of the part's last run (audit RC3-29)", async () => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([
        { id: 'last-run-id', status: 'ready', source: { partIndex: 0, textDigest: '', paragraphCount: null },
          brief: { purpose: 'series_regular', style: 'WATERCOLOUR STYLE', allow_voiceover: false, target_duration_sec: 90 },
          views: { story: 'LAST STORY', screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [],
          checkErrors: [], calls: [], approval: null, error: null, jobId: 'last-run-id' },
      ]);
      return () => {};
    });
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect(screen.getByText('LAST STORY')).toBeTruthy());
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    const brief = mockSubmitJob.mock.calls[0][0].brief;
    expect(brief.style).toBe('WATERCOLOUR STYLE');
    expect(brief.target_duration_sec).toBe(60); // the length is Story setup's (or the default), not the old run's
  });

  it('a new part clears the later step picks and shares the part', async () => {
    renderPage();
    await waitFor(() => expect(screen.getAllByRole('combobox')[0]).toBeTruthy());
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: '1' } });
    expect(mockSetRc3Selection).toHaveBeenCalledWith({ partIndex: 1, runId: null, directionId: null, storyboardId: null });
  });

  it('starts on the part picked earlier and records the part on run', async () => {
    mithrilState.rc3Selection.partIndex = 1;
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-2' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].text).toBe('SECOND PART TEXT');
    // already shared, so no write
    expect(mockSetRc3Selection).not.toHaveBeenCalled();
  });

  it('shares the part on run when none was picked yet', async () => {
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-3' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSetRc3Selection).toHaveBeenCalledWith({ partIndex: 0 }));
  });

  // Audit F6b (owner-approved Option A): Story setup's genre goes into the brief, as its canonical id.
  it("sends Story setup's genre with the brief", async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s', genreHint: 'romance_fantasy' };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.genre).toBe('romance_fantasy');
  });

  it('sends no genre when Story setup has none it can use', async () => {
    mithrilState.pipelineSettingsLoaded = true;
    mithrilState.pipelineSettings = { targetDuration: '60s', genreHint: 'Fantasy' }; // old value, split in two since
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect('genre' in mockSubmitJob.mock.calls[0][0].brief).toBe(false);
  });

  // #1156: no style input; the genre is shown from Story setup and changed there.
  describe('art style and genre (#1156)', () => {
    const genreText = () => screen.getByTestId('rc3-script-genre').textContent;

    it('has no art style input', () => {
      renderPage();
      expect(screen.queryByDisplayValue(DEFAULT_BRIEF_FORM.style)).toBeNull();
    });

    it("shows Story setup's genre and follows a change", () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { genreHint: 'romance_fantasy' };
      const view = renderPage();
      expect(genreText()).toBe(t('genre_romance_fantasy'));
      mithrilState.pipelineSettings = { genreHint: 'thriller' };
      rerender(view);
      expect(genreText()).toBe(t('genre_thriller'));
    });

    it.each([undefined, 'Fantasy'])('says no genre is chosen for %j', (genreHint) => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { genreHint };
      renderPage();
      expect(genreText()).toBe(t('rc3_script_genre_none'));
    });

    it('shows neither before the settings are read', () => {
      renderPage();
      expect(genreText()).toBe('');
    });

    it('opens Story setup to change it', () => {
      mithrilState.projectType = 'text-to-video-rc3';
      renderPage();
      fireEvent.click(screen.getByText(t('rc3_script_genre_change')));
      expect(mockSetCurrentStage).toHaveBeenCalledWith(1);
    });

    it("sends the Sheets step's drawing style as the brief's style", async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { rc3ArtStyle: 'INK WASH' };
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      renderPage();
      await waitFor(() => expect(runEnabled()).toBe(true));
      fireEvent.click(screen.getByText(t('rc3_script_run')));
      await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
      expect(mockSubmitJob.mock.calls[0][0].brief.style).toBe('INK WASH');
    });
  });

  // --- UX follow-ups to the final E2E (21 Nov) ----------------------------------------------------------------------
  const rerender = (view: ReturnType<typeof renderPage>) =>
    view.rerender(
      <LanguageProvider>
        <Rc3Script />
      </LanguageProvider>
    );
  const runEnabled = () => !(screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled;

  it('shows the new story once Story setup has prepared it, without a reload (one chapter)', async () => {
    mithrilState.isStageSkipped = (stage) => stage === 2;
    mithrilState.storySetupStatus = { sourceRevision: 'rev-1', step: 'completed' };
    mockGetChapter.mockResolvedValue({ content: 'OLD CHAPTER' });
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    const view = renderPage();
    await waitFor(() => expect(runEnabled()).toBe(true));

    // "Apply changes" in another tab: the old chapter is removed while the new story is prepared.
    mithrilState.storySetupStatus = { sourceRevision: 'rev-2', step: 'upload' };
    mockGetChapter.mockResolvedValue(null);
    rerender(view);
    expect(await screen.findByText(t('rc3_script_source_preparing'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_no_source'))).toBeNull();

    // The analysis finishes and rebuilds the chapter under the same version.
    mockGetChapter.mockResolvedValue({ content: 'NEW CHAPTER' });
    mithrilState.storySetupStatus = { sourceRevision: 'rev-2', step: 'completed' };
    rerender(view);
    act(() => sourceChanged.notify?.());
    await waitFor(() => expect(runEnabled()).toBe(true));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0]).toMatchObject({ text: 'NEW CHAPTER', sourceRevision: 'rev-2' });
  });

  it('reads the parts again when Story setup rebuilds them under the same version (episodes)', async () => {
    mithrilState.storySetupStatus = { sourceRevision: 'rev-1', step: 'completed' };
    mockGetStorySplits.mockResolvedValue({ parts: [{ text: 'REBUILT PART' }] });
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
    renderPage();
    await waitFor(() => expect(runEnabled()).toBe(true));
    expect(mockGetStorySplits).not.toHaveBeenCalled();

    act(() => sourceChanged.notify?.());
    await waitFor(() => expect(mockGetStorySplits).toHaveBeenCalledWith('p1'));
    await new Promise((resolve) => setTimeout(resolve, 0));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].text).toBe('REBUILT PART');
  });

  it('follows the story only while the page is open', async () => {
    const view = renderPage();
    await waitFor(() => expect(mockSubscribeSource).toHaveBeenCalledWith('p1', expect.any(Function)));
    view.unmount();
    expect(mockUnsubscribeSource).toHaveBeenCalled();
  });

  it('says the glossary changed when only the glossary did', async () => {
    mithrilState.storySourceState = { digests: ['d1'], revision: 'rev-1', appliedAt: null, glossaryDigest: 'g2', loaded: true };
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([{
        ...partRun('glossary-run', 0, 'GLOSSARY CHANGED SCRIPT'),
        source: { partIndex: 0, textDigest: 'd1', paragraphCount: null, sourceRevision: 'rev-1', glossaryDigest: 'g1' },
      }]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect(screen.getByText('GLOSSARY CHANGED SCRIPT')).toBeTruthy());
    expect(screen.getByText(t('rc3_script_outdated_glossary_title'))).toBeTruthy();
    expect(screen.getByText(t('rc3_script_outdated_glossary_body'))).toBeTruthy();
    expect(screen.getAllByText(t('rc3_script_outdated_glossary_badge')).length).toBeGreaterThan(0);
    expect(screen.getByTestId('script-outdated-no-approve').textContent).toBe(t('rc3_script_outdated_glossary_no_approve'));
    expect(screen.queryByText(t('rc3_script_outdated_body'))).toBeNull();
  });

  // --- Audit N1 (final audit, 21 Nov): the project's purpose wins over what earlier runs recorded ----------------------
  // Runs made before the trailer fix (RC3-02) all recorded `series_regular`, so restoring the last run's purpose put a
  // trailer project back on "Regular episode".
  describe('purpose with earlier runs (audit N1)', () => {
    const earlierRun = (brief: Record<string, unknown>) => ({
      id: 'earlier-run-id', status: 'ready', source: { partIndex: 0, textDigest: '', paragraphCount: null }, brief,
      views: { story: 'EARLIER STORY', screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [],
      checkErrors: [], calls: [], approval: null, error: null, jobId: 'earlier-run-id',
    });
    const withRuns = (runs: unknown[]) =>
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
        callback(runs);
        return () => {};
      });
    const submittedBrief = async () => {
      fireEvent.click(screen.getByText(t('rc3_script_run')));
      await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
      return mockSubmitJob.mock.calls[0][0].brief as Record<string, unknown>;
    };

    it('a trailer project whose latest run recorded a regular episode still starts as a trailer', async () => {
      vi.stubEnv('NEXT_PUBLIC_RC3_VOICEOVER_ENABLED', 'true');
      mithrilState.projectType = 'webnovel-trailer-rc3';
      withRuns([earlierRun({ purpose: 'series_regular', style: 'WATERCOLOUR STYLE', allow_voiceover: true })]);
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      renderPage();
      // The last run was read: its style is back.
      await waitFor(() => expect(screen.getByText('EARLIER STORY')).toBeTruthy());

      const brief = await submittedBrief();
      expect(brief.purpose).toBe('trailer');
      // The other fields of the last run are still restored.
      expect(brief.style).toBe('WATERCOLOUR STYLE');
      expect(brief.allow_voiceover).toBe(true);
      vi.stubEnv('NEXT_PUBLIC_RC3_VOICEOVER_ENABLED', '');
    });

    it('also when the project type arrives after the runs', async () => {
      mithrilState.projectType = undefined; // not loaded yet
      withRuns([earlierRun({ purpose: 'series_regular', style: 'WATERCOLOUR STYLE' })]);
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      const view = renderPage();
      await waitFor(() => expect(screen.getByText('EARLIER STORY')).toBeTruthy());

      mithrilState.projectType = 'webnovel-trailer-rc3';
      view.rerender(
        <LanguageProvider>
          <Rc3Script />
        </LanguageProvider>
      );
      expect((await submittedBrief()).purpose).toBe('trailer');
    });

    it.each([
      ['webnovel-trailer-rc3', null, 'trailer'],
      ['webnovel-trailer-rc3', 'series_regular', 'trailer'],
      ['webnovel-trailer-rc3', 'series_final', 'trailer'],
      ['webnovel-trailer-rc3', 'trailer', 'trailer'],
      ['text-to-video-rc3', null, 'series_regular'],
      ['text-to-video-rc3', 'series_regular', 'series_regular'],
      ['text-to-video-rc3', 'series_final', 'series_final'],
      ['text-to-video-rc3', 'trailer', 'trailer'],
    ] as const)('project %s, latest run %s: the script is written as %s', async (projectType, lastPurpose, expected) => {
      mithrilState.projectType = projectType;
      if (lastPurpose) withRuns([earlierRun({ purpose: lastPurpose, style: 'WATERCOLOUR STYLE' })]);
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      renderPage();
      if (lastPurpose) await waitFor(() => expect(screen.getByText('EARLIER STORY')).toBeTruthy());
      await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
      expect((await submittedBrief()).purpose).toBe(expected);
    });

    it('a regular project keeps the purpose of its latest run when the project type arrives late', async () => {
      mithrilState.projectType = undefined;
      withRuns([earlierRun({ purpose: 'series_final', style: 'WATERCOLOUR STYLE' })]);
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'job-1' });
      const view = renderPage();
      await waitFor(() => expect(screen.getByText('EARLIER STORY')).toBeTruthy());
      mithrilState.projectType = 'text-to-video-rc3';
      view.rerender(
        <LanguageProvider>
          <Rc3Script />
        </LanguageProvider>
      );
      expect((await submittedBrief()).purpose).toBe('series_final');
    });
  });
  // --- Step 2 UX: the RC3 Script step's bounded workspace -------------------------------------------------------------
  describe('Script step workspace (Step 2 UX)', () => {
    const readyRunDoc = (id: string, extra: Record<string, unknown> = {}) => ({
      id, status: 'ready', source: { partIndex: 0, textDigest: 'x', paragraphCount: null }, brief: {},
      views: { story: 'WORKSPACE STORY', screenplay: 's', scriptDigest: 'd' }, model: null, storyIssues: [], scriptIssues: [],
      checkErrors: [], calls: [], approval: null, error: null, jobId: id, ...extra,
    });
    const showRuns = (runs: unknown[]) =>
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
        callback(runs);
        return () => {};
      });
    const renderStep = () =>
      render(
        <LanguageProvider>
          <Rc3Script nested={false} />
        </LanguageProvider>
      );

    it('puts the script first: settings closed to one line, the review and the drafts beside the script', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { genreHint: 'thriller' };
      showRuns([readyRunDoc('ws-run')]);
      renderStep();
      await waitFor(() => expect(screen.getByText('WORKSPACE STORY')).toBeTruthy());
      const settings = screen.getByTestId('script-settings');
      expect(within(settings).getByRole('button', { name: new RegExp(t('rc3_settings_change')) }).getAttribute('aria-expanded')).toBe('false');
      // The closed line names the genre, as the open fields do; the drawing style is set on the Sheets step (#1156).
      const line = within(settings).getByRole('button', { name: new RegExp(t('rc3_settings_change')) });
      expect(line.textContent).toContain(t('genre_thriller'));
      expect(line.textContent).not.toContain(DEFAULT_BRIEF_FORM.style);
      expect(screen.getByTestId('script-editor').className).toContain('[grid-area:center]');
      const review = screen.getByTestId('script-review-column');
      expect(review.className).toContain('[grid-area:right]');
      expect(within(review).getByText(t('rc3_script_runs'))).toBeTruthy();
    });

    it('says it is still reading, keeps the paid button off and the settings closed until the scripts are answered', async () => {
      let read: (runs: unknown[], answered?: boolean) => void = () => {};
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: typeof read) => {
        read = callback;
        return () => {};
      });
      renderStep();
      // The story text is in, so only the scripts still hold the button back.
      await waitFor(() => expect((screen.getAllByRole('combobox')[0] as HTMLSelectElement).disabled).toBe(false));
      const button = () => screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement;
      const opened = () => within(screen.getByTestId('script-settings')).queryByRole('button', { name: new RegExp(t('rc3_settings_close')) });
      const stillReading = () => {
        expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_script_loading'));
        expect(screen.queryByText(t('rc3_script_no_runs'))).toBeNull();
        expect(opened()).toBeNull();
        expect(button().disabled).toBe(true);
      };
      stillReading();
      fireEvent.click(button());
      expect(mockSubmitJob).not.toHaveBeenCalled();
      act(() => read([], false)); // Firestore's own empty list after 10 s without an answer
      stillReading();

      act(() => read([], true));
      expect(screen.getByText(t('rc3_script_no_runs'))).toBeTruthy();
      expect(opened()).toBeTruthy();
      expect(button().disabled).toBe(false);

      act(() => read([readyRunDoc('ws-run')], true));
      expect(screen.queryByText(t('rc3_script_no_runs'))).toBeNull();
      expect(screen.queryByTestId('read-state')).toBeNull();
      expect(screen.getByText('WORKSPACE STORY')).toBeTruthy();
      expect(button().disabled).toBe(false);
    });

    it.each([true, false])('scripts that cannot be read are an error, with the paid button off (nested: %s)', async (nested) => {
      let read: (runs: unknown[]) => void = () => {};
      let fail: (error: Error) => void = () => {};
      mockSubscribeRuns.mockImplementation((_projectId: string, callback: typeof read, onError: typeof fail) => {
        read = callback;
        fail = onError;
        return () => {};
      });
      render(
        <LanguageProvider>
          <Rc3Script nested={nested} />
        </LanguageProvider>
      );
      await waitFor(() => expect((screen.getAllByRole('combobox')[0] as HTMLSelectElement).disabled).toBe(false));
      const button = () => screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement;
      act(() => fail(new Error('denied')));
      expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_read_failed'));
      expect(screen.queryByText(t('rc3_script_no_runs'))).toBeNull();
      expect(button().disabled).toBe(true);
      // Lost after a script was read: the script stays on the page, with the same line.
      act(() => read([readyRunDoc('ws-run')]));
      expect(button().disabled).toBe(false);
      act(() => fail(new Error('denied')));
      expect(screen.getByText('WORKSPACE STORY')).toBeTruthy();
      expect(screen.getByTestId('read-state').textContent).toBe(t('rc3_read_failed'));
      expect(button().disabled).toBe(true);
    });

    it('opens the settings before the first script', async () => {
      showRuns([]);
      renderStep();
      await waitFor(() => expect(screen.getByText(t('rc3_script_no_runs'))).toBeTruthy());
      expect(within(screen.getByTestId('script-settings')).getByRole('button', { name: new RegExp(t('rc3_settings_close')) }).getAttribute('aria-expanded')).toBe('true');
    });

    it('saves a change by itself, with what was there before, and no Apply button', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { targetDuration: '60s', customInstruction: 'FIRST NOTES' };
      showRuns([]);
      const view = renderStep();
      fireEvent.change(await screen.findByDisplayValue('FIRST NOTES'), { target: { value: 'SECOND NOTES' } });
      expect(screen.queryByTestId('rc3-brief-apply')).toBeNull();
      // Leaving the step at once (Next, Previous, another step) still saves it.
      view.unmount();
      await waitFor(() => expect(mockSetPipelineSettings).toHaveBeenCalledTimes(1));
      const patch = mockSetPipelineSettings.mock.calls[0][0];
      expect(patch.rc3Brief.productionConditions).toBe('SECOND NOTES');
      expect(patch.rc3BriefLog.map((e: { brief: { productionConditions: string } }) => e.brief.productionConditions)).toEqual(['FIRST NOTES', 'SECOND NOTES']);
    });

    it('saves nothing when the producer changed nothing', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      mithrilState.pipelineSettings = { targetDuration: '90s', customInstruction: 'FROM SETUP' };
      showRuns([]);
      const view = renderStep();
      await screen.findByDisplayValue('FROM SETUP');
      view.unmount();
      expect(mockSetPipelineSettings).not.toHaveBeenCalled();
    });

    it('brings back an earlier version, and writes only from the settings in use', async () => {
      mithrilState.pipelineSettingsLoaded = true;
      const brief = (notes: string) => ({ targetDurationSec: 60, style: 'INK', productionConditions: notes, allowVoiceover: false });
      mithrilState.pipelineSettings = {
        targetDuration: '60s',
        rc3Brief: brief('NEW NOTES'),
        rc3BriefLog: [
          { brief: brief('OLD NOTES'), at: '2026-12-17T10:00:00.000Z', by: 'PD' },
          { brief: brief('NEW NOTES'), at: '2026-12-18T10:00:00.000Z', by: 'PD' },
        ],
      };
      mockSubmitJob.mockResolvedValue({ success: true, jobId: 'j' });
      showRuns([]);
      renderStep();
      fireEvent.click(await screen.findByTestId('script-settings-history'));
      expect(screen.getAllByTestId('script-settings-version')).toHaveLength(2);
      fireEvent.click(screen.getByRole('button', { name: t('rc3_settings_use_again') }));
      expect(screen.getByDisplayValue('OLD NOTES')).toBeTruthy();
      fireEvent.click(screen.getByText(t('rc3_script_run')));
      await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
      expect(mockSubmitJob.mock.calls[0][0].brief.production_conditions).toBe('OLD NOTES');
    });

    it('puts the outdated notice at the top of the document', async () => {
      mithrilState.storySourceState = { digests: null, revision: 'now', appliedAt: null };
      showRuns([readyRunDoc('old-run', { source: { partIndex: 0, textDigest: 'x', paragraphCount: null, sourceRevision: 'before' } })]);
      renderStep();
      await waitFor(() => expect(screen.getByText('WORKSPACE STORY')).toBeTruthy());
      expect(within(screen.getByTestId('script-editor')).getByText(t('rc3_script_outdated_title'))).toBeTruthy();
      expect(screen.getByTestId('rc3-review-outdated')).toBeTruthy();
    });

    it("the tool page (the old workflow's projects) keeps its layout", async () => {
      showRuns([readyRunDoc('tool-run')]);
      renderPage();
      await waitFor(() => expect(screen.getByText('WORKSPACE STORY')).toBeTruthy());
      expect(screen.queryByTestId('rc3-script-workspace')).toBeNull();
      expect(screen.queryByTestId('script-review-column')).toBeNull();
      expect(screen.getByText(t('rc3_script_check_clean'))).toBeTruthy();
    });
  });
});

describe('what is asked before a script is paid for (19 Dec 2026)', () => {
  const parts = mithrilState.storySplitter.result;
  const THOUGHTS = '“Are you coming?”\n‘He has no idea what he asks of me.’\n‘If I say yes there is no way back.’\n‘So this is how it ends for us.’';
  beforeEach(() => {
    vi.stubEnv('NEXT_PUBLIC_RC3_VOICEOVER_ENABLED', 'true');
    mithrilState.storySplitter.result = { parts: [{ text: THOUGHTS }, { text: 'SECOND PART TEXT' }] };
    mockSubmitJob.mockResolvedValue({ success: true, jobId: 'j1' });
  });
  afterEach(() => {
    mithrilState.storySplitter.result = parts;
    vi.unstubAllEnvs();
  });
  const write = () => fireEvent.click(screen.getByRole('button', { name: t('rc3_script_run') }));

  it('does not write while the question is open; the answer is saved, and then it writes with narration', async () => {
    renderPage();
    await screen.findByTestId('story-question-narration');
    write();
    expect(mockSubmitJob).not.toHaveBeenCalled();
    expect(screen.getByTestId('story-questions-waiting')).toBeTruthy();
    fireEvent.click(screen.getByTestId('story-question-narration-yes'));
    expect(mockSubmitJob).not.toHaveBeenCalled(); // an answer alone costs nothing
    expect(mockSetPipelineSettings).toHaveBeenCalledWith({
      rc3Brief: expect.objectContaining({ allowVoiceover: true, storyAnswers: [expect.stringMatching(/^narration:/)] }),
    });
    expect(screen.queryByTestId('story-questions')).toBeNull();
    write();
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    expect(mockSubmitJob.mock.calls[0][0].brief.allow_voiceover).toBe(true);
    expect('storyAnswers' in mockSubmitJob.mock.calls[0][0].brief).toBe(false);
  });

  it('a script already written: asked only when another one is asked for', async () => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback([{ id: 'r1', status: 'failed', source: { partIndex: 0 }, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], views: null, script: null, approval: null, edits: [] }]);
      return () => {};
    });
    renderPage();
    await waitFor(() => expect((screen.getAllByRole('button', { name: t('rc3_script_run') })[0] as HTMLButtonElement).disabled).toBe(false));
    expect(screen.queryByTestId('story-questions')).toBeNull();
    fireEvent.click(screen.getAllByRole('button', { name: t('rc3_script_run') })[0]);
    expect(await screen.findByTestId('story-question-narration')).toBeTruthy();
    expect(mockSubmitJob).not.toHaveBeenCalled();
  });
});

describe('while a draft is being written', () => {
  const run = (id: string, status: string, { partIndex = 0, ageMs = 0 } = {}) => ({
    id, status, source: { partIndex, textDigest: '', paragraphCount: null },
    views: status === 'ready' ? { story: `STORY ${id}`, screenplay: 's', scriptDigest: 'd' } : null,
    model: null, storyIssues: [], scriptIssues: [], checkErrors: [], calls: [], approval: null, error: null, jobId: id,
    createdAt: { toMillis: () => Date.now() - ageMs, toDate: () => new Date(Date.now() - ageMs) },
  });
  const show = (...runs: unknown[]) => {
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      callback(runs);
      return () => {};
    });
    renderPage();
  };
  const button = () => document.querySelector('[data-fix-id="script-run"]') as HTMLButtonElement;
  const ready = () => waitFor(() => expect(button().disabled).toBe(false));

  it('the button says Writing and is off, with Stop beside it; another part can still be written', async () => {
    show(run('w', 'running'));
    await waitFor(() => expect(button().textContent).toContain(t('rc3_script_running')));
    expect(button().disabled).toBe(true);
    expect(screen.getByTestId('rc3-script-stop')).toBeTruthy();
    expect(screen.queryByTestId('rc3-script-view-progress')).toBeNull();

    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: '1' } });
    await ready();
    expect(button().textContent).toContain(t('rc3_script_run'));
    expect(screen.queryByTestId('rc3-script-stop')).toBeNull();
  });

  it('on an older draft: Stop stays, and View progress opens the one being written', async () => {
    show(run('w', 'running'), run('old', 'ready'));
    fireEvent.click(screen.getByText(`${t('rc3_script_source_part').replace('{n}', '1')} · #1`));
    expect(await screen.findByText('STORY old')).toBeTruthy();
    expect(button().disabled).toBe(true);
    expect(screen.getByTestId('rc3-script-stop')).toBeTruthy();
    fireEvent.click(screen.getByTestId('rc3-script-view-progress'));
    await waitFor(() => expect(screen.queryByText('STORY old')).toBeNull());
    expect(screen.queryByTestId('rc3-script-view-progress')).toBeNull();
  });

  it('a draft a lost worker left behind does not hold the button', async () => {
    show(run('lost', 'running', { ageMs: 3 * 60 * 60 * 1000 }));
    await ready();
    expect(screen.getByTestId('rc3-script-stop')).toBeTruthy();
  });

  it('a Stop the server took frees the button; a refused one does not', async () => {
    show(run('w', 'running'));
    mockCancelJob.mockResolvedValueOnce({ success: false, error: 'no' }).mockResolvedValueOnce({ success: true });
    const stop = () => fireEvent.click(within(screen.getByTestId('rc3-script-stop')).getByRole('button'));
    stop();
    await waitFor(() => expect(screen.getByTestId('rc3-script-stop').dataset.state).toBe('idle'));
    expect(button().disabled).toBe(true);
    stop();
    await ready();
    expect(screen.getByTestId('rc3-script-stop').dataset.state).toBe('stopping');
  });

  it('refused because it was started elsewhere: opens that draft instead of an error', async () => {
    let push: (runs: unknown[]) => void = () => {};
    mockSubscribeRuns.mockImplementation((_projectId: string, callback: (runs: unknown[]) => void) => {
      push = callback;
      callback([run('old', 'ready')]);
      return () => {};
    });
    mockSubmitJob.mockResolvedValue({ success: false, error: 'ALREADY', code: 'already_running', runningJobId: 'w' });
    renderPage();
    await ready();
    fireEvent.click(button());
    await waitFor(() => expect(mockSubmitJob).toHaveBeenCalledTimes(1));
    act(() => push([run('w', 'running'), run('old', 'ready')]));
    await waitFor(() => expect(screen.queryByText('STORY old')).toBeNull());
    expect(screen.queryByText('ALREADY')).toBeNull();
  });
});
