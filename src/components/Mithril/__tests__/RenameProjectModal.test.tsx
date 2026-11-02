// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';
import type { ProjectMetadata } from '../services/firestore';

const updateProject = vi.fn();
const setProjectSeries = vi.fn();
const getIdConverter = vi.fn();

vi.mock('../services/firestore', () => ({
  updateProject: (...args: unknown[]) => updateProject(...args),
  setProjectSeries: (...args: unknown[]) => setProjectSeries(...args),
  getIdConverter: (...args: unknown[]) => getIdConverter(...args),
}));

vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user: { id: 'u1', role: 'user' } }),
}));

vi.mock('@/components/shadcnUI/Dialog', () => ({
  Dialog: ({ open, children }: { open: boolean; children: React.ReactNode }) => (open ? <div>{children}</div> : null),
  DialogContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogHeader: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
  DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
  DialogFooter: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
}));

// The picker is covered in ContinuitySection.test.tsx; here it is a pair of buttons.
vi.mock('../ContinuitySection', () => ({
  default: ({ onChange, projectType, mode }: {
    onChange: (patch: Record<string, unknown>) => void;
    projectType: string;
    mode: string;
  }) => (
    <div data-testid="series-section" data-type={projectType} data-mode={mode}>
      <button type="button" onClick={() => onChange({ seriesId: 's2' })}>pick-s2</button>
      <button type="button" onClick={() => onChange({ seriesId: undefined })}>clear</button>
      <button type="button" onClick={() => onChange({ predecessorId: 'p0', continuity: 'recap' })}>continue-p0</button>
    </div>
  ),
}));

import RenameProjectModal from '../RenameProjectModal';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const project = (overrides: Partial<ProjectMetadata> = {}): ProjectMetadata =>
  ({ id: 'p1', name: 'Ep 1', projectType: 'text-to-video', ownerId: 'u1', ...overrides }) as ProjectMetadata;

const renderModal = (p: ProjectMetadata) => {
  const onProjectRenamed = vi.fn();
  render(
    <LanguageProvider>
      <RenameProjectModal open onOpenChange={() => {}} project={p} onProjectRenamed={onProjectRenamed} />
    </LanguageProvider>
  );
  return { onProjectRenamed };
};

const save = () => fireEvent.click(screen.getByRole('button', { name: 'Save' }));

beforeEach(() => {
  updateProject.mockResolvedValue(undefined);
  setProjectSeries.mockResolvedValue(undefined);
  getIdConverter.mockResolvedValue(null);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('RenameProjectModal series', () => {
  it('shows the section in settings mode for text-to-video types', () => {
    renderModal(project());
    const section = screen.getByTestId('series-section');
    expect(section.dataset.mode).toBe('settings');
    expect(section.dataset.type).toBe('text-to-video');
  });

  it.each(['manga-to-video', 'video-to-video'] as const)('hides the section for %s', (projectType) => {
    renderModal(project({ projectType }));
    expect(screen.queryByTestId('series-section')).toBeNull();
  });

  it('saves a chosen series through setProjectSeries only', async () => {
    const { onProjectRenamed } = renderModal(project());
    fireEvent.click(screen.getByText('pick-s2'));
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(updateProject).not.toHaveBeenCalled();
    expect(setProjectSeries).toHaveBeenCalledWith(
      'p1',
      { seriesId: 's2', predecessorId: null, continuity: null },
      { id: 'u1', role: 'user' }
    );
    expect(onProjectRenamed.mock.calls[0][0]).toMatchObject({ id: 'p1', seriesId: 's2' });
  });

  it('clears the series with null', async () => {
    const { onProjectRenamed } = renderModal(project({ seriesId: 's1' }));
    fireEvent.click(screen.getByText('clear'));
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(setProjectSeries.mock.calls[0][1]).toMatchObject({ seriesId: null });
    expect(onProjectRenamed.mock.calls[0][0].seriesId).toBeUndefined();
  });

  it('saves the name through updateProject when only the name changed', async () => {
    const { onProjectRenamed } = renderModal(project());
    fireEvent.change(screen.getByLabelText('Project Name'), { target: { value: 'Ep 2' } });
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(updateProject).toHaveBeenCalledWith('p1', { name: 'Ep 2' }, { id: 'u1', role: 'user' });
    expect(setProjectSeries).not.toHaveBeenCalled();
  });

  it('asks first when the glossary exists and the series changes', async () => {
    getIdConverter.mockResolvedValue({ id: 'doc' });
    const { onProjectRenamed } = renderModal(project({ seriesId: 's1' }));
    fireEvent.click(screen.getByText('pick-s2'));
    save();

    expect(await screen.findByText(t('series_change_confirm'))).toBeTruthy();
    expect(setProjectSeries).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: t('series_change_confirm_ok') }));
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(setProjectSeries).toHaveBeenCalledTimes(1);
  });

  it('does not ask when there is no glossary', async () => {
    const { onProjectRenamed } = renderModal(project({ seriesId: 's1' }));
    fireEvent.click(screen.getByText('pick-s2'));
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(screen.queryByText(t('series_change_confirm'))).toBeNull();
  });

  it('saves "Continues from" without asking, and leaves a legacy episodeNumber alone', async () => {
    getIdConverter.mockResolvedValue({ id: 'doc' });
    const { onProjectRenamed } = renderModal(project({ seriesId: 's1', episodeNumber: 3 }));
    fireEvent.click(screen.getByText('continue-p0'));
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(getIdConverter).not.toHaveBeenCalled();
    const value = setProjectSeries.mock.calls[0][1];
    expect(value).toEqual({ seriesId: 's1', predecessorId: 'p0', continuity: 'recap' });
    expect(value).not.toHaveProperty('episodeNumber');
    expect(onProjectRenamed.mock.calls[0][0]).toMatchObject({ predecessorId: 'p0', continuity: 'recap', episodeNumber: 3 });
  });
});
