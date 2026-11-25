"use client";

import { useCallback } from "react";
import { Checkbox } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { PromptReadingTranslation } from "../../hooks/usePromptReadingTranslation";
import PromptReadingBadge from "../../shared/PromptReadingBadge";
import type { Rc3ProviderTextCheck } from "../../services/firestore/types";

/**
 * The #804 reading layer for RC3 pages (#1010 D8). A provider-bound field is English, so a Korean
 * PD reads it through `usePromptReadingTranslation` (one instance per section). The English stays
 * the canonical text; nothing here is saved or sent. `sourceKo` is the PD's own Korean original
 * (#1010 D6): when it exists it is the reading, with no model call.
 */

interface Rc3ReadingTextProps {
  /** The canonical English text, exactly as stored and sent. */
  text: string;
  /** The PD's Korean original for this field, if they edited it in Korean. */
  sourceKo?: string | null;
  kind: "image" | "video";
  reading: PromptReadingTranslation;
  /** The section's "show original" toggle: render the English as it is sent. */
  showOriginal: boolean;
  className?: string;
  testId?: string;
  as?: "p" | "div" | "dd";
}

export function Rc3ReadingText({
  text,
  sourceKo,
  kind,
  reading,
  showOriginal,
  className,
  testId,
  as: Tag = "div",
}: Rc3ReadingTextProps) {
  const readActive = reading.active && !showOriginal;
  const display = readActive
    ? reading.getDisplay(text, sourceKo)
    : { text, isTranslated: false, isLoading: false };

  const setNode = useCallback(
    (el: HTMLElement | null) => {
      // The PD's own Korean is already the reading: no model call for it.
      if (readActive && el && !sourceKo) reading.registerNode(el, text, kind);
    },
    [readActive, reading, text, kind, sourceKo]
  );

  return (
    <>
      <Tag ref={setNode as never} className={className} data-testid={testId}>
        {display.text}
      </Tag>
      {readActive && display.isTranslated && (
        <div className="mt-1">
          <PromptReadingBadge englishText={text} />
        </div>
      )}
    </>
  );
}

/** Shown only while the section is being read in Korean: the PD can see the English that is sent. */
export function Rc3ShowOriginalToggle({
  reading,
  value,
  onChange,
}: {
  reading: PromptReadingTranslation;
  value: boolean;
  onChange: (next: boolean) => void;
}) {
  const { t } = useLanguage();
  if (!reading.active) return null;
  return (
    <label className="inline-flex cursor-pointer select-none items-center gap-2 text-xs font-medium text-ink-muted transition-colors hover:text-ink">
      <Checkbox checked={value} onChange={(e) => onChange(e.target.checked)} data-testid="rc3-show-original" />
      {t("rc3_language_show_original")}
    </label>
  );
}

/** Muted warning: Korean reached (or will reach) a provider. Missing check on old docs: nothing. */
export function Rc3LanguageFlag({
  check,
  testId,
  hintKey = "rc3_language_flag_hint",
}: {
  check: Rc3ProviderTextCheck | undefined;
  testId?: string;
  /** The tooltip: a sheet's check is of the prompt the next draw sends, not of what was sent. */
  hintKey?: "rc3_language_flag_hint" | "rc3_language_flag_sheet_hint";
}) {
  const { t } = useLanguage();
  if (!check?.flagged) return null;
  const percent = String(Math.round(check.hangulShare * 100));
  return (
    <span
      className="rounded-full px-2 py-0.5 text-xs font-bold bg-status-draft/15 text-status-draft"
      title={t(hintKey)}
      data-testid={testId}
    >
      {interpolate(t("rc3_language_flag"), { percent })}
    </span>
  );
}
