"use client";

import { TriangleAlert, UserRoundPen } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import { parseStep3DirectionMark, parseStep3PackageMark, step3NamesOfIds } from "../utils/step3Gate";

/**
 * E-04c (E04B-D3, AC-E04B-6): a direction that was started past the character approval check, with the reason the
 * person gave. Read from the copy the server writes onto the direction (`step3Gate`); shown only while the server's
 * Step 3 planning switch is on (`step3Planning` in the config), so a direction made while it was on shows nothing once
 * it is off. The reason is the person's own words and is shown as plain text.
 */
export function Step3DirectionMark({ step3Gate, nameOf }: { step3Gate: unknown; nameOf: (id: string) => string }) {
  const { t } = useLanguage();
  const on = useRc3Config()?.step3Planning === true;
  const mark = on ? parseStep3DirectionMark(step3Gate) : null;
  if (!mark) return null;
  const names = step3NamesOfIds(mark.ids, nameOf);
  return (
    <section
      role="note"
      data-testid="step3-direction-mark"
      className="space-y-1.5 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3"
    >
      <h5 className="flex items-center gap-2 text-sm font-semibold text-status-draft">
        <UserRoundPen aria-hidden className="size-4 shrink-0" />
        {t("rc3_step3_mark_unapproved_title")}
      </h5>
      {names.length > 0 && (
        <p className="text-sm text-ink" data-testid="step3-direction-mark-names">
          {interpolate(t("rc3_step3_mark_unapproved_names"), { names: names.join(", ") })}
        </p>
      )}
      <p className="text-xs font-medium text-ink-muted">{t("rc3_step3_mark_unapproved_reason")}</p>
      <p className="whitespace-pre-line break-words text-sm text-ink" data-testid="step3-direction-mark-reason">
        {mark.reason}
      </p>
    </section>
  );
}

/**
 * E-04c (E04B-D1 b, AC-R4): a storyboard made from approved character details that differ from the ones its direction
 * was planned with (`step3Planning.directionPackage.status` is `changed`); for a comparison that failed (a fault, not
 * an expected state: `parseStep3PackageMark`), one quiet "could not check" line (E04C-R-L1). Shown only while the switch
 * is on; `current` and the expected `unknown` states show nothing.
 */
export function Step3StoryboardMark({ step3Planning, nameOf }: { step3Planning: unknown; nameOf: (id: string) => string }) {
  const { t } = useLanguage();
  const on = useRc3Config()?.step3Planning === true;
  const mark = on ? parseStep3PackageMark(step3Planning) : null;
  if (!mark) return null;
  if (mark.kind === "unchecked") {
    // E04C-R-L1: a fault while comparing (not an expected state): one quiet line, no alarm.
    return (
      <p role="status" data-testid="step3-storyboard-unchecked" className="text-sm text-ink-muted">
        {t("rc3_step3_mark_unchecked")}
      </p>
    );
  }
  const names = step3NamesOfIds(mark.ids, nameOf);
  return (
    <section
      role="note"
      data-testid="step3-storyboard-mark"
      className="space-y-1.5 rounded-2xl border border-status-draft/30 bg-status-draft/10 px-4 py-3"
    >
      <h5 className="flex items-center gap-2 text-sm font-semibold text-status-draft">
        <TriangleAlert aria-hidden className="size-4 shrink-0" />
        {t("rc3_step3_mark_changed_title")}
      </h5>
      {names.length > 0 && (
        <p className="text-sm text-ink" data-testid="step3-storyboard-mark-names">
          {interpolate(t("rc3_step3_mark_changed_names"), { names: names.join(", ") })}
        </p>
      )}
      <p className="text-sm text-ink-muted">{t("rc3_step3_mark_changed_hint")}</p>
    </section>
  );
}
