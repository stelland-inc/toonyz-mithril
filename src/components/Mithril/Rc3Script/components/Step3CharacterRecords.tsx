'use client';

import { useId, useState } from 'react';
import { Loader2, Sparkles, UserRound } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { Disclosure, StatusPill, type StatusTone } from '@/features/studio/Workspace';
import { NativeSelect, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { stageKey } from '@/lib/rc3/voiceStages';
import { REASONS, START, type Step3Failure, type UseRc3Step3Records } from '../hooks/useRc3Step3Records';
import {
  acceptAllOps,
  addOutfitOp,
  approvalNames,
  genderChoice,
  numberedNames,
  personName,
  personViews,
  rowActions,
  rowOps,
  textIn,
  typedText,
  GENDER_CHOICES,
  GENDER_FIELD,
  HEIGHT_FIELD,
  heightLooksLikeMetres,
  heightText,
  LOOK_LISTS,
  type FactRow,
  type LookList,
  type PersonView,
  type Readiness,
  type RowKind,
  type VersionView,
} from '../utils/step3Records';
import type { Step3Op, Step3PageRecord, Step3Text } from '../utils/step3RecordsApi';
import { carriesSomething } from '../utils/step3Carried';
import { Step3Questions } from './Step3Questions';
import { cropStatus, pinStatus, type CropKind, type CropStatus } from '@/lib/rc4/picturePins';
import { pinTarget, type UsePicturePins } from '../hooks/usePicturePins';
import { anyEffect, NO_EFFECTS, type Step3DirectionState, type Step3Effects, type Step3Impact } from '@/lib/rc4/step3Impact';
import { Step3DownstreamPanel, Step3PersonImpactLine } from './Step3Downstream';

/**
 * Stream G wave 1 (S3-201): the character page on the Step 3 records. One card per person; inside it, one tab per
 * version (a life stage or a look), and every look value with where it came from. The PD types a value, accepts, edits or
 * rejects a suggestion, decides a design that differs from the story (the story's value stays beside it), and approves a
 * version. Shown only with the page switch on (`step3Records`); it changes no request for a picture.
 */

export const ORIGIN_KEYS: Record<RowKind, TranslationKey> = {
  stated: 'rc3_s3rec_origin_stated',
  design: 'rc3_s3rec_origin_design',
  suggestion: 'rc3_s3rec_origin_suggestion',
  notStated: 'rc3_s3rec_origin_not_stated',
  shared: 'rc3_s3rec_origin_shared',
  fromAge: 'rc3_s3rec_origin_from_age',
  differs: 'rc3_s3rec_origin_differs',
  conflict: 'rc3_s3rec_origin_conflict',
};

export const FIELD_KEYS: Record<FactRow['field'], TranslationKey> = {
  apparentAge: 'rc3_s3rec_field_apparentAge',
  hairColour: 'rc3_s3rec_field_hairColour',
  hairStyle: 'rc3_s3rec_field_hairStyle',
  eyes: 'rc3_s3rec_field_eyes',
  build: 'rc3_s3rec_field_build',
  outfit: 'rc3_s3rec_field_outfit',
  face: 'rc3_s3rec_field_face',
  skin: 'rc3_s3rec_field_skin',
  marks: 'rc3_s3rec_field_marks',
  accessories: 'rc3_s3rec_field_accessories',
  gender: 'rc3_s3rec_field_gender',
  height: 'rc3_s3rec_field_height',
};

/** C4: a gender choice in the page's words, by its English word (the stored text's). */
export const GENDER_KEYS: Record<string, TranslationKey> = {
  female: 'rc3_s3rec_gender_female',
  male: 'rc3_s3rec_gender_male',
};

/** What a row shows of a text: a gender in the page's words, anything else as written. */
export function shownText(row: Pick<FactRow, 'field'>, text: Step3Text | null | undefined, language: string, t: (key: TranslationKey) => string): string {
  const choice = row.field === GENDER_FIELD ? genderChoice(text) : null;
  return choice?.en ? t(GENDER_KEYS[choice.en]) : textIn(text, language);
}

export const READINESS: Record<Readiness, { key: TranslationKey; tone: StatusTone }> = {
  needsInformation: { key: 'rc3_s3rec_ready_needs', tone: 'blocked' },
  toReview: { key: 'rc3_s3rec_ready_review', tone: 'running' },
  ready: { key: 'rc3_s3rec_ready_ready', tone: 'ready' },
};

export const FAILURE_KEYS: Record<Step3Failure, TranslationKey> = {
  notAvailableYet: 'rc3_s3rec_fail_not_available',
  changedSince: 'rc3_s3rec_fail_changed',
  notAllowed: 'rc3_s3rec_fail_not_allowed',
  notAWriter: 'rc3_s3rec_fail_not_a_writer',
  notTaken: 'rc3_s3rec_fail_not_taken',
  busy: 'rc3_s3rec_fail_busy',
  unreadable: 'rc3_s3rec_read_failed',
  seriesNotYet: 'rc3_s3rec_fail_series',
  notReady: 'rc3_s3rec_fail_not_ready',
  noStory: 'rc3_s3rec_fail_no_story',
  noSpend: 'rc3_s3rec_fail_no_spend',
  failed: 'rc3_s3rec_fail_failed',
};

export const ORIGIN_TONE: Record<RowKind, string> = {
  stated: 'border-status-completed/30 text-status-completed',
  design: 'border-brand-strong/30 text-brand-strong',
  suggestion: 'border-status-draft/40 text-status-draft',
  notStated: 'border-line-strong text-ink-subtle',
  shared: 'border-line-strong text-ink-muted',
  fromAge: 'border-line-strong text-ink-muted',
  differs: 'border-status-failed/30 text-status-failed',
  conflict: 'border-status-failed/40 text-status-failed',
};

export type Editing = { where: string; mode: 'decide' | 'edit' | 'change' | 'differ' | 'add' } | null;

function RowEditor({
  label,
  initial,
  needsReason,
  disabled,
  onSave,
  onCancel,
}: {
  label: string;
  initial: string;
  needsReason: boolean;
  disabled: boolean;
  onSave: (value: string, reason: string) => void;
  onCancel: () => void;
}) {
  const { t } = useLanguage();
  const [value, setValue] = useState(initial);
  const [reason, setReason] = useState('');
  const ready = value.trim().length > 0 && (!needsReason || reason.trim().length > 0);
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready) onSave(value, reason);
      }}
    >
      <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-xs text-ink-muted">
        {interpolate(t('rc3_s3rec_value_label'), { field: label })}
        <input
          autoFocus
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="h-9 rounded-xl border border-line-strong bg-canvas/60 px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
        />
      </label>
      {needsReason && (
        <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-xs text-ink-muted">
          {t('rc3_s3rec_reason_label')}
          <input
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            className="h-9 rounded-xl border border-line-strong bg-canvas/60 px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          />
        </label>
      )}
      <Button size="sm" type="submit" disabled={disabled || !ready}>
        {t('rc3_s3rec_save')}
      </Button>
      <Button size="sm" type="button" variant="ghost" onClick={onCancel}>
        {t('rc3_s3rec_cancel')}
      </Button>
    </form>
  );
}

