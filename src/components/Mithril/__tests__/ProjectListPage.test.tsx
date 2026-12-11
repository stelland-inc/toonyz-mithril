// @vitest-environment jsdom
/**
 * Behaviour of /projects that the redesign must keep: URL ↔ tabs, the view-mode key,
 * open routing per UI mode, New Project routing, and the copy / delete / bulk-delete
 * call sequences. Assertions are on routes and service calls only; the `ui` helpers
 * are the one place that knows how the page is laid out.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { interpolate, translate, type TranslationKey } from '@/lib/i18n';
import type { ProjectMetadata } from '../services/firestore';

// Radix menus measure with ResizeObserver; motion and the dialog read matchMedia.
vi.hoisted(() => {
  if (typeof window !== 'undefined' && !window.ResizeObserver) {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    } as unknown as typeof ResizeObserver;
  }
  if (typeof window !== 'undefined' && !window.matchMedia) {
    window.matchMedia = ((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => {},
      removeEventListener: () => {},
      addListener: () => {},
      removeListener: () => {},
      dispatchEvent: () => false,
    })) as unknown as typeof window.matchMedia;
  }
});

const push = vi.fn();
const replace = vi.fn();
let search = new URLSearchParams();
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push, replace, back: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => search,
  usePathname: () => '/projects',
}));

const setCurrentProject = vi.fn();
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ setCurrentProject, currentProject: null }),
}));

const user = { id: 'u1', role: 'user', email: 'a@b.c', displayName: 'Ada' };
vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user, isAuthenticated: true, isAdmin: false, isLoading: false, logout: vi.fn() }),
}));
vi.mock('@/components/Mithril/auth', () => ({
  useMithrilAuth: () => ({ user, isAuthenticated: true, isAdmin: false, isLoading: false, logout: vi.fn() }),
}));

let uiMode: 'simple' | 'expert' = 'expert';
vi.mock('../hooks/useUiMode', () => ({
  useUiMode: () => ({ uiMode, setUiMode: vi.fn(), hydrated: true }),
}));
vi.mock('@/components/Mithril/hooks/useUiMode', () => ({
  useUiMode: () => ({ uiMode, setUiMode: vi.fn(), hydrated: true }),
}));

const toast = vi.fn();
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast }) }));

const listProjects = vi.fn();
const deleteProject = vi.fn();
const copyProject = vi.fn();
const finalizeProjectCopy = vi.fn();
const markProjectCopyFailed = vi.fn();
const { ProjectCopyIncompleteError } = vi.hoisted(() => ({
  ProjectCopyIncompleteError: class ProjectCopyIncompleteError extends Error {
    constructor(readonly copyProjectId: string) {
      super(`incomplete ${copyProjectId}`);
    }
  },
}));
vi.mock('../services/firestore', () => ({
  listProjects: (...a: unknown[]) => listProjects(...a),
  deleteProject: (...a: unknown[]) => deleteProject(...a),
  copyProject: (...a: unknown[]) => copyProject(...a),
  finalizeProjectCopy: (...a: unknown[]) => finalizeProjectCopy(...a),
  markProjectCopyFailed: (...a: unknown[]) => markProjectCopyFailed(...a),
  ProjectCopyIncompleteError,
}));

const clearAllProjectFiles = vi.fn();
const copyAllProjectFiles = vi.fn();
vi.mock('../services/s3', () => ({
  clearAllProjectFiles: (...a: unknown[]) => clearAllProjectFiles(...a),
  copyAllProjectFiles: (...a: unknown[]) => copyAllProjectFiles(...a),
}));

// Chrome around the page is covered elsewhere.
vi.mock('../MithrilHeader', () => ({ default: () => null }));
vi.mock('../RenameProjectModal', () => ({ default: () => null }));
// The copy dialog's own form is not under test: confirming copies with a fixed name.
vi.mock('../CopyProjectModal', () => ({
  default: ({ open, onConfirm }: { open: boolean; onConfirm: (name: string) => Promise<void> }) =>
    open ? (
      <button type="button" onClick={() => void onConfirm('Copied')}>
        confirm-copy
      </button>
    ) : null,
}));

import ProjectListPage from '../ProjectListPage';

const t = (key: TranslationKey) => translate(key, 'ko');
const ts = (seconds: number) => ({ toDate: () => new Date(seconds * 1000) });

const project = (o: Partial<ProjectMetadata>): ProjectMetadata =>
  ({
    name: o.id,
    projectType: 'text-to-video',
    currentStage: 3,
    ownerId: 'u1',
    createdAt: ts(1_700_000_000),
    updatedAt: ts(1_700_000_000),
    ...o,
  }) as ProjectMetadata;

const FIXTURES = [
  project({ id: 'p1', name: 'Novel One', projectType: 'text-to-video', currentStage: 3 }),
  project({ id: 'p2', name: 'Trailer Two', projectType: 'webnovel-trailer', currentStage: 0 as number }),
  project({ id: 'p3', name: 'Webtoon Three', projectType: 'webtoon-to-video', currentStage: 2 }),
];

/**
 * How the page is laid out. Only this object changes when the markup does. Browsing shows
 * a billboard and one row per type; the full list with its tools (filters, select, bulk
 * delete, view) is the search view, opened from the search icon. Per-project actions go
 * through that list.
 */
