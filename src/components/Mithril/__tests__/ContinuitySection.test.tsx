// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const listSeriesFor = vi.fn();
const createSeries = vi.fn();
const listProjectsBySeries = vi.fn();

vi.mock('../services/firestore', () => ({
  listSeriesFor: (...args: unknown[]) => listSeriesFor(...args),
  createSeries: (...args: unknown[]) => createSeries(...args),
  listProjectsBySeries: (...args: unknown[]) => listProjectsBySeries(...args),
}));

// Radix Select needs pointer events jsdom lacks; a native <select> keeps the logic testable.
vi.mock('@/components/shadcnUI/Select', () => ({
  Select: ({ value, onValueChange, disabled, children }: {
    value: string;
    onValueChange: (v: string) => void;
    disabled?: boolean;
    children: React.ReactNode;
  }) => (
    <select value={value} disabled={disabled} onChange={(e) => onValueChange(e.target.value)}>
      <option value="" hidden />
      {children}
    </select>
  ),
  SelectTrigger: () => null,
  SelectValue: () => null,
  SelectContent: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  SelectItem: ({ value, disabled, children }: { value: string; disabled?: boolean; children: React.ReactNode }) => (
    <option value={value} disabled={disabled}>{children}</option>
  ),
}));

// W1: the episode order section is tested on its own; here only whether it shows.
vi.mock('../EpisodeOrderSection', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="episode-order-stub">{projectId}</div>,
}));
vi.mock('../RelationsSections', () => ({
  RelationshipsSection: ({ projectId }: { projectId: string }) => <div data-testid="relationships-stub">{projectId}</div>,
  IdentityStatesSection: ({ projectId }: { projectId: string }) => <div data-testid="identity-stub">{projectId}</div>,
}));
vi.mock('../AbilitiesSection', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="abilities-stub">{projectId}</div>,
}));
vi.mock('../EntityRegistrySection', () => ({
  default: ({ projectId }: { projectId: string }) => <div data-testid="entity-registry-stub">{projectId}</div>,
}));

import ContinuitySection from '../ContinuitySection';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');
const user = { id: 'u1', role: 'user' as const };

type Props = React.ComponentProps<typeof ContinuitySection>;
const renderSection = (props: Partial<Props> = {}) => {
  const onChange = vi.fn();
  render(
    <LanguageProvider>
      <ContinuitySection
        value={{}}
        onChange={onChange}
        projectType="text-to-video"
        mode="create"
        user={user}
        {...props}
      />
    </LanguageProvider>
  );
  return { onChange };
};

const optionTexts = () => screen.getAllByRole('option').map((o) => o.textContent);

