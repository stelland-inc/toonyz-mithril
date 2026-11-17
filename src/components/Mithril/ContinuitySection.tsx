"use client";

import { useEffect, useMemo, useState } from 'react';
import { ChevronDown, Loader2, Plus } from 'lucide-react';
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
import { useLanguage } from '@/contexts/LanguageContext';
import {
  listSeriesFor,
  createSeries,
  listProjectsBySeries,
  type SeriesDocument,
  type ProjectMetadata,
  type UserContext,
} from './services/firestore';
import { fromRc3ProjectType, isRc3ProjectType, type ProjectType } from './config/projectTypes';
import EpisodeOrderSection from './EpisodeOrderSection';
import EntityRegistrySection from './EntityRegistrySection';
import AbilitiesSection from './AbilitiesSection';
import { IdentityStatesSection, RelationshipsSection } from './RelationsSections';
import {
  isRc3AbilitiesEnabled,
  isRc3RelationshipsEnabled,
  isRc3StoryTimelineEnabled,
  rc3EntityRegistryMode,
} from '@/lib/rc3/rc3World';

const NEW_SERIES_VALUE = '__new_series__';
const STANDALONE_VALUE = '__standalone__';
const NO_SERIES_VALUE = '__no_series__';
const NO_PREDECESSOR_VALUE = '__none__';

export interface ContinuityValue {
  seriesId?: string;
  predecessorId?: string;
  continuity?: 'continues' | 'recap';
  /** `create` mode only: the creator chose Standalone on purpose (#986). */
  standalone?: boolean;
}

interface ContinuitySectionProps {
  value: ContinuityValue;
  onChange: (patch: Partial<ContinuityValue>) => void;
  /** Only series of this exact type are listed, and new series are made with it. */
  projectType: ProjectType;
  /**
   * `create` adds Standalone and preselects nothing, so the choice is explicit; it has no
   * predecessor or continuity. `settings` offers "No series" to clear it and a collapsed
   * "Continues from" section.
   */
  mode: 'create' | 'settings';
  /** Excluded from the predecessor picker (a project can't precede itself). */
  currentProjectId?: string;
  /** Series are limited to this user's own (admins see all); siblings to projects they can open. */
  user: UserContext;
  disabled?: boolean;
}

const triggerClass = 'bg-black border-white/15 text-white';

/**
 * Series (and, in settings, predecessor/continuity) controls, shared by the project
 * creation page and project settings (#561, #986).
 */
