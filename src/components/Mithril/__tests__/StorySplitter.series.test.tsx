// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const startStorySplit = vi.fn();
let currentProject: { seriesId?: string } | null = null;

vi.mock('../MithrilContext', () => ({
  useMithril: () => ({
    setStageResult: vi.fn(),
    storySplitter: { isLoading: false, error: null, result: null },
    startStorySplit: (...args: unknown[]) => startStorySplit(...args),
    clearStorySplit: vi.fn(),
    isStageSkipped: vi.fn(),
    goToNextStage: vi.fn(),
    lastStorySplitterJobId: null,
    pipelineSettings: null,
  }),
}));
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProjectId: 'p1', currentProject }),
}));
vi.mock('../shared/useEvalScores', () => ({ useEvalScores: () => ({ schemaScore: null }) }));
vi.mock('../shared/ProjectSeriesNote', () => ({
  ProjectSeriesNote: () => <div data-testid="series-note" />,
}));
vi.mock('../services/firestore', () => ({
  getIdConverter: vi.fn().mockResolvedValue(null),
  getChapter: vi.fn().mockResolvedValue({ content: 'chapter text', filename: 'a.txt' }),
}));
vi.mock('../IdConverter/idConverterChunks', () => ({ loadConvertedText: vi.fn() }));

import StorySplitter from '../StorySplitter';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const mockConfig = (episodeModeEnabled: boolean) => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: true,
    json: async () => ({ episodeModeEnabled }),
  }));
};

const renderStage = async () => {
  const view = render(<LanguageProvider><StorySplitter /></LanguageProvider>);
  await waitFor(() => expect(screen.getByRole('button', { name: t('storysplitter_split_story') })).toBeTruthy());
  return view;
};

describe('StorySplitter series comes from the project', () => {
  beforeEach(() => {
    startStorySplit.mockReset();
    currentProject = null;
  });
  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  it('shows the read-only note and no series input in episode mode', async () => {
    mockConfig(true);
    const { container } = await renderStage();
    await waitFor(() => expect(screen.getByTestId('series-note')).toBeTruthy());
    expect(container.querySelector('#seriesId')).toBeNull();
  });

  it('sends the project series with the episode-mode split options', async () => {
    mockConfig(true);
    currentProject = { seriesId: 's1' };
    await renderStage();
    await waitFor(() => expect(screen.getByTestId('series-note')).toBeTruthy());
    await waitFor(() => expect((screen.getByRole('button', { name: t('storysplitter_split_story') }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: t('storysplitter_split_story') }));
    await waitFor(() => expect(startStorySplit).toHaveBeenCalled());
    expect(startStorySplit.mock.calls[0][3]).toEqual({ autoEpisodes: true, seriesId: 's1' });
  });

  it('omits seriesId when the project has none', async () => {
    mockConfig(true);
    await renderStage();
    await waitFor(() => expect(screen.getByTestId('series-note')).toBeTruthy());
    await waitFor(() => expect((screen.getByRole('button', { name: t('storysplitter_split_story') }) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByRole('button', { name: t('storysplitter_split_story') }));
    await waitFor(() => expect(startStorySplit).toHaveBeenCalled());
    expect(startStorySplit.mock.calls[0][3]).toEqual({ autoEpisodes: true, seriesId: undefined });
  });
});