beforeEach(() => {
  listSeriesFor.mockResolvedValue([{ id: 's1', name: 'Solo' }]);
  listProjectsBySeries.mockResolvedValue([]);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ContinuitySection', () => {
  it('lists only what listSeriesFor returns for this type and user', async () => {
    renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(listSeriesFor).toHaveBeenCalledWith({ projectType: 'text-to-video', user });
  });

  it('offers Standalone in create mode only', async () => {
    renderSection({ mode: 'create' });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(optionTexts()).toContain(t('series_option_standalone'));
    cleanup();

    renderSection({ mode: 'settings' });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(optionTexts()).not.toContain(t('series_option_standalone'));
    expect(optionTexts()).toContain(t('series_placeholder_none'));
  });

  it('preselects nothing in create mode', async () => {
    renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('');
  });

  it('reports Standalone as an explicit choice', async () => {
    const { onChange } = renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '__standalone__' } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ standalone: true, seriesId: undefined }));
  });

  it('picks a listed series', async () => {
    const { onChange } = renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 's1' } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ seriesId: 's1', standalone: false }));
  });

  it('clears the series with "No series" in settings mode', async () => {
    const { onChange } = renderSection({ mode: 'settings', value: { seriesId: 's1' } });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    fireEvent.change(screen.getAllByRole('combobox')[0], { target: { value: '__no_series__' } });
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ seriesId: undefined }));
  });

  it('creates a series with the project type and owner', async () => {
    createSeries.mockResolvedValue({ created: true, series: { id: 'new1', name: 'Fresh' } });
    const { onChange } = renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '__new_series__' } });
    fireEvent.change(screen.getByPlaceholderText(t('series_new_name_placeholder')), { target: { value: 'Fresh' } });
    fireEvent.click(screen.getByText(t('series_create_button')));
    await waitFor(() => expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ seriesId: 'new1' })));
    expect(createSeries).toHaveBeenCalledWith({
      name: 'Fresh',
      ipCode: undefined,
      projectType: 'text-to-video',
      ownerId: 'u1',
    });
  });

  it('offers the existing series when the name is a duplicate', async () => {
    createSeries.mockResolvedValue({ created: false, existing: { id: 's1', name: 'Solo' } });
    const { onChange } = renderSection();
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    fireEvent.change(screen.getByRole('combobox'), { target: { value: '__new_series__' } });
    fireEvent.change(screen.getByPlaceholderText(t('series_new_name_placeholder')), { target: { value: ' solo ' } });
    fireEvent.click(screen.getByText(t('series_create_button')));

    expect(await screen.findByText(new RegExp(t('series_duplicate_notice')))).toBeTruthy();
    expect(onChange).not.toHaveBeenCalled();

    fireEvent.click(screen.getByText(t('series_use_existing')));
    expect(onChange).toHaveBeenCalledWith(expect.objectContaining({ seriesId: 's1' }));
  });

  it('shows a series that is not in the list as a read-only legacy value', async () => {
    renderSection({ mode: 'settings', value: { seriesId: 'old-free-text' } });
    const legacy = await screen.findByText(`${t('series_legacy_value')}: old-free-text`);
    expect((legacy as HTMLOptionElement).disabled).toBe(true);
  });

  it('has no predecessor controls in create mode, and loads no siblings', async () => {
    renderSection({ value: { seriesId: 's1' } });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(screen.queryByText(t('series_continues_from'))).toBeNull();
    expect(screen.queryByText(t('series_predecessor'))).toBeNull();
    expect(listProjectsBySeries).not.toHaveBeenCalled();
  });

  it('keeps "Continues from" collapsed in settings until opened, and hidden without a series', async () => {
    renderSection({ mode: 'settings' });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(screen.queryByText(t('series_continues_from'))).toBeNull();
    cleanup();

    renderSection({ mode: 'settings', value: { seriesId: 's1' } });
    const toggle = await screen.findByText(t('series_continues_from'));
    expect(screen.queryByText(t('series_predecessor'))).toBeNull();
    fireEvent.click(toggle);
    expect(await screen.findByText(t('series_predecessor'))).toBeTruthy();
  });

  it('shows continues/recap only once a predecessor is picked, open by default then', async () => {
    renderSection({ mode: 'settings', value: { seriesId: 's1' } });
    fireEvent.click(await screen.findByText(t('series_continues_from')));
    await screen.findByText(t('series_predecessor'));
    expect(screen.queryByText(t('series_continuity'))).toBeNull();
    cleanup();

    renderSection({ mode: 'settings', value: { seriesId: 's1', predecessorId: 'p0' } });
    expect(await screen.findByText(t('series_continuity'))).toBeTruthy();
  });

  it('has no episode number input in either mode', async () => {
    renderSection({ mode: 'settings', value: { seriesId: 's1', predecessorId: 'p0' } });
    await screen.findByText(t('series_continuity'));
    expect(document.querySelector('input[type="number"]')).toBeNull();
    cleanup();
    renderSection({ value: { seriesId: 's1' } });
    await waitFor(() => expect(optionTexts()).toContain('Solo'));
    expect(document.querySelector('input[type="number"]')).toBeNull();
  });

  it('shows the episode order only for an RC3 project in a series, with the W1 flag (W1)', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED', 'true');
    try {
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect((await screen.findByTestId('episode-order-stub')).textContent).toBe('p1');
      cleanup();
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video', currentProjectId: 'p1' });
      expect(screen.queryByTestId('episode-order-stub')).toBeNull();
      cleanup();
      renderSection({ mode: 'settings', value: {}, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect(screen.queryByTestId('episode-order-stub')).toBeNull();
      cleanup();
      vi.stubEnv('NEXT_PUBLIC_RC3_STORY_TIMELINE_ENABLED', 'false');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect(screen.queryByTestId('episode-order-stub')).toBeNull();
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it('shows the series entities for an RC3 project in a series unless the W2 mode is off (W2)', async () => {
    try {
      vi.stubEnv('NEXT_PUBLIC_RC3_ENTITY_REGISTRY_MODE', 'shadow');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect((await screen.findByTestId('entity-registry-stub')).textContent).toBe('p1');
      cleanup();
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video', currentProjectId: 'p1' });
      expect(screen.queryByTestId('entity-registry-stub')).toBeNull();
      cleanup();
      vi.stubEnv('NEXT_PUBLIC_RC3_ENTITY_REGISTRY_MODE', 'off');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect(screen.queryByTestId('entity-registry-stub')).toBeNull();
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it('shows the abilities for an RC3 project in a series with the W7 flags (W7)', async () => {
    try {
      vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'true');
      vi.stubEnv('NEXT_PUBLIC_RC3_ABILITIES_ENABLED', 'true');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect((await screen.findByTestId('abilities-stub')).textContent).toBe('p1');
      cleanup();
      vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'false');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect(screen.queryByTestId('abilities-stub')).toBeNull();
    } finally {
      vi.unstubAllEnvs();
    }
  });

  it('shows relationships and identity states with the W8 flags (W8)', async () => {
    try {
      vi.stubEnv('NEXT_PUBLIC_RC3_WORLD_STATE_ENABLED', 'true');
      vi.stubEnv('NEXT_PUBLIC_RC3_RELATIONSHIPS_ENABLED', 'true');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect((await screen.findByTestId('relationships-stub')).textContent).toBe('p1');
      expect(screen.getByTestId('identity-stub').textContent).toBe('p1');
      cleanup();
      vi.stubEnv('NEXT_PUBLIC_RC3_RELATIONSHIPS_ENABLED', 'false');
      renderSection({ mode: 'settings', value: { seriesId: 's1' }, projectType: 'text-to-video-rc3', currentProjectId: 'p1' });
      expect(screen.queryByTestId('relationships-stub')).toBeNull();
    } finally {
      vi.unstubAllEnvs();
    }
  });
});
