// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const submitJob = vi.fn();
const updateProject = vi.fn();
let currentProject: { seriesId?: string } | null = null;

vi.mock('../../MithrilContext', () => ({
  useMithril: () => ({
    currentProjectId: 'p1',
    customApiKey: '',
    previousStage: null,
    setCurrentStage: vi.fn(),
  }),
}));
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProject, setCurrentProject: vi.fn() }),
}));
vi.mock('../../services/firestore', () => ({
  getSeries: vi.fn().mockResolvedValue(null),
  updateProject: (...args: unknown[]) => updateProject(...args),
}));
vi.mock('../useCharacterLabelingOrchestrator', () => ({
  useCharacterLabelingOrchestrator: () => ({
    submitJob: (...args: unknown[]) => submitJob(...args),
    cancelJob: vi.fn(),
    pendingUpdates: [],
    clearPendingUpdates: vi.fn(),
  }),
}));
vi.mock('../CharacterLabelingReviewPanel', () => ({
  CharacterLabelingReviewPanel: ({ seriesId }: { seriesId: string }) => <div data-testid="review-panel">{seriesId}</div>,
}));
vi.mock('../MasterPromotionReviewPanel', () => ({
  MasterPromotionReviewPanel: () => null,
}));

import CharacterLabeling from '../index';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const renderStage = () => render(<LanguageProvider><CharacterLabeling /></LanguageProvider>);
const runButton = () => screen.getByRole('button', { name: new RegExp(t('charlabel_run')) }) as HTMLButtonElement;
const typeEpisodeText = (container: HTMLElement) => {
  const area = container.querySelector('textarea') as HTMLTextAreaElement;
  fireEvent.change(area, { target: { value: 'episode body' } });
};

describe('CharacterLabeling series is read-only', () => {
  beforeEach(() => {
    submitJob.mockReset();
    updateProject.mockReset();
    currentProject = null;
  });
  afterEach(cleanup);

  it('disables submit and shows the reason when the project has no series', () => {
    const { container } = renderStage();
    typeEpisodeText(container);
    expect(runButton().disabled).toBe(true);
    expect(screen.getByText(t('charlabel_series_required'))).toBeTruthy();
  });

  it('has no series text input and never writes the project', async () => {
    currentProject = { seriesId: 's1' };
    submitJob.mockResolvedValue({ success: true, jobId: 'j1', status: 'pending' });
    const { container } = renderStage();
    expect(container.querySelectorAll('input[type="text"], input:not([type])').length).toBe(1); // episode label only
    typeEpisodeText(container);
    expect(runButton().disabled).toBe(false);
    fireEvent.click(runButton());
    await waitFor(() => expect(submitJob).toHaveBeenCalled());
    expect(submitJob.mock.calls[0][0]).toMatchObject({ seriesId: 's1' });
    expect(updateProject).not.toHaveBeenCalled();
  });

  it('rejects an imported review file from a different series', async () => {
    currentProject = { seriesId: 's1' };
    const { container } = renderStage();
    const file = new File(
      [JSON.stringify({ seriesId: 'other', proposedUpserts: [{}] })],
      'review.json',
      { type: 'application/json' }
    );
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    fireEvent.change(fileInput, { target: { files: [file] } });
    await waitFor(() => expect(screen.getByText(t('charlabel_series_mismatch'))).toBeTruthy());
    expect(screen.queryByTestId('review-panel')).toBeNull();
  });
});
