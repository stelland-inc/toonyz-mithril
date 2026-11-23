'use client';

import { useRef, useState } from 'react';
import { ChevronDown, ImagePlus, PencilLine, RotateCcw, X } from 'lucide-react';

import { Button, Collapse, Field, Textarea, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate, type TranslationKey } from '@/lib/i18n';
import type { Rc3IdentityList } from '@/lib/rc3/rc3Identity';
import type { PromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import type { Rc3IdentityListState } from '../hooks/useRc3Identity';
import { MAX_REFERENCES, type Rc3IdentityNotice, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { sheetPromptCheck } from '../utils/language';
import { sendOrder } from '../utils/nextDrawing';
import { Rc3LanguageFlag, Rc3ReadingText } from './Rc3Reading';
import type { Rc3SheetRow } from '../utils/sheets';

type SheetActions = Pick<
  UseRc3Sheets,
  'defaultPrompt' | 'nextDrawing' | 'saveDescription' | 'savePrompt' | 'rebuildPrompt' | 'addReferences' | 'removeReference'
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
  /** M0 CP1.3: the row's last Draw went without its identity reference, and why. */
  identityNotice?: Rc3IdentityNotice;
  /** The name the page shows for a character card, by ID (never a raw ID); absent or unknown: the sentence's name. */
  nameOf?: (entityId: string) => string | undefined;
}

/**
 * Per-row edit area of the RC3 sheets step (#1000): description, the exact image prompt the
 * next draw sends, and (characters and items) reference images. Every box saves on blur and
 * is keyed by what it shows, so it picks up a saved or rebuilt value without a draft state.
 */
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
}: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  // M0 CP1.4: an edit in progress in the prompt box, and what the box showed when it began. The box is rebuilt when
  // what it shows changes (the identity clause added when the identity list arrives, a saved edit); while the PD is
  // typing it is not, so their text is never replaced. Cleared when they leave the box (after the save, if any).
  const [promptDraft, setPromptDraft] = useState<{ from: string } | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);
  const disabled = !row.docId;

  const edited = Boolean(row.promptBasis && row.prompt);
  const older = edited && row.promptBasis !== row.description;
  // M0 CP1.2: what the next draw of a character or item sends, from the same builder the draw uses.
  const next = row.kind === 'background' ? null : actions.nextDrawing(row, identityList);
  const anchor = next?.anchor ?? null;
  const baseName = anchor ? (nameOf?.(anchor.baseId) ?? anchor.baseName) : '';
  // An edited prompt is shown as the PD typed it (Korean if they wrote Korean); else the default, with the identity
  // clause when the next draw follows a base's identity.
  const shownPrompt = edited ? (row.promptSourceKo ?? row.prompt ?? '') : (next?.promptText ?? actions.defaultPrompt(row));
  // The box shows English unless the PD's own Korean is stored for an edit (#1010 D8).
  const boxIsEnglish = !edited || !row.promptSourceKo;
  const promptCheck = sheetPromptCheck(row, actions.defaultPrompt);
  const canHaveReferences = row.kind !== 'background';
  const refCount = row.referenceImageRefs.length;
  // M0 CP1.3: a linked reference the next drawing cannot use, or a link not known yet, is said on the card.
  const link = next?.identity ?? { status: 'none' as const };
  const nameFor = (baseId: string, fallback: string) => nameOf?.(baseId) ?? fallback;
  // CP1.3 fix pass: with no identity list on the page (still being read, or its read failed), the card goes by what the
  // last Draw actually did, when Draw read the list itself: it no longer says it is checking, or could not check.
  const drawChecked = link.status === 'unknown' && identityNotice != null && identityNotice.kind !== 'unreadable';
  const lastSent = link.status === 'unknown' && identityNotice?.kind === 'used' ? identityNotice : null;
  const linkLine: { key: TranslationKey; vars?: Record<string, string>; state: string; warn: boolean } | null =
    row.kind !== 'character' || !identityState || drawChecked
      ? null
      : link.status === 'unknown'
        ? identityState === 'failed'
          ? { key: 'rc3_sheets_identity_list_failed', state: 'failed', warn: true }
          : { key: 'rc3_sheets_identity_checking', state: 'loading', warn: false }
        : link.status === 'unreadable'
          ? { key: 'rc3_sheets_identity_unreadable', state: 'unreadable', warn: true }
          : link.status === 'unavailable'
            ? {
                key: 'rc3_sheets_identity_unavailable',
                vars: { base: nameFor(link.baseId, link.baseName) },
                state: 'unavailable',
                warn: true,
              }
            : null;
  const staleLink = identityState === 'stale' && (link.status === 'used' || link.status === 'unavailable');
  // The identity reference in the reference images: the next drawing's, else the one the last Draw sent (fix pass).
  const firstRef = anchor
    ? { imageUrl: anchor.imageUrl, base: baseName }
    : lastSent
      ? { imageUrl: lastSent.imageUrl, base: nameFor(lastSent.baseId, lastSent.baseName) }
      : null;
  // The uploads that identity reference leaves out: exactly those the last Draw left out while the uploads are as they
  // were; if the PD removed one since, what that reference leaves out now.
  const notSent = lastSent ? sendOrder(lastSent.imageUrl, row.referenceImageRefs, MAX_REFERENCES).notSent : (next?.notSent ?? []);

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
        {interpolate(t(linkLine.key), linkLine.vars ?? {})}
      </p>
    )}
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
        <div className="min-w-0 space-y-1 text-xs leading-relaxed">
          <div className="font-semibold text-ink">{interpolate(t('rc3_sheets_identity_next'), { base: baseName })}</div>
          <p className="text-ink-muted" data-testid={`sheet-identity-source-${row.id}`}>
            {interpolate(t(anchor.source === 'face' ? 'rc3_sheets_identity_face' : 'rc3_sheets_identity_sheet'), {
              base: baseName,
            })}
          </p>
          <p className="text-ink-subtle">{interpolate(t('rc3_sheets_identity_keeps'), { base: baseName })}</p>
          {notSent.length > 0 && (
            // CP1.3: the identity reference takes one of the places, so the last uploads are not sent; never silently.
            <p className="font-medium text-status-draft" data-testid={`sheet-identity-not-sent-${row.id}`}>
              {interpolate(t('rc3_sheets_identity_not_sent'), { n: notSent.length, max: MAX_REFERENCES })}
            </p>
          )}
        </div>
      </div>
    )}
    {staleLink && (
      <p className="text-xs leading-relaxed text-ink-subtle" data-testid={`sheet-identity-stale-${row.id}`}>
        {t('rc3_sheets_identity_stale')}
      </p>
    )}
    {identityNotice && (
      <p
        role="status"
        className={cn(
          'rounded-xl border px-3 py-2 text-xs leading-relaxed',
          identityNotice.kind === 'used' && identityNotice.notSent.length === 0
            ? 'border-line bg-white/[0.03] text-ink-muted'
            : 'border-status-draft/30 bg-status-draft/10 text-status-draft'
        )}
        data-testid={`sheet-identity-notice-${row.id}`}
        data-kind={identityNotice.kind}
      >
        {identityNotice.kind === 'used' ? (
          // CP1.3 fix pass: what the last Draw sent, from its own request.
          <>
            {interpolate(t('rc3_sheets_identity_notice_used'), { base: nameFor(identityNotice.baseId, identityNotice.baseName) })}
            {identityNotice.notSent.length > 0 && (
              <span className="mt-1 block font-medium" data-testid={`sheet-identity-notice-not-sent-${row.id}`}>
                {interpolate(t('rc3_sheets_identity_notice_used_not_sent'), {
                  n: identityNotice.notSent.length,
                  max: MAX_REFERENCES,
                })}
              </span>
            )}
          </>
        ) : identityNotice.kind === 'unavailable' ? (
          interpolate(t('rc3_sheets_identity_notice_unavailable'), {
            base: nameFor(identityNotice.baseId, identityNotice.baseName),
          })
        ) : (
          t('rc3_sheets_identity_notice_unreadable')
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
                disabled={disabled}
                onBlur={(e) => {
                  if (e.target.value !== row.description) void actions.saveDescription(row, e.target.value);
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
                key={promptDraft ? promptDraft.from : shownPrompt}
                autoGrow
                maxRows={12}
                rows={4}
                aria-label={t('rc3_sheets_prompt')}
                className="px-3.5 py-2.5 text-small leading-relaxed"
                defaultValue={promptDraft ? promptDraft.from : shownPrompt}
                disabled={disabled}
                onChange={() => {
                  if (!promptDraft) setPromptDraft({ from: shownPrompt });
                }}
                onBlur={(e) => {
                  // Saved when it differs from what the box showed when the edit began (as before, when nothing changed
                  // underneath it): an edit is never compared with a prompt the PD did not see.
                  const from = promptDraft?.from ?? shownPrompt;
                  if (e.target.value === from) {
                    setPromptDraft(null);
                    return;
                  }
                  void Promise.resolve(actions.savePrompt(row, e.target.value)).finally(() => setPromptDraft(null));
                }}
              />
            </Field>
            {anchor && (
              // M0 CP1.2: the sentence the next draw adds after the instructions above, exactly as it is sent.
              <div className="space-y-1 rounded-xl border border-line bg-white/[0.03] px-3 py-2" data-testid={`sheet-identity-added-${row.id}`}>
                <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t('rc3_sheets_identity_added')}</div>
                <p className="whitespace-pre-wrap text-xs leading-relaxed text-ink" data-testid={`sheet-identity-sentence-${row.id}`}>
                  {anchor.sentence}
                </p>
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
            {edited && (
              <Button
                variant="secondary"
                size="sm"
                disabled={disabled || busy}
                onClick={() => void actions.rebuildPrompt(row)}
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
                {firstRef && (
                  // CP1.3: the identity reference, in the place it is sent (first); it is not one of the row's uploads.
                  <li
                    className="relative aspect-square overflow-hidden rounded-xl border border-brand/40 bg-black/30"
                    data-testid={`sheet-ref-identity-${row.id}`}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img
                      src={firstRef.imageUrl}
                      alt={interpolate(t('rc3_sheets_identity_image_alt'), { base: firstRef.base })}
                      className="h-full w-full object-cover"
                    />
                    <span className="absolute inset-x-1.5 bottom-1.5 truncate rounded-full bg-brand/80 px-2 py-0.5 text-center text-[10px] font-semibold text-white backdrop-blur">
                      {t('rc3_sheets_identity_tile')}
                    </span>
                  </li>
                )}
                {row.referenceImageRefs.map((url) => (
                  <li
                    key={url}
                    className="group relative aspect-square overflow-hidden rounded-xl border border-line bg-black/30"
                    data-testid={`sheet-ref-${row.id}`}
                    data-sent={notSent.includes(url) ? 'false' : 'true'}
                  >
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={url} alt="" className={cn('h-full w-full object-cover', notSent.includes(url) && 'opacity-40')} />
                    {notSent.includes(url) && (
                      <span className="absolute inset-x-1.5 bottom-1.5 truncate rounded-full bg-black/75 px-2 py-0.5 text-center text-[10px] font-semibold text-white backdrop-blur">
                        {t('rc3_sheets_reference_not_sent')}
                      </span>
                    )}
                    <button
                      type="button"
                      aria-label={t('rc3_sheets_references_remove')}
                      title={t('rc3_sheets_references_remove')}
                      className="absolute right-1.5 top-1.5 flex size-6 items-center justify-center rounded-full bg-black/70 text-white opacity-0 backdrop-blur transition-opacity duration-200 hover:bg-status-failed focus-visible:opacity-100 group-hover:opacity-100 [@media(hover:none)]:opacity-100"
                      disabled={busy}
                      onClick={() => void actions.removeReference(row, url)}
                    >
                      <X className="size-3.5" />
                    </button>
                  </li>
                ))}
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
              {firstRef && refCount > 0 && (
                // CP1.3: only beside uploads, where the order matters.
                <p className="text-[12px] text-ink-muted" data-testid={`sheet-identity-first-${row.id}`}>
                  {interpolate(t('rc3_sheets_identity_first'), { base: firstRef.base })}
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
