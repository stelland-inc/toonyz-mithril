'use client';

import { useEffect, useState } from 'react';
import { Check, EyeOff, History, Loader2, Pencil, Plus, Sparkles } from 'lucide-react';

import { Button, Dialog, DialogContent, DialogDescription, DialogTitle, Field, Input, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { REASONS, type UseRc3Step3Records } from '../hooks/useRc3Step3Records';
import type { UsePicturePins } from '../hooks/usePicturePins';
import { useTranslateOnSave } from '../../hooks/useTranslateOnSave';
import { openFields, readableQuote, versionBase, versionOf, writtenText, type CharacterCard as Card } from '../utils/step3Cards';
import { LOOK_LISTS, numberedNames, type FactRow, type LookField } from '../utils/step3Records';
import type { Step3Op, Step3RecordList, Step3Text } from '../utils/step3RecordsApi';
import { FAILURE_KEYS, FIELD_KEYS, FactRowView, ListAdder, PicturePinLine, approvalText, versionName, type Editing } from './Step3CharacterRecords';

/**
 * Owner decisions 2026-12-19: what one character card asks and shows, beside that character's picture. The story's own
 * facts are on it already; for the rest the person writes them, or lets AI work them out. One press approves the card as
 * it stands. A change to an approved card asks first: correct it, or keep it and make a new version of the same person.
 */

/** A face the script keeps from the viewer: its sentence, whether pictures will hide the face, and the way to change it. */
export interface HiddenFace {
  quote: string;
  hidden: boolean;
  busy: boolean;
  onChange: (hidden: boolean) => void;
}

type Pending = { ops: Step3Op[]; field: FactRow['field'] };

/** What each kind of change is offered as, so a new version has a name before anything is typed. */
const VERSION_NAMES: Partial<Record<FactRow['field'], TranslationKey>> = {
  hairColour: 'rc3_card_version_hair',
  hairStyle: 'rc3_card_version_hair',
  outfit: 'rc3_card_version_outfit',
  accessories: 'rc3_card_version_outfit',
  marks: 'rc3_card_version_injury',
};

export function CharacterCard({
  card,
  records,
  cards,
  projectId,
  versions: versionsOn,
  pins,
  pictureOf,
  notes = [],
  hiddenFace,
  onApproved,
}: {
  card: Card;
  records: UseRc3Step3Records;
  /** Everyone's cards by script ID, so a quoted sentence says their names. */
  cards: Map<string, Card>;
  projectId: string;
  /** Whether versions of one person are on here (the server's outfit switch). */
  versions: boolean;
  pins?: UsePicturePins;
  pictureOf?: (cardId: string) => string | null;
  /** Who in the same scene looks too much like this person, in words. */
  notes?: string[];
  /** Set when the script hides this person's face, or the pictures do. */
  hiddenFace?: HiddenFace;
  /** The list as it is after an approval, so the page can go on to the drawings. */
  onApproved: (list: Step3RecordList, approvedNow: Card[]) => void;
}) {
  const { t, language } = useLanguage();
  const { save: translate } = useTranslateOnSave();
  const { person } = card;
  const { record } = person;
  const inUse = card.view.state.stateKey;
  const [shown, setShown] = useState(inUse);
  const [editing, setEditing] = useState<Editing>(null);
  const [pending, setPending] = useState<Pending | null>(null);
  const [writing, setWriting] = useState(false);
  const [typing, setTyping] = useState(false);
  useEffect(() => setShown(inUse), [inUse]);

  const view = person.versions.find((v) => v.state.stateKey === shown) ?? card.view;
  const base = versionBase(view.state);
  const ofThisAge = person.versions.filter((v) => versionBase(v.state) === base);
  const names = numberedNames(ofThisAge.map((v) => versionName(v, language, t)));
  const list = records.list;
  const may = record.changeable && Boolean(list?.available.change);
  const running = records.busy === record.recordKey || writing;
  const off = records.busy !== null || writing || !may;
  const open = openFields(view);
  const kept = list?.fill?.guesses?.[record.recordKey]?.[view.state.stateKey] ?? [];
  const filling = list?.fill?.status === 'running';
  const suggestions = [...person.shared, ...view.rows, ...view.lists].filter((row) => row.kind === 'suggestion').length;
  const from = list?.carried?.[record.recordKey];
  const failure = records.failure?.target === record.recordKey ? records.failure.why : null;
  const using = view.state.stateKey === inUse;

  /** A value typed in Korean also gets its English words, which the drawing reads best; without them it is kept as typed. */
  const withEnglish = async (ops: Step3Op[]): Promise<Step3Op[]> =>
    Promise.all(
      ops.map(async (op) => {
        if (!('text' in op) || !op.text?.ko || op.text.en) return op;
        const made = await translate(op.text.ko, 'image', projectId).catch(() => null);
        return made?.translated ? ({ ...op, text: { ...op.text, en: made.finalValue } } as Step3Op) : op;
      })
    );

  const send = async (run: (ops: Step3Op[]) => Promise<unknown>, ops: Step3Op[]) => {
    setWriting(true);
    try {
      await run(await withEnglish(ops));
    } finally {
      setWriting(false);
    }
  };

  const change = (row: Pick<FactRow, 'field'>) => (ops: Step3Op[]) => {
    const settled = view.approval !== 'notApproved' || Boolean(from);
    if (versionsOn && settled && versionOf(view, ops, { en: '-' })) return setPending({ ops, field: row.field });
    void send((made) => records.change(record, made, REASONS.change), ops);
  };

  const saveVersion = (label: Step3Text) => {
    if (!pending) return;
    setPending(null);
    void send(async (made) => {
      const op = versionOf(view, made, label);
      if (op) await records.addVersion(record, op);
    }, pending.ops);
  };

  const letAi = () =>
    void (open.some((field) => kept.includes(field))
      ? records.guess(record.recordKey, view.state.stateKey)
      : records.fill({ recordKeys: [record.recordKey], guess: true }));

  const approve = async () => {
    const after = await records.approveCard(record.recordKey, view.state.stateKey);
    if (after) onApproved(after, [card]);
  };

  const waits = view.canApprove || suggestions > 0 || (person.recordWaits && view.approval !== 'notApproved');

  return (
    <section data-testid="character-card" data-done={card.done} aria-label={t('rc3_card_title')} className="min-w-0 space-y-4">
      {(ofThisAge.length > 1 || from) && (
        <div className="space-y-2">
          {from && (
            <p className="flex items-center gap-1.5 text-xs text-ink-muted" data-testid="character-card-carried">
              <History aria-hidden className="size-3.5" />
              {from.episodeNumber
                ? interpolate(t('rc3_card_from_episode'), { n: from.episodeNumber })
                : interpolate(t('rc3_card_from_project'), { title: from.title ?? '' })}
            </p>
          )}
          {ofThisAge.length > 1 && (
            <div role="tablist" aria-label={t('rc3_s3rec_versions')} className="flex flex-wrap items-center gap-1.5">
              {ofThisAge.map((v, n) => (
                <button
                  key={v.state.stateKey}
                  type="button"
                  role="tab"
                  aria-selected={v === view}
                  onClick={() => {
                    setShown(v.state.stateKey);
                    setEditing(null);
                    setTyping(false);
                  }}
                  className={cn(
                    'inline-flex min-h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-brand-strong/60',
                    v === view ? 'border-brand-strong/40 bg-brand/15 text-ink' : 'border-line text-ink-muted hover:text-ink'
                  )}
                >
                  {v.state.stateKey === inUse && <Check aria-hidden className="size-3.5 text-status-completed" />}
                  {names[n]}
                </button>
              ))}
            </div>
          )}
          {!using && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-line bg-white/[0.03] px-3.5 py-2.5 text-small text-ink-muted">
              {interpolate(t('rc3_card_other_in_use'), { name: names[ofThisAge.findIndex((v) => v.state.stateKey === inUse)] ?? '' })}
              <Button size="sm" variant="secondary" disabled={off} onClick={() => void records.choose(record, view.state.stateKey)}>
                {t('rc3_card_use_this')}
              </Button>
            </div>
          )}
        </div>
      )}

      {may && open.length > 0 && (
        <div className="space-y-3 rounded-2xl border border-brand-strong/25 bg-brand/[0.07] p-4" data-testid="character-card-open">
          <p className="text-small leading-relaxed text-ink">
            {interpolate(t('rc3_card_not_in_script'), { fields: open.map((field) => t(FIELD_KEYS[field])).join(', ') })}
          </p>
          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="primary" disabled={off || filling} onClick={letAi} data-testid="character-card-ai">
              {filling ? <Loader2 aria-hidden className="animate-spin" /> : <Sparkles aria-hidden />}
              {t(filling ? 'rc3_card_ai_running' : 'rc3_card_ai')}
            </Button>
            <Button
              size="sm"
              variant="secondary"
              disabled={off}
              aria-expanded={typing}
              onClick={() => setTyping(!typing)}
            >
              <Pencil aria-hidden />
              {t('rc3_card_myself')}
            </Button>
          </div>
          {typing && (
            <OpenFields
              fields={open}
              disabled={off}
              onSave={(ops) => {
                setTyping(false);
                void send((made) => records.change(record, made, REASONS.change), ops);
              }}
              whereOf={(field) => `states.${view.state.stateKey}.${field}`}
            />
          )}
        </div>
      )}

      {hiddenFace && (
        <div
          data-testid="character-card-hidden-face"
          data-hidden={hiddenFace.hidden}
          className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-line bg-white/[0.03] px-4 py-3"
        >
          <div className="min-w-0 flex-1 space-y-1">
            <p className="flex items-center gap-2 text-small font-medium text-ink">
              <EyeOff aria-hidden className="size-4 shrink-0 text-ink-muted" />
              {t(hiddenFace.hidden ? 'rc3_card_face_hidden' : 'rc3_card_face_shown')}
            </p>
            {hiddenFace.quote && (
              <p className="text-xs leading-relaxed text-ink-muted">
                {interpolate(t('rc3_card_face_quote'), { quote: readableQuote(hiddenFace.quote, cards, language) })}
              </p>
            )}
          </div>
          <Button size="sm" variant="secondary" disabled={off || hiddenFace.busy} onClick={() => hiddenFace.onChange(!hiddenFace.hidden)}>
            {t(hiddenFace.hidden ? 'rc3_card_face_show' : 'rc3_card_face_hide')}
          </Button>
        </div>
      )}

      {notes.map((note) => (
        <p key={note} className="rounded-xl border border-status-draft/30 bg-status-draft/[0.06] px-3.5 py-2.5 text-xs leading-relaxed text-ink">
          {note}
        </p>
      ))}

      <ul className="rounded-2xl border border-line bg-white/[0.02] px-4">
        {[...view.rows.filter((row) => !person.shared.some((s) => s.field === row.field)), ...view.lists, ...person.shared].map((row) => (
          <FactRowView
            key={row.where}
            row={row}
            changeable={may}
            disabled={off}
            editing={editing}
            setEditing={setEditing}
            onOps={change(row)}
            inCard
            quoteOf={(quote) => readableQuote(quote, cards, language)}
          />
        ))}
      </ul>
      {may && (
        <div className="flex flex-wrap items-center gap-1.5">
          {LOOK_LISTS.map((field) => (
            <ListAdder
              key={field}
              field={field}
              base={`states.${view.state.stateKey}`}
              disabled={off}
              editing={editing}
              setEditing={setEditing}
              onOps={change({ field })}
            />
          ))}
          {versionsOn && view.approval !== 'notApproved' && (
            <NewVersion
              disabled={off}
              onMake={(label) =>
                void records.addVersion(record, { op: 'addState', kind: 'condition', modifies: base, label, look: {} })
              }
            />
          )}
        </div>
      )}

      {failure && (
        <p role="alert" className="text-small text-status-failed">
          {t(FAILURE_KEYS[failure])}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
        <p className="min-w-0 flex-1 text-small text-ink-muted" data-testid="character-card-state">
          {open.length > 0
            ? interpolate(t('rc3_card_left'), { n: open.length })
            : waits && view.approval === 'notApproved'
              ? t(suggestions > 0 ? 'rc3_card_check_guesses' : 'rc3_card_check')
              : approvalText(view, record, t)}
        </p>
        {may && waits && (
          <Button
            variant="primary"
            disabled={off || open.length > 0 || !list?.available.approve}
            onClick={() => void approve()}
            data-testid="character-card-approve"
          >
            {running ? <Loader2 aria-hidden className="animate-spin" /> : <Check aria-hidden />}
            {t('rc3_card_approve')}
          </Button>
        )}
      </div>
      {pins && view.approval !== 'notApproved' && using && (
        <PicturePinLine
          pins={pins}
          record={record}
          stateKey={view.state.stateKey}
          cardId={view.state.sheet?.cardId ?? null}
          pictureOf={pictureOf}
          disabled={off}
        />
      )}

      <ChangeDialog
        key={pending ? pending.field : 'closed'}
        pending={pending}
        name={names[ofThisAge.indexOf(view)] ?? ''}
        onClose={() => setPending(null)}
        onCorrect={() => {
          const ops = pending?.ops ?? [];
          setPending(null);
          void send((made) => records.change(record, made, REASONS.change), ops);
        }}
        onVersion={saveVersion}
      />
    </section>
  );
}

/** Everything the script leaves open, in one small form; what is left empty stays open. */
function OpenFields({
  fields,
  disabled,
  whereOf,
  onSave,
}: {
  fields: LookField[];
  disabled: boolean;
  whereOf: (field: LookField) => string;
  onSave: (ops: Step3Op[]) => void;
}) {
  const { t } = useLanguage();
  const [values, setValues] = useState<Partial<Record<LookField, string>>>({});
  const ops = fields.flatMap((field): Step3Op[] => {
    const text = writtenText(values[field] ?? '');
    return text ? [{ op: 'design', where: whereOf(field), text }] : [];
  });
  return (
    <form
      className="grid gap-3 border-t border-line pt-3 sm:grid-cols-2"
      data-testid="character-card-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (ops.length > 0) onSave(ops);
      }}
    >
      {fields.map((field, n) => (
        <Field key={field} label={t(FIELD_KEYS[field])}>
          <Input
            autoFocus={n === 0}
            value={values[field] ?? ''}
            onChange={(event) => setValues({ ...values, [field]: event.target.value })}
            maxLength={300}
          />
        </Field>
      ))}
      <div className="sm:col-span-2">
        <Button type="submit" size="sm" variant="primary" disabled={disabled || ops.length === 0}>
          {t('rc3_s3rec_save')}
        </Button>
      </div>
    </form>
  );
}

