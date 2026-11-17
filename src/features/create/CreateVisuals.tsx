'use client';

import Image from 'next/image';
import type { LucideIcon } from 'lucide-react';
import { ArrowUpRight, Check } from 'lucide-react';
import { cn } from '@/ui';

/**
 * Presentation pieces of the New Project page (`CreateProjectPage`). They hold no state and
 * call no services: every label arrives translated, every action is a callback the page owns.
 */

/** Violet stage lighting behind the page: one key light from the top, two soft fills. */
export function CreateBackdrop() {
  return (
    <div aria-hidden className="pointer-events-none absolute inset-0 overflow-hidden">
      <div className="absolute -top-[22rem] left-1/2 h-[46rem] w-[78rem] -translate-x-1/2 rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand-deep)/0.5),transparent)] blur-2xl" />
      <div className="absolute -left-56 top-[28rem] h-[36rem] w-[36rem] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand)/0.14),transparent)] blur-3xl" />
      <div className="absolute -right-64 top-[46rem] h-[40rem] w-[40rem] rounded-full bg-[radial-gradient(closest-side,rgb(var(--m-brand-strong)/0.09),transparent)] blur-3xl" />
      <div className="absolute inset-x-0 top-0 h-px bg-[linear-gradient(90deg,transparent,rgb(var(--m-brand-strong)/0.45),transparent)]" />
    </div>
  );
}

interface TypeCardProps {
  id: string;
  title: string;
  description: string;
  art: string;
  icon: LucideIcon;
  /** e.g. "7 stages" — from the type's real stage list. */
  stageCount: string;
  /** Stage names in order; shown on featured cards. */
  stages: string[];
  featured?: boolean;
  onSelect: () => void;
}

/**
 * One production type as a cinematic poster. Its accessible name is the title alone
 * (`aria-labelledby`); the description and the stage list are its description.
 */
