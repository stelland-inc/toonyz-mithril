'use client';

import { useLanguage } from '@/contexts/LanguageContext';
import { ArrowRight, Loader2 } from 'lucide-react';
import { Button, NativeSelect } from '@/ui';
import type { TranslationKey } from '@/lib/i18n/translations.generated';
import type { ReadState } from '../../services/firestore/liveList';

export interface Rc3PickerOption {
  id: string;
  label: string;
}

/**
 * S3-007 R-M3: why approved items of the earlier step are not offered, in the PD's language, one sentence per line;
 * `actionKey` labels the button that goes to `approveStageId` (by default "Go approve it").
 */
export interface Rc3PickerNotice {
  lines: string[];
  actionKey?: TranslationKey;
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
  /**
   * S3-007 R-M3: shown inline (`role="status"`) when approved items are left out. With nothing left to pick it
   * replaces the "approve X first" message, which would be wrong then; otherwise it shows below the picker. It changes
   * neither the options nor the selection.
   */
  notice?: Rc3PickerNotice;
  /**
   * Whether the options have been answered (by default they have). While `loading` with nothing to show it says so
   * instead of asking for an approval that may exist; `error` says the list cannot be read.
   */
  state?: ReadState;
}

/** The button that sends the PD to an earlier step says which step and what to do there. */
const GO_APPROVE_KEYS: Record<number, TranslationKey> = {
  40: 'rc3_go_approve_script',
  42: 'rc3_go_approve_direction',
  43: 'rc3_go_approve_storyboard',
  44: 'rc3_go_approve_video',
};

const NOTICE_CLASS =
  'flex flex-wrap items-center gap-3 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-2.5 text-small text-status-draft';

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
  notice,
  state = 'ready',
}: Rc3UpstreamPickerProps) {
  const { t } = useLanguage();

  // Handoff §6: name the step and the verb ("Review the script in Script"), never "Go approve it".
  const specificGoKey: TranslationKey =
    approveStageId !== undefined && GO_APPROVE_KEYS[approveStageId] ? GO_APPROVE_KEYS[approveStageId] : 'rc3_step_go_approve';
  const goButton = (labelKeyOfButton: TranslationKey) =>
    approveStageId !== undefined && (
      <Button variant="secondary" size="sm" onClick={() => onGoApprove(approveStageId)}>
        {t(labelKeyOfButton)}
        <ArrowRight aria-hidden />
      </Button>
    );
  const noticeBox = (box: Rc3PickerNotice, wide: boolean) => (
    <div role="status" data-testid="rc3-picker-notice" className={wide ? `${NOTICE_CLASS} w-full basis-full` : NOTICE_CLASS}>
      <div className="min-w-0 space-y-1">
        {box.lines.map((line, i) => (
          <p key={i}>{line}</p>
        ))}
      </div>
      {goButton(box.actionKey ?? specificGoKey)}
    </div>
  );

  const failedLine = state === 'error' && (
    <p role="alert" data-testid="rc3-picker-failed" className="text-small text-status-failed">
      {t(labelKey)}: {t('rc3_read_failed')}
    </p>
  );

  if (options.length === 0) {
    if (failedLine) return failedLine;
    if (state === 'loading') {
      return (
        <p role="status" data-testid="rc3-picker-loading" className="flex items-center gap-2 text-small text-ink-muted">
          <Loader2 aria-hidden className="size-4 animate-spin motion-reduce:animate-none" />
          {t(labelKey)}: {t('rc3_read_loading')}
        </p>
      );
    }
    if (notice) return noticeBox(notice, false);
    return (
      <div className={NOTICE_CLASS}>
        <span>{t(missingKey)}</span>
        {goButton(specificGoKey)}
      </div>
    );
  }

  const current = options.find((o) => o.id === selectedId) ?? options[0];
  return (
    <>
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
      {notice && noticeBox(notice, true)}
      {failedLine}
    </>
  );
}
