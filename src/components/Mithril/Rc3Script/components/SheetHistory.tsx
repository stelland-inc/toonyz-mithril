'use client';

import { Loader2 } from 'lucide-react';

import { Button } from '@/features/studio/StudioButton';
import { useLanguage } from '@/contexts/LanguageContext';
import { interpolate } from '@/lib/i18n';
import type { TranslationKey } from '@/lib/i18n';
import type { Rc3SheetDraw } from '../../services/firestore/types';
import type { Rc3SheetRestoreErrorCode } from '../hooks/useRc3Sheets';
import type { Rc3SheetRow } from '../utils/sheets';
import { DrawnWith } from './DrawnWith';
import { pageDateTime } from '../utils/pageDate';

/** One message per code a restore can fail with (#1020 S7); anything else is generic. */
const RESTORE_ERROR_KEYS: Record<string, TranslationKey> = {
  sheet_changed: 'rc3_sheets_restore_error_sheet_changed',
  entry_not_found: 'rc3_sheets_restore_error_entry_not_found',
};

/**
 * S10: the image was drawn from a description other than the row's current one. Trimmed, as the
 * direction compares. An unknown description (null) never warns.
 */
export function drawnFromOlderText(
  draw: Pick<Rc3SheetDraw, 'description' | 'fromRecord'> | null,
  description: string
): boolean {
  if (!draw || draw.description === null) return false;
  // C-12 review C12-R-M4: a picture drawn from the approved record was drawn from the record's words, not a card line.
  if (drawnFromRecordVersion(draw) !== null) return false;
  return draw.description.trim() !== description.trim();
}

/**
 * C-12 review C12-R-M4: the version of the approved record a picture was drawn from (sheets from records on), or null:
 * drawn from its card line as before (and then the older-description check applies).
 */
export function drawnFromRecordVersion(draw: Pick<Rc3SheetDraw, 'fromRecord'> | null): number | null {
  const version = draw?.fromRecord?.source?.version;
  return typeof version === 'number' && Number.isInteger(version) ? version : null;
}

function formatDrawnAt(value: number): string {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? '' : pageDateTime(date);
}

interface SheetHistoryProps {
  row: Rc3SheetRow;
  /**
   * Step 3 raw-ID follow-up (D1): the name the page shows for this card, for the images' alt text ("{name}의 이전 버전").
   * Absent: the row's label, as before.
   */
  name?: string;
  /** S7: the row is drawing or a restore is saving, so no restore can start. */
  disabled: boolean;
  /** A restore of this row is saving. */
  saving: boolean;
  /** Why this row's last restore failed, or null. */
  errorCode: Rc3SheetRestoreErrorCode | null;
  onRestore: (row: Rc3SheetRow, entry: Rc3SheetDraw) => void;
}

/**
 * A sheet's earlier images (#1020): collapsed, newest first, images drawn before history was kept
 * last (S9). **Use this sheet** makes one current again with no image call; the hook writes the
 * swap and patches the row. Renders nothing for a sheet drawn once (R1).
 */
export function SheetHistory({ row, name, disabled, saving, errorCode, onRestore }: SheetHistoryProps) {
  const { t } = useLanguage();
  const entries = row.history ?? [];
  const imageAlt = name ? interpolate(t('rc3_sheets_history_image_alt'), { name }) : row.label;
  // The error stays visible after a refusal reloads the rows, even if the list emptied.
  if (entries.length === 0 && !errorCode) return null;

  return (
    <div className="space-y-2">
      {entries.length > 0 && (
        <details className="group space-y-3 rounded-2xl border border-line bg-white/[0.02] p-3" data-testid={`sheet-history-${row.id}`}>
          <summary className="cursor-pointer select-none text-xs font-medium text-ink-muted marker:text-ink-subtle hover:text-ink">
            {interpolate(t('rc3_sheets_history_title'), { n: String(entries.length) })}
          </summary>
          <ul className="mt-3 grid grid-cols-2 gap-2">
            {entries.map((entry) => (
              <li
                key={entry.imageRef}
                className="flex flex-col gap-1.5 rounded-xl border border-line bg-black/30 p-2"
                data-testid={`sheet-entry-${row.id}-${entry.imageRef}`}
              >
                <div className="flex flex-wrap items-center gap-2 text-xs text-ink-muted">
                  <span data-testid={`sheet-entry-time-${row.id}-${entry.imageRef}`}>
                    {entry.drawnAt === null ? t('rc3_sheets_history_before_kept') : formatDrawnAt(entry.drawnAt)}
                  </span>
                  <Button
                    variant="outline"
                    className="h-auto gap-1 px-2 py-0.5 text-xs"
                    onClick={() => onRestore(row, entry)}
                    disabled={disabled || !row.docId}
                    data-testid={`sheet-use-${row.id}-${entry.imageRef}`}
                  >
                    {saving && <Loader2 className="h-3 w-3 animate-spin" />}
                    {t('rc3_sheets_history_use')}
                  </Button>
                </div>
                <DrawnWith model={entry.imageModel} />
                {drawnFromRecordVersion(entry) !== null && (
                  <p className="text-xs text-ink-muted" data-testid={`sheet-entry-record-${row.id}-${entry.imageRef}`}>
                    {interpolate(t('rc3_sheets_history_from_record'), { version: String(drawnFromRecordVersion(entry)) })}
                  </p>
                )}
                {drawnFromOlderText(entry, row.description) && (
                  <p
                    className="text-xs text-status-draft"
                    data-testid={`sheet-entry-older-${row.id}-${entry.imageRef}`}
                  >
                    {t('rc3_sheets_history_older_text')}
                  </p>
                )}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={entry.imageRef} alt={imageAlt} loading="lazy" className="order-first aspect-[16/9] w-full rounded-lg bg-black/50 object-contain" />
              </li>
            ))}
          </ul>
        </details>
      )}
      {errorCode && (
        <p role="alert" className="text-sm text-status-failed" data-testid={`sheet-restore-error-${row.id}`}>
          {t(RESTORE_ERROR_KEYS[errorCode] ?? 'rc3_sheets_restore_error_generic')}
        </p>
      )}
    </div>
  );
}
