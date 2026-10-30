"use client";

import { useState, useEffect } from 'react';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from '@/components/shadcnUI/Dialog';
import { Button } from '@/components/shadcnUI/Button';
import { Input } from '@/components/shadcnUI/Input';
import { Label } from '@/components/shadcnUI/Label';
import {
  updateProject,
  setProjectSeries,
  getIdConverter,
  ProjectMetadata,
} from './services/firestore';
import { useMithrilAuth } from './auth/MithrilAuthContext';
import { useLanguage } from '@/contexts/LanguageContext';
import { isTextToVideoType } from './config/projectTypes';
import ContinuitySection, { type ContinuityValue } from './ContinuitySection';
import { Loader2 } from 'lucide-react';

function seriesValueOf(project: ProjectMetadata | null): ContinuityValue {
  return {
    seriesId: project?.seriesId ?? undefined,
    episodeNumber: project?.episodeNumber ?? undefined,
    predecessorId: project?.predecessorId ?? undefined,
    continuity: project?.continuity ?? undefined,
  };
}

function sameSeriesValue(a: ContinuityValue, b: ContinuityValue): boolean {
  return (
    a.seriesId === b.seriesId &&
    a.episodeNumber === b.episodeNumber &&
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
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (project) {
      setName(project.name);
      setSeriesValue(seriesValueOf(project));
      setConfirmingSeriesChange(false);
    }
  }, [project]);

  const showSeries = Boolean(project && isTextToVideoType(project.projectType));

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();

    if (!name.trim()) {
      setError('Project name is required');
      return;
    }

    if (!project || !user) {
      return;
    }

    const trimmedName = name.trim();
    const nameChanged = trimmedName !== project.name;
    const originalSeries = seriesValueOf(project);
    const seriesChanged = showSeries && !sameSeriesValue(seriesValue, originalSeries);

    if (!nameChanged && !seriesChanged) {
      handleClose();
      return;
    }

    try {
      setLoading(true);
      setError(null);
      const userContext = { id: user.id, role: user.role };

      // A different series after the glossary is built: the existing conversion stays as is,
      // so ask first. Only a changed or cleared series counts, not an episode-number edit.
      if (seriesChanged && !confirmingSeriesChange && seriesValue.seriesId !== originalSeries.seriesId) {
        if (await getIdConverter(project.id)) {
          setConfirmingSeriesChange(true);
          return;
        }
      }

      if (nameChanged) {
        await updateProject(project.id, { name: trimmedName }, userContext);
      }
      if (seriesChanged) {
        await setProjectSeries(
          project.id,
          {
            seriesId: seriesValue.seriesId ?? null,
            episodeNumber: seriesValue.episodeNumber ?? null,
            predecessorId: seriesValue.predecessorId ?? null,
            continuity: seriesValue.continuity ?? null,
          },
          userContext
        );
      }

      onProjectRenamed({
        ...project,
        name: trimmedName,
        ...(seriesChanged
          ? {
              seriesId: seriesValue.seriesId,
              episodeNumber: seriesValue.episodeNumber,
              predecessorId: seriesValue.predecessorId,
              continuity: seriesValue.continuity,
            }
          : {}),
      });
    } catch (err) {
      console.error('Failed to update project:', err);
      setError(seriesChanged ? t('series_save_failed') : 'Failed to update project. Please try again.');
    } finally {
      setLoading(false);
    }
  }

  function handleClose() {
    if (!loading) {
      setName(project?.name || '');
      setSeriesValue(seriesValueOf(project));
      setConfirmingSeriesChange(false);
      setError(null);
      onOpenChange(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={handleClose}>
      <DialogContent className="sm:max-w-md bg-black border-white/10">
        <DialogHeader>
          <DialogTitle>Project Settings</DialogTitle>
          <DialogDescription>Rename the project</DialogDescription>
        </DialogHeader>

        <form onSubmit={handleSubmit}>
          <div className="grid gap-4 py-4">
            <div className="grid gap-2">
              <Label htmlFor="rename-name">Project Name</Label>
              <Input
                id="rename-name"
                placeholder="e.g., My Story Chapter 1"
                value={name}
                onChange={(e) => setName(e.target.value)}
                disabled={loading}
                autoFocus
                className="bg-black border-white/15 text-white placeholder:text-white/40"
              />
              {error && (
                <p className="text-sm text-red-500">{error}</p>
              )}
            </div>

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

            {confirmingSeriesChange && (
              <p className="text-sm text-amber-400">{t('series_change_confirm')}</p>
            )}
          </div>

          <DialogFooter>
            <Button
              type="button"
              variant="outline"
              onClick={handleClose}
              disabled={loading}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={loading || !name.trim()}>
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 mr-2 animate-spin" />
                  Saving...
                </>
              ) : (
                confirmingSeriesChange ? t('series_change_confirm_ok') : 'Save'
              )}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}