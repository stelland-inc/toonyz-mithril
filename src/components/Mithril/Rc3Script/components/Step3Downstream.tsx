'use client';

import { CircleCheck, ChevronDown, Info, TriangleAlert, Waypoints } from 'lucide-react';

import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import {
  anyEffect,
  personImpact,
  type Step3DirectionState,
  type Step3Effects,
  type Step3Impact,
} from '@/lib/rc4/step3Impact';
import type { PicturePin } from '@/lib/rc4/picturePins';
import { cn } from '@/ui';
import { approvalWaits, approvedLookCount, lookTodos } from '../utils/step3Downstream';
import type { PersonView, VersionView } from '../utils/step3Records';

/**
 * CC-14 (character consistency audit 2026-12-11): what the writer's Step 3 choices change later, in plain words, so they
 * can act on it. Shown only for the character-identity switches the server says run (`step3EffectsOf`); with every one
 * off, nothing here draws and the page is as before. Nothing here decides or refuses anything: each line says what a
 * later step already does.
 */

/** The fold's lines, one per effect, in the order a story is made. */
const EFFECT_LINES: Array<[keyof Step3Effects, TranslationKey]> = [
  ['staleness', 'rc3_s3fx_effect_staleness'],
  ['pins', 'rc3_s3fx_effect_pins'],
  ['crops', 'rc3_s3fx_effect_crops'],
  ['castIntegrity', 'rc3_s3fx_effect_cast'],
  ['labels', 'rc3_s3fx_effect_labels'],
  ['videoPlanLook', 'rc3_s3fx_effect_video_plan'],
  ['voices', 'rc3_s3fx_effect_voices'],
];

const NOTE = 'flex items-start gap-2 rounded-2xl border px-4 py-3 text-sm';
const TONES = {
  ready: 'border-status-completed/30 bg-status-completed/10 text-ink',
  warn: 'border-status-draft/30 bg-status-draft/10 text-ink',
  quiet: 'border-line bg-white/[0.02] text-ink-muted',
} as const;

function DirectionLine({
  impact,
  direction,
  nameOf,
}: {
  impact: Step3Impact | null;
  direction: Step3DirectionState;
  nameOf: (recordKey: string) => string;
}) {
  const { t } = useLanguage();
  // Review M-1: while the directions are read, nothing is said (never "no direction yet" on a guess).
  if (direction === 'reading') return null;
  if (direction === 'none' || direction === 'dropped') {
    return (
      <p role="status" data-testid="step3-fx-direction" data-state={direction} className={cn(NOTE, TONES.quiet)}>
        <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
        {t(direction === 'none' ? 'rc3_s3fx_direction_none' : 'rc3_s3fx_direction_dropped')}
      </p>
    );
  }
  // Not read yet, or the read failed: nothing is said (never "up to date" on a guess).
  if (!impact) return null;
  if (impact.status === 'current') {
    return (
      <p role="status" data-testid="step3-fx-direction" data-state="current" className={cn(NOTE, TONES.ready)}>
        <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-status-completed" />
        {t('rc3_s3fx_direction_current')}
      </p>
    );
  }
  if (impact.status === 'changed') {
    const named = impact.changed.map(nameOf);
    // One person may hold several records (one per version): each name is said once.
    const names = [...new Set(named.filter(Boolean))];
    // Review L-1: a changed record the page cannot name (not readable here) is said as "and others".
    const more = named.some((name) => !name);
    return (
      <div role="alert" data-testid="step3-fx-direction" data-state="changed" className={cn(NOTE, TONES.warn)}>
        <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-status-draft" />
        <div className="space-y-1">
          <p className="font-semibold text-status-draft">{t('rc3_s3fx_direction_changed_title')}</p>
          <p data-testid="step3-fx-direction-names">
            {names.length > 0
              ? interpolate(t(more ? 'rc3_s3fx_direction_changed_names_more' : 'rc3_s3fx_direction_changed_names'), {
                  names: names.join(', '),
                })
              : t('rc3_s3fx_direction_changed_someone')}
          </p>
          <p>{t('rc3_s3fx_direction_changed_action')}</p>
        </div>
      </div>
    );
  }
  return (
    <p role="status" data-testid="step3-fx-direction" data-state="unknown" className={cn(NOTE, TONES.quiet)}>
      <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
      {t('rc3_s3fx_direction_unknown')}
    </p>
  );
}

