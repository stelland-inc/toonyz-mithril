'use client';

import { ChevronDown, FileText, Play, Upload, X } from 'lucide-react';
import { motion } from 'motion/react';
import type { ReactNode } from 'react';
import { GUIDED_STYLES, GUIDED_STYLE_ORDER } from '@/components/Mithril/Studio/styleConfig';
import { WORK_GENRES, type WorkGenreId } from '@/components/Mithril/config/workGenres';
import { ALL_STYLE_IDS, getStyleEntry } from '@/lib/ai/directing-style';
import {
  Button,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogReveal,
  DialogTitle,
  IconButton,
  SPRING_EXPAND,
  SegmentedControl,
  cn,
  noLayoutCrossfade,
  useDialogShared,
} from '@/ui';
import {
  MODEL_OPTIONS,
  QUICKSTART_ASPECT_RATIOS,
  QUICKSTART_DURATIONS,
  QUICKSTART_EPISODE_MAX,
  QUICKSTART_EPISODE_MIN,
  QUICKSTART_FILE_ACCEPT,
  UPLOAD_TYPES,
  type DisplayAspectRatio,
} from '../quickstart';
import type { LandingFlows } from '../hooks/useLandingFlows';
import type { PageT } from '../hooks/usePageLanguage';
import { StylePackPicker } from './StylePackPicker';

const VISUAL_STYLE_PACKS = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);

const controlClass =
  'w-full rounded-xl border border-line bg-surface-raised px-3.5 text-body text-ink placeholder:text-ink-subtle outline-none transition-[border-color,box-shadow] duration-200 hover:border-line-strong focus-visible:border-brand-strong/60 focus-visible:ring-2 focus-visible:ring-brand/30';

function FormRow({ label, hint, children, className }: { label: ReactNode; hint?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-2', className)}>
      <p className="text-small font-medium text-ink-muted">
        {label} {hint && <span className="text-ink-subtle">{hint}</span>}
      </p>
      {children}
    </div>
  );
}

function RatioIcon({ ratio }: { ratio: DisplayAspectRatio }) {
  const dims = QUICKSTART_ASPECT_RATIOS.find((r) => r.value === ratio)?.dims ?? { w: 16, h: 9 };
  return (
    <span className="inline-flex size-4 items-center justify-center" aria-hidden>
      <span className="rounded-[2px] border-[1.5px] border-current" style={{ width: dims.w * 0.8, height: dims.h * 0.8 }} />
    </span>
  );
}

/** Shared with the hero's "Make a Trailer" card, which expands into this dialog. */
export const TRAILER_LAYOUT = { card: 'trailer-card', icon: 'trailer-icon' } as const;

/**
 * Trailer quick-start: story + Stage 1 settings, then create the project.
 * `layoutId` is set when it was opened from the hero card (it then grows out of it).
 */