/** C4: a gender is chosen from the list, never typed, so the record keeps one of the texts the server allows. */
function GenderEditor({
  label,
  initial,
  needsReason,
  disabled,
  onSave,
  onCancel,
}: {
  label: string;
  initial: Step3Text | null;
  needsReason: boolean;
  disabled: boolean;
  onSave: (text: Step3Text, reason: string) => void;
  onCancel: () => void;
}) {
  const { t } = useLanguage();
  const [value, setValue] = useState(genderChoice(initial)?.en ?? '');
  const [reason, setReason] = useState('');
  const chosen = GENDER_CHOICES.find((choice) => choice.en === value) ?? null;
  const ready = chosen !== null && (!needsReason || reason.trim().length > 0);
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && chosen) onSave(chosen, reason);
      }}
    >
      <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-xs text-ink-muted">
        {interpolate(t('rc3_s3rec_value_label'), { field: label })}
        <NativeSelect size="sm" value={value} onChange={(event) => setValue(event.target.value)}>
          <option value="" disabled>
            {t('rc3_s3rec_gender_choose')}
          </option>
          {GENDER_CHOICES.map((choice) => (
            <option key={choice.en} value={choice.en}>
              {t(GENDER_KEYS[choice.en ?? ''])}
            </option>
          ))}
        </NativeSelect>
      </label>
      {needsReason && (
        <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-xs text-ink-muted">
          {t('rc3_s3rec_reason_label')}
          <input
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            className="h-9 rounded-xl border border-line-strong bg-canvas/60 px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          />
        </label>
      )}
      <Button size="sm" type="submit" disabled={disabled || !ready}>
        {t('rc3_s3rec_save')}
      </Button>
      <Button size="sm" type="button" variant="ghost" onClick={onCancel}>
        {t('rc3_s3rec_cancel')}
      </Button>
    </form>
  );
}

/** W6: a height in centimetres, saved as "<n> cm" in every language (the only form the server keeps). */
function HeightEditor({
  label,
  initial,
  needsReason,
  disabled,
  onSave,
  onCancel,
}: {
  label: string;
  initial: Step3Text | null;
  needsReason: boolean;
  disabled: boolean;
  onSave: (text: Step3Text, reason: string) => void;
  onCancel: () => void;
}) {
  const { t } = useLanguage();
  const [value, setValue] = useState((initial?.en ?? '').replace(/ cm$/, ''));
  const [reason, setReason] = useState('');
  const text = heightText(value);
  const ready = text !== null && (!needsReason || reason.trim().length > 0);
  return (
    <form
      className="mt-2 flex flex-wrap items-end gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (ready && text) onSave(text, reason);
      }}
      data-testid="height-editor"
    >
      <label className="flex min-w-[8rem] flex-col gap-1 text-xs text-ink-muted">
        {interpolate(t('rc3_s3rec_height_label'), { field: label })}
        <input
          inputMode="decimal"
          value={value}
          onChange={(event) => setValue(event.target.value)}
          className="h-9 w-28 rounded-xl border border-line-strong bg-canvas/60 px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          data-testid="height-input"
        />
        {heightLooksLikeMetres(value) && (
          <span className="text-status-failed" role="alert" data-testid="height-metres">
            {t('rc3_s3rec_height_metres')}
          </span>
        )}
      </label>
      {needsReason && (
        <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-xs text-ink-muted">
          {t('rc3_s3rec_reason_label')}
          <input
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            className="h-9 rounded-xl border border-line-strong bg-canvas/60 px-3 text-sm text-ink outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/60"
          />
        </label>
      )}
      <Button size="sm" type="submit" disabled={disabled || !ready} data-testid="height-save">
        {t('rc3_s3rec_save')}
      </Button>
      <Button size="sm" type="button" variant="ghost" onClick={onCancel}>
        {t('rc3_s3rec_cancel')}
      </Button>
      <p className="w-full text-xs text-ink-muted">{t('rc3_s3rec_height_hint')}</p>
    </form>
  );
}

