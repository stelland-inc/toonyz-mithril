'use client';

import { useRef, useState } from 'react';
import { ChevronDown, ImagePlus, Loader2, PencilLine, RotateCcw, X } from 'lucide-react';

import { Button, Collapse, Field, Textarea, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3VariantAnchorDetails } from '@/lib/rc3/rc3Identity';
import type { PromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import type { Rc3IdentityListState } from '../hooks/useRc3Identity';
import { MAX_REFERENCES, type Rc3IdentityNotice, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { sheetPromptCheck } from '../utils/language';
import { Rc3LanguageFlag, Rc3ReadingText } from './Rc3Reading';
import { spellId } from '../utils/entityLabels';
import { drawActionKey, promptBasisOf, type Rc3SheetRow } from '../utils/sheets';

type SheetActions = Pick<
  UseRc3Sheets,
  | 'defaultPrompt'
  | 'nextDrawing'
  | 'recordLook'
  | 'saveDescription'
  | 'descriptionUnchanged'
  | 'savePrompt'
  | 'rebuildPrompt'
  | 'unsavedPrompt'
  | 'promptUnchanged'
  | 'addReferences'
  | 'removeReference'
>;

interface Props {
  row: Rc3SheetRow;
  actions: SheetActions;
  /** A draw or another edit is running on this row. */
  busy?: boolean;
  /** #1010 D8: the step's reading layer and its "show original" toggle. Absent: no reading. */
  reading?: PromptReadingTranslation;
  showOriginal?: boolean;
  /**
   * M0 CP1.2: the project's identity list as the page holds it (identity assets on), so the card shows the identity
   * reference and the sentence the next draw adds. Absent or null: no anchor is shown, as no anchor is known.
   */
  identityList?: Rc3IdentityList | null;
  /**
   * M0 CP1.3: where the page's identity list stands (identity assets on; absent when off), so a character card says
   * when its link is still being read or could not be read, instead of showing nothing.
   */
  identityState?: Rc3IdentityListState;
  /**
   * M0 CP1.3: what the row's last Draw did with its identity reference, when the card could not show it beforehand
   * (S3-005 final pass: history only; the next drawing is described from the current list and uploads).
   */
  identityNotice?: Rc3IdentityNotice;
  /** The name the page shows for a character card, by ID (never a raw ID); absent or unknown: the sentence's name. */
  nameOf?: (entityId: string) => string | undefined;
  /**
   * Step 3 raw-ID follow-up (E2): how a base outside the page with no sheet name is spelled out. Absent: `spellId`, as
   * before. Only the name shown changes; the sentence the drawing sends is unchanged.
   */
  spellName?: (entityId: string) => string;
  /**
   * S3-004b fix pass (B1): an Accept of the prompt guard's suggestion is running for this row: the description box is
   * locked until it ends, so typing done meanwhile can never be replaced by the text it saves.
   */
  descriptionLocked?: boolean;
}

/**
 * Per-row edit area of the RC3 sheets step (#1000): description, the exact image prompt the
 * next draw sends, and (characters and items) reference images. Every box saves on blur. The
 * description box is keyed by what it shows, so it picks up a saved value without a draft state;
 * the prompt box is a controlled field (S3-005 review R-2), so the PD's text outlives what changes
 * underneath it.
 */
// #1097 D14: which picture of the base a drawing goes with, as the card and the last-drawing notice name it.
const ANCHOR_SOURCE: Record<Rc3VariantAnchorDetails['source'], TranslationKey> = {
  face: 'rc3_sheets_identity_face',
  torso: 'rc3_sheets_identity_torso',
  sheet: 'rc3_sheets_identity_sheet',
};
const USED_NOTICE: Record<Rc3VariantAnchorDetails['source'], TranslationKey> = {
  face: 'rc3_sheets_identity_notice_used',
  torso: 'rc3_sheets_identity_notice_used_torso',
  sheet: 'rc3_sheets_identity_notice_used_sheet',
};

export function SheetEditArea({
  row,
  actions,
  busy,
  reading,
  showOriginal = false,
  identityList = null,
  identityState,
  identityNotice,
  nameOf,
  spellName = spellId,
  descriptionLocked = false,
}: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  // M0 CP1.4 and S3-005 review R-2: what the PD is typing in the prompt box (`text`), and what the box held when they
  // started or last left it (`from`). While it is set the box shows it, whatever else changes what the box would show
  // (the identity clause when the identity list arrives, an earlier save or a drawing landing); text they left that is
  // not stored yet is the hook's `unsavedPrompt`, so it outlives this box too. With neither, the box follows the card.
  const [promptDraft, setPromptDraft] = useState<{ text: string; from: string } | null>(null);
  // What the box showed before the edits that are not stored yet: going back to it by hand undoes them.
  const promptOrigin = useRef<{ text: string; edited: boolean } | null>(null);
  const promptSaves = useRef(0);
  const fileRef = useRef<HTMLInputElement>(null);
  const disabled = !row.docId;

  // C-12 (S3-202, review C12-R-M3): with sheets from records on, a character with an approved look is drawn from it.
  // The box then shows the record's prompt, the one the draw sends, cannot be edited, and says why.
  const fromRecord = Boolean(actions.recordLook?.(row));
  const edited = !fromRecord && Boolean(row.promptBasis && row.prompt);
  const older = edited && row.promptBasis !== promptBasisOf(row.description);
  // M0 CP1.2: what the next draw of a character or item sends, from the same builder the draw uses.
  const next = row.kind === 'background' ? null : actions.nextDrawing(row, identityList);
  const anchor = next?.anchor ?? null;
  // #1071 (S7): the project style the next draw adds, when the instructions do not name it.
  const styleSentence = next?.styleSentence ?? null;
  // S3-005 review R-1: a base the page does not name (renamed, or outside this run's cast) is named as the identity
  // panel names it: the name its sheet has, else its ID spelled out as words; never the raw ID (the identity list's
  // `name` is the ID itself when the sheet has no other). Display only: the sentence the drawing sends is unchanged.
  const readableName = (baseId: string, fallback: string) => {
    const shown = nameOf?.(baseId);
    if (shown) return shown;
    const listed = fallback.trim();
    // Step 3 raw-ID follow-up (E2): the drawing's own spelled fallback (`spellId`, from `nextDrawing`) is spelled the
    // page's way too, so the card and the identity panel name the base alike.
    return listed && listed !== baseId && listed !== spellId(baseId) ? listed : spellName(baseId);
  };
  const baseName = anchor ? readableName(anchor.baseId, anchor.baseName) : '';
  // An edited prompt is shown as the PD typed it (Korean if they wrote Korean); else the default, with the identity
  // clause when the next draw follows a base's identity.
  const shownPrompt = edited ? (row.promptSourceKo ?? row.prompt ?? '') : (next?.promptText ?? actions.defaultPrompt(row));
  // The box shows English unless the PD's own Korean is stored for an edit (#1010 D8).
  const boxIsEnglish = !edited || !row.promptSourceKo;
  const unsavedPrompt = actions.unsavedPrompt?.(row) ?? null;

  function savePromptText(text: string) {
    const save = ++promptSaves.current;
    setPromptDraft((d) => (d ? { ...d, from: text } : d));
    // The box is the card's again once the last save asked for from it ended and the PD has typed nothing since.
    const settled = () => setPromptDraft((d) => (d && d.text === text && promptSaves.current === save ? null : d));
    void Promise.resolve(actions.savePrompt(row, text)).then(settled, settled);
  }

  /** The PD leaves the prompt box: their text is saved when it is not what the box held when they started (CP1.4: never
   *  compared with a prompt they did not see), and saved again when its last save failed. */
  function leavePromptBox() {
    if (!promptDraft) {
      if (unsavedPrompt?.failed) savePromptText(unsavedPrompt.text);
      return;
    }
    const { text, from } = promptDraft;
    if (unsavedPrompt?.failed && text === shownPrompt) {
      // Back, by hand, to what is stored (or built): nothing is unsaved any more, and a Draw sends exactly this.
      setPromptDraft(null);
      actions.promptUnchanged?.(row);
      return;
    }
    if (unsavedPrompt && promptOrigin.current?.text === text && !promptOrigin.current.edited) {
      // Back to the instructions built from the description, while an edit is on its way or one of them was stored.
      setPromptDraft(null);
      void actions.rebuildPrompt(row);
      return;
    }
    if (text === from && !unsavedPrompt?.failed) {
      setPromptDraft(null);
      return;
    }
    savePromptText(text);
  }
  const promptCheck = sheetPromptCheck(row, actions.defaultPrompt);
  const canHaveReferences = row.kind !== 'background';
  const refCount = row.referenceImageRefs.length;
  // M0 CP1.3: a linked reference the next drawing cannot use, or a link not known yet, is said on the card.
  const link = next?.identity ?? { status: 'none' as const };
  const nameFor = readableName;
  // #1097 D14: the row's face is hidden, so the drawing keeps the base's hair colour and build, nothing of its face.
  const faceHiddenRow = row.kind === 'character' && isFaceHidden(identityList?.records?.[row.id] ?? null);
  // S3-005 final pass: every line that names the action names the button as it reads now (Draw, or Redraw).
  const action = t(drawActionKey(row));
  // The one line on what the next drawing does about a link, when it does not follow a base (that is the box below).
  // The page's list is the one Draw goes by (S3-005 final pass): while it is read, Draw waits for it; if it cannot be
  // read, Draw goes without a linked-character reference. Never worded as if a link existed when that is not known.
  const linkLine: { key: TranslationKey; vars?: Record<string, string>; state: string; warn: boolean } | null =
    row.kind !== 'character' || !identityState
      ? null
      : link.status === 'unknown'
        ? identityState === 'failed'
          ? { key: 'rc3_sheets_identity_list_failed', vars: { action }, state: 'failed', warn: true }
          : { key: 'rc3_sheets_identity_checking', state: 'loading', warn: false }
        : link.status === 'unreadable'
          ? { key: 'rc3_sheets_identity_unreadable', state: 'unreadable', warn: true }
          : link.status === 'unavailable'
            ? {
                // A base that is a card on this page can be drawn here first; another one cannot (renamed, or not
                // in this run), so the card points to the link settings instead.
                key: nameOf?.(link.baseId) !== undefined ? 'rc3_sheets_identity_unavailable' : 'rc3_sheets_identity_unavailable_elsewhere',
                vars: { base: nameFor(link.baseId, link.baseName) },
                state: 'unavailable',
                warn: true,
              }
            : null;
  // The last read of a linked card's list failed: Draw reads it again first, and goes without the reference if it
  // still cannot (`forDraw`), never with the one shown from the earlier read.
  const staleLink = identityState === 'stale' && (link.status === 'used' || link.status === 'unavailable');
  const staleNote = staleLink && (
    <p className="text-xs leading-relaxed text-status-draft" data-testid={`sheet-identity-stale-${row.id}`}>
      {interpolate(t('rc3_sheets_identity_stale'), { action })}
    </p>
  );
  // The uploads the next drawing leaves out (the identity reference takes one of the places); only ever the current
  // selection, so a removed or re-added upload changes it at once.
  const notSent = next?.notSent ?? [];

  const sameUploads = (a: string[], b: string[]) => a.length === b.length && a.every((url) => b.includes(url));

  function noticeText(n: Rc3IdentityNotice): string {
    switch (n.kind) {
      case 'used':
        // Which picture went: the card may have shown another before the press (a face rejected meanwhile).
        return interpolate(t(USED_NOTICE[n.source]), {
          base: nameFor(n.baseId, n.baseName),
        });
      case 'unavailable':
        return interpolate(t('rc3_sheets_identity_notice_unavailable'), { base: nameFor(n.baseId, n.baseName) });
      case 'not_refreshed':
        return interpolate(t('rc3_sheets_identity_notice_not_refreshed'), { base: nameFor(n.baseId, n.baseName) });
      default:
        return t('rc3_sheets_identity_notice_unreadable');
    }
  }

  return (
    <>
    {linkLine && (
      <p
        className={cn(
          'text-xs leading-relaxed',
          linkLine.warn ? 'rounded-xl border border-status-draft/30 bg-status-draft/10 px-3 py-2 text-status-draft' : 'text-ink-subtle'
        )}
        data-testid={`sheet-identity-status-${row.id}`}
        data-state={linkLine.state}
      >
        {linkLine.state === 'loading' && <Loader2 aria-hidden className="mr-1.5 inline size-3 animate-spin align-[-2px]" />}
        {interpolate(t(linkLine.key), linkLine.vars ?? {})}
      </p>
    )}
    {!anchor && staleNote}
    {anchor && (
      // M0 CP1.2: always on the card, not only when Edit is open: whose identity the next drawing follows, and which
      // picture of theirs it is sent.
      <div
        className="flex items-start gap-3 rounded-xl border border-brand/30 bg-brand/[0.06] p-3"
        data-testid={`sheet-identity-${row.id}`}
        data-source={anchor.source}
      >
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={anchor.imageUrl}
          alt={interpolate(t('rc3_sheets_identity_image_alt'), { base: baseName })}
          className="size-14 shrink-0 rounded-lg border border-line bg-black/30 object-cover"
          data-testid={`sheet-identity-image-${row.id}`}
        />
        <div className="min-w-0 flex-1 space-y-1 text-xs leading-relaxed">
          <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
            <span className="min-w-0 break-words font-semibold text-ink">{interpolate(t('rc3_sheets_identity_next'), { base: baseName })}</span>
            {identityState === 'reloading' && (
              // A read is on its way: Draw waits for it and goes by what it brings (`forDraw`); the box then shows it.
              <span role="status" className="inline-flex items-center gap-1 text-[11px] text-ink-subtle" data-testid={`sheet-identity-updating-${row.id}`}>
                <Loader2 aria-hidden className="size-3 animate-spin" />
                {t('rc3_sheets_identity_updating')}
              </span>
            )}
          </div>
          <p className="text-ink-muted" data-testid={`sheet-identity-source-${row.id}`}>
            {interpolate(t(faceHiddenRow && anchor.source === 'sheet' ? 'rc3_sheets_identity_sheet_face_hidden' : ANCHOR_SOURCE[anchor.source]), {
              base: baseName,
            })}
          </p>
          <p className="text-ink-subtle">
            {interpolate(t(faceHiddenRow ? 'rc3_sheets_identity_keeps_face_hidden' : 'rc3_sheets_identity_keeps'), {
              base: baseName,
            })}
          </p>
          {notSent.length > 0 && (
            // CP1.3: the identity reference takes one of the places, so the last uploads are not sent; never silently.
            <p className="font-medium text-status-draft" data-testid={`sheet-identity-not-sent-${row.id}`}>
              {interpolate(t('rc3_sheets_identity_not_sent'), { n: notSent.length, max: MAX_REFERENCES })}
            </p>
          )}
          {staleNote}
        </div>
      </div>
    )}
    {identityNotice && (
      // What the last drawing did, when the card could not show it before the press; never what the next one does.
      <p
        role="status"
        className={cn(
          // History, so quieter than the next drawing's own line above it: a neutral box, with the text in the warning
          // colour only when the last drawing went without the identity reference.
          'rounded-xl border border-line bg-white/[0.03] px-3 py-2 text-xs leading-relaxed',
          identityNotice.kind === 'used' ? 'text-ink-muted' : 'text-status-draft'
        )}
        data-testid={`sheet-identity-notice-${row.id}`}
        data-kind={identityNotice.kind}
      >
        {noticeText(identityNotice)}
        {identityNotice.kind === 'used' && identityNotice.notSent.length > 0 && !sameUploads(identityNotice.notSent, notSent) && (
          // How many uploads that request left out, as a fact about it: what to do now is said (if anything) by the
          // next drawing's own line, from the uploads as they are now. Not repeated while the next drawing leaves out
          // exactly the same ones (that line already says so).
          <span className="mt-1 block" data-testid={`sheet-identity-notice-not-sent-${row.id}`}>
            {interpolate(t('rc3_sheets_identity_notice_used_not_sent'), {
              n: identityNotice.notSent.length,
              max: MAX_REFERENCES,
            })}
          </span>
        )}
      </p>
    )}
    <div className={cn('w-full overflow-clip rounded-2xl border transition-colors duration-300', open ? 'border-line-strong bg-white/[0.02]' : 'border-line')}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left text-small font-semibold text-ink outline-none transition-colors hover:bg-white/[0.03] focus-visible:bg-white/[0.05]"
      >
        <span className="inline-flex items-center gap-2.5">
          <span aria-hidden className="flex size-7 items-center justify-center rounded-lg bg-brand/15 text-brand-strong [&_svg]:size-3.5">
            <PencilLine />
          </span>
          {t('rc3_sheets_edit')}
        </span>
        <span className="inline-flex items-center gap-2">
          {open && (
            <span className="rounded-full border border-line-strong bg-white/[0.04] px-2.5 py-0.5 text-[11px] font-medium text-ink-muted">
              {t('rc3_sheets_edit_close')}
            </span>
          )}
          <ChevronDown aria-hidden className={cn('size-4 text-ink-subtle transition-transform duration-300 ease-out-expo', open && 'rotate-180')} />
        </span>
      </button>

      {unsavedPrompt?.refused && (
        // R-2: the next drawing follows these instructions exactly (the hint under the box), so a Draw refuses until they
        // are stored; said here too while Edit is closed. Leaving the box again saves them, and Rebuild drops them.
        <p
          role="status"
          className="border-t border-line px-4 py-3 text-xs leading-relaxed text-status-draft"
          data-testid={`sheet-prompt-unsaved-${row.id}`}
        >
          {interpolate(t('rc3_sheets_prompt_unsaved'), { action })}
        </p>
      )}

      <Collapse open={open} unmountOnExit>
        <div className="space-y-6 border-t border-line p-4">
          <div className="space-y-2">
            <Field label={t('rc3_sheets_description')} hint={t('rc3_sheets_description_hint')}>
              <Textarea
                key={row.description}
                autoGrow
                maxRows={8}
                rows={2}
                aria-label={t('rc3_sheets_description')}
                className="px-3.5 py-2.5 text-small"
                defaultValue={row.description}
                disabled={disabled || descriptionLocked}
                onBlur={(e) => {
                  if (e.target.value !== row.description) void actions.saveDescription(row, e.target.value);
                  else actions.descriptionUnchanged?.(row);
                }}
              />
            </Field>
            {row.glossaryDescription && (
              <p className="rounded-xl bg-white/[0.03] px-3 py-2 text-[12px] leading-relaxed text-ink-muted">
                <span className="font-medium text-ink-subtle">{t('rc3_sheets_original')}:</span> {row.glossaryDescription}
              </p>
            )}
          </div>

          <div className="space-y-2">
            <Field
              label={t('rc3_sheets_prompt')}
              labelAction={
                edited ? (
                  <span className="rounded-full bg-brand/15 px-2 py-0.5 text-[11px] font-medium text-brand-strong">{t('rc3_sheets_prompt_edited')}</span>
                ) : undefined
              }
              hint={t('rc3_sheets_prompt_hint')}
            >
              <Textarea
                autoGrow
                maxRows={12}
                rows={4}
                aria-label={t('rc3_sheets_prompt')}
                className="px-3.5 py-2.5 text-small leading-relaxed"
                value={fromRecord ? shownPrompt : (promptDraft?.text ?? unsavedPrompt?.text ?? shownPrompt)}
                disabled={disabled}
                readOnly={fromRecord}
                onChange={(e) => {
                  const typed = e.target.value;
                  if (!promptDraft && !unsavedPrompt) promptOrigin.current = { text: shownPrompt, edited };
                  setPromptDraft((d) => ({ text: typed, from: d?.from ?? unsavedPrompt?.text ?? shownPrompt }));
                }}
                onBlur={fromRecord ? undefined : leavePromptBox}
              />
            </Field>
            {fromRecord && (
              <p className="text-xs text-ink-muted" data-testid={`sheet-from-record-${row.id}`}>
                {t('rc3_sheets_prompt_from_record')}
              </p>
            )}
            {(anchor || styleSentence) && (
              // M0 CP1.2, #1071: the sentences the next draw adds after the instructions above, exactly and in the order sent.
              <div
                className="space-y-1 rounded-xl border border-line bg-white/[0.03] px-3 py-2"
                data-testid={`${anchor ? 'sheet-identity-added' : 'sheet-style-added'}-${row.id}`}
              >
                <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t('rc3_sheets_identity_added')}</div>
                {anchor && (
                  <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink" data-testid={`sheet-identity-sentence-${row.id}`}>
                    {anchor.sentence}
                  </p>
                )}
                {styleSentence && (
                  <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink" data-testid={`sheet-style-sentence-${row.id}`}>
                    {styleSentence}
                  </p>
                )}
              </div>
            )}
            <Rc3LanguageFlag check={promptCheck} testId={`sheet-lang-flag-${row.id}`} hintKey="rc3_language_flag_sheet_hint" />
            {reading?.active && boxIsEnglish && !showOriginal && shownPrompt.trim() && (
              <div className="space-y-1 rounded-xl border border-line bg-white/[0.03] px-3 py-2">
                <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t('rc3_language_reading')}</div>
                <Rc3ReadingText
                  text={shownPrompt}
                  kind="image"
                  reading={reading}
                  showOriginal={showOriginal}
                  className="whitespace-pre-wrap text-xs leading-relaxed text-ink"
                  testId={`sheet-reading-${row.id}`}
                />
              </div>
            )}
            {older && (
              <p className="text-xs text-status-draft">{t('rc3_sheets_prompt_older')}</p>
            )}
            {!fromRecord && (edited || unsavedPrompt?.refused) && (
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled || busy}
                onClick={() => {
                  setPromptDraft(null);
                  void actions.rebuildPrompt(row);
                }}
              >
                <RotateCcw aria-hidden />
                {t('rc3_sheets_prompt_rebuild')}
              </Button>
            )}
          </div>

          {canHaveReferences && (
            <div className="space-y-2.5">
              <div className="flex items-baseline justify-between gap-3">
                <div className="text-small font-medium text-ink-muted">{t('rc3_sheets_references')}</div>
                <span className="font-label text-[11px] tabular-nums text-ink-subtle">
                  {interpolate(t('rc3_sheets_references_count'), { n: refCount, max: MAX_REFERENCES })}
                </span>
              </div>
              <ul className="grid grid-cols-3 gap-2.5 sm:grid-cols-4">
                {anchor && (
                  // CP1.3: the identity reference, in the place it is sent (first); it is not one of the row's uploads.
                  <li
                    className="relative aspect-square overflow-hidden rounded-xl border border-brand/40 bg-black/30"
                    data-testid={`sheet-ref-identity-${row.id}`}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={anchor.imageUrl}
                      alt={interpolate(t('rc3_sheets_identity_image_alt'), { base: baseName })}
                      className="h-full w-full object-cover"
                    />
                    <span aria-hidden className="absolute inset-x-1.5 bottom-1.5 line-clamp-2 break-words rounded-lg bg-brand/80 px-1.5 py-0.5 text-center text-[10px] font-semibold leading-tight text-white backdrop-blur">
                      {t('rc3_sheets_identity_tile')}
                    </span>
                  </li>
                )}
                {row.referenceImageRefs.map((url, i) => {
                  const left = notSent.includes(url);
                  const label = interpolate(t(left ? 'rc3_sheets_reference_alt_not_sent' : 'rc3_sheets_reference_alt'), { n: i + 1 });
                  return (
                  <li
                    key={url}
                    className={cn(
                      'group relative aspect-square overflow-hidden rounded-xl border bg-black/30',
                      // S3-005 final pass: an upload the next drawing leaves out is told apart by more than its fade.
                      left ? 'border-dashed border-status-draft/60' : 'border-line'
                    )}
                    data-testid={`sheet-ref-${row.id}`}
                    data-sent={left ? 'false' : 'true'}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={url} alt={label} className={cn('h-full w-full object-cover', left && 'opacity-40 grayscale')} />
                    {left && (
                      <span aria-hidden className="absolute inset-x-1.5 bottom-1.5 line-clamp-2 break-words rounded-lg bg-black/75 px-1.5 py-0.5 text-center text-[10px] font-semibold leading-tight text-white backdrop-blur">
                        {t('rc3_sheets_reference_not_sent')}
                      </span>
                    )}
                    <button
                      type="button"
                      aria-label={interpolate(t('rc3_sheets_references_remove_n'), { n: i + 1 })}
                      title={t('rc3_sheets_references_remove')}
                      className="absolute right-1.5 top-1.5 flex size-6 items-center justify-center rounded-full bg-black/70 text-white opacity-0 backdrop-blur transition-opacity duration-200 hover:bg-status-failed focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100"
                      disabled={busy}
                      onClick={() => void actions.removeReference(row, url)}
                    >
                      <X className="size-3.5" />
                    </button>
                  </li>
                  );
                })}
                {refCount < MAX_REFERENCES && (
                  <li>
                    <button
                      type="button"
                      className="flex aspect-square w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-line-strong text-ink-subtle outline-none transition-colors duration-200 hover:border-brand-strong/60 hover:bg-brand/[0.06] hover:text-brand-strong focus-visible:ring-2 focus-visible:ring-brand-strong/60 disabled:pointer-events-none disabled:opacity-40"
                      disabled={disabled || busy}
                      onClick={() => fileRef.current?.click()}
                    >
                      <ImagePlus aria-hidden className="size-5" />
                      <span className="text-[11px] font-medium">{t('rc3_sheets_references_add')}</span>
                    </button>
                  </li>
                )}
              </ul>
              <p className="text-[12px] text-ink-subtle">{t('rc3_sheets_references_hint')}</p>
              {anchor && refCount > 0 && (
                // CP1.3: only beside uploads, where the order matters.
                <p className="text-[12px] text-ink-muted" data-testid={`sheet-identity-first-${row.id}`}>
                  {interpolate(t('rc3_sheets_identity_first'), { base: baseName })}
                </p>
              )}
              <input
                ref={fileRef}
                type="file"
                accept="image/*"
                multiple
                className="hidden"
                data-testid={`rc3-ref-input-${row.id}`}
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []);
                  e.target.value = '';
                  if (files.length > 0) void actions.addReferences(row, files);
                }}
              />
            </div>
          )}

          <p className="border-t border-line pt-3 text-[12px] text-ink-subtle">{t('rc3_sheets_autosave')}</p>
        </div>
      </Collapse>
    </div>
    </>
  );
}
