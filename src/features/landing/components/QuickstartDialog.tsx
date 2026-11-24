'use client';

import {
  AlertCircle,
  ArrowRight,
  Clapperboard,
  FileText,
  Layers,
  Minus,
  Play,
  Plus,
  RectangleHorizontal,
  Timer,
  Upload,
  X,
} from 'lucide-react';
import { AnimatePresence, LayoutGroup, motion } from 'motion/react';
import type { ReactNode } from 'react';
import { GUIDED_STYLES, GUIDED_STYLE_ORDER } from '@/components/Mithril/Studio/styleConfig';
import { WORK_GENRES, type WorkGenreId } from '@/components/Mithril/config/workGenres';
import { ALL_STYLE_IDS, getStyleEntry } from '@/lib/ai/directing-style';
import { interpolate } from '@/lib/i18n';
import {
  Button,
  DURATION,
  Dialog,
  DialogContent,
  DialogDescription,
  DialogReveal,
  DialogTitle,
  EASE_OUT_EXPO,
  IconButton,
  SPRING_EXPAND,
  SPRING_SNAPPY,
  SegmentedControl,
  Select,
  cn,
  type SelectGroup,
  type SelectOption,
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
  parseEpisodeCount,
  type DisplayAspectRatio,
} from '../quickstart';
import type { LandingFlows } from '../hooks/useLandingFlows';
import type { PageT } from '../hooks/usePageLanguage';
import { StylePackPicker } from './StylePackPicker';

const VISUAL_STYLE_PACKS = GUIDED_STYLE_ORDER.filter((id) => GUIDED_STYLES[id].pack);

/**
 * Field chrome shared by the select, number and note inputs. The `focus:` resets
 * cancel the Flowbite form plugin's square blue focus ring (it styles every
 * textarea/select/number input on :focus); the brand ring replaces it.
 */
const fieldClass = cn(
  'w-full rounded-xl border border-line bg-white/[0.025] px-3.5 text-body text-ink shadow-none placeholder:text-ink-subtle',
  'outline-none transition-[border-color,box-shadow,background-color] duration-200',
  'hover:border-line-strong focus:border-brand-strong/60 focus:bg-white/[0.04] focus:outline-none focus:ring-0 focus:ring-offset-0',
  'focus:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
);

/** Bare textarea inside a framed box: no border or ring of its own. */
const bareTextareaClass =
  'w-full resize-none border-0 bg-transparent text-body text-ink shadow-none outline-none placeholder:text-ink-subtle focus:border-0 focus:outline-none focus:ring-0 focus:ring-offset-0';