export function FactRowView({
  row,
  changeable,
  disabled,
  editing,
  setEditing,
  onOps,
  inCard = false,
  quoteOf = (quote) => quote,
}: {
  row: FactRow;
  changeable: boolean;
  disabled: boolean;
  editing: Editing;
  setEditing: (editing: Editing) => void;
  onOps: (ops: Step3Op[]) => void;
  /** On the character card (`CharacterCard`): its one Approve takes every suggestion, so a row offers no Accept. */
  inCard?: boolean;
  /** How a story sentence is shown. */
  quoteOf?: (quote: string) => string;
}) {
  const { t, language } = useLanguage();
  const label = t(FIELD_KEYS[row.field]);
  const shown = shownText(row, row.value, language, t);
  const open = editing?.where === row.where ? editing : null;
  const actions = changeable ? rowActions(row).filter((action) => !inCard || action !== 'accept') : [];
  const button = (key: TranslationKey, run: () => void, variant: 'default' | 'outline' | 'ghost' = 'outline') => (
    <Button key={key} size="sm" variant={variant} disabled={disabled} onClick={run}>
      {t(key)}
    </Button>
  );
  return (
    <li data-testid="step3-fact-row" data-field={row.field} data-origin={row.kind} className="border-b border-line py-3 last:border-b-0">
      <div className="grid gap-x-3 gap-y-1.5 sm:grid-cols-[7.5rem_minmax(0,1fr)_auto] sm:items-start">
        <div className="text-sm font-medium text-ink">
          {label}
          {row.required && !inCard && <span className="block text-[11px] font-normal text-ink-subtle">{t('rc3_s3rec_required')}</span>}
        </div>
        <div className="min-w-0 space-y-1 text-sm">
          {row.kind === 'conflict' ? (
            <ul className="space-y-1">
              {row.choices.map((choice, n) => (
                <li key={n} className="flex flex-wrap items-center gap-2">
                  <span className="break-words text-ink">{shownText(row, choice, language, t)}</span>
                  {actions.includes('choose') &&
                    button('rc3_s3rec_choose', () => onOps([rowOps.choose(row, choice)]))}
                </li>
              ))}
            </ul>
          ) : (
            <p className={cn('break-words', shown ? 'text-ink' : 'text-ink-subtle')}>{shown || t('rc3_s3rec_no_value')}</p>
          )}
          {row.field === 'outfit' && row.kind !== 'conflict' && carriesSomething(row.value) && (
            // PV12-F1: a quiet note, never a block: a carried thing can change hands, so it is better its own accessory.
            <p data-testid="step3-carried-note" className="break-words text-xs text-ink-muted">
              {interpolate(t('rc3_s3rec_outfit_carries'), { field: t(FIELD_KEYS.accessories) })}
            </p>
          )}
          {row.quote && (
            <p className="break-words text-xs text-ink-muted">{interpolate(t('rc3_s3rec_quote'), { quote: quoteOf(row.quote) })}</p>
          )}
          {row.kind === 'differs' && (
            <p className="break-words text-xs text-ink-muted">
              {interpolate(t('rc3_s3rec_story_value'), { value: shownText(row, row.story, language, t) })}
              {row.reason ? ` · ${interpolate(t('rc3_s3rec_reason'), { reason: row.reason })}` : ''}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:justify-end">
          <span
            data-testid="step3-origin"
            className={cn('inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold', ORIGIN_TONE[row.kind])}
          >
            {t(inCard && row.kind === 'suggestion' ? 'rc3_card_guess' : ORIGIN_KEYS[row.kind])}
          </span>
          {!open && actions.includes('accept') && button('rc3_s3rec_accept', () => onOps([rowOps.accept(row)]), 'default')}
          {!open && actions.includes('edit') && button('rc3_s3rec_edit', () => setEditing({ where: row.where, mode: 'edit' }))}
          {!open && actions.includes('reject') && button('rc3_s3rec_reject', () => onOps([rowOps.reject(row)]), 'ghost')}
          {!open && actions.includes('decide') && button('rc3_s3rec_decide', () => setEditing({ where: row.where, mode: 'decide' }))}
          {!open && actions.includes('change') && button('rc3_s3rec_change', () => setEditing({ where: row.where, mode: 'change' }))}
          {!open && actions.includes('differ') && button('rc3_s3rec_differ', () => setEditing({ where: row.where, mode: 'differ' }), 'ghost')}
        </div>
      </div>
      {open && row.field === GENDER_FIELD && (
        <GenderEditor
          label={label}
          initial={open.mode === 'edit' || open.mode === 'change' ? row.value : null}
          needsReason={open.mode === 'differ'}
          disabled={disabled}
          onCancel={() => setEditing(null)}
          onSave={(text, reason) => {
            const op =
              open.mode === 'edit'
                ? rowOps.edit(row, text)
                : open.mode === 'differ'
                  ? rowOps.differ(row, text, reason.trim())
                  : rowOps.decide(row, text);
            setEditing(null);
            onOps([op]);
          }}
        />
      )}
      {open && row.field === HEIGHT_FIELD && (
        <HeightEditor
          label={label}
          initial={open.mode === 'edit' || open.mode === 'change' ? row.value : null}
          needsReason={open.mode === 'differ'}
          disabled={disabled}
          onCancel={() => setEditing(null)}
          onSave={(text, reason) => {
            const op =
              open.mode === 'edit'
                ? rowOps.edit(row, text)
                : open.mode === 'differ'
                  ? rowOps.differ(row, text, reason.trim())
                  : rowOps.decide(row, text);
            setEditing(null);
            onOps([op]);
          }}
        />
      )}
      {open && row.field !== GENDER_FIELD && row.field !== HEIGHT_FIELD && (
        <RowEditor
          label={label}
          initial={open.mode === 'edit' || open.mode === 'change' ? shown : ''}
          needsReason={open.mode === 'differ'}
          disabled={disabled}
          onCancel={() => setEditing(null)}
          onSave={(value, reason) => {
            const text = typedText(value, language);
            if (!text) return;
            const op =
              open.mode === 'edit'
                ? rowOps.edit(row, text)
                : open.mode === 'differ'
                  ? rowOps.differ(row, text, reason.trim())
                  : rowOps.decide(row, text);
            setEditing(null);
            onOps([op]);
          }}
        />
      )}
    </li>
  );
}

export function ListAdder({
  field,
  base,
  disabled,
  editing,
  setEditing,
  onOps,
}: {
  field: LookList;
  base: string;
  disabled: boolean;
  editing: Editing;
  setEditing: (editing: Editing) => void;
  onOps: (ops: Step3Op[]) => void;
}) {
  const { t, language } = useLanguage();
  const where = `${base}.${field}[+]`;
  const label = t(FIELD_KEYS[field]);
  if (editing?.where === where) {
    return (
      <RowEditor
        label={label}
        initial=""
        needsReason={false}
        disabled={disabled}
        onCancel={() => setEditing(null)}
        onSave={(value) => {
          const text = typedText(value, language);
          if (!text) return;
          setEditing(null);
          onOps([rowOps.add(field, base, text)]);
        }}
      />
    );
  }
  return (
    <Button size="sm" variant="ghost" disabled={disabled} onClick={() => setEditing({ where, mode: 'add' })}>
      {interpolate(t('rc3_s3rec_add'), { field: label })}
    </Button>
  );
}

export function versionName(view: VersionView, language: string, t: (key: TranslationKey) => string): string {
  const { state } = view;
  const own = state.ageCategory ? t(stageKey(state.ageCategory)) : textIn(state.label, language) || t('rc3_s3rec_version_unnamed');
  // CC-5 (outfit switch): an outfit is named with its age ("Adult · School uniform").
  if (!view.age) return own;
  const age = view.age.ageCategory ? t(stageKey(view.age.ageCategory)) : textIn(view.age.label, language);
  return age ? interpolate(t('rc3_s3rec_outfit_version'), { age, outfit: own }) : own;
}

/**
 * CC-5 (D-CC-1): add one more outfit to an age: its name and, if the owner wants, what is worn. It keeps everything
 * else of that age and is used only once the owner approves it, like any version.
 */
function OutfitAdder({ age, disabled, onOps }: { age: VersionView; disabled: boolean; onOps: (ops: Step3Op[]) => void }) {
  const { t, language } = useLanguage();
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [wearing, setWearing] = useState('');
  if (!open) {
    return (
      <Button size="sm" variant="ghost" disabled={disabled} onClick={() => setOpen(true)} data-testid="step3-outfit-add">
        {t('rc3_s3rec_outfit_add')}
      </Button>
    );
  }
  const label = typedText(name, language);
  return (
    <form
      data-testid="step3-outfit-form"
      className="w-full space-y-2 rounded-2xl border border-line p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!label) return;
        setOpen(false);
        setName('');
        setWearing('');
        onOps([addOutfitOp(age.state, label, typedText(wearing, language))]);
      }}
    >
      <p className="text-xs text-ink-muted">{t('rc3_s3rec_outfit_hint')}</p>
      <label className="flex flex-col gap-1 text-xs text-ink-muted">
        {t('rc3_s3rec_outfit_name')}
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          className="rounded-lg border border-line bg-surface px-2 py-1 text-sm text-ink"
        />
      </label>
      <label className="flex flex-col gap-1 text-xs text-ink-muted">
        {t('rc3_s3rec_outfit_wearing')}
        <input
          value={wearing}
          onChange={(event) => setWearing(event.target.value)}
          className="rounded-lg border border-line bg-surface px-2 py-1 text-sm text-ink"
        />
      </label>
      <div className="flex gap-2">
        <Button size="sm" type="submit" disabled={disabled || !label}>
          {t('rc3_s3rec_save')}
        </Button>
        <Button size="sm" variant="ghost" type="button" onClick={() => setOpen(false)}>
          {t('rc3_s3rec_cancel')}
        </Button>
      </div>
    </form>
  );
}