export default function ContinuitySection({
  value,
  onChange,
  projectType: projectTypeProp,
  mode,
  currentProjectId,
  user,
  disabled,
}: ContinuitySectionProps) {
  const { t } = useLanguage();
  // An RC3 project (#991) shares the series of its base type.
  const projectType = fromRc3ProjectType(projectTypeProp);
  const [series, setSeries] = useState<SeriesDocument[]>([]);
  const [seriesLoading, setSeriesLoading] = useState(false);
  const [isCreatingSeries, setIsCreatingSeries] = useState(false);
  const [newSeriesName, setNewSeriesName] = useState('');
  const [newSeriesIpCode, setNewSeriesIpCode] = useState('');
  const [creatingSeries, setCreatingSeries] = useState(false);
  const [createSeriesError, setCreateSeriesError] = useState<string | null>(null);
  const [duplicateSeries, setDuplicateSeries] = useState<SeriesDocument | null>(null);

  const [siblingProjects, setSiblingProjects] = useState<ProjectMetadata[]>([]);
  const [siblingsLoading, setSiblingsLoading] = useState(false);
  const [continuesOpen, setContinuesOpen] = useState(Boolean(value.predecessorId));

  const userId = user.id;
  const userRole = user.role;

  useEffect(() => {
    let cancelled = false;
    setSeriesLoading(true);
    void listSeriesFor({ projectType, user: { id: userId, role: userRole } })
      .then((list) => {
        if (!cancelled) setSeries(list);
      })
      .catch(() => {
        if (!cancelled) setSeries([]);
      })
      .finally(() => {
        if (!cancelled) setSeriesLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectType, userId, userRole]);

  useEffect(() => {
    if (mode !== 'settings' || !value.seriesId) {
      setSiblingProjects([]);
      return;
    }
    let cancelled = false;
    setSiblingsLoading(true);
    void listProjectsBySeries(value.seriesId, { id: userId, role: userRole }, currentProjectId)
      .then((list) => {
        if (!cancelled) setSiblingProjects(list);
      })
      .catch(() => {
        if (!cancelled) setSiblingProjects([]);
      })
      .finally(() => {
        if (!cancelled) setSiblingsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [mode, value.seriesId, currentProjectId, userId, userRole]);

  function selectSeries(seriesId: string) {
    onChange({ seriesId, standalone: false, predecessorId: undefined, continuity: undefined });
  }

  function resetNewSeriesForm() {
    setIsCreatingSeries(false);
    setNewSeriesName('');
    setNewSeriesIpCode('');
    setCreateSeriesError(null);
    setDuplicateSeries(null);
  }

  async function handleCreateSeries() {
    const trimmedName = newSeriesName.trim();
    if (!trimmedName) {
      setCreateSeriesError(t('series_name_required'));
      return;
    }
    setCreatingSeries(true);
    setCreateSeriesError(null);
    setDuplicateSeries(null);
    try {
      const result = await createSeries({
        name: trimmedName,
        ipCode: newSeriesIpCode.trim() || undefined,
        projectType,
        ownerId: userId,
      });
      if (!result.created) {
        setDuplicateSeries(result.existing);
        return;
      }
      setSeries((prev) => [...prev, result.series]);
      selectSeries(result.series.id);
      resetNewSeriesForm();
    } catch {
      setCreateSeriesError(t('series_create_failed'));
    } finally {
      setCreatingSeries(false);
    }
  }

  function handleUseExisting() {
    if (!duplicateSeries) return;
    const existing = duplicateSeries;
    setSeries((prev) => (prev.some((s) => s.id === existing.id) ? prev : [...prev, existing]));
    selectSeries(existing.id);
    resetNewSeriesForm();
  }

  // A series set the old way (free text, no registry doc or no type) isn't in the
  // list. Keep it visible, read-only, until the creator picks a listed one.
  const legacySeriesId =
    !seriesLoading && value.seriesId && !series.some((s) => s.id === value.seriesId)
      ? value.seriesId
      : null;

  const selectValue = useMemo(() => {
    if (value.seriesId) return value.seriesId;
    if (mode === 'create' && value.standalone) return STANDALONE_VALUE;
    return '';
  }, [value.seriesId, value.standalone, mode]);

  function handleSeriesSelect(selected: string) {
    if (selected === NEW_SERIES_VALUE) {
      setIsCreatingSeries(true);
      return;
    }
    if (selected === STANDALONE_VALUE) {
      onChange({
        seriesId: undefined,
        standalone: true,
        predecessorId: undefined,
        continuity: undefined,
      });
      return;
    }
    if (selected === NO_SERIES_VALUE) {
      onChange({
        seriesId: undefined,
        predecessorId: undefined,
        continuity: undefined,
      });
      return;
    }
    selectSeries(selected);
  }

  function handlePredecessorSelect(selected: string) {
    if (selected === NO_PREDECESSOR_VALUE) {
      onChange({ predecessorId: undefined, continuity: undefined });
      return;
    }
    onChange({ predecessorId: selected });
  }

  const showContinues = mode === 'settings' && Boolean(value.seriesId);
  // W1: the series' episode order for RC3 continuity.
  const showEpisodeOrder =
    showContinues && Boolean(currentProjectId) && isRc3ProjectType(projectTypeProp) && isRc3StoryTimelineEnabled();
  // W2: the series' characters, places and items, and the PD's identity decisions.
  const showEntities =
    showContinues && Boolean(currentProjectId) && isRc3ProjectType(projectTypeProp) && rc3EntityRegistryMode() !== 'off';
  // W7: the series' abilities.
  const showAbilities =
    showContinues && Boolean(currentProjectId) && isRc3ProjectType(projectTypeProp) && isRc3AbilitiesEnabled();
  // W8: the series' relationships and identity states.
  const showRelations =
    showContinues && Boolean(currentProjectId) && isRc3ProjectType(projectTypeProp) && isRc3RelationshipsEnabled();

  return (
    <div className="grid gap-4 rounded-lg border border-white/10 p-4">
      <div className="grid gap-1">
        <p className="text-xs font-semibold uppercase tracking-wide text-gray-400">
          {t('series_section_title')}
        </p>
        <p className="text-xs text-gray-500">{t('series_section_hint')}</p>
      </div>

      <div className="grid gap-2">
        <Label>{t('series_section_title')}</Label>
        {isCreatingSeries ? (
          <div className="grid gap-2">
            <Input
              placeholder={t('series_new_name_placeholder')}
              value={newSeriesName}
              onChange={(e) => {
                setNewSeriesName(e.target.value);
                setDuplicateSeries(null);
              }}
              disabled={creatingSeries}
              autoFocus
              className="bg-black border-white/15 text-white placeholder:text-white/40"
            />
            <Input
              placeholder={t('series_new_ip_placeholder')}
              value={newSeriesIpCode}
              onChange={(e) => setNewSeriesIpCode(e.target.value)}
              disabled={creatingSeries}
              className="bg-black border-white/15 text-white placeholder:text-white/40"
            />
            {createSeriesError && <p className="text-sm text-red-400">{createSeriesError}</p>}
            {duplicateSeries && (
              <div className="grid gap-2">
                <p className="text-sm text-amber-400">
                  {t('series_duplicate_notice')} ({duplicateSeries.name})
                </p>
                <Button type="button" size="sm" variant="outline" onClick={handleUseExisting}>
                  {t('series_use_existing')}
                </Button>
              </div>
            )}
            <div className="flex gap-2">
              <Button
                type="button"
                size="sm"
                onClick={() => void handleCreateSeries()}
                disabled={creatingSeries || !newSeriesName.trim()}
              >
                {creatingSeries ? <Loader2 className="w-4 h-4 mr-2 animate-spin" /> : null}
                {t('series_create_button')}
              </Button>
              <Button
                type="button"
                size="sm"
                variant="outline"
                onClick={resetNewSeriesForm}
                disabled={creatingSeries}
              >
                {t('cancel')}
              </Button>
            </div>
          </div>
        ) : (
          <Select
            value={selectValue}
            onValueChange={handleSeriesSelect}
            disabled={disabled || seriesLoading}
          >
            <SelectTrigger className={triggerClass}>
              <SelectValue
                placeholder={
                  seriesLoading
                    ? t('series_placeholder_loading')
                    : mode === 'create'
                      ? t('series_placeholder_choose')
                      : t('series_placeholder_none')
                }
              />
            </SelectTrigger>
            <SelectContent className="z-[600]">
              {mode === 'create' && (
                <SelectItem value={STANDALONE_VALUE}>{t('series_option_standalone')}</SelectItem>
              )}
              {mode === 'settings' && (
                <SelectItem value={NO_SERIES_VALUE}>{t('series_placeholder_none')}</SelectItem>
              )}
              {legacySeriesId && (
                <SelectItem value={legacySeriesId} disabled>
                  {t('series_legacy_value')}: {legacySeriesId}
                </SelectItem>
              )}
              {series.map((s) => (
                <SelectItem key={s.id} value={s.id}>
                  {s.name}
                </SelectItem>
              ))}
              <SelectItem value={NEW_SERIES_VALUE}>
                <span className="flex items-center gap-1.5">
                  <Plus className="w-3.5 h-3.5" />
                  {t('series_option_new')}
                </span>
              </SelectItem>
            </SelectContent>
          </Select>
        )}
      </div>

      {showContinues && (
        <div className="grid gap-3">
          <button
            type="button"
            aria-expanded={continuesOpen}
            onClick={() => setContinuesOpen((open) => !open)}
            className="flex items-center gap-1.5 text-sm text-gray-300 hover:text-white"
          >
            <ChevronDown className={`w-4 h-4 transition-transform ${continuesOpen ? '' : '-rotate-90'}`} />
            {t('series_continues_from')}
          </button>
          {continuesOpen && (
            <>
          <div className="grid gap-2">
            <Label>{t('series_predecessor')}</Label>
            <Select
              value={value.predecessorId ?? NO_PREDECESSOR_VALUE}
              onValueChange={handlePredecessorSelect}
              disabled={disabled || siblingsLoading || siblingProjects.length === 0}
            >
              <SelectTrigger className={triggerClass}>
                <SelectValue
                  placeholder={
                    siblingsLoading
                      ? t('series_predecessor_loading')
                      : siblingProjects.length === 0
                        ? t('series_predecessor_empty')
                        : t('series_predecessor_none')
                  }
                />
              </SelectTrigger>
              <SelectContent className="z-[600]">
                <SelectItem value={NO_PREDECESSOR_VALUE}>{t('series_predecessor_none')}</SelectItem>
                {siblingProjects.map((project) => (
                  <SelectItem key={project.id} value={project.id}>
                    {project.name}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>

          {value.predecessorId && (
            <div className="grid gap-2">
              <Label>{t('series_continuity')}</Label>
              <div className="flex gap-2">
                {(['continues', 'recap'] as const).map((option) => {
                  const isSelected = value.continuity === option;
                  return (
                    <button
                      key={option}
                      type="button"
                      disabled={disabled}
                      onClick={() => onChange({ continuity: isSelected ? undefined : option })}
                      className={`
                        px-3 py-1.5 rounded-md border text-sm transition-colors
                        ${isSelected
                          ? 'border-[#619CD1] bg-[#619CD1]/10 text-[#619CD1]'
                          : 'border-white/10 text-gray-300 hover:border-white/20'
                        }
                        ${disabled ? 'opacity-50 cursor-not-allowed' : 'cursor-pointer'}
                      `}
                    >
                      {t(option === 'continues' ? 'series_continuity_continues' : 'series_continuity_recap')}
                    </button>
                  );
                })}
              </div>
            </div>
          )}
            </>
          )}
        </div>
      )}

      {showEpisodeOrder && currentProjectId && (
        <EpisodeOrderSection key={value.seriesId} projectId={currentProjectId} />
      )}

      {showEntities && currentProjectId && (
        <EntityRegistrySection key={`entities-${value.seriesId}`} projectId={currentProjectId} />
      )}

      {showAbilities && currentProjectId && (
        <AbilitiesSection key={`abilities-${value.seriesId}`} projectId={currentProjectId} />
      )}

      {showRelations && currentProjectId && (
        <>
          <RelationshipsSection key={`relationships-${value.seriesId}`} projectId={currentProjectId} />
          <IdentityStatesSection key={`identity-${value.seriesId}`} projectId={currentProjectId} />
        </>
      )}
    </div>
  );
}