export function TypeCard({ id, title, description, art, icon: Icon, stageCount, stages, featured = false, onSelect }: TypeCardProps) {
  const titleId = `newproj-type-${id}-title`;
  const descId = `newproj-type-${id}-desc`;
  const shown = stages.slice(0, 5);
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-labelledby={titleId}
      aria-describedby={descId}
      className={cn(
        'group relative isolate flex h-full w-full flex-col overflow-hidden rounded-[28px] border border-white/[0.08] bg-surface text-left outline-none',
        'shadow-[0_30px_70px_-40px_rgb(0_0_0/0.95)] transition-[transform,box-shadow,border-color] duration-500 ease-out-expo',
        'hover:-translate-y-1.5 hover:border-brand-strong/40 hover:shadow-[0_44px_100px_-44px_rgb(var(--m-brand)/0.8)]',
        'focus-visible:ring-2 focus-visible:ring-brand-strong/80 focus-visible:ring-offset-2 focus-visible:ring-offset-canvas',
        'motion-reduce:transition-none motion-reduce:hover:translate-y-0',
        featured ? 'min-h-[22rem] p-7 sm:min-h-[24rem] sm:p-8' : 'min-h-[18.5rem] p-6',
      )}
    >
      <Image
        src={art}
        alt=""
        fill
        sizes={featured ? '(min-width: 1024px) 50vw, 100vw' : '(min-width: 1024px) 25vw, (min-width: 640px) 50vw, 100vw'}
        className="-z-20 object-cover saturate-[1.05] transition-transform duration-[1400ms] ease-out-expo group-hover:scale-[1.07] motion-reduce:group-hover:scale-100"
      />
      {/* Legibility: a soft top shade for the chips, a deep floor for the text. */}
      <span aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,rgb(var(--m-canvas)/0.45)_0%,rgb(var(--m-canvas)/0.05)_28%,rgb(var(--m-canvas)/0.45)_58%,rgb(var(--m-canvas)/0.96)_100%)]" />
      {/* Violet rim light that rises on hover. */}
      <span aria-hidden className="absolute inset-0 -z-10 opacity-0 transition-opacity duration-700 group-hover:opacity-100 bg-[radial-gradient(110%_75%_at_0%_100%,rgb(var(--m-brand-deep)/0.6),transparent_62%)]" />
      <span aria-hidden className="pointer-events-none absolute inset-0 rounded-[28px] ring-1 ring-inset ring-white/[0.06]" />

      <span className="flex items-start justify-between gap-3">
        <span aria-hidden className="flex size-11 items-center justify-center rounded-2xl border border-white/15 bg-canvas/45 text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.12)] backdrop-blur-md [&_svg]:size-5">
          <Icon />
        </span>
        <span className="rounded-full border border-white/15 bg-canvas/50 px-3 py-1 font-label text-[11px] uppercase tracking-[0.18em] text-white/85 backdrop-blur-md">
          {stageCount}
        </span>
      </span>

      <span className="mt-auto flex items-end justify-between gap-5 pt-14">
        <span className="min-w-0">
          <span
            id={titleId}
            className={cn(
              'block font-display font-medium leading-[1.04] tracking-[-0.015em] text-white',
              featured ? 'text-[2.25rem] sm:text-[2.75rem]' : 'text-[1.75rem]',
            )}
          >
            {title}
          </span>
          <span id={descId} className="block">
            <span className={cn('mt-2 block text-small leading-relaxed text-white/70', featured ? 'line-clamp-2 max-w-lg' : 'line-clamp-2')}>
              {description}
            </span>
            {featured && shown.length > 0 && (
              <span className="mt-5 flex flex-wrap items-center gap-1.5">
                {shown.map((stage, i) => (
                  <span
                    key={`${stage}-${i}`}
                    className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.07] px-2.5 py-1 text-[12px] text-white/85 backdrop-blur-md"
                  >
                    <span className="font-label text-[10px] text-brand-strong">{String(i + 1).padStart(2, '0')}</span>
                    {stage}
                  </span>
                ))}
                {stages.length > shown.length && (
                  <span className="px-1 font-label text-[11px] text-white/55">+{stages.length - shown.length}</span>
                )}
              </span>
            )}
          </span>
        </span>
        <span
          aria-hidden
          className={cn(
            'flex shrink-0 items-center justify-center rounded-full border border-white/25 bg-canvas/30 text-white backdrop-blur-md',
            'transition-[background-color,border-color,box-shadow] duration-300 group-hover:border-transparent group-hover:bg-brand-gradient group-hover:shadow-[0_12px_30px_-8px_rgb(var(--m-brand)/0.95)]',
            featured ? 'size-14' : 'size-11',
          )}
        >
          <ArrowUpRight className="size-5 transition-transform duration-300 group-hover:rotate-45 motion-reduce:transition-none" />
        </span>
      </span>
    </button>
  );
}

export interface PosterChip {
  label: string;
  tone?: 'neutral' | 'ok' | 'attention';
}

const CHIP_TONE: Record<NonNullable<PosterChip['tone']>, string> = {
  neutral: 'border-white/15 bg-canvas/45 text-white/85',
  ok: 'border-status-completed/30 bg-status-completed/15 text-[rgb(134_239_172)]',
  attention: 'border-status-draft/35 bg-status-draft/15 text-[rgb(253_211_77)]',
};

interface ProjectPosterProps {
  art: string;
  icon: LucideIcon;
  typeTitle: string;
  eyebrow: string;
  name: string;
  untitled: string;
  chips: PosterChip[];
  /** Change-type control; omitted when the page was deep-linked to a type. */
  action?: React.ReactNode;
  compact?: boolean;
}

