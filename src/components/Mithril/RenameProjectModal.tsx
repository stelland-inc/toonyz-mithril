"use client";

import { useState, useEffect } from 'react';
import { Settings2 } from 'lucide-react';
import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, Field, Input } from '@/ui';
import {
  updateProject,
  setProjectSeries,
  getIdConverter,
  ProjectMetadata,
} from './services/firestore';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { isRc3ProjectType, isTextToVideoType } from './config/projectTypes';
import ContinuitySection, { type ContinuityValue } from './ContinuitySection';
import OutputLanguageField from './OutputLanguageField';
import VideoStoryboardField from './VideoStoryboardField';
import { hasRc3Storyboard } from './services/firestore/rc3Runs';
import { projectOutputLanguage, type OutputLanguage } from '@/lib/rc3/outputLanguage';

function seriesValueOf(project: ProjectMetadata | null): ContinuityValue {
  return {
    seriesId: project?.seriesId ?? undefined,
    predecessorId: project?.predecessorId ?? undefined,
    continuity: project?.continuity ?? undefined,
  };
}

function sameSeriesValue(a: ContinuityValue, b: ContinuityValue): boolean {
  return (
    a.seriesId === b.seriesId &&
    a.predecessorId === b.predecessorId &&
    a.continuity === b.continuity
  );
}

interface RenameProjectModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  project: ProjectMetadata | null;
  onProjectRenamed: (project: ProjectMetadata) => void;
}

