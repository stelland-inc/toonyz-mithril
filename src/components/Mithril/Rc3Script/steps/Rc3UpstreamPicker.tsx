'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { Button } from '@/components/shadcnUI/Button';
import type { TranslationKey } from '@/lib/i18n/translations.generated';

export interface Rc3PickerOption {
  id: string;
  label: string;
}

interface Rc3UpstreamPickerProps {
  /** i18n key of the field label, e.g. "Script run". */
  labelKey: TranslationKey;
  /** i18n key of the "approve X first" message shown when nothing is approved yet. */
  missingKey: TranslationKey;
  options: Rc3PickerOption[];
  selectedId: string | null;
  onChange: (id: string) => void;
  /** Stage to send the PD to when nothing is approved; omitted when the stage is unknown. */
  approveStageId?: number;
  onGoApprove: (stageId: number) => void;
}

/**
 * Which approved item of the earlier step this step works on (#991 D6). None approved: say what
 * to approve first, with a link. One: show it. Two or more: a select.
 */
export function Rc3UpstreamPicker({
  labelKey,
  missingKey,
  options,
  selectedId,
  onChange,
  approveStageId,
  onGoApprove,
}: Rc3UpstreamPickerProps) {
  const { t } = useLanguage();

  if (options.length === 0) {
    return (
      <div className="flex flex-wrap items-center gap-3 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-800 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-200">
        <span>{t(missingKey)}</span>
        {approveStageId !== undefined && (
          <Button variant="outline" className="h-auto px-3 py-1 text-xs" onClick={() => onGoApprove(approveStageId)}>
            {t('rc3_step_go_approve')}
          </Button>
        )}
      </div>
    );
  }

  const current = options.find((o) => o.id === selectedId) ?? options[0];
  return (
    <label className="flex flex-wrap items-center gap-3 text-sm">
      <span className="font-medium text-gray-700 dark:text-gray-300">{t(labelKey)}</span>
      {options.length === 1 ? (
        <span className="font-mono text-xs text-gray-900 dark:text-gray-100">{current.label}</span>
      ) : (
        <select
          className="rounded-md border border-gray-300 bg-white px-3 py-1.5 font-mono text-xs text-gray-900 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-100"
          value={current.id}
          onChange={(event) => onChange(event.target.value)}
        >
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.label}
            </option>
          ))}
        </select>
      )}
    </label>
  );
}