export function QuickstartDialog({ t, q, layoutId }: { t: PageT; q: LandingFlows['quickstart']; layoutId?: string }) {
  return (
    <Dialog open={q.open} onOpenChange={(open) => !open && q.close()}>
      <DialogContent size="lg" layoutId={layoutId} className="flex flex-col gap-0 p-0 sm:p-0">
        <div className="border-b border-line px-6 pb-5 pt-6 sm:px-8">
          <div className="mb-3 flex items-center gap-3">
            <TrailerMark />
            <DialogReveal>
              <p className="font-label text-[10px] uppercase tracking-[0.22em] text-brand-strong">{t('mithril_home_intro_trailer_title')}</p>
            </DialogReveal>
          </div>
          <DialogReveal>
            <DialogTitle className="text-title-lg sm:text-display-md">{t('mithril_home_quickstart_title')}</DialogTitle>
            <DialogDescription>{t('mithril_home_quickstart_subtitle')}</DialogDescription>
          </DialogReveal>
        </div>

        {/* Only this middle part scrolls; its height leaves room for the header and
            footer so the dialog itself never needs a second scrollbar. */}
        <DialogReveal className="m-scroll flex max-h-[min(640px,calc(100dvh-21.5rem))] flex-col gap-6 overflow-y-auto px-6 py-6 sm:px-8 md:max-h-[min(640px,calc(100dvh-18.5rem))]">
          {/* Story text: paste, drop a file, or pick one */}
          <FormRow label={t('mithril_home_quickstart_text_label')}>
            <input
              ref={q.fileInputRef}
              type="file"
              accept={QUICKSTART_FILE_ACCEPT}
              className="sr-only"
              tabIndex={-1}
              aria-hidden
              onChange={(e) => void q.selectFile(e.target.files?.[0] ?? null)}
            />
            {q.uploadedFile ? (
              <div className="flex items-center gap-3 rounded-xl border border-line-strong bg-surface-raised px-3.5 py-3">
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-brand-soft text-brand-strong" aria-hidden>
                  <FileText className="size-4" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-body text-ink">{q.uploadedFile.name}</p>
                  <p className="text-small text-ink-subtle">{(q.uploadedFile.size / 1024).toFixed(0)} KB</p>
                </div>
                <IconButton label={t('mithril_home_quickstart_remove_file')} size="icon-sm" onClick={q.removeFile}>
                  <X />
                </IconButton>
              </div>
            ) : (
              <div
                {...q.dropzone}
                className={cn(
                  'relative rounded-xl border transition-colors duration-150',
                  q.isDragOver
                    ? 'border-brand-strong bg-brand-soft'
                    : 'border-line bg-surface-raised focus-within:border-brand-strong/60 hover:border-line-strong',
                )}
              >
                <textarea
                  value={q.storyText}
                  onChange={(e) => q.setStoryText(e.target.value)}
                  placeholder={t('mithril_home_quickstart_text_placeholder')}
                  aria-label={t('mithril_home_quickstart_text_label')}
                  rows={4}
                  className="w-full resize-none bg-transparent px-3.5 pb-2 pt-3 text-body text-ink outline-none placeholder:text-ink-subtle"
                />
                <div className="flex items-center justify-between gap-3 border-t border-line px-3.5 py-2">
                  <span className="text-small text-ink-subtle">{t('mithril_home_quickstart_dropzone_hint')}</span>
                  <Button variant="ghost" size="sm" onClick={() => q.fileInputRef.current?.click()}>
                    <Upload />
                    {t('mithril_home_quickstart_upload_file')}
                  </Button>
                </div>
                {q.isDragOver && (
                  <div className="pointer-events-none absolute inset-0 flex items-center justify-center rounded-xl bg-surface-overlay/90">
                    <p className="text-body font-medium text-brand-strong">{t('mithril_home_quickstart_drop_here')}</p>
                  </div>
                )}
              </div>
            )}
          </FormRow>

          {/* Required (#920): the project is not created until a genre is picked. */}
          <FormRow label={<>{t('charsheet_genre_label')} <span className="text-status-draft">*</span></>}>
            <GenrePicker t={t} value={q.genre} onChange={q.setGenre} />
            {q.genre === null && <p className="text-small text-status-draft">{t('genre_select_required')}</p>}
          </FormRow>

          <div className="grid gap-6 sm:grid-cols-2">
            <FormRow label={t('mithril_home_quickstart_model_label')}>
              <SegmentedControl
                label={t('mithril_home_quickstart_model_label')}
                value={q.model}
                onChange={q.setModel}
                options={MODEL_OPTIONS.map((m) => ({ value: m.value, label: m.label }))}
                fullWidth
              />
            </FormRow>
            <FormRow label={t('mithril_home_quickstart_duration_label')}>
              <SegmentedControl
                label={t('mithril_home_quickstart_duration_label')}
                value={q.targetDuration}
                onChange={q.setTargetDuration}
                options={QUICKSTART_DURATIONS.map((d) => ({ value: d.value, label: t(d.labelKey) }))}
                fullWidth
              />
            </FormRow>
            <FormRow label={t('mithril_home_quickstart_upload_type_label')}>
              <SegmentedControl
                label={t('mithril_home_quickstart_upload_type_label')}
                value={q.uploadType}
                onChange={q.setUploadType}
                options={UPLOAD_TYPES.map((u) => ({ value: u.value, label: t(u.labelKey) }))}
                fullWidth
              />
            </FormRow>
            {q.uploadType === 'novel' && (
              <FormRow label={t('mithril_home_quickstart_episode_label')}>
                <input
                  type="number"
                  min={QUICKSTART_EPISODE_MIN}
                  max={QUICKSTART_EPISODE_MAX}
                  value={q.episodeCountInput}
                  onChange={(e) => q.changeEpisodeCount(e.target.value)}
                  onBlur={q.commitEpisodeCount}
                  aria-label={t('mithril_home_quickstart_episode_label')}
                  className={cn(controlClass, 'h-11 tabular-nums')}
                />
              </FormRow>
            )}
          </div>

          <FormRow label={t('trailer_aspect_ratio')}>
            <SegmentedControl
              label={t('trailer_aspect_ratio')}
              value={q.aspectRatio}
              onChange={q.setAspectRatio}
              options={QUICKSTART_ASPECT_RATIOS.map((r) => ({
                value: r.value,
                title: r.value,
                label: (
                  <>
                    <RatioIcon ratio={r.value} />
                    {r.value}
                  </>
                ),
              }))}
              className="w-full sm:w-auto"
            />
          </FormRow>

          <FormRow label={t('trailer_directing_style')}>
            <div className="relative">
              <ChevronDown className="pointer-events-none absolute right-3.5 top-1/2 size-4 -translate-y-1/2 text-ink-muted" aria-hidden />
              <select
                value={q.directingStyleId ?? ''}
                onChange={(e) => q.selectDirectingStyle(e.target.value || undefined)}
                aria-label={t('trailer_directing_style')}
                className={cn(controlClass, 'h-11 appearance-none pr-10')}
              >
                <option value="" className="bg-surface-overlay">
                  {t('trailer_style_none')}
                </option>
                {ALL_STYLE_IDS.map((id) => {
                  const entry = getStyleEntry(id);
                  if (!entry) return null;
                  return (
                    <option key={id} value={id} className="bg-surface-overlay">
                      {entry.preset.displayName} / {t(entry.card.titleKey)}
                    </option>
                  );
                })}
              </select>
            </div>
          </FormRow>

          {VISUAL_STYLE_PACKS.length > 0 && (
            <FormRow label={t('trailer_visual_style_pack')}>
              <StylePackPicker
                t={t}
                label={t('trailer_visual_style_pack')}
                options={VISUAL_STYLE_PACKS}
                selectedId={q.visualStyleId}
                onSelect={q.selectVisualStyle}
              />
            </FormRow>
          )}

          <FormRow label={t('mithril_home_quickstart_instruction_label')} hint={t('mithril_home_optional')}>
            <textarea
              value={q.customInstruction}
              onChange={(e) => q.setCustomInstruction(e.target.value)}
              placeholder={t('mithril_home_quickstart_instruction_placeholder')}
              aria-label={t('mithril_home_quickstart_instruction_label')}
              rows={2}
              className={cn(controlClass, 'resize-none py-2.5')}
            />
          </FormRow>

          {q.submitError && (
            <p role="alert" className="text-small text-status-failed">
              {q.submitError}
            </p>
          )}
        </DialogReveal>

        <DialogReveal className="flex items-center gap-3 border-t border-line px-6 py-5 sm:px-8">
          <Button variant="ghost" onClick={q.close} disabled={q.submitting}>
            {t('mithril_home_cancel')}
          </Button>
          <Button className="flex-1" onClick={q.submit} loading={q.submitting} disabled={q.genre === null}>
            {q.submitting ? t('mithril_home_quickstart_submitting') : t('mithril_home_quickstart_start')}
          </Button>
        </DialogReveal>
      </DialogContent>
    </Dialog>
  );
}