/** The project as it will appear, updated live while the form is filled in. */
export function ProjectPoster({ art, icon: Icon, typeTitle, eyebrow, name, untitled, chips, action, compact = false }: ProjectPosterProps) {
  const title = name.trim();
  if (compact) {
    return (
      <div className="relative isolate flex items-center gap-4 overflow-hidden rounded-3xl border border-white/[0.08] bg-surface p-3 pr-4 shadow-card">
        <Image src={art} alt="" fill sizes="768px" className="-z-20 object-cover opacity-30 blur-[2px]" />
        <span aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(90deg,rgb(var(--m-canvas)/0.92)_35%,rgb(var(--m-canvas)/0.65))]" />
        <span className="relative size-16 shrink-0 overflow-hidden rounded-2xl border border-white/10">
          <Image src={art} alt="" fill sizes="64px" className="object-cover" />
        </span>
        <span className="min-w-0 flex-1">
          <span className="flex items-center gap-1.5 text-[12px] font-medium text-brand-strong [&_svg]:size-3.5">
            <Icon aria-hidden />
            {typeTitle}
          </span>
          <span className={cn('mt-0.5 block truncate font-display text-title-md leading-tight', title ? 'text-ink' : 'italic text-ink-subtle')}>
            {title || untitled}
          </span>
        </span>
        {action}
      </div>
    );
  }
  return (
    <div className="relative isolate overflow-hidden rounded-[28px] border border-white/[0.08] bg-surface shadow-[0_50px_110px_-60px_rgb(var(--m-brand)/0.75)]">
      <div className="relative aspect-[4/3.45]">
        <Image src={art} alt="" fill sizes="420px" priority className="-z-20 object-cover" />
        <span aria-hidden className="absolute inset-0 -z-10 bg-[linear-gradient(180deg,rgb(var(--m-canvas)/0.55)_0%,rgb(var(--m-canvas)/0)_26%,rgb(var(--m-canvas)/0.35)_52%,rgb(var(--m-canvas)/0.97)_100%)]" />
        <span aria-hidden className="absolute inset-0 -z-10 bg-[radial-gradient(90%_55%_at_15%_100%,rgb(var(--m-brand-deep)/0.45),transparent_70%)]" />
        <span aria-hidden className="pointer-events-none absolute inset-0 rounded-[28px] ring-1 ring-inset ring-white/[0.06]" />

        <div className="absolute inset-x-0 top-0 flex items-start justify-between gap-3 p-5">
          <span className="inline-flex items-center gap-2 rounded-full border border-white/15 bg-canvas/50 py-1.5 pl-2 pr-3.5 text-small font-medium text-white backdrop-blur-md">
            <span aria-hidden className="flex size-6 items-center justify-center rounded-full bg-brand-gradient [&_svg]:size-3.5">
              <Icon />
            </span>
            {typeTitle}
          </span>
          {action}
        </div>

        <div className="absolute inset-x-0 bottom-0 p-6">
          <p className="font-label text-[11px] uppercase tracking-[0.24em] text-brand-strong">{eyebrow}</p>
          <p
            className={cn(
              'mt-2 line-clamp-3 break-words font-display text-[2rem] font-medium leading-[1.06] tracking-[-0.01em] transition-colors',
              title ? 'text-white' : 'italic text-white/35',
            )}
          >
            {title || untitled}
          </p>
          {chips.length > 0 && (
            <ul className="mt-4 flex flex-wrap gap-1.5">
              {chips.map((chip, i) => (
                <li
                  key={`${chip.label}-${i}`}
                  className={cn('rounded-full border px-2.5 py-1 text-[12px] font-medium backdrop-blur-md', CHIP_TONE[chip.tone ?? 'neutral'])}
                >
                  {chip.label}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}

/** The stages the new project will go through, in order (from the stage config, not invented). */
export function ProductionFlow({ title, count, startLabel, stages }: { title: string; count: string; startLabel: string; stages: string[] }) {
  if (stages.length === 0) return null;
  return (
    <section className="rounded-3xl border border-line bg-surface/60 p-5 shadow-card backdrop-blur-xl">
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-small font-semibold text-ink">{title}</h3>
        <span className="font-label text-[11px] uppercase tracking-[0.18em] text-ink-subtle">{count}</span>
      </div>
      <ol className="mt-3">
        {stages.map((stage, i) => (
          <li key={`${stage}-${i}`} className="relative flex items-center gap-3 py-1">
            {i < stages.length - 1 && (
              <span aria-hidden className="absolute left-[13px] top-[17px] h-full w-px bg-[linear-gradient(180deg,rgb(var(--m-brand-strong)/0.45),rgb(255_255_255/0.08))]" />
            )}
            <span
              className={cn(
                'relative z-10 flex size-[27px] shrink-0 items-center justify-center rounded-full font-label text-[11px] tabular-nums',
                i === 0
                  ? 'bg-brand-gradient text-white shadow-[0_6px_18px_-6px_rgb(var(--m-brand)/0.95)]'
                  : 'border border-white/[0.12] bg-surface-raised text-ink-muted',
              )}
            >
              {i + 1}
            </span>
            <span className={cn('min-w-0 truncate text-small', i === 0 ? 'font-semibold text-ink' : 'text-ink-muted')}>{stage}</span>
            {i === 0 && (
              <span className="ml-auto shrink-0 rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-medium text-brand-strong">{startLabel}</span>
            )}
          </li>
        ))}
      </ol>
    </section>
  );
}

interface VariantTileProps {
  label: string;
  icon: LucideIcon;
  selected: boolean;
  adult: boolean;
  adultTitle: string;
  disabled?: boolean;
  /**
   * Shown but not selectable yet (adult, 3D background). Not the native `disabled`
   * attribute: a disabled button swallows the pointer, and hovering is what shows
   * the "coming soon" note through `onUnavailableHover`.
   */
  unavailable?: boolean;
  onUnavailableHover?: (point: { x: number; y: number } | null) => void;
  onSelect: () => void;
}

/** One variant of the chosen type (General, NSFW, 3D background…). A toggle button. */
export function VariantTile({ label, icon: Icon, selected, adult, adultTitle, disabled, unavailable, onUnavailableHover, onSelect }: VariantTileProps) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      aria-disabled={unavailable || undefined}
      onClick={() => {
        if (!unavailable) onSelect();
      }}
      onMouseMove={unavailable && onUnavailableHover ? (e) => onUnavailableHover({ x: e.clientX, y: e.clientY }) : undefined}
      onMouseLeave={unavailable && onUnavailableHover ? () => onUnavailableHover(null) : undefined}
      disabled={disabled}
      className={cn(
        'group relative flex min-h-[4.25rem] w-full items-center gap-3 rounded-2xl border p-3 pr-3.5 text-left outline-none',
        'transition-[background-color,border-color,box-shadow] duration-200 focus-visible:ring-2 focus-visible:ring-brand-strong/70 disabled:opacity-50',
        unavailable
          ? 'cursor-pointer border-line-strong bg-white/[0.02] opacity-50'
          : selected
            ? 'border-brand-strong/60 bg-[linear-gradient(135deg,rgb(var(--m-brand)/0.24),rgb(var(--m-brand-deep)/0.1))] shadow-[0_14px_34px_-18px_rgb(var(--m-brand)/0.95)]'
            : 'border-line-strong bg-white/[0.025] hover:border-white/20 hover:bg-white/[0.05]',
      )}
    >
      <span
        aria-hidden
        className={cn(
          'flex size-10 shrink-0 items-center justify-center rounded-xl transition-colors [&_svg]:size-[18px]',
          selected ? 'bg-brand-gradient text-white' : 'bg-white/[0.06] text-ink-muted group-hover:text-ink',
        )}
      >
        <Icon />
      </span>
      <span className={cn('min-w-0 flex-1 text-body font-semibold', selected ? 'text-ink' : 'text-ink-muted group-hover:text-ink')}>{label}</span>
      {adult && (
        <span title={adultTitle} className="rounded-md bg-status-failed/15 px-1.5 py-0.5 text-[10px] font-bold leading-none text-status-failed">
          18+
        </span>
      )}
      <span
        aria-hidden
        className={cn(
          'flex size-5 shrink-0 items-center justify-center rounded-full border transition-colors',
          selected ? 'border-transparent bg-brand text-white' : 'border-white/20',
        )}
      >
        {selected && <Check className="size-3" strokeWidth={3} />}
      </span>
    </button>
  );
}
