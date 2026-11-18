'use client';

import { useRef, useState } from 'react';
import { ChevronDown, ImagePlus, PencilLine, RotateCcw, X } from 'lucide-react';

import { Button, Collapse, Field, Textarea, cn } from '@/ui';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { PromptReadingTranslation } from '../../hooks/usePromptReadingTranslation';
import { MAX_REFERENCES, type UseRc3Sheets } from '../hooks/useRc3Sheets';
import { sheetPromptCheck } from '../utils/language';
import { Rc3LanguageFlag, Rc3ReadingText } from './Rc3Reading';
import type { Rc3SheetRow } from '../utils/sheets';

type SheetActions = Pick<
  UseRc3Sheets,
  'defaultPrompt' | 'saveDescription' | 'savePrompt' | 'rebuildPrompt' | 'addReferences' | 'removeReference'
>;

interface Props {
  row: Rc3SheetRow;
  actions: SheetActions;
  /** A draw or another edit is running on this row. */
  busy?: boolean;
  /** #1010 D8: the step's reading layer and its "show original" toggle. Absent: no reading. */
  reading?: PromptReadingTranslation;
  showOriginal?: boolean;
}

/**
 * Per-row edit area of the RC3 sheets step (#1000): description, the exact image prompt the
 * next draw sends, and (characters and items) reference images. Every box saves on blur and
 * is keyed by what it shows, so it picks up a saved or rebuilt value without a draft state.
 */
export function SheetEditArea({ row, actions, busy, reading, showOriginal = false }: Props) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const disabled = !row.docId;

  const edited = Boolean(row.promptBasis && row.prompt);
  const older = edited && row.promptBasis !== row.description;
  // An edited prompt is shown as the PD typed it (Korean if they wrote Korean); else the default.
  const shownPrompt = edited ? (row.promptSourceKo ?? row.prompt ?? '') : actions.defaultPrompt(row);
  // The box shows English unless the PD's own Korean is stored for an edit (#1010 D8).
  const boxIsEnglish = !edited || !row.promptSourceKo;
  const promptCheck = sheetPromptCheck(row, actions.defaultPrompt);
  const canHaveReferences = row.kind !== 'background';
  const refCount = row.referenceImageRefs.length;

  return (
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
                key={shownPrompt}
                autoGrow
                maxRows={12}
                rows={4}
                aria-label={t('rc3_sheets_prompt')}
                className="px-3.5 py-2.5 text-small leading-relaxed"
                defaultValue={shownPrompt}
                disabled={disabled}
                onBlur={(e) => {
                  if (e.target.value !== shownPrompt) void actions.savePrompt(row, e.target.value);
                }}
              />
            </Field>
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
                {row.referenceImageRefs.map((url) => (
                  <li key={url} className="group relative aspect-square overflow-hidden rounded-xl border border-line bg-black/30">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={url} alt="" className="h-full w-full object-cover" />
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
  );
}