/** Work-genre chips (#920): the same list and labels as WorkGenreChips, in the new design. */
function GenrePicker({ t, value, onChange }: { t: PageT; value: WorkGenreId | null; onChange: (next: WorkGenreId) => void }) {
  return (
    <div role="radiogroup" aria-label={t('charsheet_genre_label')} className="flex flex-wrap gap-2">
      {WORK_GENRES.map((opt) => {
        const selected = value === opt.id;
        return (
          <button
            key={opt.id}
            type="button"
            role="radio"
            aria-checked={selected}
            onClick={() => onChange(opt.id)}
            className={cn(
              'rounded-full border px-3.5 py-1.5 text-small font-medium transition-colors duration-150 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand/40',
              selected
                ? 'border-brand-strong bg-brand-soft text-brand-strong'
                : 'border-line text-ink-muted hover:border-line-strong hover:text-ink',
            )}
          >
            {t(opt.labelKey)}
          </button>
        );
      })}
    </div>
  );
}

/** The play mark in the header; it is the hero card's own icon when the card expanded into this dialog. */
function TrailerMark() {
  const shared = useDialogShared();
  return (
    <motion.span
      layoutId={shared ? TRAILER_LAYOUT.icon : undefined}
      {...noLayoutCrossfade}
      transition={{ layout: SPRING_EXPAND }}
      aria-hidden
      className="flex size-9 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand-strong [&_svg]:size-4"
    >
      <Play className="ml-0.5" fill="currentColor" />
    </motion.span>
  );
}
