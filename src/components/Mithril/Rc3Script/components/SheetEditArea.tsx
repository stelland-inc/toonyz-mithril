'use client';

import { useRef, useState } from 'react';
import { ChevronDown, ImagePlus, Loader2, PencilLine, RotateCcw, X } from 'lucide-react';

import { Button, Collapse, Field, Textarea, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import { isFaceHidden, type Rc3IdentityList, type Rc3VariantAnchorDetails } from '@/lib/rc3/rc3Identity';
import type { Rc3IdentityListState } from '../hooks/useRc3Identity';
import { MAX_REFERENCES, type Rc3IdentityNotice, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { spellId } from '../utils/entityLabels';
import { drawActionKey, promptBasisOf, type Rc3SheetRow } from '../utils/sheets';

type SheetActions = Pick<
  UseRc3Sheets,
  | 'defaultPrompt'
  | 'nextDrawing'
  | 'recordLook'
  | 'saveDescription'
  | 'descriptionUnchanged'
  | 'rebuildPrompt'
  | 'unsavedPrompt'
  | 'addReferences'
  | 'removeReference'
> &
  Partial<Pick<UseRc3Sheets, 'styleText' | 'backgroundSetText' | 'outputLanguage'>>;

interface Props {
  row: Rc3SheetRow;
  actions: SheetActions;
  /** A draw or another edit is running on this row. */
  busy?: boolean;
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
 * Per-row edit area of the RC3 sheets step (#1000): the description (Korean; #1097) and (characters and
 * items) reference images. The description saves on blur and is keyed by what it shows, so it picks up a
 * saved value without a draft state. The prompt the draw sends is built from the description's English
 * copy and is not shown: the card says what is added to it (identity, style), and a row whose prompt the
 * PD edited earlier says that prompt is still in use, with the way back.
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
  identityList = null,
  identityState,
  identityNotice,
  nameOf,
  spellName = spellId,
  descriptionLocked = false,
}: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const disabled = !row.docId;

  // C-12 (S3-202, review C12-R-M3): with sheets from records on, a character with an approved look is drawn from it.
  // The prompt then comes from the record, not the description or an edit, and the card says so.
  const fromRecord = Boolean(actions.recordLook?.(row));
  const edited = !fromRecord && Boolean(row.promptBasis && row.prompt);
  const older = edited && row.promptBasis !== promptBasisOf(row.description);
  // M0 CP1.2: what the next draw of a character or item sends, from the same builder the draw uses.
  const next = row.kind === 'background' ? null : actions.nextDrawing(row, identityList);
  const anchor = next?.anchor ?? null;
  // #1097 D7: the style notice says the project style is in what the next draw sends, whether the template carries it
  // (every default prompt ends with it) or the draw adds it (#1071 S7, an edited prompt that doesn't name it).
  const style = actions.styleText?.trim() ?? '';
  const sentPrompt = next ? next.prompt : edited ? (row.prompt ?? '') : actions.defaultPrompt(row);
  const styleApplied = Boolean(style) && sentPrompt.includes(style);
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
  const canHaveReferences = row.kind !== 'background';
  // #1121 D8: what a background is drawn from, said once its copy is current for the description. No copy yet, or an
  // outdated one, says nothing; so does the switch off.
  const copyCurrent = Boolean(row.descriptionEn?.trim()) && row.descriptionEnBasis?.trim() === row.description.trim();
  // #1122 D9: a project that writes in English reads the set text the picture is drawn from, not its Korean rendering.
  const setText = actions.outputLanguage === 'en' ? row.descriptionEn : row.descriptionSetKo;
  const setLine =
    row.kind === 'background' && actions.backgroundSetText && copyCurrent && row.descriptionEnMode === 'set:v1' && setText
      ? setText
      : null;
  const setFallback = row.kind === 'background' && actions.backgroundSetText && copyCurrent && row.descriptionEnMode === 'literal';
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
            {setLine && (
              <p className="text-xs leading-relaxed text-ink-muted" data-testid={`sheet-bg-set-${row.id}`}>
                {interpolate(t('rc3_sheets_bg_set_line'), { text: setLine })}
                <span className="block">{t('rc3_sheets_bg_set_hint')}</span>
              </p>
            )}
            {setFallback && (
              <p className="text-xs leading-relaxed text-ink-muted" data-testid={`sheet-bg-set-fallback-${row.id}`}>
                {t('rc3_sheets_bg_set_fallback')}
              </p>
            )}
            {row.glossaryDescription && (
              <p className="rounded-xl bg-white/[0.03] px-3 py-2 text-[12px] leading-relaxed text-ink-muted">
                <span className="font-medium text-ink-subtle">{t('rc3_sheets_original')}:</span> {row.glossaryDescription}
              </p>
            )}
          </div>

          <div className="space-y-2">
            {anchor && (
              <p className="text-xs leading-relaxed text-ink-muted" data-testid={`sheet-identity-added-notice-${row.id}`}>
                {interpolate(t('rc3_sheets_identity_notice'), { name: baseName })}
              </p>
            )}
            {styleApplied && (
              <p className="text-xs leading-relaxed text-ink-muted" data-testid={`sheet-style-notice-${row.id}`}>
                {t('rc3_sheets_style_notice')}
              </p>
            )}
            {fromRecord && (
              <p className="text-xs text-ink-muted" data-testid={`sheet-from-record-${row.id}`}>
                {t('rc3_sheets_prompt_from_record')}
              </p>
            )}
            {/* #1097: a prompt save the draw refuses for (only "remove and draw" still saves one) is cleared by Rebuild:
                with no prompt box, it is the only way back, so it shows for that row too. */}
            {(edited || (!fromRecord && actions.unsavedPrompt?.(row)?.refused)) && (
              <div className="space-y-2">
                {edited && (
                  <p className="text-xs text-status-draft" data-testid={`sheet-prompt-in-use-${row.id}`}>
                    {t(older ? 'rc3_sheets_prompt_in_use_older' : 'rc3_sheets_prompt_in_use')}
                  </p>
                )}
                <Button variant="secondary" size="sm" disabled={disabled || busy} onClick={() => void actions.rebuildPrompt(row)}>
                  <RotateCcw aria-hidden />
                  {t('rc3_sheets_prompt_rebuild')}
                </Button>
              </div>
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
