"use client";

import { useEffect, useState } from 'react';
import { useLanguage } from '@/contexts/LanguageContext';
import { useProject } from '@/contexts/ProjectContext';
import { getSeries } from '../services/firestore';

/**
 * Read-only series line for stages that used to take a free-text series ID
 * (#986). The series is chosen at creation or in Project Settings, never here.
 */
export function ProjectSeriesNote({ className }: { className?: string }) {
  const { t } = useLanguage();
  const { currentProject } = useProject();
  const seriesId = currentProject?.seriesId;
  const [name, setName] = useState<string | null>(null);

  useEffect(() => {
    setName(null);
    if (!seriesId) return;
    let cancelled = false;
    getSeries(seriesId)
      .then((series) => {
        if (!cancelled) setName(series?.name ?? null);
      })
      .catch((err) => console.error('[ProjectSeriesNote] getSeries failed:', err));
    return () => {
      cancelled = true;
    };
  }, [seriesId]);

  return (
    <p className={className ?? 'text-xs text-gray-500 dark:text-gray-400'}>
      <span className="font-medium">{t('series_note_label')}:</span>{' '}
      <span data-testid="project-series-name">
        {seriesId ? (name ?? seriesId) : t('series_note_none')}
      </span>
      {' · '}
      {t('series_note_change')}
    </p>
  );
}
