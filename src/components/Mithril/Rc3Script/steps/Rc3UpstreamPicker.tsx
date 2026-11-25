'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { ArrowRight } from 'lucide-react';
import { Button, NativeSelect } from '@/ui';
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
      <div className="flex flex-wrap items-center gap-3 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-2.5 text-small text-status-draft">
        <span>{t(missingKey)}</span>
        {approveStageId !== undefined && (
          <Button variant="secondary" size="sm" onClick={() => onGoApprove(approveStageId)}>
            {t('rc3_step_go_approve')}
            <ArrowRight aria-hidden />
          </Button>
        )}
      </div>
    );
  }

  const current = options.find((o) => o.id === selectedId) ?? options[0];
  return (
    <label className="flex flex-wrap items-center gap-2.5 text-small">
      <span className="font-medium text-ink-muted">{t(labelKey)}</span>
      {options.length === 1 ? (
        <span className="rounded-lg border border-line bg-white/[0.03] px-3 py-1.5 text-small font-medium tabular-nums text-ink">{current.label}</span>
      ) : (
        <NativeSelect
          size="sm"
          wrapperClassName="min-w-[9rem]"
          className="font-medium tabular-nums"
          value={current.id}
          onChange={(event) => onChange(event.target.value)}
        >
          {options.map((option) => (
            <option key={option.id} value={option.id}>
              {option.label}
            </option>
          ))}
        </NativeSelect>
      )}
    </label>
  );
}