function LooksLine({
  people,
  pins,
  pictureOf,
  cropsOn,
  lookName,
}: {
  people: PersonView[];
  pins: PicturePin[];
  pictureOf?: (cardId: string) => string | null;
  cropsOn: boolean;
  lookName: (person: PersonView, view: VersionView) => string;
}) {
  const { t } = useLanguage();
  if (approvedLookCount(people) === 0) return null;
  const todos = lookTodos(people, pins, pictureOf, cropsOn);
  if (todos.length === 0) {
    return (
      <p role="status" data-testid="step3-fx-looks" data-state="ready" className={cn(NOTE, TONES.ready)}>
        <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0 text-status-completed" />
        {t(cropsOn ? 'rc3_s3fx_looks_ready_crops' : 'rc3_s3fx_looks_ready')}
      </p>
    );
  }
  const pictures = todos.filter((todo) => todo.need === 'picture').map((todo) => lookName(todo.person, todo.view));
  const crops = todos.filter((todo) => todo.need === 'crops').map((todo) => lookName(todo.person, todo.view));
  return (
    <div role="status" data-testid="step3-fx-looks" data-state="waiting" className={cn(NOTE, TONES.warn)}>
      <TriangleAlert aria-hidden className="mt-0.5 size-4 shrink-0 text-status-draft" />
      <div className="space-y-1">
        {pictures.length > 0 && (
          <p data-testid="step3-fx-looks-pictures">
            {interpolate(t('rc3_s3fx_looks_need_picture'), { looks: pictures.join(', ') })}
          </p>
        )}
        {crops.length > 0 && (
          <p data-testid="step3-fx-looks-crops">{interpolate(t('rc3_s3fx_looks_need_crops'), { looks: crops.join(', ') })}</p>
        )}
        <p className="text-ink-muted">{t('rc3_s3fx_looks_wait')}</p>
      </div>
    </div>
  );
}

/**
 * The panel above the person cards: whether the Step 4 direction in use still matches the people approved here (CC-3),
 * which approved looks still need a picture or crops before their shots can be drawn (CC-1, CC-2), and, folded, one
 * plain line for each later step an approval here changes.
 */
export function Step3DownstreamPanel({
  effects,
  impact,
  direction,
  people,
  pins,
  pictureOf,
  nameOf,
  lookName,
}: {
  effects: Step3Effects;
  impact: Step3Impact | null;
  /** What the page knows about the direction later steps use now (`useRc3Upstream`'s picked direction). */
  direction: Step3DirectionState;
  people: PersonView[];
  /** CC-1: the project's pins, or null while the pins are off. */
  pins: PicturePin[] | null;
  pictureOf?: (cardId: string) => string | null;
  nameOf: (recordKey: string) => string;
  lookName: (person: PersonView, view: VersionView) => string;
}) {
  const { t } = useLanguage();
  if (!anyEffect(effects)) return null;
  const lines = EFFECT_LINES.filter(([effect]) => effects[effect]);
  return (
    <section
      aria-labelledby="step3-fx-title"
      data-testid="step3-downstream"
      className="space-y-3 rounded-3xl border border-line bg-surface-raised/40 px-5 py-4 shadow-card"
    >
      <h4 id="step3-fx-title" className="flex items-center gap-2 text-sm font-semibold text-ink">
        <Waypoints aria-hidden className="size-4 text-brand-strong" />
        {t('rc3_s3fx_title')}
      </h4>
      {effects.staleness && <DirectionLine impact={impact} direction={direction} nameOf={nameOf} />}
      {effects.pins && pins && (
        <LooksLine people={people} pins={pins} pictureOf={pictureOf} cropsOn={effects.crops} lookName={lookName} />
      )}
      <details className="group rounded-2xl border border-line bg-white/[0.02]" data-testid="step3-fx-details">
        <summary className="flex cursor-pointer list-none items-center justify-between gap-3 rounded-2xl px-3.5 py-2.5 text-small font-semibold text-ink outline-none transition-colors duration-200 hover:bg-white/[0.03] focus-visible:bg-white/[0.05] [&::-webkit-details-marker]:hidden">
          {t('rc3_s3fx_details')}
          <ChevronDown
            aria-hidden
            className="size-4 shrink-0 text-ink-subtle transition-transform duration-300 ease-out-expo group-open:rotate-180 motion-reduce:transition-none"
          />
        </summary>
        <ul className="list-disc space-y-1.5 border-t border-line py-3 pl-8 pr-4 text-sm text-ink-muted">
          {lines.map(([effect, key]) => (
            <li key={effect} data-testid={`step3-fx-effect-${effect}`}>
              {t(key)}
            </li>
          ))}
        </ul>
      </details>
    </section>
  );
}

const PERSON_LINES = {
  changed: 'rc3_s3fx_person_changed',
  wouldChange: 'rc3_s3fx_person_would_change',
  used: 'rc3_s3fx_person_used',
} as const;

/**
 * One person's line beside the direction (CC-3): approved again since it was made, used by it and an approval waiting
 * (approving may mean a new direction), or used by it as approved now. Nothing for a person the direction was not made
 * from, or while its verdict is not known.
 */
export function Step3PersonImpactLine({ impact, person }: { impact: Step3Impact | null; person: PersonView }) {
  const { t } = useLanguage();
  const said = personImpact(impact, person.record.recordKey, approvalWaits(person));
  if (said.kind === 'none') return null;
  return (
    <p
      data-testid="step3-person-impact"
      data-impact={said.kind}
      className={cn('text-xs', said.kind === 'used' ? 'text-ink-muted' : 'text-status-draft')}
    >
      {interpolate(t(PERSON_LINES[said.kind]), { version: 'version' in said ? said.version : '' })}
    </p>
  );
}
