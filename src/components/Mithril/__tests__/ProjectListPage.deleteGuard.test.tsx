// @vitest-environment jsdom
/**
 * D-4 (src/lib/projectDeletion.ts): the delete handlers themselves refuse, not only the disabled buttons. The view is
 * replaced by a stub that hands back the page's model, so the handlers are called directly, the way an unexpected UI
 * path would call them.
 */
import React from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { LanguageProvider } from '@/contexts/LanguageContext';
import { translate, type TranslationKey } from '@/lib/i18n';
import type { ProjectMetadata } from '../services/firestore';
import type { ProjectsViewModel } from '@/features/projects/ProjectsView';

vi.hoisted(() => {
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

vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn(), replace: vi.fn(), back: vi.fn(), prefetch: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
  usePathname: () => '/projects',
}));
vi.mock('@/contexts/ProjectContext', () => ({ useProject: () => ({ setCurrentProject: vi.fn(), currentProject: null }) }));
const user = { id: 'u1', role: 'admin', email: 'a@b.c', displayName: 'Ada' };
vi.mock('../auth/MithrilAuthContext', () => ({
  useMithrilAuth: () => ({ user, isAuthenticated: true, isAdmin: true, isLoading: false, logout: vi.fn() }),
}));
vi.mock('../hooks/useUiMode', () => ({ useUiMode: () => ({ uiMode: 'expert', setUiMode: vi.fn(), hydrated: true }) }));
const toast = vi.fn();
vi.mock('@/hooks/use-toast', () => ({ useToast: () => ({ toast }) }));

const listProjects = vi.fn();
const deleteProject = vi.fn();
vi.mock('../services/firestore', () => ({
  listProjects: (...a: unknown[]) => listProjects(...a),
  deleteProject: (...a: unknown[]) => deleteProject(...a),
  copyProject: vi.fn(),
  finalizeProjectCopy: vi.fn(),
  markProjectCopyFailed: vi.fn(),
  ProjectCopyIncompleteError: class extends Error {},
}));
const clearAllProjectFiles = vi.fn();
vi.mock('../services/s3', () => ({
  clearAllProjectFiles: (...a: unknown[]) => clearAllProjectFiles(...a),
  copyAllProjectFiles: vi.fn(),
}));
vi.mock('../RenameProjectModal', () => ({ default: () => null }));
vi.mock('../CopyProjectModal', () => ({ default: () => null }));

let captured: { model: ProjectsViewModel } | null = null;
vi.mock('@/features/projects/ProjectsView', () => ({
  ProjectsView: (props: { model: ProjectsViewModel; dialogs: React.ReactNode }) => {
    captured = { model: props.model };
    return <div>{props.dialogs}</div>;
  },
}));

import ProjectListPage from '../ProjectListPage';

const t = (key: TranslationKey) => translate(key, 'ko');
const project = (id: string): ProjectMetadata =>
  ({ id, name: id, projectType: 'text-to-video', currentStage: 1, ownerId: 'u1' }) as ProjectMetadata;

beforeEach(() => {
  captured = null;
  listProjects.mockResolvedValue([project('p1'), project('p2')]);
  render(
    <LanguageProvider>
      <ProjectListPage />
    </LanguageProvider>,
  );
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const model = () => captured!.model;
const loaded = () => waitFor(() => expect(model().projects).toHaveLength(2));
const unavailableNotice = expect.objectContaining({
  title: t('mithril_projects_delete_unavailable_title'),
  description: t('mithril_projects_delete_unavailable'),
});

describe('ProjectListPage — delete handlers refuse when called directly', () => {
  it('marks every item and the bulk action as unavailable', async () => {
    await loaded();
    expect(model().deleteUnavailable).toBe(true);
    expect(model().itemProps(model().projects[0]).deleteUnavailable).toBe(true);
  });

  it("an item's delete explains, opens no confirmation and removes nothing", async () => {
    await loaded();
    act(() => model().itemProps(model().projects[0]).onDelete());
    expect(toast).toHaveBeenCalledWith(unavailableNotice);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
  });

  it('the bulk delete, with projects selected, explains and removes nothing', async () => {
    await loaded();
    act(() => model().onToggleSelectMode());
    act(() => model().itemProps(model().projects[0]).onToggleSelect());
    act(() => model().itemProps(model().projects[1]).onToggleSelect());
    await waitFor(() => expect(model().selectedCount).toBe(2));
    act(() => model().onDeleteSelected());
    expect(toast).toHaveBeenCalledWith(unavailableNotice);
    expect(screen.queryByRole('alertdialog')).toBeNull();
    expect(clearAllProjectFiles).not.toHaveBeenCalled();
    expect(deleteProject).not.toHaveBeenCalled();
    expect(model().projects).toHaveLength(2);
  });
});
