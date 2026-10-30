"use client";

import { useEffect, useMemo, useState } from 'react';
import { Loader2, Plus } from 'lucide-react';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/shadcnUI/Select';
import { Input } from '@/components/shadcnUI/Input';
import { Label } from '@/components/shadcnUI/Label';
import { Button } from '@/components/shadcnUI/Button';
import {
  listSeries,
  upsertSeries,
  listProjectsBySeries,
  type SeriesDocument,
  type ProjectMetadata,
  type UserContext,
} from './services/firestore';

const NEW_SERIES_VALUE = '__new_series__';
const NO_PREDECESSOR_VALUE = '__none__';

export interface ContinuityValue {
  seriesId?: string;
  episodeNumber?: number;
  predecessorId?: string;
  continuity?: 'continues' | 'recap';
}

interface ContinuitySectionProps {
  value: ContinuityValue;
  onChange: (patch: Partial<ContinuityValue>) => void;
  /** Excluded from the predecessor picker (a project can't precede itself). */
  currentProjectId?: string;
  /** Siblings are filtered to projects this user can open (#986). */
  user: UserContext;
  disabled?: boolean;
}

function slugifySeriesName(name: string): string {
  return name
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '') || `series-${Date.now()}`;
}

/**
 * Series/episode/predecessor/continuity controls, shared by the project
 * creation modal and project settings (#561).
 */
