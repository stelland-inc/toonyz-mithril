// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockAuth = vi.fn();
const mockSubscribeRuns = vi.fn();
const mockSubmitJob = vi.fn();
const mockSetCurrentStage = vi.fn();

// Stable references: the page's parts effect depends on `storySplitter.result`, so a fresh
// object per render would loop forever.
const mithrilState = {
  storySplitter: { result: { parts: [{ text: 'FIRST PART TEXT' }, { text: 'SECOND PART TEXT' }] } },
  isStageSkipped: () => false,
  projectType: 'text-to-video',
  previousStage: null,
  setCurrentStage: mockSetCurrentStage,
};
vi.mock('../MithrilContext', () => ({ useMithril: () => mithrilState }));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ currentProjectId: 'p1' }) }));
vi.mock('../auth/MithrilAuthContext', () => ({ useMithrilAuth: () => mockAuth() }));
vi.mock('../services/firestore', () => ({ getChapter: vi.fn() }));
vi.mock('../services/firestore/rc3Runs', () => ({
  subscribeToRc3Runs: (...args: unknown[]) => mockSubscribeRuns(...args),
  markRc3ScriptApproved: vi.fn(),
  isRc3ScriptApproved: () => false,
}));
vi.mock('./hooks/useRc3ScriptOrchestrator', () => ({
  useRc3ScriptOrchestrator: () => ({
    submitJob: mockSubmitJob,
    cancelJob: vi.fn(),
    pendingCompletedUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));

import Rc3Script from './index';

const renderPage = () =>
  render(
    <LanguageProvider>
      <Rc3Script />
    </LanguageProvider>
  );

beforeEach(() => {
  vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
  mockAuth.mockReturnValue({ user: { id: 'u1', displayName: 'PD', email: 'pd@x.y' }, isAdmin: true });
  mockSubscribeRuns.mockReturnValue(() => {});
  mockSubmitJob.mockReset();
  mockSetCurrentStage.mockReset();
  mockSubscribeRuns.mockClear();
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

  it('shows only the admin notice to a non-admin and never subscribes to runs', () => {
    mockAuth.mockReturnValue({ user: { id: 'u2', displayName: 'U', email: 'u@x.y' }, isAdmin: false });
    renderPage();
    expect(screen.getByText(t('rc3_script_admin_only'))).toBeTruthy();
    expect(screen.queryByText(t('rc3_script_run'))).toBeNull();
    expect(mockSubscribeRuns).not.toHaveBeenCalled();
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

  it('shows the proxy error when submit fails', async () => {
    mockSubmitJob.mockResolvedValue({ success: false, error: 'Admin access required' });
    renderPage();
    await waitFor(() => expect((screen.getByText(t('rc3_script_run')).closest('button') as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByText(t('rc3_script_run')));
    await waitFor(() => expect(screen.getByText('Admin access required')).toBeTruthy());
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
    expect(screen.getByText('newest-r')).toBeTruthy();
    expect(screen.getByText('older-ru')).toBeTruthy();
  });
});