const nextFrame = () => act(() => new Promise<void>((resolve) => requestAnimationFrame(() => resolve())));

const ui = {
  /** The search view (opened from the search icon if needed): the full list with its tools. */
  library(query?: string) {
    const name = query ? interpolate(t('mithril_projects_results_for'), { query }) : t('mithril_projects_all');
    if (!screen.queryByRole('region', { name })) {
      fireEvent.click(screen.getByRole('button', { name: t('mithril_app_search_open') }));
    }
    return screen.getByRole('region', { name });
  },
  async loaded() {
    await screen.findAllByText('Novel One');
  },
  /** Opens a project the way a person does: by its name. */
  open(name: string) {
    fireEvent.click(within(ui.library()).getByRole('button', { name: new RegExp(`^${name}`) }));
  },
  newProject() {
    fireEvent.click(screen.getAllByRole('button', { name: /새 프로젝트|New Project/ })[0]);
  },
  tab(label: RegExp) {
    fireEvent.click(within(screen.getByRole('navigation', { name: t('mithril_projects_filter_type') })).getByRole('button', { name: label }));
  },
  view(mode: 'list' | 'grid') {
    fireEvent.click(within(ui.library()).getByRole('button', { name: t(mode === 'grid' ? 'mithril_projects_view_grid' : 'mithril_projects_view_list') }));
  },
  async openMenu(name: string) {
    const scope = ui.library();
    // Opening search focuses its field on the next frame; let that happen before the menu opens.
    await nextFrame();
    const trigger = within(scope).getByRole('button', { name: `${t('mithril_projects_actions')}: ${name}` });
    await act(async () => {
      fireEvent.keyDown(trigger, { key: 'Enter' });
    });
  },
  async action(name: string, item: 'copy' | 'delete') {
    await ui.openMenu(name);
    const label = t(item === 'copy' ? 'mithril_projects_action_copy' : 'mithril_projects_action_delete');
    fireEvent.click(await screen.findByRole('menuitem', { name: label }));
  },
  async confirmDelete() {
    const dialog = await screen.findByRole('alertdialog');
    fireEvent.click(within(dialog).getByRole('button', { name: t('mithril_projects_delete_confirm') }));
  },
  selectMode() {
    fireEvent.click(within(ui.library()).getByRole('button', { name: t('mithril_projects_select') }));
  },
  check(name: string) {
    fireEvent.click(ui.checkbox(name));
  },
  /** The selection actions replace the tools once their exit animation finishes. */
  async bulkDelete() {
    fireEvent.click(await within(ui.library()).findByRole('button', { name: t('mithril_projects_delete_selected') }));
  },
  checkbox(name: string) {
    return within(ui.library()).getByRole('checkbox', { name: `${t('mithril_projects_select_item')}: ${name}` }) as HTMLInputElement;
  },
  isView(mode: 'list' | 'grid') {
    const label = t(mode === 'grid' ? 'mithril_projects_view_grid' : 'mithril_projects_view_list');
    return within(ui.library()).getByRole('button', { name: label }).getAttribute('aria-pressed') === 'true';
  },
  /** Anywhere on the page (billboard, rows or the list). */
  shown(name: string) {
    return screen.queryAllByText(name).length > 0;
  },
};

