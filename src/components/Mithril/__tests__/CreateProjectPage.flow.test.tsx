// @vitest-environment jsdom
/**
 * New Project behaviour the redesign keeps: the type grid and Back, the Trailer path
 * (sample prefill, required genre, createProject → savePipelineSettings → staged story →
 * quickstart), the plain editor route for image types, and the double-submit guard.
 * Assertions are on service calls and routes; the `ui` helpers know the markup.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import { WORK_GENRES } from '../config/workGenres';

const push = vi.fn();
const back = vi.fn();
let search = '';
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, back }),
  useSearchParams: () => new URLSearchParams(search),
}));
vi.mock('next/image', () => ({
  // eslint-disable-next-line @next/next/no-img-element
  default: (props: { alt?: string; src?: string }) => <img alt={props.alt ?? ''} src={String(props.src)} />,
}));

const createProject = vi.fn();
const getProject = vi.fn();
const savePipelineSettings = vi.fn();
const updateProject = vi.fn();
vi.mock('../services/firestore', () => ({
  createProject: (...a: unknown[]) => createProject(...a),
  getProject: (...a: unknown[]) => getProject(...a),
}));
vi.mock('../services/firestore/pipelineSettings', () => ({ savePipelineSettings: (...a: unknown[]) => savePipelineSettings(...a) }));
vi.mock('../services/firestore/projects', () => ({ updateProject: (...a: unknown[]) => updateProject(...a) }));
vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user: { id: 'u1', role: 'user' } }),
}));
// Series picking is covered in CreateProjectPage.series.test.tsx.
vi.mock('../ContinuitySection', () => ({
  default: ({ onChange }: { onChange: (patch: Record<string, unknown>) => void }) => (
    <button type="button" onClick={() => onChange({ standalone: true })}>
      standalone
    </button>
  ),
}));

import CreateProjectPage from '../CreateProjectPage';

const t = (key: TranslationKey) => translate(key, 'ko');
const SAMPLE = 'Once upon a time.';

const ui = {
  start: () => screen.getByRole('button', { name: t('newproj_start') }) as HTMLButtonElement,
  nameInput: () => screen.getByPlaceholderText(t('newproj_name_placeholder')) as HTMLInputElement,
  category: (id: string) => screen.getByRole('button', { name: new RegExp(t(`newproj_cat_${id}_title` as TranslationKey)) }),
  back: () => screen.getAllByRole('button', { name: new RegExp(`^(${t('newproj_go_back')}|${t('newproj_back')})$`) })[0],
  genre: () => screen.getByRole('button', { name: t(WORK_GENRES[0].labelKey) }),
};

const renderPage = () =>
  render(
    <LanguageProvider>
      <CreateProjectPage />
    </LanguageProvider>,
  );

beforeEach(() => {
  search = '';
  createProject.mockResolvedValue('p-new');
  getProject.mockImplementation(async (id: string) => ({ id, projectType: 'webnovel-trailer' }));
  savePipelineSettings.mockResolvedValue(undefined);
  vi.stubGlobal('fetch', vi.fn(async () => ({ text: async () => SAMPLE })));
  sessionStorage.clear();
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe('CreateProjectPage — type grid', () => {
  it('picking a type opens its form; Back returns to the grid, and Back on the grid leaves', () => {
    renderPage();
    fireEvent.click(ui.category('manga-to-video'));
    expect(ui.nameInput()).toBeTruthy();
    fireEvent.click(ui.back());
    expect(screen.queryByPlaceholderText(t('newproj_name_placeholder'))).toBeNull();
    expect(back).not.toHaveBeenCalled();
    fireEvent.click(ui.back());
    expect(back).toHaveBeenCalledTimes(1);
  });

  it('a deep link (?category=) goes back to wherever the person came from', () => {
    search = 'category=manga-to-video';
    renderPage();
    fireEvent.click(ui.back());
    expect(back).toHaveBeenCalledTimes(1);
  });
});

describe('CreateProjectPage — routes after creating', () => {
  it('image types open the editor', async () => {
    search = 'category=manga-to-video';
    getProject.mockResolvedValue({ id: 'p-new', projectType: 'manga-to-video' });
    renderPage();
    fireEvent.change(ui.nameInput(), { target: { value: 'Panels' } });
    fireEvent.click(ui.start());
    await waitFor(() => expect(push).toHaveBeenCalledWith('/mithril?project=p-new'));
    expect(createProject).toHaveBeenCalledWith({ name: 'Panels', projectType: 'manga-to-video', ownerId: 'u1' }, { id: 'u1', role: 'user' });
    expect(savePipelineSettings).not.toHaveBeenCalled();
  });

  it('a double click creates one project', async () => {
    search = 'category=manga-to-video';
    let resolve: (id: string) => void = () => {};
    createProject.mockImplementation(() => new Promise<string>((r) => (resolve = r)));
    renderPage();
    fireEvent.change(ui.nameInput(), { target: { value: 'Panels' } });
    const start = ui.start();
    fireEvent.click(start);
    fireEvent.click(start);
    await act(async () => resolve('p-new'));
    expect(createProject).toHaveBeenCalledTimes(1);
  });
});

describe('CreateProjectPage — Trailer', () => {
  it('prefills the sample, needs a genre, saves the settings, stages the story and opens quickstart', async () => {
    search = 'category=webnovel-trailer';
    renderPage();
    await waitFor(() => expect(screen.getByDisplayValue(SAMPLE)).toBeTruthy());
    expect(ui.nameInput().value).toBe('Sample Trailer');
    fireEvent.click(screen.getByText('standalone'));
    expect(ui.start().disabled).toBe(true);

    fireEvent.click(ui.genre());
    expect(ui.start().disabled).toBe(false);
    fireEvent.click(ui.start());

    await waitFor(() => expect(push).toHaveBeenCalledWith('/mithril/quickstart?project=p-new'));
    expect(createProject.mock.calls[0][0]).toMatchObject({ name: 'Sample Trailer', projectType: 'webnovel-trailer', ownerId: 'u1' });
    expect(savePipelineSettings).toHaveBeenCalledWith('p-new', {
      targetDuration: '30s',
      videoProvider: 'seedance',
      aspectRatio: '16:9',
      genreHint: WORK_GENRES[0].id,
      episodeCount: 8,
    });
    expect(createProject.mock.invocationCallOrder[0]).toBeLessThan(savePipelineSettings.mock.invocationCallOrder[0]);
    expect(JSON.parse(sessionStorage.getItem('mithril_quickstart_text_p-new')!)).toEqual({ text: SAMPLE, fileName: 'Story text' });
  });
});
