"use client";

import { useEffect, useState, ReactNode } from 'react';
import { useRouter } from 'next/navigation';
import { useProject } from '@/contexts/ProjectContext';
import { getProject } from './services/firestore';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { FolderKanban, TriangleAlert } from 'lucide-react';
import { useLanguage } from '@/contexts/LanguageContext';
import type { TranslationKey } from '@/lib/i18n';
import { Button, Spinner } from '@/ui';

interface MithrilProjectLoaderProps {
  projectId?: string;
  children: ReactNode;
}

export default function MithrilProjectLoader({
  projectId,
  children,
}: MithrilProjectLoaderProps) {
  const router = useRouter();
  const { user } = useMithrilAuth();
  const { currentProject, setCurrentProject } = useProject();
  const { t } = useLanguage();
  const [loading, setLoading] = useState(true);
  // A translation key, so the message follows the language switch.
  const [error, setError] = useState<TranslationKey | null>(null);

  useEffect(() => {
    async function loadProject() {
      // No projectId provided - redirect to projects page
      if (!projectId) {
        router.replace('/projects');
        return;
      }

      // Wait for user to be available
      if (!user) {
        return;
      }

      // Project already loaded in context
      if (currentProject?.id === projectId) {
        setLoading(false);
        return;
      }

      try {
        setLoading(true);
        setError(null);

        const project = await getProject(projectId, { id: user.id, role: user.role });

        if (!project) {
          setError('mithril_studio_project_not_found');
          return;
        }

        setCurrentProject(project);
      } catch (err) {
        console.error('Failed to load project:', err);
        setError('mithril_studio_project_load_failed');
      } finally {
        setLoading(false);
      }
    }

    loadProject();
  }, [projectId, currentProject?.id, setCurrentProject, router, user]);

  if (loading) {
    return (
      <div className="flex min-h-[100svh] items-center justify-center bg-canvas bg-[radial-gradient(50%_40%_at_50%_40%,rgb(var(--m-brand)/0.1),transparent)] font-ui">
        <div role="status" className="flex flex-col items-center gap-4">
          <span className="flex size-14 items-center justify-center rounded-2xl border border-line bg-surface text-brand-strong shadow-card">
            <Spinner className="size-6" />
          </span>
          <p className="text-small text-ink-muted">{t('mithril_studio_loading_project')}</p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div className="flex min-h-[100svh] items-center justify-center bg-canvas px-6 font-ui">
        <div role="alert" className="flex max-w-sm flex-col items-center gap-4 text-center">
          <span aria-hidden className="flex size-12 items-center justify-center rounded-2xl bg-status-failed/10 text-status-failed">
            <TriangleAlert className="size-6" />
          </span>
          <p className="text-title-md font-semibold text-ink">{t(error)}</p>
          <Button variant="secondary" onClick={() => router.push('/projects')}>
            <FolderKanban />
            {t('mithril_studio_go_to_projects')}
          </Button>
        </div>
      </div>
    );
  }

  if (!currentProject) {
    return null;
  }

  return <>{children}</>;
}