const renderPage = () =>
  render(
    <LanguageProvider>
      <ProjectListPage />
    </LanguageProvider>,
  );

beforeEach(() => {
  search = new URLSearchParams();
  uiMode = 'expert';
  localStorage.clear();
  listProjects.mockResolvedValue(FIXTURES);
  deleteProject.mockResolvedValue(undefined);
  clearAllProjectFiles.mockResolvedValue(undefined);
  copyAllProjectFiles.mockResolvedValue(undefined);
  copyProject.mockImplementation(async (_src: string, name: string) =>
    project({ id: 'p9', name, projectType: 'text-to-video', copyStatus: 'copying' }),
  );
  finalizeProjectCopy.mockImplementation(async (id: string) =>
    project({ id, name: 'Copied', projectType: 'text-to-video', copyStatus: 'ready' }),
  );
  markProjectCopyFailed.mockResolvedValue(undefined);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('ProjectListPage — loading and filters', () => {
  it('lists the projects of the signed-in user', async () => {
    renderPage();
    await ui.loaded();
    expect(listProjects).toHaveBeenCalledWith({ id: 'u1', role: 'user' });
    expect(within(ui.library()).getByText('Trailer Two')).toBeTruthy();
    expect(within(ui.library()).getByText('Webtoon Three')).toBeTruthy();
  });

  it('features the most recently edited project and offers to continue it', async () => {
    renderPage();
    await ui.loaded();
    fireEvent.click(screen.getByRole('button', { name: t('mithril_projects_hero_continue') }));
    expect(push).toHaveBeenCalledWith('/mithril?project=p1&stage=3');
  });

  it('search starts from all types, and closing it clears every filter', async () => {
    search = new URLSearchParams('category=webnovel-trailer');
    renderPage();
    await screen.findAllByText('Trailer Two');
    const list = ui.library();
    expect(replace).toHaveBeenLastCalledWith('/projects');
    expect(within(list).getByText('Novel One')).toBeTruthy();

    const types = within(list).getByRole('group', { name: t('mithril_projects_filter_type') });
    fireEvent.click(within(types).getByRole('button', { name: new RegExp(t('mithril_projects_category_trailer')) }));
    expect(replace).toHaveBeenLastCalledWith('/projects?category=webnovel-trailer');
    const progressGroup = () => within(ui.library()).getByRole('group', { name: t('mithril_projects_filter_progress') });
    fireEvent.click(within(progressGroup()).getByRole('button', { name: new RegExp(t('mithril_projects_progress_in_progress')) }));
    fireEvent.change(screen.getAllByRole('searchbox')[0], { target: { value: 'Two' } });

    fireEvent.click(screen.getByRole('button', { name: t('mithril_projects_search_close') }));
    expect(replace).toHaveBeenLastCalledWith('/projects');

    const again = ui.library();
    expect(within(again).getByText('Novel One')).toBeTruthy();
    expect(within(progressGroup()).getByRole('button', { name: new RegExp(t('mithril_projects_filter_all')) }).getAttribute('aria-pressed')).toBe('true');
    expect((screen.getAllByRole('searchbox')[0] as HTMLInputElement).value).toBe('');
  });

  it('row titles count every project of their type, beyond the cards mounted so far', async () => {
    const many = Array.from({ length: 30 }, (_, i) => project({ id: `n${i}`, name: `Novel ${i}`, projectType: 'text-to-video' }));
    listProjects.mockResolvedValue(many);
    renderPage();
    await screen.findAllByText('Novel 0');
    const row = screen.getByRole('region', { name: new RegExp(`^${t('mithril_projects_category_novel')}`) });
    expect(within(row).getByText('30')).toBeTruthy();
    // Cards mount in batches of 20 as the row scrolls.
    expect(within(row).getAllByRole('listitem')).toHaveLength(20);
  });

  it('features a finished video when there is one, with Play', async () => {
    listProjects.mockResolvedValue([...FIXTURES, project({ id: 'p4', name: 'Done Four', projectType: 'webnovel-trailer', finalVideoUrl: 'https://cdn/x.mp4' })]);
    renderPage();
    await ui.loaded();
    expect(screen.getByRole('heading', { name: 'Done Four', level: 2 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: t('mithril_projects_play') }));
    expect(push).toHaveBeenCalledWith('/mithril/export?projectId=p4');
  });

  it('closing search, or picking a section in the bar, goes back to browsing', async () => {
    renderPage();
    await ui.loaded();
    ui.library();
    fireEvent.click(screen.getByRole('button', { name: t('mithril_projects_search_close') }));
    expect(screen.queryByRole('region', { name: t('mithril_projects_all') })).toBeNull();
    expect(screen.getByRole('button', { name: t('mithril_projects_hero_continue') })).toBeTruthy();

    ui.library();
    ui.tab(new RegExp(t('mithril_projects_category_novel')));
    expect(replace).toHaveBeenLastCalledWith('/projects?category=novel-to-video');
    expect(screen.queryByRole('region', { name: t('mithril_projects_all') })).toBeNull();
  });

  it('starts on the category in ?category= and ignores an unknown one', async () => {
    search = new URLSearchParams('category=webnovel-trailer');
    renderPage();
    await screen.findAllByText('Trailer Two');
    expect(ui.shown('Novel One')).toBe(false);
    cleanup();

    search = new URLSearchParams('category=nope');
    renderPage();
    await ui.loaded();
    expect(ui.shown('Trailer Two')).toBe(true);
  });

  it('writes the chosen type tab to the URL with router.replace', async () => {
    renderPage();
    await ui.loaded();
    ui.tab(new RegExp(t('mithril_projects_category_novel')));
    expect(replace).toHaveBeenLastCalledWith('/projects?category=novel-to-video');
    // Filtered-out cards leave with a short exit animation.
    await waitFor(() => expect(ui.shown('Trailer Two')).toBe(false));
    ui.tab(new RegExp(t('mithril_projects_nav_home')));
    expect(replace).toHaveBeenLastCalledWith('/projects');
  });

  it('shows an error with retry when loading fails, instead of an empty list', async () => {
    listProjects.mockRejectedValueOnce(new Error('offline'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    const alert = await screen.findByRole('alert');
    expect(within(alert).getByText(t('mithril_projects_error_title'))).toBeTruthy();
    fireEvent.click(within(alert).getByRole('button', { name: t('mithril_projects_retry') }));
    await ui.loaded();
    expect(listProjects).toHaveBeenCalledTimes(2);
  });
});

describe('ProjectListPage — view mode', () => {
  it('restores and saves the view under mithril_projects_view_mode', async () => {
    localStorage.setItem('mithril_projects_view_mode', 'grid');
    renderPage();
    await ui.loaded();
    expect(ui.isView('grid')).toBe(true);
    ui.view('list');
    expect(localStorage.getItem('mithril_projects_view_mode')).toBe('list');
  });
});

describe('ProjectListPage — navigation', () => {
  it('expert mode opens the stepper at the saved stage, after setting the current project', async () => {
    renderPage();
    await ui.loaded();
    ui.open('Novel One');
    expect(setCurrentProject).toHaveBeenCalledWith(FIXTURES[0]);
    expect(push).toHaveBeenCalledWith('/mithril?project=p1&stage=3');
    expect(setCurrentProject.mock.invocationCallOrder[0]).toBeLessThan(push.mock.invocationCallOrder[0]);
  });

  it('falls back to stage 1 when the project has no stage yet', async () => {
    renderPage();
    await ui.loaded();
    ui.open('Trailer Two');
    expect(push).toHaveBeenCalledWith('/mithril?project=p2&stage=1');
  });

  it('simple mode opens the guided studio route', async () => {
    uiMode = 'simple';
    renderPage();
    await ui.loaded();
    ui.open('Novel One');
    expect(push).toHaveBeenCalledWith('/mithril/studio?project=p1');
  });

  it('New Project goes to the source picker, or straight to the selected category', async () => {
    renderPage();
    await ui.loaded();
    ui.newProject();
    expect(push).toHaveBeenLastCalledWith('/mithril/video');
    cleanup();

    search = new URLSearchParams('category=webnovel-trailer');
    renderPage();
    await screen.findAllByText('Trailer Two');
    ui.newProject();
    expect(push).toHaveBeenLastCalledWith('/mithril/new-project?category=webnovel-trailer');
  });
});

// Project deletion is unavailable for now (owner decision D-4, src/lib/projectDeletion.ts): the Sandbox rules refuse
// a client delete of a project document, so nothing may be removed first.
describe('ProjectListPage — delete is unavailable', () => {
  it('shows Delete as paused in the menu, opens no dialog and removes nothing', async () => {
    renderPage();
    await ui.loaded();
    await ui.openMenu('Novel One');
    const paused = await screen.findByRole('menuitem', { name: t('mithril_projects_delete_unavailable_short') });
    expect(paused.getAttribute('aria-disabled')).toBe('true');
    expect(screen.queryByRole('menuitem', { name: t('mithril_projects_action_delete') })).toBeNull();
    fireEvent.click(paused);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
    expect(ui.shown('Novel One')).toBe(true);
  });

  it('shows Delete as paused in the grid view too', async () => {
    renderPage();
    await ui.loaded();
    ui.view('grid');
    await waitFor(() => expect(ui.isView('grid')).toBe(true));
    await ui.openMenu('Novel One');
    const paused = await screen.findByRole('menuitem', { name: t('mithril_projects_delete_unavailable_short') });
    expect(paused.getAttribute('aria-disabled')).toBe('true');
    expect(screen.queryByRole('menuitem', { name: t('mithril_projects_action_delete') })).toBeNull();
  });

  it('shows the bulk Delete as paused and disabled, with the reason', async () => {
    renderPage();
    await ui.loaded();
    ui.selectMode();
    ui.check('Novel One');
    const bulk = await within(ui.library()).findByRole('button', { name: t('mithril_projects_delete_unavailable_short') });
    expect((bulk as HTMLButtonElement).disabled).toBe(true);
    expect(bulk.getAttribute('title')).toBe(t('mithril_projects_delete_unavailable'));
    expect(within(ui.library()).queryByRole('button', { name: t('mithril_projects_delete_selected') })).toBeNull();
    fireEvent.click(bulk);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
  });
});

describe('ProjectListPage — copy', () => {
  const source = () => FIXTURES[0];

  it('copies the documents, then the files, then finishes the copy, and lists it first', async () => {
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await screen.findAllByText('Copied');
    expect(copyProject).toHaveBeenCalledWith('p1', 'Copied', { id: 'u1', role: 'user' });
    expect(copyAllProjectFiles).toHaveBeenCalledWith('p1', 'p9');
    expect(finalizeProjectCopy).toHaveBeenCalledWith('p9', source(), { id: 'u1', role: 'user' });
    expect(copyProject.mock.invocationCallOrder[0]).toBeLessThan(copyAllProjectFiles.mock.invocationCallOrder[0]);
    expect(copyAllProjectFiles.mock.invocationCallOrder[0]).toBeLessThan(finalizeProjectCopy.mock.invocationCallOrder[0]);
    expect(markProjectCopyFailed).not.toHaveBeenCalled();
    expect(toast).toHaveBeenCalledWith(expect.objectContaining({ variant: 'success' }));
  });

  it('keeps a copy whose files failed: marks it failed, hides it, deletes nothing and says so', async () => {
    const s3Error = new Error('s3');
    copyAllProjectFiles.mockRejectedValueOnce(s3Error);
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await waitFor(() => expect(markProjectCopyFailed).toHaveBeenCalledWith('p9', s3Error));
    expect(finalizeProjectCopy).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(
        expect.objectContaining({ variant: 'destructive', description: t('mithril_projects_toast_copy_incomplete_body') }),
      ),
    );
    expect(ui.shown('Copied')).toBe(false);
  });

  it('keeps a copy that could not be finished the same way', async () => {
    const finishError = new Error('finish');
    finalizeProjectCopy.mockRejectedValueOnce(finishError);
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await waitFor(() => expect(markProjectCopyFailed).toHaveBeenCalledWith('p9', finishError));
    expect(deleteProject).not.toHaveBeenCalled();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: t('mithril_projects_toast_copy_incomplete_body') })),
    );
    expect(ui.shown('Copied')).toBe(false);
  });

  it('still reports the kept copy when marking it failed fails too', async () => {
    copyAllProjectFiles.mockRejectedValueOnce(new Error('s3'));
    markProjectCopyFailed.mockRejectedValueOnce(new Error('offline'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: t('mithril_projects_toast_copy_incomplete_body') })),
    );
    expect(deleteProject).not.toHaveBeenCalled();
  });

  it('reports an incomplete copy when the document copy failed after the copy was created', async () => {
    copyProject.mockRejectedValueOnce(new ProjectCopyIncompleteError('p9'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: t('mithril_projects_toast_copy_incomplete_body') })),
    );
    expect(copyAllProjectFiles).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
  });

  it('says the copy failed (nothing kept) when no copy was created', async () => {
    copyProject.mockRejectedValueOnce(new Error('Project not found'));
    vi.spyOn(console, 'error').mockImplementation(() => {});
    renderPage();
    await ui.loaded();
    await ui.action('Novel One', 'copy');
    fireEvent.click(screen.getByRole('button', { name: 'confirm-copy' }));
    await waitFor(() =>
      expect(toast).toHaveBeenCalledWith(expect.objectContaining({ description: t('mithril_projects_toast_copy_failed_body') })),
    );
    expect(markProjectCopyFailed).not.toHaveBeenCalled();
  });
});