export default function RenameProjectModal({
  open,
  onOpenChange,
  project,
  onProjectRenamed,
}: RenameProjectModalProps) {
  const { user } = useMithrilAuth();
  const { t } = useLanguage();
  const [name, setName] = useState('');
  const [seriesValue, setSeriesValue] = useState<ContinuityValue>({});
  const [confirmingSeriesChange, setConfirmingSeriesChange] = useState(false);
  // Null until the control is touched, so saving a new name never stores a language nobody chose (#1122).
  const [outputLanguage, setOutputLanguage] = useState<OutputLanguage | null>(null);
  // Null until touched, like the language.
  const [videoStoryboard, setVideoStoryboard] = useState<boolean | null>(null);
  const [confirmingVideoStoryboard, setConfirmingVideoStoryboard] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (project) {
      setName(project.name);
      setSeriesValue(seriesValueOf(project));
      setConfirmingSeriesChange(false);
      setOutputLanguage(null);
      setVideoStoryboard(null);
      setConfirmingVideoStoryboard(false);
    }
  }, [project]);

  const showSeries = Boolean(project && isTextToVideoType(project.projectType));
  const showLanguage = Boolean(project && isRc3ProjectType(project.projectType));

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    if (!name.trim()) {
      setError(t('mithril_projects_name_required'));
      return;
    }

    if (!project || !user) {
      return;
    }

    const trimmedName = name.trim();
    const nameChanged = trimmedName !== project.name;
    const originalSeries = seriesValueOf(project);
    const seriesChanged = showSeries && !sameSeriesValue(seriesValue, originalSeries);

    const languageChanged = showLanguage && outputLanguage !== null && outputLanguage !== project.outputLanguage;
    const videoStoryboardChanged =
      showLanguage && videoStoryboard !== null && videoStoryboard !== (project.videoStoryboard === true);
    const updates = {
      ...(videoStoryboardChanged ? { videoStoryboard } : {}),
      ...(nameChanged ? { name: trimmedName } : {}),
      ...(languageChanged ? { outputLanguage } : {}),
    };

    if (!nameChanged && !seriesChanged && !languageChanged && !videoStoryboardChanged) {
      handleClose();
      return;
    }

    try {
      setLoading(true);
      setError(null);
      const userContext = { id: user.id, role: user.role };

      // A different series after the glossary is built: the existing conversion stays as is,
      // so ask first. Only a changed or cleared series counts, not a predecessor edit.
      if (seriesChanged && !confirmingSeriesChange && seriesValue.seriesId !== originalSeries.seriesId) {
        if (await getIdConverter(project.id)) {
          setConfirmingSeriesChange(true);
          return;
        }
      }

      // Turning it on hides the normal steps' work, so ask first when there is some (#1186 D20).
      if (videoStoryboardChanged && videoStoryboard && !confirmingVideoStoryboard) {
        if (project.finalVideoUrl || (await hasRc3Storyboard(project.id))) {
          setConfirmingVideoStoryboard(true);
          return;
        }
      }

      if (nameChanged || languageChanged || videoStoryboardChanged) {
        await updateProject(project.id, updates, userContext);
      }
      if (seriesChanged) {
        await setProjectSeries(
          project.id,
          {
            seriesId: seriesValue.seriesId ?? null,
            predecessorId: seriesValue.predecessorId ?? null,
            continuity: seriesValue.continuity ?? null,
          },
          userContext
        );
      }

      onProjectRenamed({
        ...project,
        name: trimmedName,
        ...(languageChanged ? { outputLanguage } : {}),
        ...(videoStoryboardChanged ? { videoStoryboard } : {}),
        ...(seriesChanged
          ? {
              seriesId: seriesValue.seriesId,
              predecessorId: seriesValue.predecessorId,
              continuity: seriesValue.continuity,
            }
          : {}),
      });
    } catch (err) {
      console.error('Failed to update project:', err);
      setError(seriesChanged ? t('series_save_failed') : t('mithril_projects_update_failed'));
    } finally {
      setLoading(false);
    }
  }

  function handleClose() {
    if (!loading) {
      setName(project?.name || '');
      setSeriesValue(seriesValueOf(project));
      setConfirmingSeriesChange(false);
      setOutputLanguage(null);
      setVideoStoryboard(null);
      setConfirmingVideoStoryboard(false);
      setError(null);
      onOpenChange(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent size="sm" closeLabel={loading ? undefined : t('mithril_projects_close')} className="font-ui">
        <span aria-hidden className="mb-5 flex size-12 items-center justify-center rounded-2xl bg-brand-soft text-brand-strong [&_svg]:size-[22px]">
          <Settings2 />
        </span>
        <DialogTitle>{t('mithril_projects_settings_title')}</DialogTitle>
        <DialogDescription>{t('mithril_projects_settings_body')}</DialogDescription>

        <form onSubmit={handleSubmit} className="mt-6">
          <div className="grid gap-5">
            <Field label={t('mithril_projects_settings_name')} error={error ?? undefined}>
              <Input
                placeholder={t('mithril_projects_settings_placeholder')}
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={loading}
                autoFocus
              />
            </Field>

            {showSeries && project && user && (
              <ContinuitySection
                value={seriesValue}
                onChange={(patch) => {
                  setConfirmingSeriesChange(false);
                  setSeriesValue((prev) => ({ ...prev, ...patch }));
                }}
                projectType={project.projectType}
                mode="settings"
                currentProjectId={project.id}
                user={{ id: user.id, role: user.role }}
                disabled={loading}
              />
            )}

            {showLanguage && (
              <OutputLanguageField
                value={outputLanguage ?? projectOutputLanguage(project)}
                onChange={setOutputLanguage}
                disabled={loading}
              />
            )}

            {showLanguage && (
              <VideoStoryboardField
                checked={videoStoryboard ?? project?.videoStoryboard === true}
                onChange={(checked) => {
                  setConfirmingVideoStoryboard(false);
                  setVideoStoryboard(checked);
                }}
                disabled={loading}
              />
            )}

            {confirmingVideoStoryboard && (
              <p role="alert" className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft">
                {t('mithril_project_video_storyboard_confirm')}
              </p>
            )}

            {confirmingSeriesChange && (
              <p role="alert" className="rounded-xl border border-status-draft/30 bg-status-draft/10 px-3.5 py-2.5 text-small text-status-draft">
                {t('series_change_confirm')}
              </p>
            )}
          </div>

          <div className="mt-7 flex flex-col-reverse gap-2.5 sm:flex-row sm:justify-end">
            <Button type="button" variant="secondary" onClick={handleClose} disabled={loading}>
              {t('mithril_projects_cancel')}
            </Button>
            <Button type="submit" loading={loading} disabled={loading || !name.trim()}>
              {loading
                ? t('mithril_projects_saving')
                : confirmingSeriesChange || confirmingVideoStoryboard
                  ? t('series_change_confirm_ok')
                  : t('mithril_projects_save')}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
