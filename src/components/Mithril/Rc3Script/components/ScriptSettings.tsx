'use client';

import { useId, useState, type ReactNode } from 'react';
import { ChevronDown, History, RotateCcw, SlidersHorizontal, Undo2 } from 'lucide-react';
import { Button, Collapse, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { Rc3SavedBrief } from '../../services/firestore/types';
import { savedBriefDiffers } from '../utils/brief';
import { addNotes, noteLines, type BriefVersion } from '../utils/briefHistory';

/** One short fact of the settings ("60 s"). */
function Fact({ children, title, className }: { children: ReactNode; title?: string; className?: string }) {
  return (
    <span title={title} className={cn('min-w-0 truncate rounded-full border border-line bg-white/[0.04] px-2.5 py-1 text-[12px] font-medium text-ink-muted', className)}>
      {children}
    </span>
  );
}

function VersionRow({
  version,
  current,
  runLabel,
  narration,
  onUse,
  onAddNotes,
}: {
  version: BriefVersion;
  current: Rc3SavedBrief;
  runLabel: (runId: string) => string;
  narration: boolean;
  onUse: () => void;
  onAddNotes: () => void;
}) {
  const { t, language } = useLanguage();
  const same = !savedBriefDiffers(version.brief, current);
  const { brief } = version;
  const notes = noteLines(brief.productionConditions);
  const time = version.at ? new Date(version.at) : null;
  const canAddNotes = !same && addNotes(current.productionConditions, brief.productionConditions) !== current.productionConditions;
  return (
    <li className="relative pl-6" data-testid="script-settings-version">
      <span aria-hidden className={cn('absolute left-0 top-1.5 size-2.5 rounded-full border-2', same ? 'border-brand-strong bg-brand-strong' : 'border-line-strong bg-canvas')} />
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2">
        <div className="min-w-0 flex-1 basis-64 space-y-1.5">
          <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-ink-subtle">
            {time && !Number.isNaN(time.getTime()) && (
              <time dateTime={version.at}>{time.toLocaleString(language === 'ko' ? 'ko-KR' : 'en-US', { dateStyle: 'medium', timeStyle: 'short' })}</time>
            )}
            {version.by && <span>· {version.by}</span>}
            {same && <span className="font-semibold text-brand-strong">{t('rc3_settings_now')}</span>}
            {version.runIds.map((id) => (
              <span key={id} className="rounded-md bg-white/[0.06] px-1.5 py-0.5 text-[11px] text-ink-muted">
                {interpolate(t('rc3_settings_used_for'), { draft: runLabel(id) })}
              </span>
            ))}
          </p>
          <p className="text-small text-ink">
            {interpolate(t('rc3_settings_seconds'), { n: brief.targetDurationSec })} · {brief.style || '–'}
            {narration && brief.allowVoiceover && <> · {t('rc3_script_allow_voiceover')}</>}
          </p>
          {notes.length > 0 ? (
            <ul className="space-y-0.5 border-l-2 border-line pl-3 text-small text-ink-muted">
              {notes.map((line, i) => (
                <li key={i} className="[overflow-wrap:anywhere]">{line}</li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-ink-subtle">{t('rc3_settings_no_notes')}</p>
          )}
        </div>
        {!same && (
          <div className="flex shrink-0 flex-wrap gap-2">
            {canAddNotes && (
              <Button variant="ghost" size="sm" onClick={onAddNotes}>
                <Undo2 aria-hidden />
                {t('rc3_settings_add_notes')}
              </Button>
            )}
            <Button variant="secondary" size="sm" onClick={onUse}>
              <RotateCcw aria-hidden />
              {t('rc3_settings_use_again')}
            </Button>
          </div>
        )}
      </div>
    </li>
  );
}

/**
 * The settings the next script is written from, as one line until they are needed: the script itself is what the page is
 * for. Open before the first script, or on "Change settings". Under the fields, every earlier version of the settings.
 */
export function ScriptSettings({
  brief,
  genre,
  fields,
  versions,
  runLabel,
  narration,
  open,
  onOpenChange,
  onRestore,
  status,
  error,
}: {
  brief: Rc3SavedBrief;
  /** Story setup's genre as shown in the fields; empty until the project's settings are read. */
  genre: string;
  fields: ReactNode;
  versions: BriefVersion[];
  runLabel: (runId: string) => string;
  /** Whether narration can be chosen here at all. */
  narration: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onRestore: (brief: Partial<Rc3SavedBrief>) => void;
  /** "Saved", "Saving", "Could not save". */
  status?: ReactNode;
  /** A field still missing, said on the closed line too. */
  error?: string;
}) {
  const { t } = useLanguage();
  const id = useId();
  const [historyOpen, setHistoryOpen] = useState(false);
  const notes = noteLines(brief.productionConditions);
  // With only the version on the page there is nothing earlier to show.
  const earlier = versions.some((v) => savedBriefDiffers(v.brief, brief));
  return (
    <section data-fix-id="script-settings" data-testid="script-settings" className="min-w-0 rounded-2xl border border-line bg-surface-raised/40 shadow-card">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-2.5">
        <button
          type="button"
          aria-expanded={open}
          aria-controls={id}
          onClick={() => onOpenChange(!open)}
          className="group flex min-w-0 flex-1 basis-80 items-center gap-3 rounded-lg text-left outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
        >
          <span className="flex shrink-0 items-center gap-2 text-small font-semibold text-ink">
            <SlidersHorizontal className="size-4 text-brand-strong" aria-hidden />
            {t('rc3_ws_brief')}
          </span>
          <span className={cn('hidden min-w-0 flex-1 items-center gap-1.5 transition-opacity duration-200 sm:flex', open && 'opacity-0')} aria-hidden={open}>
            <Fact className="shrink-0 tabular-nums">{interpolate(t('rc3_settings_seconds'), { n: brief.targetDurationSec })}</Fact>
            {genre && <Fact title={genre} className="max-w-[14rem]">{genre}</Fact>}
            {narration && brief.allowVoiceover && <Fact className="shrink-0">{t('rc3_script_allow_voiceover')}</Fact>}
            <Fact title={brief.productionConditions}>{notes.length > 0 ? notes.join(' / ') : t('rc3_settings_no_notes')}</Fact>
          </span>
          <span className="ml-auto flex shrink-0 items-center gap-1 text-[12px] font-medium text-ink-muted transition-colors group-hover:text-ink">
            {t(open ? 'rc3_settings_close' : 'rc3_settings_change')}
            <ChevronDown aria-hidden className={cn('size-4 transition-transform duration-300 ease-out-expo motion-reduce:transition-none', open && 'rotate-180')} />
          </span>
        </button>
        {(error || status) && <span className={cn('text-small', error && 'text-status-failed')}>{error ?? status}</span>}
      </div>
      <Collapse open={open} id={id}>
        <div className="space-y-5 border-t border-line p-5">
          {fields}
          {earlier && (
            <div className="border-t border-line pt-4">
              <button
                type="button"
                aria-expanded={historyOpen}
                onClick={() => setHistoryOpen((v) => !v)}
                className="flex items-center gap-2 rounded-lg text-small font-medium text-ink-muted outline-none transition-colors hover:text-ink focus-visible:ring-2 focus-visible:ring-brand-strong/60"
                data-testid="script-settings-history"
              >
                <History className="size-4" aria-hidden />
                {interpolate(t('rc3_settings_history'), { n: versions.length })}
                <ChevronDown aria-hidden className={cn('size-4 transition-transform duration-300', historyOpen && 'rotate-180')} />
              </button>
              {historyOpen && (
                <div className="mt-3 space-y-4">
                  <p className="max-w-3xl text-small text-ink-subtle">{t('rc3_settings_history_hint')}</p>
                  <ol className="space-y-5">
                    {versions.map((version, i) => (
                      <VersionRow
                        key={`${version.at}-${i}`}
                        version={version}
                        current={brief}
                        runLabel={runLabel}
                        narration={narration}
                        onUse={() => onRestore(version.brief)}
                        onAddNotes={() => onRestore({ productionConditions: addNotes(brief.productionConditions, version.brief.productionConditions) })}
                      />
                    ))}
                  </ol>
                </div>
              )}
            </div>
          )}
        </div>
      </Collapse>
    </section>
  );
}