describe('ProjectListPage — display-only filters', () => {
  it('filters by name from the search box and from ?q=', async () => {
    search = new URLSearchParams('q=trail');
    renderPage();
    await screen.findAllByText('Trailer Two');
    // Searching replaces the billboard and rows with the results.
    expect(within(ui.library('trail')).getByText('Trailer Two')).toBeTruthy();
    await waitFor(() => expect(ui.shown('Novel One')).toBe(false));

    fireEvent.change(screen.getAllByRole('searchbox')[0], { target: { value: 'webtoon' } });
    await screen.findAllByText('Webtoon Three');
    await waitFor(() => expect(ui.shown('Trailer Two')).toBe(false));
    expect(listProjects).toHaveBeenCalledTimes(1);
  });

  it('shows completed projects (with a final video) under Completed, with a Watch action', async () => {
    listProjects.mockResolvedValue([...FIXTURES, project({ id: 'p4', name: 'Done Four', projectType: 'webnovel-trailer', finalVideoUrl: 'https://cdn/x.mp4' })]);
    renderPage();
    await ui.loaded();
    fireEvent.click(
      within(within(ui.library()).getByRole('group', { name: t('mithril_projects_filter_progress') })).getByRole('button', {
        name: new RegExp(t('mithril_projects_progress_completed')),
      }),
    );
    await waitFor(() => expect(within(ui.library()).queryByText('Novel One')).toBeNull());
    expect(within(ui.library()).getByText('Done Four')).toBeTruthy();

    await ui.openMenu('Done Four');
    fireEvent.click(await screen.findByRole('menuitem', { name: t('mithril_projects_action_watch') }));
    expect(push).toHaveBeenCalledWith('/mithril/export?projectId=p4');
  });

  it('offers Watch only for projects with a final video', async () => {
    renderPage();
    await ui.loaded();
    await ui.openMenu('Novel One');
    await screen.findByRole('menuitem', { name: t('mithril_projects_action_copy') });
    expect(screen.queryByRole('menuitem', { name: t('mithril_projects_action_watch') })).toBeNull();
  });
});