export default function ContinuitySection({
  value,
  onChange,
  currentProjectId,
  user,
  disabled,
}: ContinuitySectionProps) {
  const [series, setSeries] = useState<SeriesDocument[]>([]);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [isCreatingSeries, setIsCreatingSeries] = useState(false);
  const [newSeriesName, setNewSeriesName] = useState('');
  const [newSeriesIpCode, setNewSeriesIpCode] = useState('');
  const [creatingSeries, setCreatingSeries] = useState(false);
  const [createSeriesError, setCreateSeriesError] = useState<string | null>(null);

  const [siblingProjects, setSiblingProjects] = useState<ProjectMetadata[]>([]);
  const [siblingsLoading, setSiblingsLoading] = useState(false);

  useEffect(() => {
    let cancelled = false;
    setSeriesLoading(true);
    void listSeries()
      .then((list) => {
        if (!cancelled) setSeries(list);
      })
      .finally(() => {
        if (!cancelled) setSeriesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (!value.seriesId) {
      setSiblingProjects([]);
      return;
    }
    let cancelled = false;
    setSiblingsLoading(true);
    void listProjectsBySeries(value.seriesId, user, currentProjectId)
      .then((list) => {
        if (!cancelled) setSiblingProjects(list);
      })
      .finally(() => {
        if (!cancelled) setSiblingsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [value.seriesId, currentProjectId, user]);

  async function handleCreateSeries() {
    const trimmedName = newSeriesName.trim();
    if (!trimmedName) {
      setCreateSeriesError('Series name is required');
      return;
    }
    setCreatingSeries(true);
    setCreateSeriesError(null);
    try {
      const seriesId = slugifySeriesName(trimmedName);
      await upsertSeries(seriesId, {
        name: trimmedName,
        ipCode: newSeriesIpCode.trim() || undefined,
      });
      setSeries((prev) => [...prev, { id: seriesId, name: trimmedName, ipCode: newSeriesIpCode.trim() || undefined }]);
      onChange({ seriesId });
      setIsCreatingSeries(false);
      setNewSeriesName('');
      setNewSeriesIpCode('');
    } catch (err) {
      setCreateSeriesError(err instanceof Error ? err.message : 'Failed to create series');
    } finally {
      setCreatingSeries(false);
    }
  }

  // Ensure the currently-selected series is always shown, even if it isn't in
  // the registry (e.g. a seriesId set via CharacterLabeling free-text that never
  // created a `series` doc). Without this the Select renders blank for it.
  const seriesOptions = useMemo(() => {
    if (value.seriesId && !series.some((s) => s.id === value.seriesId)) {
      return [{ id: value.seriesId, name: value.seriesId }, ...series];
    }
    return series;
  }, [series, value.seriesId]);

  function handleSeriesSelect(selected: string) {
    if (selected === NEW_SERIES_VALUE) {
      setIsCreatingSeries(true);
      return;
    }
    onChange({ seriesId: selected, predecessorId: undefined, continuity: undefined });
  }

  function handlePredecessorSelect(selected: string) {
    if (selected === NO_PREDECESSOR_VALUE) {
      onChange({ predecessorId: undefined, continuity: undefined });
      return;
    }
    onChange({ predecessorId: selected });
  }

  return (
    <div className="grid gap-4 rounded-lg border border-gray-200 p-4 dark:border-gray-700">
      <p className="text-xs font-semibold uppercase tracking-wide text-gray-500 dark:text-gray-400">
        Continuity (optional)
      </p>

      {/* Series picker */}
      <div className="grid gap-2">
        <Label>Series</Label>
        {isCreatingSeries ? (
          <div className="grid gap-2">
            <Input
              placeholder="Series name"
              value={newSeriesName}
              onChange={(e) => setNewSeriesName(e.target.value)}
              disabled={creatingSeries}
              autoFocus
            />
            <Input
              placeholder="IP code (optional)"
              value={newSeriesIpCode}
              onChange={(e) => setNewSeriesIpCode(e.target.value)}
              disabled={creatingSeries}
            />
            {createSeriesError && <p className="text-sm text-red-500">{createSeriesError}</p>}
            <div className="flex gap-2">
              <Button type="button" size="sm" onClick={handleCreateSeries} disabled={creatingSeries || !newSeriesName.trim()}>
                {creatingSeries ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : null}
                Create series
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={() => {
                  setIsCreatingSeries(false);
                  setCreateSeriesError(null);
                }}
                disabled={creatingSeries}
              >
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <Select
            value={value.seriesId ?? ''}
            onValueChange={handleSeriesSelect}
            disabled={disabled || seriesLoading}
          >
            <SelectTrigger>
              <SelectValue placeholder={seriesLoading ? 'Loading series…' : 'No series'} />
            </SelectTrigger>
            <SelectContent className="z-[600]">
              {seriesOptions.map((s) => (
                <SelectItem key={s.id} value={s.id}>
                  {s.name}
                </SelectItem>
              ))}
              <SelectItem value={NEW_SERIES_VALUE}>
                <span className="flex items-center gap-1.5">
                  <Plus className="w-3.5 h-3.5" />
                  New series
                </span>
              </SelectItem>
            </SelectContent>
          </Select>
        )}
      </div>

      {value.seriesId && (
        <>
          {/* Episode number */}
          <div className="grid gap-2">
            <Label htmlFor="episode-number">Episode number</Label>
            <Input
              id="episode-number"
              type="number"
              min={1}
              placeholder="1"
              value={value.episodeNumber ?? ''}
              onChange={(e) => {
                const parsed = e.target.value === '' ? undefined : Number(e.target.value);
                onChange({ episodeNumber: parsed !== undefined && Number.isFinite(parsed) ? parsed : undefined });
              }}
              disabled={disabled}
            />
          </div>

          {/* Predecessor picker */}
          <div className="grid gap-2">
            <Label>Predecessor episode</Label>
            <Select
              value={value.predecessorId ?? NO_PREDECESSOR_VALUE}
              onValueChange={handlePredecessorSelect}
              disabled={disabled || siblingsLoading || siblingProjects.length === 0}
            >
              <SelectTrigger>
                <SelectValue
                  placeholder={
                    siblingsLoading
                      ? 'Loading episodes…'
                      : siblingProjects.length === 0
                        ? 'No other episodes in this series yet'
                        : 'None'
                  }
                />
              </SelectTrigger>
              <SelectContent className="z-[600]">
                <SelectItem value={NO_PREDECESSOR_VALUE}>None</SelectItem>
                {siblingProjects.map((project) => (
                  <SelectItem key={project.id} value={project.id}>
                    {project.name}
                    {project.episodeNumber !== undefined ? ` (Episode ${project.episodeNumber})` : ''}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {/* Continuity toggle — only when a predecessor is set */}
          {value.predecessorId && (
            <div className="grid gap-2">
              <Label>Continuity</Label>
              <div className="flex gap-2">
                {(['continues', 'recap'] as const).map((mode) => {
                  const isSelected = value.continuity === mode;
                  return (
                    <button
                      key={mode}
                      type="button"
                      disabled={disabled}
                      onClick={() => onChange({ continuity: isSelected ? undefined : mode })}
                      className={`
                        px-3 py-1.5 rounded-md border text-sm capitalize transition-colors
                        ${isSelected
                          ? 'border-[#619CD1] bg-[#619CD1]/10 text-[#619CD1]'
                          : 'border-gray-200 dark:border-gray-700 text-gray-600 dark:text-gray-300 hover:border-gray-300 dark:hover:border-gray-600'
                        }
                        ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
                      `}
                    >
                      {mode}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}