/** "Change this card, or make a new version of the same person?" Nothing is written before the answer. */
function ChangeDialog({
  pending,
  name,
  onClose,
  onCorrect,
  onVersion,
}: {
  pending: Pending | null;
  name: string;
  onClose: () => void;
  onCorrect: () => void;
  onVersion: (label: Step3Text) => void;
}) {
  const { t } = useLanguage();
  const [typed, setTyped] = useState(() => t((pending && VERSION_NAMES[pending.field]) || 'rc3_card_version_other'));
  const label = writtenText(typed);
  return (
    <Dialog open={pending !== null} onOpenChange={(next) => !next && onClose()}>
      <DialogContent className="max-w-lg" data-testid="character-change-dialog">
        <div className="space-y-5 p-6">
          <div className="space-y-2 pr-8">
            <DialogTitle className="font-display text-title-lg text-ink">{t('rc3_card_change_title')}</DialogTitle>
            <DialogDescription className="text-body text-ink-muted">
              {interpolate(t('rc3_card_change_body'), { name })}
            </DialogDescription>
          </div>
          <form
            className="space-y-3 rounded-2xl border border-brand-strong/30 bg-brand/[0.07] p-4"
            onSubmit={(event) => {
              event.preventDefault();
              if (label) onVersion(label);
            }}
          >
            <p className="text-small font-medium text-ink">{t('rc3_card_change_new')}</p>
            <p className="text-small text-ink-muted">{t('rc3_card_change_new_hint')}</p>
            <Field label={t('rc3_card_version_name')}>
              <Input value={typed} onChange={(event) => setTyped(event.target.value)} maxLength={80} />
            </Field>
            <Button type="submit" variant="primary" disabled={!label}>
              <Plus aria-hidden />
              {t('rc3_card_change_new_button')}
            </Button>
          </form>
          <div className="space-y-3 rounded-2xl border border-line p-4">
            <p className="text-small font-medium text-ink">{t('rc3_card_change_same')}</p>
            <p className="text-small text-ink-muted">{t('rc3_card_change_same_hint')}</p>
            <Button variant="secondary" onClick={onCorrect}>
              <Pencil aria-hidden />
              {t('rc3_card_change_same_button')}
            </Button>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** A new version started by hand: its name first, then what differs is written on its own card. */
function NewVersion({ disabled, onMake }: { disabled: boolean; onMake: (label: Step3Text) => void }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState('');
  const label = writtenText(typed);
  if (!open) {
    return (
      <Button size="sm" variant="ghost" disabled={disabled} onClick={() => setOpen(true)}>
        <Plus aria-hidden />
        {t('rc3_card_new_version')}
      </Button>
    );
  }
  return (
    <form
      className="flex w-full flex-wrap items-end gap-2 rounded-2xl border border-line p-3"
      onSubmit={(event) => {
        event.preventDefault();
        if (!label) return;
        setOpen(false);
        setTyped('');
        onMake(label);
      }}
    >
      <Field label={t('rc3_card_version_name')} hint={t('rc3_card_version_hint')} className="min-w-[14rem] flex-1">
        <Input autoFocus value={typed} onChange={(event) => setTyped(event.target.value)} maxLength={80} />
      </Field>
      <Button size="sm" type="submit" variant="primary" disabled={disabled || !label}>
        {t('rc3_s3rec_save')}
      </Button>
      <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>
        {t('rc3_s3rec_cancel')}
      </Button>
    </form>
  );
}
