'use client';

import { useId, useMemo, useState, type ReactNode } from 'react';
import { UserRound } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { StatusPill } from '@/features/studio/Workspace';
import { cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import type { UseRc3Step3Cast } from '../hooks/useRc3Step3Cast';
import {
  lookAlikes,
  markRows,
  notesFor,
  referenceVersion,
  valueOf,
  type AlikeFact,
  type CastSide,
  type LookAlike,
} from '../utils/step3Cast';
import { personName, personViews, textIn, type FactRow, type PersonView, type VersionView } from '../utils/step3Records';
import type { Step3PageRecord } from '../utils/step3RecordsApi';
import { FIELD_KEYS, ORIGIN_KEYS, ORIGIN_TONE, READINESS, approvalText, versionName } from './Step3CharacterRecords';

/**
 * S3-207 (G-03): the cast side by side. One compact card per person with the key look facts (age group, age, hair colour,
 * hairstyle, eyes, build, the usual outfit, lasting marks), each with where it came from, the version's approval and its
 * readiness, and "not decided yet" where nothing is known. When two people who share a scene look alike
 * (`utils/step3Cast.ts`), both cards say so, with the scenes and the facts that are the same. It reads only what the
 * character page already read, and the scenes of the run (`useRc3Step3Cast`); it writes nothing.
 */

type Translate = (key: TranslationKey) => string;

const CARD_FIELDS = ['apparentAge', 'hairColour', 'hairStyle', 'eyes', 'build', 'outfit'] as const;
const MOST_SCENES = 3; // a note names this many scenes, then says how many more

function factWord(fact: AlikeFact, t: Translate): string {
  return fact === 'ageGroup' ? t('rc3_s3cast_age_group') : t(FIELD_KEYS[fact]);
}

/** The scenes of a note, in plain words: "Scene 2 (School — day), Scene 5 and 2 more scenes". Never a scene ID. */
export function sceneWords(scenes: LookAlike['scenes'], labels: Record<string, string>, t: Translate): string {
  const named = scenes.slice(0, MOST_SCENES).map(({ sceneId, number }) =>
    labels[sceneId]
      ? interpolate(t('rc3_s3cast_scene_named'), { number, place: labels[sceneId] })
      : interpolate(t('rc3_s3cast_scene'), { number })
  );
  const more = scenes.length - named.length;
  return more > 0 ? `${named.join(', ')} ${interpolate(t('rc3_s3cast_more_scenes'), { count: more })}` : named.join(', ');
}

function NotDecided({ children }: { children?: ReactNode }) {
  const { t } = useLanguage();
  return (
    <span className="inline-flex flex-wrap items-center gap-1.5">
      <span data-testid="step3-cast-not-decided" className="rounded-md border border-dashed border-line-strong px-1.5 text-xs text-ink-subtle">
        {t('rc3_s3cast_not_decided')}
      </span>
      {children}
    </span>
  );
}

function Origin({ row }: { row: FactRow }) {
  const { t } = useLanguage();
  return (
    <span
      data-testid="step3-cast-origin"
      className={cn('inline-flex rounded-full border px-1.5 py-px text-[10px] font-semibold', ORIGIN_TONE[row.kind])}
    >
      {t(ORIGIN_KEYS[row.kind])}
    </span>
  );
}

/** One fact: its value and where it came from, or "not decided yet" (with the story's two statements, if so). */
function FactValue({ row }: { row: FactRow | undefined }) {
  const { language } = useLanguage();
  const value = valueOf(row);
  if (!row || !value) return <NotDecided>{row?.kind === 'conflict' && <Origin row={row} />}</NotDecided>;
  return (
    <span className="inline-flex min-w-0 flex-wrap items-center gap-1.5">
      <span className="break-words text-ink">{textIn(value, language)}</span>
      <Origin row={row} />
    </span>
  );
}

function Fact({ field, label, children }: { field: string; label: string; children: ReactNode }) {
  return (
    <div data-testid="step3-cast-fact" data-field={field} className="grid grid-cols-[6.5rem_minmax(0,1fr)] gap-2 py-1">
      <dt className="text-xs text-ink-muted">{label}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

function sideName(people: PersonView[], side: CastSide, language: string, t: Translate): string {
  const person = people.find((p) => p.record.recordKey === side.recordKey);
  if (!person) return t('rc3_s3rec_unnamed');
  const name = personName(person.record, language) || t('rc3_s3rec_unnamed');
  const view = person.versions.find((v) => v.state.stateKey === side.stateKey);
  // A version is named only where the person has more than one.
  return person.versions.length > 1 && view
    ? interpolate(t('rc3_s3rec_candidate'), { name, version: versionName(view, language, t) })
    : name;
}

function CastCard({
  person,
  people,
  alikes,
  sceneLabels,
}: {
  person: PersonView;
  people: PersonView[];
  alikes: LookAlike[];
  sceneLabels: Record<string, string>;
}) {
  const { t, language } = useLanguage();
  const { record } = person;
  const titleId = useId();
  const [chosen, setChosen] = useState<string | null>(null);
  const view: VersionView | null =
    person.versions.find((v) => v.state.stateKey === chosen) ?? referenceVersion(person);
  const notes = notesFor(record.recordKey, alikes);
  const status = READINESS[person.readiness];
  const name = personName(record, language) || t('rc3_s3rec_unnamed');
  // Every mark row, known or not: one the story states two ways shows "Not decided yet" with its origin (S207-R-M1).
  const marks = view ? markRows(person, view) : [];

  return (
    <article
      aria-labelledby={titleId}
      data-testid="step3-cast-card"
      data-alike={notes.length > 0 ? 'yes' : 'no'}
      className={cn(
        'flex min-w-0 flex-col gap-3 rounded-2xl border bg-surface-raised/40 p-4 shadow-card',
        notes.length > 0 ? 'border-status-draft/50' : 'border-line'
      )}
    >
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          <UserRound aria-hidden className="size-4 shrink-0 text-ink-subtle" />
          <h5 id={titleId} className="break-words text-sm font-semibold text-ink">
            {name}
          </h5>
        </div>
        <StatusPill tone={status.tone} testId="step3-cast-status">
          {t(status.key)}
        </StatusPill>
      </header>

      {person.versions.length > 1 && (
        <div role="group" aria-label={t('rc3_s3cast_versions')} className="flex flex-wrap gap-1.5">
          {person.versions.map((v) => (
            <button
              key={v.state.stateKey}
              type="button"
              aria-pressed={v === view}
              onClick={() => setChosen(v.state.stateKey)}
              className={cn(
                'rounded-full border px-2.5 py-0.5 text-xs',
                v === view ? 'border-brand-strong/40 bg-brand/15 text-ink' : 'border-line text-ink-muted hover:text-ink'
              )}
            >
              {versionName(v, language, t)}
            </button>
          ))}
        </div>
      )}

      {!view ? (
        <p className="text-sm text-ink-muted">{t('rc3_s3rec_no_versions')}</p>
      ) : (
        <>
          <p className="text-xs text-ink-muted" data-testid="step3-cast-version">
            {t(READINESS[view.readiness].key)} · {approvalText(view, record, t)}
          </p>
          <dl className="divide-y divide-line/50">
            <Fact field="ageGroup" label={t('rc3_s3cast_age_group')}>
              {view.state.ageCategory ? (
                <span className="text-ink">{t(stageKey(view.state.ageCategory))}</span>
              ) : (
                <NotDecided />
              )}
            </Fact>
            {CARD_FIELDS.map((field) => (
              <Fact key={field} field={field} label={t(FIELD_KEYS[field])}>
                <FactValue row={view.rows.find((row) => row.field === field)} />
              </Fact>
            ))}
            <Fact field="marks" label={t(FIELD_KEYS.marks)}>
              {marks.length === 0 ? (
                <span data-testid="step3-cast-no-marks" className="text-xs text-ink-subtle">
                  {t('rc3_s3cast_no_marks')}
                </span>
              ) : (
                <ul className="space-y-1">
                  {marks.map((row) => (
                    <li key={row.where}>
                      <FactValue row={row} />
                    </li>
                  ))}
                </ul>
              )}
            </Fact>
          </dl>
        </>
      )}

      {notes.length > 0 && (
        <section aria-label={t('rc3_s3cast_alike_title')} className="space-y-2">
          <h6 className="text-xs font-semibold text-status-draft">{t('rc3_s3cast_alike_title')}</h6>
          <ul className="space-y-2">
            {notes.map(({ own, other, alike }) => {
              const ownView = person.versions.find((v) => v.state.stateKey === own.stateKey);
              return (
                <li
                  key={`${own.stateKey}|${other.recordKey}|${other.stateKey}`}
                  data-testid="step3-cast-alike"
                  className="rounded-xl border border-status-draft/30 bg-status-draft/5 px-3 py-2 text-xs leading-relaxed text-ink"
                >
                  {person.versions.length > 1 && ownView && (
                    <span className="mr-1.5 rounded-full border border-line-strong px-1.5 text-[10px] text-ink-muted">
                      {versionName(ownView, language, t)}
                    </span>
                  )}
                  {interpolate(t('rc3_s3cast_alike'), {
                    name: sideName(people, other, language, t),
                    scenes: sceneWords(alike.scenes, sceneLabels, t),
                    facts: alike.same.map((fact) => factWord(fact, t)).join(', '),
                  })}{' '}
                  {t(alike.outfit === 'same' ? 'rc3_s3cast_alike_outfit_same' : 'rc3_s3cast_alike_outfit_open')}{' '}
                  {t(alike.marks === 'same' ? 'rc3_s3cast_alike_marks_same' : 'rc3_s3cast_alike_marks_none')}{' '}
                  {t('rc3_s3cast_alike_fix')}
                </li>
              );
            })}
          </ul>
        </section>
      )}
    </article>
  );
}

export function Step3CastSideBySide({
  records,
  cast,
  sceneLabels = {},
}: {
  records: Step3PageRecord[];
  cast?: UseRc3Step3Cast;
  /** A scene's place and time in words, by scene ID ("School — day"), from the script the page shows. */
  sceneLabels?: Record<string, string>;
}) {
  const { t } = useLanguage();
  const titleId = useId();
  const people = useMemo(() => personViews(records), [records]);
  const scenes = cast?.scenes ?? null;
  const alikes = useMemo(() => (scenes ? lookAlikes(people, scenes) : []), [people, scenes]);
  if (people.length === 0) return null;
  const pairs = alikes.length;

  return (
    <section aria-labelledby={titleId} data-testid="step3-cast" className="space-y-3 rounded-3xl border border-line bg-surface-raised/20 p-4">
      <div className="space-y-1">
        <h4 id={titleId} className="text-sm font-semibold text-ink">
          {t('rc3_s3cast_title')}
        </h4>
        <p className="max-w-4xl text-xs text-ink-muted">{t('rc3_s3cast_intro')}</p>
        {cast && (
          <div data-testid="step3-cast-state" className="flex flex-wrap items-center gap-2 text-xs">
            {cast.failure ? (
              <>
                <span className="text-status-failed">{t('rc3_s3cast_failed')}</span>
                <Button size="sm" variant="outline" disabled={cast.loading} onClick={() => void cast.reload()}>
                  {t('rc3_s3rec_read_again')}
                </Button>
              </>
            ) : !cast.hasRun ? (
              <span className="text-ink-muted">{t('rc3_s3cast_no_run')}</span>
            ) : scenes === null ? (
              <span className="text-ink-muted">{t('rc3_s3cast_checking')}</span>
            ) : pairs === 0 ? (
              <span className="text-ink-muted">{t('rc3_s3cast_none_alike')}</span>
            ) : (
              <span className="font-medium text-status-draft">{interpolate(t('rc3_s3cast_alike_count'), { count: pairs })}</span>
            )}
          </div>
        )}
      </div>
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
        {people.map((person) => (
          <CastCard
            key={person.record.recordKey}
            person={person}
            people={people}
            alikes={alikes}
            sceneLabels={sceneLabels}
          />
        ))}
      </div>
    </section>
  );
}
