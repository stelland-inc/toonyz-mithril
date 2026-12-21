// @vitest-environment jsdom
/* eslint-disable mithril/no-raw-hangul -- test fixtures: Korean labels and story text, not UI strings */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate } from '@/lib/i18n';

const push = vi.fn();
let category = 'novel-to-video';
let projectType = 'text-to-video-rc3';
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
  getProject.mockResolvedValue({ id: 'p-new', projectType });
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

async function startProject(cat: string, created: string) {
  category = cat;
  projectType = created;
  getProject.mockResolvedValue({ id: 'p-new', projectType });
  renderPage();
  typeName('Ep 1');
  fireEvent.click(screen.getByText('standalone'));
  fireEvent.click(startButton());
  await waitFor(() => expect(push).toHaveBeenCalled());
}

describe('CreateProjectPage RC3 routing (#991 D3)', () => {
  afterEach(() => vi.unstubAllEnvs());

  it.each([
    ['novel-to-video', 'text-to-video-rc3'],
    ['webnovel-trailer', 'webnovel-trailer-rc3'],
  ])('%s created as RC3 opens stage 1, never quickstart', async (cat, created) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    await startProject(cat, created);
    expect(push).toHaveBeenCalledWith('/mithril?project=p-new');
    expect(push).not.toHaveBeenCalledWith(expect.stringContaining('quickstart'));
  });

  it('flag OFF: Novel to Video still goes to quickstart', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', '');
    await startProject('novel-to-video', 'text-to-video');
    expect(push).toHaveBeenCalledWith('/mithril/quickstart?project=p-new');
  });
});

describe('CreateProjectPage content language (#1122 R10)', () => {
  afterEach(() => vi.unstubAllEnvs());

  async function create(cat: string, touch?: string) {
    category = cat;
    renderPage();
    typeName('Ep 1');
    fireEvent.click(screen.getByText('standalone'));
    if (touch) fireEvent.click(screen.getByRole('button', { name: touch }));
    fireEvent.click(startButton());
    await waitFor(() => expect(createProject).toHaveBeenCalled());
    return createProject.mock.calls[0][0] as Record<string, unknown>;
  }

  it('an untouched default is not stored', async () => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    expect(await create('novel-to-video')).not.toHaveProperty('outputLanguage');
  });

  it.each([
    ['English', 'en'],
    ['한국어', 'ko'],
  ])('stores %s once chosen', async (label, value) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', 'true');
    expect(await create('novel-to-video', label)).toMatchObject({ outputLanguage: value });
  });

  it.each([
    ['a non-RC3 type', 'true', 'manga-to-video'],
    ['RC3 off', '', 'novel-to-video'],
  ])('shows no field for %s', (_name, flag, cat) => {
    vi.stubEnv('NEXT_PUBLIC_RC3_ENABLED', flag);
    category = cat;
    renderPage();
    expect(screen.queryByRole('group', { name: t('mithril_project_output_language') })).toBeNull();
  });
});
