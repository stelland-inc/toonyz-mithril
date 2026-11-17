'use client';

import { useRef, useState } from 'react';
import { ChevronDown, Pencil, X } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { Textarea } from '@/components/shadcnUI/Textarea';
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
    <div className="w-full">
      <Button
        variant="outline"
        className="h-10 w-full justify-between gap-2 px-3.5"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="inline-flex items-center gap-2">
          <Pencil aria-hidden className="text-brand-strong" />
          {open ? t('rc3_sheets_edit_close') : t('rc3_sheets_edit')}
        </span>
        <ChevronDown aria-hidden className={open ? 'rotate-180 transition-transform' : 'transition-transform'} />
      </Button>

      {open && (
        <div className="mt-3 space-y-4 rounded-2xl border border-line bg-white/[0.02] p-4">
          <div className="space-y-1">
            <label className="text-xs font-bold text-ink">
              {t('rc3_sheets_description')}
              <Textarea
                key={row.description}
                aria-label={t('rc3_sheets_description')}
                className="mt-1 min-h-[72px] text-xs font-normal"
                defaultValue={row.description}
                disabled={disabled}
                onBlur={(e) => {
                  if (e.target.value !== row.description) void actions.saveDescription(row, e.target.value);
                }}
              />
            </label>
            <p className="text-xs text-ink-muted">{t('rc3_sheets_description_hint')}</p>
            {row.glossaryDescription && (
              <p className="text-xs text-ink-muted">
                {t('rc3_sheets_original')}: {row.glossaryDescription}
              </p>
            )}
          </div>

          <div className="space-y-1">
            <label className="text-xs font-bold text-ink">
              {t('rc3_sheets_prompt')}
              {edited && (
                <span className="ml-2 font-normal text-ink-muted">
                  {t('rc3_sheets_prompt_edited')}
                </span>
              )}
              <Textarea
                key={shownPrompt}
                aria-label={t('rc3_sheets_prompt')}
                className="mt-1 min-h-[120px] text-xs font-normal"
                defaultValue={shownPrompt}
                disabled={disabled}
                onBlur={(e) => {
                  if (e.target.value !== shownPrompt) void actions.savePrompt(row, e.target.value);
                }}
              />
            </label>
            <p className="text-xs text-ink-muted">{t('rc3_sheets_prompt_hint')}</p>
            <Rc3LanguageFlag check={promptCheck} testId={`sheet-lang-flag-${row.id}`} hintKey="rc3_language_flag_sheet_hint" />
            {reading?.active && boxIsEnglish && !showOriginal && shownPrompt.trim() && (
              <div className="space-y-1 rounded px-2 py-1 bg-surface-overlay">
                <div className="text-xs font-bold text-ink-muted">{t('rc3_language_reading')}</div>
                <Rc3ReadingText
                  text={shownPrompt}
                  kind="image"
                  reading={reading}
                  showOriginal={showOriginal}
                  className="whitespace-pre-wrap text-xs text-ink"
                  testId={`sheet-reading-${row.id}`}
                />
              </div>
            )}
            {older && (
              <p className="text-xs text-status-draft">{t('rc3_sheets_prompt_older')}</p>
            )}
            {edited && (
              <Button
                variant="outline"
                className="h-auto px-3 py-1 text-xs"
                disabled={disabled || busy}
                onClick={() => void actions.rebuildPrompt(row)}
              >
                {t('rc3_sheets_prompt_rebuild')}
              </Button>
            )}
          </div>

          {canHaveReferences && (
            <div className="space-y-1">
              <div className="text-xs font-bold text-ink">
                {t('rc3_sheets_references')}{' '}
                <span className="font-normal text-ink-muted">
                  {interpolate(t('rc3_sheets_references_count'), { n: refCount, max: MAX_REFERENCES })}
                </span>
              </div>
              <p className="text-xs text-ink-muted">{t('rc3_sheets_references_hint')}</p>
              <ul className="flex flex-wrap gap-2">
                {row.referenceImageRefs.map((url) => (
                  <li key={url} className="relative">
                    {/* eslint-disable-next-line @next/next/no-img-element */}
                    <img src={url} alt="" className="h-24 w-24 rounded object-cover" />
                    <button
                      type="button"
                      aria-label={t('rc3_sheets_references_remove')}
                      className="absolute -right-1 -top-1 rounded-full bg-surface-overlay p-0.5 text-white"
                      disabled={busy}
                      onClick={() => void actions.removeReference(row, url)}
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </li>
                ))}
              </ul>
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
              <Button
                variant="outline"
                className="h-auto px-3 py-1 text-xs"
                disabled={disabled || busy || refCount >= MAX_REFERENCES}
                onClick={() => fileRef.current?.click()}
              >
                {t('rc3_sheets_references_add')}
              </Button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
