// @vitest-environment jsdom
/**
 * What the studio header does, independent of its look: the projects menu loads the list
 * only when opened and links to /projects (and per category), the Expert switch stores the
 * mode and posts { uiMode }, sign out calls logout(), the project name opens Project
 * settings, Admin is for admins only, and the tab title follows the project.
 * The `ui` object is the one place that knows the markup.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';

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

let pathname = '/mithril';
vi.mock('next/navigation', () => ({
  usePathname: () => pathname,
  useSearchParams: () => new URLSearchParams(),
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
}));

const logout = vi.fn();
let isAdmin = false;
const user = { id: 'u1', role: 'user', email: 'ada@example.com', displayName: 'Ada' };
const auth = () => ({ user, isAuthenticated: true, isAdmin, isLoading: false, logout });
vi.mock('@/components/Mithril/auth', () => ({ useMithrilAuth: () => auth() }));
vi.mock('@/components/Mithril/auth/MithrilAuthContext', () => ({ useMithrilAuth: () => auth() }));

let currentProject: { id: string; name: string } | null = { id: 'p1', name: 'Ep 1' };
const setCurrentProject = vi.fn();
vi.mock('@/contexts/ProjectContext', () => ({
  useProject: () => ({ currentProject, setCurrentProject }),
}));

const setUiMode = vi.fn();
vi.mock('@/components/Mithril/hooks/useUiMode', () => ({
  useUiMode: () => ({ uiMode: 'simple', setUiMode, hydrated: true }),
}));

const listProjects = vi.fn();
vi.mock('@/components/Mithril/services/firestore', () => ({
  listProjects: (...a: unknown[]) => listProjects(...a),
}));

vi.mock('@/components/Mithril/RenameProjectModal', () => ({
  default: ({ open }: { open: boolean }) => (open ? <div data-testid="project-settings" /> : null),
}));

import MithrilHeader from '../MithrilHeader';

const t = (key: TranslationKey) => translate(key, 'ko');

const ui = {
  async openProjectsMenu() {
    const trigger = screen.getByRole('button', { name: t('mithril_header_projects_menu') });
    await act(async () => {
      fireEvent.keyDown(trigger, { key: 'Enter' });
    });
  },
  expertSwitch() {
    return screen.getByRole('switch', { name: t('mithril_app_expert_mode') });
  },
  async signOut() {
    const trigger = screen.getByRole('button', { name: t('mithril_home_account_menu') });
    await act(async () => {
      fireEvent.keyDown(trigger, { key: 'Enter' });
    });
    fireEvent.click(await screen.findByRole('menuitem', { name: t('logout') }));
  },
  projectName() {
    return screen.queryByRole('button', { name: new RegExp(t('mithril_header_rename')) });
  },
  adminLink() {
    return screen.queryByRole('link', { name: t('mithril_app_nav_admin') });
  },
};

const renderHeader = () =>
  render(
    <LanguageProvider>
      <MithrilHeader />
    </LanguageProvider>,
  );

const fetchMock = vi.fn();
beforeEach(() => {
  pathname = '/mithril';
  isAdmin = false;
  currentProject = { id: 'p1', name: 'Ep 1' };
  listProjects.mockResolvedValue([
    { id: 'a', name: 'A', projectType: 'webnovel-trailer' },
    { id: 'b', name: 'B', projectType: 'text-to-video' },
  ]);
  fetchMock.mockResolvedValue({ ok: true });
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

describe('MithrilHeader', () => {
  it('loads projects only when the projects menu opens, and links to them', async () => {
    renderHeader();
    expect(listProjects).not.toHaveBeenCalled();
    await ui.openProjectsMenu();
    await waitFor(() => expect(listProjects).toHaveBeenCalledWith({ id: 'u1', role: 'user' }));
    await waitFor(() => {
      const hrefs = Array.from(document.querySelectorAll('[role="menu"] a')).map((a) => a.getAttribute('href'));
      expect(hrefs).toEqual(['/projects', '/projects?category=webnovel-trailer', '/projects?category=novel-to-video']);
    });
  });

  it('Expert switch stores the mode and posts it to the preferences', async () => {
    renderHeader();
    const sw = ui.expertSwitch();
    expect(sw.getAttribute('aria-checked')).toBe('false');
    fireEvent.click(sw);
    expect(setUiMode).toHaveBeenCalledWith('expert');
    expect(fetchMock).toHaveBeenCalledWith(
      '/api/mithril/user/preferences',
      expect.objectContaining({ method: 'POST', body: JSON.stringify({ uiMode: 'expert' }) }),
    );
  });

  it('signs out through logout()', async () => {
    renderHeader();
    await ui.signOut();
    expect(logout).toHaveBeenCalledTimes(1);
  });

  it('shows the project name on studio pages and opens Project settings from it', () => {
    renderHeader();
    const name = ui.projectName();
    expect(name).toBeTruthy();
    fireEvent.click(name!);
    expect(screen.getByTestId('project-settings')).toBeTruthy();
    cleanup();

    pathname = '/projects';
    renderHeader();
    expect(ui.projectName()).toBeNull();
  });

  it('shows Admin only to admins', () => {
    renderHeader();
    expect(ui.adminLink()).toBeNull();
    cleanup();
    isAdmin = true;
    renderHeader();
    expect(ui.adminLink()?.getAttribute('href')).toBe('/mithril/admin');
  });

  it('titles the tab after the project on studio pages', () => {
    renderHeader();
    expect(document.title).toBe('Ep 1 | Mithril');
    cleanup();
    currentProject = null;
    renderHeader();
    expect(document.title).toBe('Mithril');
  });
});