/** Numbered section: "01  Story". Sections are separated by a hairline. */
function Section({ index, title, aside, children }: { index: string; title: ReactNode; aside?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex flex-col gap-4 border-t border-line pt-7 first:border-t-0 first:pt-0">
      <div className="flex items-baseline justify-between gap-4">
        <h3 className="flex items-baseline gap-3 text-body font-semibold tracking-[-0.005em] text-ink">
          <span className="font-label text-[11px] tabular-nums tracking-[0.18em] text-brand-strong/90">{index}</span>
          {title}
        </h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

/** Small label above a control, with a leading icon. */
function FieldLabel({ icon, children }: { icon: ReactNode; children: ReactNode }) {
  return (
    <p className="flex items-center gap-2 text-small font-medium text-ink-muted [&_svg]:size-3.5 [&_svg]:text-ink-subtle">
      {icon}
      {children}
    </p>
  );
}

function Field({ icon, label, children, className }: { icon: ReactNode; label: ReactNode; children: ReactNode; className?: string }) {
  return (
    <div className={cn('flex min-w-0 flex-col gap-2.5', className)}>
      <FieldLabel icon={icon}>{label}</FieldLabel>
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
 *
 * Presentation only: every field, default, check and action comes from
 * useLandingFlows (the quick-start logic), unchanged.
 */
export function QuickstartDialog({ t, q, layoutId }: { t: PageT; q: LandingFlows['quickstart']; layoutId?: string }) {
  const genreLabel = q.genre ? t(WORK_GENRES.find((g) => g.id === q.genre)!.labelKey) : null;
  const modelLabel = MODEL_OPTIONS.find((m) => m.value === q.model)?.label;
  const durationKey = QUICKSTART_DURATIONS.find((d) => d.value === q.targetDuration)?.labelKey;
  const charCount = q.storyText.trim().length;

  return (
    <Dialog open={q.open} onOpenChange={(open) => !open && q.close()}>
      <DialogContent size="lg" layoutId={layoutId} className="flex flex-col gap-0 overflow-hidden p-0 sm:p-0">
        {/* Header, over a faint brand light */}
        <div className="relative border-b border-line px-6 pb-6 pt-6 sm:px-9 sm:pt-8">
          <span
            aria-hidden
            className="pointer-events-none absolute inset-x-0 top-0 h-40 bg-[radial-gradient(60%_100%_at_15%_0%,rgb(var(--m-brand)/0.16),transparent_70%)]"
          />
          <div className="relative mb-4 flex items-center gap-3">
            <TrailerMark />
            <DialogReveal>
              <p className="font-label text-[10px] uppercase tracking-[0.24em] text-brand-strong">{t('mithril_home_intro_trailer_title')}</p>
            </DialogReveal>
          </div>
          <DialogReveal className="relative">
            <DialogTitle className="text-title-lg sm:text-display-md">{t('mithril_home_quickstart_title')}</DialogTitle>
            <DialogDescription className="mt-2 max-w-xl">{t('mithril_home_quickstart_subtitle')}</DialogDescription>
          </DialogReveal>
        </div>

        {/* Only this middle part scrolls; its height leaves room for the header and
            footer so the dialog itself never needs a second scrollbar. */}
        <DialogReveal className="m-scroll flex max-h-[min(640px,calc(100dvh-23rem))] flex-col gap-7 overflow-y-auto px-6 py-7 sm:px-9 md:max-h-[min(640px,calc(100dvh-20rem))]">
          {/* 01 — Story: paste, drop a file, or pick one */}
          <Section
            index="01"
            title={t('mithril_home_quickstart_text_label')}
            aside={
              charCount > 0 && !q.uploadedFile ? (
                <span className="text-small tabular-nums text-ink-subtle">
                  {interpolate(t('mithril_home_quickstart_chars'), { count: charCount.toLocaleString() })}
                </span>
              ) : undefined
            }
          >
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
              <div className="flex items-center gap-3.5 rounded-2xl border border-line-strong bg-[linear-gradient(180deg,rgb(255_255_255/0.04),rgb(255_255_255/0.015))] px-4 py-3.5">
                <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-brand-soft text-brand-strong ring-1 ring-brand-strong/25" aria-hidden>
                  <FileText className="size-[18px]" />
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-body font-medium text-ink">{q.uploadedFile.name}</p>
                  <p className="text-small tabular-nums text-ink-subtle">
                    {(q.uploadedFile.size / 1024).toFixed(0)} KB
                    {charCount > 0 && <> · {interpolate(t('mithril_home_quickstart_chars'), { count: charCount.toLocaleString() })}</>}
                  </p>
                </div>
                <IconButton label={t('mithril_home_quickstart_remove_file')} size="icon-sm" onClick={q.removeFile}>
                  <X />
                </IconButton>
              </div>
            ) : (
              <div
                {...q.dropzone}
                className={cn(
                  'relative overflow-hidden rounded-2xl border transition-[border-color,box-shadow,background-color] duration-200',
                  'bg-[linear-gradient(180deg,rgb(255_255_255/0.035),rgb(255_255_255/0.012))]',
                  q.isDragOver
                    ? 'border-brand-strong bg-brand-soft shadow-[0_0_0_4px_rgb(var(--m-brand)/0.16)]'
                    : 'border-line hover:border-line-strong focus-within:border-brand-strong/60 focus-within:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]',
                )}
              >
                <textarea
                  value={q.storyText}
                  onChange={(e) => q.setStoryText(e.target.value)}
                  placeholder={t('mithril_home_quickstart_text_placeholder')}
                  aria-label={t('mithril_home_quickstart_text_label')}
                  rows={5}
                  className={cn(bareTextareaClass, 'px-4 pb-3 pt-4 leading-relaxed')}
                />
                <div className="flex items-center justify-between gap-3 border-t border-line bg-black/10 px-4 py-2.5">
                  <span className="flex min-w-0 items-center gap-2 text-small text-ink-subtle">
                    <Upload className="size-3.5 shrink-0" aria-hidden />
                    <span className="truncate">
                      {t('mithril_home_quickstart_dropzone_hint')} · {t('mithril_home_quickstart_formats')}
                    </span>
                  </span>
                  <Button variant="secondary" size="sm" className="shrink-0" onClick={() => q.fileInputRef.current?.click()}>
                    {t('mithril_home_quickstart_upload_file')}
                  </Button>
                </div>
                {q.isDragOver && (
                  <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-2 bg-surface-overlay/90 backdrop-blur-sm">
                    <Upload className="size-5 text-brand-strong" aria-hidden />
                    <p className="text-body font-medium text-brand-strong">{t('mithril_home_quickstart_drop_here')}</p>
                  </div>
                )}
              </div>
            )}
          </Section>

          {/* 02 — Genre (required, #920): the project is not created until one is picked */}
          <Section
            index="02"
            title={
              <span className="flex items-baseline gap-1.5">
                {t('charsheet_genre_label')}
                <span className="text-brand-strong" aria-hidden>
                  *
                </span>
              </span>
            }
            aside={
              <AnimatePresence mode="wait" initial={false}>
                <motion.span
                  key={q.genre ?? 'none'}
                  initial={{ opacity: 0, y: 4 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -4 }}
                  transition={{ duration: DURATION.fast, ease: EASE_OUT_EXPO }}
                  className={cn('text-small', genreLabel ? 'text-brand-strong' : 'text-ink-subtle')}
                >
                  {genreLabel ?? t('genre_select_required')}
                </motion.span>
              </AnimatePresence>
            }
          >
            <GenrePicker t={t} value={q.genre} onChange={q.setGenre} />
          </Section>

          {/* 03 — Output: model, length, ratio, source shape */}
          <Section index="03" title={t('mithril_home_quickstart_section_output')}>
            <div className="grid gap-x-6 gap-y-6 sm:grid-cols-2">
              <Field icon={<Clapperboard />} label={t('mithril_home_quickstart_model_label')}>
                <SegmentedControl
                  label={t('mithril_home_quickstart_model_label')}
                  value={q.model}
                  onChange={q.setModel}
                  options={MODEL_OPTIONS.map((m) => ({ value: m.value, label: m.label }))}
                  fullWidth
                />
              </Field>
              <Field icon={<Timer />} label={t('mithril_home_quickstart_duration_label')}>
                <SegmentedControl
                  label={t('mithril_home_quickstart_duration_label')}
                  value={q.targetDuration}
                  onChange={q.setTargetDuration}
                  options={QUICKSTART_DURATIONS.map((d) => ({ value: d.value, label: t(d.labelKey) }))}
                  fullWidth
                />
              </Field>
              <Field icon={<RectangleHorizontal />} label={t('trailer_aspect_ratio')} className="sm:col-span-2">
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
                  fullWidth
                />
              </Field>
              <Field icon={<FileText />} label={t('mithril_home_quickstart_upload_type_label')}>
                <SegmentedControl
                  label={t('mithril_home_quickstart_upload_type_label')}
                  value={q.uploadType}
                  onChange={q.setUploadType}
                  options={UPLOAD_TYPES.map((u) => ({ value: u.value, label: t(u.labelKey) }))}
                  fullWidth
                />
              </Field>
              {q.uploadType === 'novel' && (
                <Field icon={<Layers />} label={t('mithril_home_quickstart_episode_label')}>
                  <EpisodeStepper t={t} q={q} />
                </Field>
              )}
            </div>
          </Section>

          {/* 04 — Style: camera grammar and/or a visual style pack */}
          <Section index="04" title={t('mithril_home_quickstart_section_style')}>
            <Field icon={<Clapperboard />} label={t('trailer_directing_style')}>
              <DirectingStylePicker t={t} value={q.directingStyleId} onChange={q.selectDirectingStyle} />
            </Field>
            {VISUAL_STYLE_PACKS.length > 0 && (
              <Field icon={<Layers />} label={t('trailer_visual_style_pack')}>
                <StylePackPicker
                  t={t}
                  label={t('trailer_visual_style_pack')}
                  options={VISUAL_STYLE_PACKS}
                  selectedId={q.visualStyleId}
                  onSelect={q.selectVisualStyle}
                />
              </Field>
            )}
          </Section>

          {/* 05 — Notes for the director (optional) */}
          <Section
            index="05"
            title={t('mithril_home_quickstart_instruction_label')}
            aside={<span className="text-small text-ink-subtle">{t('mithril_home_optional')}</span>}
          >
            <textarea
              value={q.customInstruction}
              onChange={(e) => q.setCustomInstruction(e.target.value)}
              placeholder={t('mithril_home_quickstart_instruction_placeholder')}
              aria-label={t('mithril_home_quickstart_instruction_label')}
              rows={2}
              className={cn(fieldClass, 'resize-none py-3 leading-relaxed')}
            />
          </Section>

          {q.submitError && (
            <p
              role="alert"
              className="flex items-start gap-2.5 rounded-xl border border-status-failed/30 bg-status-failed/10 px-3.5 py-3 text-small text-status-failed"
            >
              <AlertCircle className="mt-px size-4 shrink-0" aria-hidden />
              {q.submitError}
            </p>
          )}
        </DialogReveal>

        {/* Footer: what will be created, and the one action */}
        <DialogReveal className="flex flex-col gap-3 border-t border-line bg-black/15 px-6 py-4 sm:flex-row sm:items-center sm:gap-4 sm:px-9 sm:py-5">
          <p className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-1 text-small text-ink-subtle" aria-live="polite">
            {genreLabel ? (
              <span className="font-medium text-ink">{genreLabel}</span>
            ) : (
              <span className="flex items-center gap-1.5 text-ink-muted">
                <span className="size-1.5 rounded-full bg-status-draft" aria-hidden />
                {t('genre_select_required')}
              </span>
            )}
            <Dot />
            <span>{modelLabel}</span>
            <Dot />
            <span>{durationKey ? t(durationKey) : q.targetDuration}</span>
            <Dot />
            <span className="tabular-nums">{q.aspectRatio}</span>
          </p>
          <div className="flex items-center gap-2 sm:ml-auto">
            <Button variant="ghost" onClick={q.close} disabled={q.submitting}>
              {t('mithril_home_cancel')}
            </Button>
            <Button
              className={cn(
                'min-w-[168px] flex-1 sm:flex-none',
                // A clear "not yet" state instead of a half-transparent gradient.
                'disabled:bg-none disabled:bg-white/[0.06] disabled:text-ink-subtle disabled:opacity-100 disabled:shadow-none',
              )}
              onClick={q.submit}
              loading={q.submitting}
              disabled={q.genre === null}
            >
              {q.submitting ? t('mithril_home_quickstart_submitting') : t('mithril_home_quickstart_start')}
              {!q.submitting && <ArrowRight />}
            </Button>
          </div>
        </DialogReveal>
      </DialogContent>
    </Dialog>
  );
}

/** Radix Select can't hold '' as a value; "no directing style" maps to this and back to undefined. */
const NO_DIRECTING_STYLE = '__none__';

/** The same options as before (no style, then every registry style), grouped by preset. */
function DirectingStylePicker({ t, value, onChange }: { t: PageT; value: string | undefined; onChange: (id: string | undefined) => void }) {
  const byPreset = new Map<string, SelectOption[]>();
  for (const id of ALL_STYLE_IDS) {
    const entry = getStyleEntry(id);
    if (!entry) continue;
    const preset = entry.preset.displayName;
    if (!byPreset.has(preset)) byPreset.set(preset, []);
    byPreset.get(preset)!.push({ value: id, label: t(entry.card.titleKey) });
  }
  const groups: SelectGroup[] = [
    { options: [{ value: NO_DIRECTING_STYLE, label: t('trailer_style_none') }] },
    ...[...byPreset].map(([preset, options]) => ({ label: preset, options })),
  ];
  return (
    <Select
      label={t('trailer_directing_style')}
      value={value ?? NO_DIRECTING_STYLE}
      onValueChange={(next) => onChange(next === NO_DIRECTING_STYLE ? undefined : next)}
      groups={groups}
      renderValue={(option) => {
        const entry = value ? getStyleEntry(value) : undefined;
        if (!entry || !option) return <span className="text-ink-muted">{t('trailer_style_none')}</span>;
        return (
          <span className="flex min-w-0 items-baseline gap-2">
            <span className="shrink-0 font-label text-[10px] uppercase tracking-[0.16em] text-brand-strong">{entry.preset.displayName}</span>
            <span className="truncate">{option.label}</span>
          </span>
        );
      }}
    />
  );
}

function Dot() {
  return <span aria-hidden className="size-[3px] rounded-full bg-ink-subtle/60" />;
}

/** Episode count: the same text field and clamping as before, with −/+ steps either side. */
function EpisodeStepper({ t, q }: { t: PageT; q: LandingFlows['quickstart'] }) {
  const current = parseEpisodeCount(q.episodeCountInput) ?? QUICKSTART_EPISODE_MIN;
  // Clamp here and only "change": the field then shows exactly the committed value.
  const step = (delta: number) => {
    const next = Math.max(QUICKSTART_EPISODE_MIN, Math.min(QUICKSTART_EPISODE_MAX, current + delta));
    q.changeEpisodeCount(String(next));
  };
  const stepClass =
    'flex size-11 shrink-0 items-center justify-center text-ink-muted transition-colors hover:bg-white/[0.06] hover:text-ink disabled:pointer-events-none disabled:opacity-35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-brand-strong/60';
  return (
    <div className="flex h-11 items-stretch overflow-hidden rounded-xl border border-line bg-white/[0.025] transition-[border-color,box-shadow] duration-200 hover:border-line-strong focus-within:border-brand-strong/60 focus-within:shadow-[0_0_0_4px_rgb(var(--m-brand)/0.14)]">
      <button
        type="button"
        className={stepClass}
        onClick={() => step(-1)}
        disabled={current <= QUICKSTART_EPISODE_MIN}
        aria-label={t('mithril_home_quickstart_episode_decrease')}
      >
        <Minus className="size-4" />
      </button>
      <input
        type="number"
        min={QUICKSTART_EPISODE_MIN}
        max={QUICKSTART_EPISODE_MAX}
        value={q.episodeCountInput}
        onChange={(e) => q.changeEpisodeCount(e.target.value)}
        onBlur={q.commitEpisodeCount}
        aria-label={t('mithril_home_quickstart_episode_label')}
        className="w-full min-w-0 border-0 border-x border-line bg-transparent text-center text-body tabular-nums text-ink shadow-none outline-none [appearance:textfield] focus:border-line focus:outline-none focus:ring-0 [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
      <button
        type="button"
        className={stepClass}
        onClick={() => step(1)}
        disabled={current >= QUICKSTART_EPISODE_MAX}
        aria-label={t('mithril_home_quickstart_episode_increase')}
      >
        <Plus className="size-4" />
      </button>
    </div>
  );
}

/**
 * Work-genre chips (#920): the same list and labels as WorkGenreChips, in the new design.
 * Every chip keeps its size; the selection is a lit pill that glides from the previous
 * chip to the new one (shared layout), so picking a genre never reflows the row.
 */
function GenrePicker({ t, value, onChange }: { t: PageT; value: WorkGenreId | null; onChange: (next: WorkGenreId) => void }) {
  return (
    <LayoutGroup id="quickstart-genre">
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
                'relative inline-flex h-9 items-center rounded-full border px-3.5 text-small font-medium transition-[border-color,background-color,color] duration-200',
                'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
                selected
                  ? 'border-transparent text-white'
                  : 'border-line bg-white/[0.02] text-ink-muted hover:border-line-strong hover:bg-white/[0.05] hover:text-ink',
              )}
            >
              {selected && (
                <motion.span
                  layoutId="genre-selected"
                  transition={SPRING_SNAPPY}
                  aria-hidden
                  className={cn(
                    'absolute -inset-px rounded-full',
                    'bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.55),rgb(var(--m-brand-deep)/0.45))]',
                    'shadow-[inset_0_0_0_1px_rgb(var(--m-brand-strong)/0.75),inset_0_1px_0_rgb(255_255_255/0.18),0_10px_28px_-12px_rgb(var(--m-brand)/0.95)]',
                  )}
                />
              )}
              <span className="relative">{t(opt.labelKey)}</span>
            </button>
          );
        })}
      </div>
    </LayoutGroup>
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
      className="flex size-10 shrink-0 items-center justify-center rounded-full bg-brand-soft text-brand-strong ring-1 ring-brand-strong/30 [&_svg]:size-4"
    >
      <Play className="ml-0.5" fill="currentColor" />
    </motion.span>
  );
}