export function approvalText(view: VersionView, record: Step3PageRecord, t: (key: TranslationKey) => string): string {
  if (view.approval === 'approved') return interpolate(t('rc3_s3rec_approved'), { version: record.approvedVersion ?? '' });
  if (view.approval === 'changedSinceApproval') return t('rc3_s3rec_changed');
  return t('rc3_s3rec_not_approved');
}

/** CC-1: the picture the owner approved for this look, and the button that approves the one its sheet shows now. */
const PIN_LINES = {
  pinned: 'rc3_s3pin_pinned', changed: 'rc3_s3pin_changed', old: 'rc3_s3pin_old', none: 'rc3_s3pin_none',
} as const;
const PIN_FAILURES: Record<string, TranslationKey> = {
  drawn_from_an_older_version: 'rc3_s3pin_failed_older',
  drawn_from_another_record: 'rc3_s3pin_failed_other',
  state_has_no_sheet: 'rc3_s3pin_no_sheet_linked',
  sheet_has_no_picture: 'rc3_s3pin_failed_no_sheet',
  sheet_changed: 'rc3_s3pin_failed_changed',
  record_changed: 'rc3_s3pin_failed_changed',
};

const CROP_LINES: Record<CropStatus, TranslationKey> = {
  none: 'rc3_s3crops_none',
  waiting: 'rc3_s3crops_waiting',
  approved: 'rc3_s3crops_approved',
  approvedNewCut: 'rc3_s3crops_new_cut',
  whole: 'rc3_s3crops_whole',
  rejected: 'rc3_s3crops_rejected',
};

const CROP_KIND_LABELS: Record<CropKind, TranslationKey> = {
  face: 'rc3_s3crops_face',
  body: 'rc3_s3crops_body',
  torso: 'rc3_s3crops_torso',
};

const CROP_FAILURES: Record<string, TranslationKey> = {
  crop_failed: 'rc3_s3crops_failed_cut',
  crops_changed: 'rc3_s3crops_failed_changed',
  crops_unreadable: 'rc3_s3crops_failed_changed',
  sheet_changed: 'rc3_s3pin_failed_changed',
  cut_changed: 'rc3_s3crops_failed_changed',
  no_pin: 'rc3_s3crops_failed_changed',
};

/**
 * CC-2: the crops of a pinned picture, shown only while the pin is current (`pinned`). Drawing uses only the crops the
 * owner approves here; it never cuts crops itself, and a person without approved crops holds the shot.
 */
