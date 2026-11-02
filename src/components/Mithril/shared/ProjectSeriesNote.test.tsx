// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const getSeries = vi.fn();
let currentProject: { seriesId?: string } | null = null;

vi.mock('../services/firestore', () => ({
  getSeries: (...args: unknown[]) => getSeries(...args),
}));
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProject }),
}));

import { ProjectSeriesNote } from './ProjectSeriesNote';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const renderNote = () => render(<LanguageProvider><ProjectSeriesNote /></LanguageProvider>);

describe('ProjectSeriesNote', () => {
  beforeEach(() => {
    getSeries.mockReset();
    currentProject = null;
  });
  afterEach(cleanup);

  it('shows the series name and points to Project Settings, with no input', async () => {
    currentProject = { seriesId: 's1' };
    getSeries.mockResolvedValue({ id: 's1', name: 'My Series' });
    renderNote();
    await waitFor(() => expect(screen.getByTestId('project-series-name').textContent).toBe('My Series'));
    expect(screen.getByText(new RegExp(t('series_note_change')))).toBeTruthy();
    expect(screen.queryByRole('textbox')).toBeNull();
  });

  it('falls back to the raw id while the name is unresolved', () => {
    currentProject = { seriesId: 's1' };
    getSeries.mockReturnValue(new Promise(() => {}));
    renderNote();
    expect(screen.getByTestId('project-series-name').textContent).toBe('s1');
  });

  it('shows the no-series label and skips the lookup when the project has none', () => {
    renderNote();
    expect(screen.getByTestId('project-series-name').textContent).toBe(t('series_note_none'));
    expect(getSeries).not.toHaveBeenCalled();
  });
});
