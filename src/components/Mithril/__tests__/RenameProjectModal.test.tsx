// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- test fixtures: Korean labels and story text, not UI strings */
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

const hasRc3Storyboard = vi.fn();
vi.mock('../services/firestore/rc3Runs', () => ({
  hasRc3Storyboard: (...args: unknown[]) => hasRc3Storyboard(...args),
}));

let serviceOn = false;
vi.mock('@/lib/rc3/useRc3Config', () => ({
  useRc3Config: () => (serviceOn ? { videoStoryboard: true } : null),
}));

vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user: { id: 'u1', role: 'user' } }),
}));

// The dialog shell (animation, portal) is not under test; the form inside it is.
vi.mock('@/ui', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/ui')>()),
  Dialog: ({ open, children }: { open: boolean; children: React.ReactNode }) => (open ? <div>{children}</div> : null),
  DialogContent: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  DialogTitle: ({ children }: { children: React.ReactNode }) => <h2>{children}</h2>,
  DialogDescription: ({ children }: { children: React.ReactNode }) => <p>{children}</p>,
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

const save = () => fireEvent.click(screen.getByRole('button', { name: t('mithril_projects_save') }));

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
    fireEvent.change(screen.getByLabelText(t('mithril_projects_settings_name')), { target: { value: 'Ep 2' } });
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

describe('RenameProjectModal content language (#1122 R10)', () => {
  const rc3 = (overrides: Partial<ProjectMetadata> = {}) => project({ projectType: 'text-to-video-rc3', ...overrides });
  const pick = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

  it('saves a chosen language with updateProject', async () => {
    const { onProjectRenamed } = renderModal(rc3());
    pick('English');
    save();
    await waitFor(() => expect(onProjectRenamed).toHaveBeenCalled());
    expect(updateProject).toHaveBeenCalledWith('p1', { outputLanguage: 'en' }, { id: 'u1', role: 'user' });
    expect(onProjectRenamed.mock.calls[0][0]).toMatchObject({ outputLanguage: 'en' });
  });

  it('stores Korean when it is picked on a project with no choice yet', async () => {
    renderModal(rc3());
    pick('한국어');
    save();
    await waitFor(() => expect(updateProject).toHaveBeenCalled());
    expect(updateProject.mock.calls[0][1]).toEqual({ outputLanguage: 'ko' });
  });

  it('leaves the language alone when only the name changes', async () => {
    renderModal(rc3());
    fireEvent.change(screen.getByPlaceholderText(t('mithril_projects_settings_placeholder')), {
      target: { value: 'Ep 2' },
    });
    save();
    await waitFor(() => expect(updateProject).toHaveBeenCalled());
    expect(updateProject.mock.calls[0][1]).toEqual({ name: 'Ep 2' });
  });

  it('shows the stored language', () => {
    renderModal(rc3({ outputLanguage: 'en' }));
    expect(screen.getByRole('button', { name: 'English' }).getAttribute('aria-pressed')).toBe('true');
  });

  it('shows no field for a non-RC3 type', () => {
    renderModal(project());
    expect(screen.queryByRole('button', { name: 'English' })).toBeNull();
  });
});

describe('RenameProjectModal video storyboard switch (#1186 R25)', () => {
  const rc3 = () => project({ projectType: 'text-to-video-rc3' as ProjectMetadata['projectType'] });
  const box = () => screen.queryByRole('checkbox');
  afterEach(() => {
    serviceOn = false;
  });

  it('is hidden while the service switch is off', () => {
    renderModal(rc3());
    expect(box()).toBeNull();
  });

  it('saves at once when there is no work to hide', async () => {
    serviceOn = true;
    hasRc3Storyboard.mockResolvedValue(false);
    renderModal(rc3());
    fireEvent.click(box()!);
    save();
    await waitFor(() => expect(updateProject).toHaveBeenCalledWith('p1', { videoStoryboard: true }, expect.anything()));
  });

  it('asks first when a storyboard would be hidden', async () => {
    serviceOn = true;
    hasRc3Storyboard.mockResolvedValue(true);
    renderModal(rc3());
    fireEvent.click(box()!);
    save();
    await screen.findByRole('alert');
    expect(updateProject).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: t('series_change_confirm_ok') }));
    await waitFor(() => expect(updateProject).toHaveBeenCalled());
  });
});