function PinCropsLine({
  pins,
  record,
  stateKey,
  pinnedImage,
  disabled,
}: {
  pins: UsePicturePins;
  record: Step3PageRecord;
  stateKey: string;
  pinnedImage: string;
  disabled: boolean;
}) {
  const { t } = useLanguage();
  const pin = pins.pins.find((p) => p.recordKey === record.recordKey && p.stateKey === stateKey);
  const status = cropStatus(pin);
  const cut = pin?.crops?.cut ?? null;
  const shown = status === 'approved' || status === 'rejected' ? pin?.crops?.decision?.refs ?? {} : cut?.refs ?? {};
  // A cut not decided yet (waiting, or waiting beside approved crops or the whole picture).
  const pending = cut && cut.cutId !== pin?.crops?.decision?.cutId ? cut : null;
  const busy = pins.busy !== null;
  return (
    <div className="space-y-1" data-testid="step3-pin-crops" data-crops={status}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {(['face', 'body', 'torso'] as CropKind[]).map((kind) =>
            shown[kind] ? (
              // eslint-disable-next-line @next/next/no-img-element -- a small preview of the exact crop to be approved
              <img
                key={kind}
                src={shown[kind]}
                alt={t(CROP_KIND_LABELS[kind])}
                title={t(CROP_KIND_LABELS[kind])}
                className="size-10 rounded-md border border-line object-contain"
              />
            ) : null
          )}
          <p className={cn('text-xs', status === 'approved' || status === 'approvedNewCut' || status === 'whole' ? 'text-ink-muted' : 'text-status-draft')}>
            {t(CROP_LINES[status])}
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {pending && (status === 'waiting' || status === 'approvedNewCut' || status === 'whole') && (
            <>
              <Button
                size="sm"
                variant="default"
                disabled={disabled || busy}
                onClick={() => void pins.decideCrops(record.recordKey, stateKey, pending.cutId, 'approved')}
              >
                {t('rc3_s3crops_approve')}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={disabled || busy}
                onClick={() => void pins.decideCrops(record.recordKey, stateKey, pending.cutId, 'rejected')}
              >
                {t('rc3_s3crops_reject')}
              </Button>
            </>
          )}
          <Button
            size="sm"
            variant={status === 'none' ? 'default' : 'outline'}
            disabled={disabled || busy}
            onClick={() => void pins.cutCrops(record.recordKey, stateKey, pinnedImage, status !== 'none')}
          >
            {t(status === 'none' ? 'rc3_s3crops_cut' : 'rc3_s3crops_cut_again')}
          </Button>
          {(status === 'none' || status === 'waiting' || status === 'rejected') && (
            // Phase review M-2: when the crops cannot be cut, or none suits, the owner may send the whole picture.
            <Button size="sm" variant="ghost" disabled={disabled || busy} onClick={() => void pins.sendWhole(record.recordKey, stateKey, pinnedImage)}>
              {t('rc3_s3crops_use_whole')}
            </Button>
          )}
        </div>
      </div>
    </div>
  );
}

export function PicturePinLine({
  pins,
  record,
  stateKey,
  cardId,
  pictureOf,
  disabled,
}: {
  pins: UsePicturePins;
  record: Step3PageRecord;
  stateKey: string;
  cardId: string | null;
  pictureOf?: (cardId: string) => string | null;
  disabled: boolean;
}) {
  const { t } = useLanguage();
  // Review H-1: the picture the owner sees is the one sent as the precondition; the server refuses if it changed.
  const current = cardId && pictureOf ? pictureOf(cardId) : null;
  const status = pinStatus(pins.pins, record.recordKey, stateKey, record.approvedVersion, current);
  const target = pinTarget(record.recordKey, stateKey);
  const failed = pins.failure?.target === target ? pins.failure.code : null;
  if (!cardId) {
    return (
      <p className="border-t border-line pt-3 text-xs text-status-draft" data-testid="step3-picture-pin" data-pin="unlinked">
        {t('rc3_s3pin_no_sheet_linked')}
      </p>
    );
  }
  return (
    <div className="space-y-1 border-t border-line pt-3" data-testid="step3-picture-pin" data-pin={status}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {current && (
            // eslint-disable-next-line @next/next/no-img-element -- a small preview of the exact picture to be approved
            <img src={current} alt={t('rc3_s3pin_preview')} className="size-10 rounded-md border border-line object-cover" />
          )}
          <p className={cn('text-xs', status === 'pinned' ? 'text-ink-muted' : 'text-status-draft')}>
            {interpolate(t(PIN_LINES[status]), { version: record.approvedVersion ?? '' })}
          </p>
        </div>
        <Button
          size="sm"
          variant={status === 'pinned' ? 'outline' : 'default'}
          disabled={disabled || pins.busy !== null || !current || record.approvedVersion === null}
          onClick={() => {
            if (current && record.approvedVersion !== null) {
              void pins.pin(record.recordKey, stateKey, current, record.approvedVersion);
            }
          }}
        >
          {pins.busy === target && <Loader2 className="mr-1 size-3.5 animate-spin" aria-hidden />}
          {t('rc3_s3pin_button')}
        </Button>
      </div>
      {pins.cropsOn && status === 'pinned' && current && (
        <PinCropsLine pins={pins} record={record} stateKey={stateKey} pinnedImage={current} disabled={disabled} />
      )}
      {failed && (
        <p role="alert" className="text-xs text-status-failed">
          {t(PIN_FAILURES[failed] ?? CROP_FAILURES[failed] ?? 'rc3_s3pin_failed')}
        </p>
      )}
    </div>
  );
}

