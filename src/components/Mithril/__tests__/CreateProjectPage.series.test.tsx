// @vitest-environment jsdom
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const push = vi.fn();
let category = 'novel-to-video';
const createProject = vi.fn();
const getProject = vi.fn();

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, back: vi.fn() }),
  useSearchParams: () => new URLSearchParams(`category=${category}`),
}));
vi.mock('next/image', () => ({
  // eslint-disable-next-line @next/next/no-img-element
  default: (props: { alt?: string; src?: string }) => <img alt={props.alt ?? ''} src={String(props.src)} />,
}));
vi.mock('../services/firestore', () => ({
  createProject: (...args: unknown[]) => createProject(...args),
  getProject: (...args: unknown[]) => getProject(...args),
}));
vi.mock('../services/firestore/pipelineSettings', () => ({ savePipelineSettings: vi.fn() }));
vi.mock('../services/firestore/projects', () => ({ updateProject: vi.fn() }));
vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user: { id: 'u1', role: 'user' } }),
}));

// The picker itself is covered in ContinuitySection.test.tsx.
vi.mock('../ContinuitySection', () => ({
  default: ({ value, onChange, projectType }: {
    value: { seriesId?: string; standalone?: boolean };
    onChange: (patch: Record<string, unknown>) => void;
    projectType: string;
  }) => (
    <div data-testid="series-section" data-type={projectType} data-chosen={String(Boolean(value.seriesId || value.standalone))}>
      <button type="button" onClick={() => onChange({ standalone: true, seriesId: undefined })}>standalone</button>
      <button type="button" onClick={() => onChange({ seriesId: 's1', standalone: false })}>pick-s1</button>
    </div>
  ),
}));

import CreateProjectPage from '../CreateProjectPage';

const t = (key: Parameters<typeof translate>[0]) => translate(key, 'ko');

const renderPage = () =>
  render(
    <LanguageProvider>
      <CreateProjectPage />
    </LanguageProvider>
  );

const startButton = () => screen.getByRole('button', { name: t('newproj_start') }) as HTMLButtonElement;
const typeName = (value: string) =>
  fireEvent.change(screen.getByPlaceholderText(t('newproj_name_placeholder')), { target: { value } });

beforeEach(() => {
  category = 'novel-to-video';
  createProject.mockResolvedValue('p-new');
  getProject.mockResolvedValue({ id: 'p-new' });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('CreateProjectPage series choice', () => {
  it('keeps Start disabled until a series or Standalone is chosen', () => {
    renderPage();
    typeName('Ep 1');
    expect(startButton().disabled).toBe(true);
    fireEvent.click(screen.getByText('standalone'));
    expect(startButton().disabled).toBe(false);
  });

  it('creates a Standalone project with no seriesId', async () => {
    renderPage();
    typeName('Ep 1');
    fireEvent.click(screen.getByText('standalone'));
    fireEvent.click(startButton());
    await waitFor(() => expect(createProject).toHaveBeenCalled());
    const input = createProject.mock.calls[0][0];
    expect(input).toMatchObject({ name: 'Ep 1', projectType: 'text-to-video', ownerId: 'u1' });
    expect(input.seriesId).toBeUndefined();
  });

  it('passes the chosen series to createProject', async () => {
    renderPage();
    typeName('Ep 1');
    fireEvent.click(screen.getByText('pick-s1'));
    fireEvent.click(startButton());
    await waitFor(() => expect(createProject).toHaveBeenCalled());
    const input = createProject.mock.calls[0][0];
    expect(input).toMatchObject({ seriesId: 's1', projectType: 'text-to-video' });
    expect(input).not.toHaveProperty('predecessorId');
    expect(input).not.toHaveProperty('continuity');
    expect(input).not.toHaveProperty('episodeNumber');
    expect(createProject.mock.calls[0][1]).toEqual({ id: 'u1', role: 'user' });
  });

  it('lists variants as General, General (3D), Adult, Adult (3D)', () => {
    renderPage();
    const labels = [
      t('newproj_variant_general'),
      t('newproj_variant_general_3d'),
      t('newproj_variant_nsfw'),
      t('newproj_variant_nsfw_3d'),
    ];
    const chips = screen
      .getAllByRole('button')
      .filter((b) => labels.some((l) => b.textContent?.startsWith(l)))
      .map((b) => b.textContent?.replace('18+', '').trim());
    expect(chips).toEqual(labels);
  });

  it.each(['newproj_variant_general_3d', 'newproj_variant_nsfw', 'newproj_variant_nsfw_3d'] as const)(
    'keeps %s unselectable and shows the coming-soon tooltip on hover only',
    (labelKey) => {
      renderPage();
      typeName('Ep 1');
      fireEvent.click(screen.getByText('pick-s1'));
      expect(screen.queryByRole('tooltip')).toBeNull();

      const chip = screen.getAllByRole('button').find((b) => b.textContent?.replace('18+', '').trim() === t(labelKey));
      expect(chip?.getAttribute('aria-disabled')).toBe('true');
      fireEvent.mouseMove(chip!, { clientX: 10, clientY: 10 });
      expect(screen.getByRole('tooltip').textContent).toBe(t('newproj_variant_coming_soon'));
      fireEvent.mouseLeave(chip!);
      expect(screen.queryByRole('tooltip')).toBeNull();
      fireEvent.click(chip!);
      expect(screen.queryByRole('status')).toBeNull();
      const section = screen.getByTestId('series-section');
      expect(section.dataset.type).toBe('text-to-video');
      expect(section.dataset.chosen).toBe('true');
    }
  );

  it('keeps General selectable', () => {
    renderPage();
    const general = screen.getByRole('button', { name: t('newproj_variant_general') });
    expect(general.getAttribute('aria-disabled')).toBeNull();
  });

  it('shows no series section for an image-to-video category', () => {
    category = 'manga-to-video';
    renderPage();
    typeName('Ep 1');
    expect(screen.queryByTestId('series-section')).toBeNull();
    expect(startButton().disabled).toBe(false);
  });
});