function PersonCard({
  person,
  records,
  disabled,
  failure,
  pins,
  pictureOf,
  impact,
  outfits = false,
}: {
  person: PersonView;
  records: UseRc3Step3Records;
  disabled: boolean;
  failure: Step3Failure | null;
  pins?: UsePicturePins;
  pictureOf?: (cardId: string) => string | null;
  /** CC-14: CC-3's verdict on the direction in use, only while CC-3's switch is on (absent: nothing is said). */
  impact?: Step3Impact | null;
  /** CC-5: the outfit switch (outfits may be added to an age; a version that needs information cannot be approved). */
  outfits?: boolean;
}) {
  const { t, language } = useLanguage();
  const { record } = person;
  const [open, setOpen] = useState(0);
  const [editing, setEditing] = useState<Editing>(null);
  const view = person.versions[Math.min(open, person.versions.length - 1)] ?? null;
  const versionNames = numberedNames(person.versions.map((v) => versionName(v, language, t)));
  const running = records.busy === record.recordKey;
  const off = disabled || records.busy !== null || !record.changeable;
  const name = personName(record, language) || t('rc3_s3rec_unnamed');
  const role = record.content?.role?.value;
  const roleKey: TranslationKey | null =
    role === 'main' ? 'rc3_sheets_role_main' : role === 'supporting' ? 'rc3_sheets_role_supporting' : role === 'extra' ? 'rc3_sheets_role_extra' : null;
  const onOps = (ops: Step3Op[]) => void records.change(record, ops, REASONS.change);
  const status = READINESS[person.readiness];
  const titleId = useId();

  return (
    <article
      aria-labelledby={titleId}
      data-testid="step3-person"
      data-fix-id={`person:${record.recordKey}`}
      tabIndex={-1}
      className="min-w-0 overflow-clip rounded-3xl border border-line bg-surface-raised/40 shadow-card"
    >
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <UserRound aria-hidden className="size-4 text-ink-subtle" />
          <h4 id={titleId} className="break-words text-base font-semibold text-ink">
            {name}
          </h4>
          {roleKey && (
            <span className="rounded-full border border-line-strong px-2 py-0.5 text-[11px] text-ink-muted">{t(roleKey)}</span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {running && <Loader2 aria-label={t('rc3_s3rec_saving')} className="size-4 animate-spin text-brand-strong" />}
          <StatusPill tone={status.tone} testId="step3-person-status">
            {t(status.key)}
          </StatusPill>
        </div>
      </header>

      <div className="space-y-4 px-5 py-4">
        {!record.changeable && <p className="text-xs text-ink-muted">{t('rc3_s3rec_read_only')}</p>}
        {impact !== undefined && <Step3PersonImpactLine impact={impact} person={person} />}
        {failure && (
          <p role="alert" className="text-sm text-status-failed">
            {t(FAILURE_KEYS[failure])}
          </p>
        )}

        {person.shared.length > 0 && (
          <section aria-label={t('rc3_s3rec_shared_title')} className="space-y-1">
            <h5 className="text-xs font-semibold uppercase tracking-wide text-ink-subtle">{t('rc3_s3rec_shared_title')}</h5>
            <ul>
              {person.shared.map((row) => (
                <FactRowView
                  key={row.where}
                  row={row}
                  changeable={record.changeable}
                  disabled={off}
                  editing={editing}
                  setEditing={setEditing}
                  onOps={onOps}
                />
              ))}
            </ul>
          </section>
        )}
        {person.recordWaits && record.pendingVersion !== null && (
          <Button size="sm" variant="outline" disabled={off} onClick={() => void records.approve(record, ['record'])}>
            {t('rc3_s3rec_approve_person')}
          </Button>
        )}

        {person.versions.length === 0 && <p className="text-sm text-ink-muted">{t('rc3_s3rec_no_versions')}</p>}
        {person.versions.length > 0 && (
          <div role="tablist" aria-label={t('rc3_s3rec_versions')} className="flex flex-wrap gap-2">
            {person.versions.map((v, n) => (
              <button
                key={v.state.stateKey}
                type="button"
                role="tab"
                aria-selected={v === view}
                onClick={() => {
                  setOpen(n);
                  setEditing(null);
                }}
                className={cn(
                  'inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium',
                  v === view ? 'border-brand-strong/40 bg-brand/15 text-ink' : 'border-line text-ink-muted hover:text-ink'
                )}
              >
                {versionNames[n]}
                <span className="text-ink-subtle">· {t(READINESS[v.readiness].key)}</span>
              </button>
            ))}
          </div>
        )}

        {view && (
          <section role="tabpanel" data-testid="step3-version" data-readiness={view.readiness} className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-sm text-ink" data-testid="step3-version-status">
                {t(READINESS[view.readiness].key)}
                {view.missing.length > 0 && (
                  <span className="text-ink-muted">
                    {' · '}
                    {interpolate(t('rc3_s3rec_missing'), {
                      fields: view.missing.map((field) => t(FIELD_KEYS[field])).join(', '),
                    })}
                  </span>
                )}
              </p>
              <p className="text-xs text-ink-muted" data-testid="step3-version-approval">
                {approvalText(view, record, t)}
              </p>
            </div>
            <ul>
              {view.rows.map((row) => (
                <FactRowView
                  key={row.where}
                  row={row}
                  changeable={record.changeable}
                  disabled={off}
                  editing={editing}
                  setEditing={setEditing}
                  onOps={onOps}
                />
              ))}
              {view.lists.map((row) => (
                <FactRowView
                  key={row.where}
                  row={row}
                  changeable={record.changeable}
                  disabled={off}
                  editing={editing}
                  setEditing={setEditing}
                  onOps={onOps}
                />
              ))}
            </ul>
            {record.changeable && (
              <div className="flex flex-wrap gap-2">
                {outfits && view.state.kind === 'age' && <OutfitAdder age={view} disabled={off} onOps={onOps} />}
                {LOOK_LISTS.map((field) => (
                  <ListAdder
                    key={field}
                    field={field}
                    base={`states.${view.state.stateKey}`}
                    disabled={off}
                    editing={editing}
                    setEditing={setEditing}
                    onOps={onOps}
                  />
                ))}
              </div>
            )}
            <div className="flex flex-wrap gap-2 border-t border-line pt-3">
              {record.changeable && acceptAllOps(view).length > 0 && (
                <Button size="sm" variant="outline" disabled={off} onClick={() => onOps(acceptAllOps(view))}>
                  {t('rc3_s3rec_accept_all')}
                </Button>
              )}
              {view.canApprove && (
                <Button
                  size="sm"
                  disabled={off || (outfits && (view.readiness === 'needsInformation' || view.ageFirst || view.personFirst))}
                  onClick={() => void records.approve(record, approvalNames(view, record).named)}
                >
                  {t('rc3_s3rec_approve_version')}
                </Button>
              )}
            </div>
            {outfits && view.canApprove && view.readiness === 'needsInformation' && (
              <p className="text-xs text-ink-muted" data-testid="step3-approve-needs-information">
                {t('rc3_s3rec_approve_needs_information')}
              </p>
            )}
            {outfits && view.canApprove && view.readiness !== 'needsInformation' && view.ageFirst && (
              <p className="text-xs text-ink-muted" data-testid="step3-approve-age-first">
                {t('rc3_s3rec_approve_age_first')}
              </p>
            )}
            {outfits && view.canApprove && view.readiness !== 'needsInformation' && !view.ageFirst && view.personFirst && (
              <p className="text-xs text-ink-muted" data-testid="step3-approve-person-first">
                {t('rc3_s3rec_approve_person_first')}
              </p>
            )}
            {view.canApprove && approvalNames(view, record).withPerson && (
              <p className="text-xs text-ink-muted" data-testid="step3-approve-with-person">
                {t('rc3_s3rec_approve_with_person')}
              </p>
            )}
            {pins && view.approval !== 'notApproved' && (
              <PicturePinLine
                pins={pins}
                record={record}
                stateKey={view.state.stateKey}
                cardId={view.state.sheet?.cardId ?? null}
                pictureOf={pictureOf}
                disabled={off}
              />
            )}
          </section>
        )}
      </div>
    </article>
  );
}

/**
 * First records (M1V-D1, CD-79): with no record yet and changes allowed, one action makes the project's first records from
 * what it already has (the characters the script names, the sheets already drawn). Nothing is approved by it. After it,
 * the list is read again, so the cards and the questions show through the components above.
 */
/**
 * FRR-2, FRR-8 (CD-81), review PLR-2, PLR-3: what of the last start was not written, one plain line for each reason
 * (counts only), or nothing. The first two the next start does ("try again"); the others it cannot.
 */
const PARTIAL_LINES = [
  ['records', 'rc3_s3rec_start_partial_records'],
  ['links', 'rc3_s3rec_start_partial_links'],
  ['linksRefused', 'rc3_s3rec_start_partial_links_refused'],
  ['questions', 'rc3_s3rec_start_partial_questions'],
  ['places', 'rc3_s3rec_start_partial_places'],
  ['otherKind', 'rc3_s3rec_start_partial_other_kind'],
  ['unmatched', 'rc3_s3rec_start_partial_unmatched'],
] as const;

type PartialPart = (typeof PARTIAL_LINES)[number][0];

/**
 * PLR-5: a count as a whole number, whatever the server sent: a missing or unreadable count is none, never NaN; a server
 * of before CD-81 sent `linkIds` where `links` is now.
 */
function countOf(left: unknown, part: PartialPart): number {
  const said = (left ?? {}) as Record<string, unknown>;
  const value = part === 'links' && said.links === undefined ? said.linkIds : said[part];
  return typeof value === 'number' && Number.isFinite(value) && value > 0 ? Math.floor(value) : 0;
}

function PartialLine({ records }: { records: UseRc3Step3Records }) {
  const { t } = useLanguage();
  const started = records.started;
  if (!started || records.busy === START) return null;
  const left = started.answer?.notWritten;
  const lines = PARTIAL_LINES.map(([part, key]) => [part, key, countOf(left, part)] as const).filter(([, , n]) => n > 0);
  if (lines.length === 0) return null;
  return (
    <div data-testid="step3-start-partial" className="space-y-1 text-sm text-status-draft">
      {lines.map(([part, key, count]) => (
        <p key={part}>{interpolate(t(key), { count })}</p>
      ))}
    </div>
  );
}

/** FRR-1/FRR-5: with records there, the start can be run again (it completes what a start left undone). */
function StartAgain({ records }: { records: UseRc3Step3Records }) {
  const { t } = useLanguage();
  const running = records.busy === START;
  const failure = records.failure?.target === START ? records.failure.why : null;
  return (
    <div data-testid="step3-start-again" className="flex flex-wrap items-center justify-end gap-2 px-1">
      <PartialLine records={records} />
      {failure && (
        <p role="alert" className="text-sm text-status-failed">
          {t(FAILURE_KEYS[failure])}
        </p>
      )}
      <Button size="sm" variant="ghost" disabled={records.busy !== null} onClick={() => void records.start()}>
        {running ? <Loader2 aria-hidden className="size-4 animate-spin" /> : <Sparkles aria-hidden className="size-4" />}
        {running ? t('rc3_s3rec_starting') : t('rc3_s3rec_start_again')}
      </Button>
    </div>
  );
}

function StartRecords({ records }: { records: UseRc3Step3Records }) {
  const { t } = useLanguage();
  const running = records.busy === START;
  const failure = records.failure?.target === START ? records.failure.why : null;
  const nothing =
    records.started !== null && records.started.outcome === 'nothing_new' && !running && (records.list?.questions.length ?? 0) === 0;
  return (
    <div
      data-testid="step3-start"
      className="space-y-3 rounded-3xl border border-dashed border-line-strong px-6 py-6 text-center"
    >
      <p className="mx-auto max-w-2xl text-sm text-ink-muted">{t('rc3_s3rec_start_intro')}</p>
      <Button size="sm" disabled={records.busy !== null} onClick={() => void records.start()}>
        {running ? <Loader2 aria-hidden className="size-4 animate-spin" /> : <Sparkles aria-hidden className="size-4" />}
        {running ? t('rc3_s3rec_starting') : t('rc3_s3rec_start')}
      </Button>
      {nothing && !failure && <p className="text-sm text-ink-muted">{t('rc3_s3rec_start_nothing')}</p>}
      <PartialLine records={records} />
      {failure && (
        <p role="alert" className="text-sm text-status-failed">
          {t(FAILURE_KEYS[failure])}
        </p>
      )}
    </div>
  );
}

export function Step3CharacterRecords({
  records,
  pins,
  pictureOf,
  effects = NO_EFFECTS,
  impact = null,
  direction = 'none',
  outfits = false,
  onCards,
}: {
  records: UseRc3Step3Records;
  /**
   * Owner decision 2026-12-19: the people whose card the page shows with their drawing (`CharacterCard`). Given, this
   * section holds only the rest, folded: people of other episodes, and what the approvals reach later on.
   */
  onCards?: ReadonlySet<string>;
  /** CC-1: the owner's picture pins (only with the picture pins switch). */
  pins?: UsePicturePins;
  /** CC-1: the picture a sheet card shows now, by its document ID. */
  pictureOf?: (cardId: string) => string | null;
  /** CC-14: the character-identity effects that run (`step3EffectsOf`); none by default, and the page is as before. */
  effects?: Step3Effects;
  /** CC-14: CC-3's verdict on the direction in use (with `effects.staleness`). */
  impact?: Step3Impact | null;
  /** CC-14: what the page knows about the direction later steps use now (review M-1). */
  direction?: Step3DirectionState;
  /** CC-5: the outfit switch (`outfitStates` in the config); off by default, and the page is as before. */
  outfits?: boolean;
}) {
  const { t, language } = useLanguage();
  const { list } = records;
  const people = list ? personViews(list.records, { outfits }) : [];
  const unreadable = list ? list.records.filter((r) => !r.readable).length : 0;
  const failureFor = (target: string) => (records.failure?.target === target ? records.failure.why : null);
  const questionFailure =
    records.failure && records.failure.target !== START && list && !list.records.some((r) => r.recordKey === records.failure?.target)
      ? records.failure.why
      : null;
  const startable = list !== null && list.records.length === 0 && list.available.start;
  const startAgain = list !== null && list.records.length > 0 && list.available.start;
  const shown = onCards ? people.filter((person) => !onCards.has(person.record.recordKey)) : people;

  const downstream = list && people.length > 0 && (
    <Step3DownstreamPanel
      effects={effects}
      impact={impact}
      direction={direction}
      people={people}
      pins={effects.pins && pins ? pins.pins : null}
      pictureOf={pictureOf}
      nameOf={(recordKey) => {
        // Any record of the list (a person or an item); one the page cannot read is not named.
        const record = list.records.find((r) => r.recordKey === recordKey && r.readable);
        return record ? personName(record, language) || t('rc3_s3rec_unnamed') : '';
      }}
      lookName={(person, view) => {
        const name = personName(person.record, language) || t('rc3_s3rec_unnamed');
        const names = numberedNames(person.versions.map((v) => versionName(v, language, t)));
        return person.versions.length > 1 ? `${name} (${names[person.versions.indexOf(view)]})` : name;
      }}
    />
  );
  const cards = shown.map((person) => (
    <PersonCard
      key={person.record.recordKey}
      person={person}
      records={records}
      disabled={false}
      failure={failureFor(person.record.recordKey)}
      pins={pins}
      pictureOf={pictureOf}
      impact={effects.staleness && direction === 'inUse' ? impact : undefined}
      outfits={outfits}
    />
  ));

  if (onCards) {
    return (
      <section data-testid="step3-records" className="space-y-3">
        {downstream}
        {startAgain && <StartAgain records={records} />}
        {unreadable > 0 && (
          <p className="px-1 text-xs text-ink-muted">{interpolate(t('rc3_s3rec_unreadable'), { count: unreadable })}</p>
        )}
        {list?.more && <p className="px-1 text-xs text-ink-muted">{t('rc3_s3rec_more')}</p>}
        {cards.length > 0 && (
          <Disclosure title={interpolate(t('rc3_card_elsewhere'), { n: cards.length })} bodyClassName="space-y-4 p-5">
            {cards}
          </Disclosure>
        )}
      </section>
    );
  }

  return (
    <section aria-labelledby="step3-records-title" data-testid="step3-records" className="space-y-4">
      <div className="space-y-1 px-1">
        <h3 id="step3-records-title" className="text-sm font-semibold text-ink">
          {t('rc3_s3rec_title')}
        </h3>
        {/* CC-14: with a character-identity switch on, what is approved here does reach later steps, so the old
            "does not change what is sent yet" is not said. */}
        <p className="max-w-4xl text-sm text-ink-muted" data-testid="step3-records-intro">
          {t(anyEffect(effects) ? 'rc3_s3fx_intro' : 'rc3_s3rec_intro')}
        </p>
      </div>
      {!list && records.loading && <p className="px-1 text-sm text-ink-muted">{t('rc3_s3rec_loading')}</p>}
      {records.readFailure && (
        <div role="alert" className="flex flex-wrap items-center gap-2 px-1 text-sm text-status-failed">
          {t('rc3_s3rec_read_failed')}
          <Button size="sm" variant="outline" onClick={() => void records.reload()}>
            {t('rc3_s3rec_read_again')}
          </Button>
        </div>
      )}
      {list && (
        <>
          {questionFailure && (
            <p role="alert" className="px-1 text-sm text-status-failed">
              {t(FAILURE_KEYS[questionFailure])}
            </p>
          )}
          <Step3Questions
            questions={list.questions}
            records={list.records}
            busy={records.busy}
            disabled={false}
            onAnswer={(id, reply, ids) => void records.answer(id, reply, ids)}
          />
          {startable && <StartRecords records={records} />}
          {startAgain && <StartAgain records={records} />}
          {people.length === 0 && !startable && (
            <p className="rounded-3xl border border-dashed border-line-strong px-6 py-6 text-center text-sm text-ink-muted">
              {t('rc3_s3rec_empty')}
            </p>
          )}
          {unreadable > 0 && (
            <p className="px-1 text-xs text-ink-muted">{interpolate(t('rc3_s3rec_unreadable'), { count: unreadable })}</p>
          )}
          {list.more && <p className="px-1 text-xs text-ink-muted">{t('rc3_s3rec_more')}</p>}
          {downstream}
          <div className="space-y-4">
            {cards}
          </div>
        </>
      )}
    </section>
  );
}
