"use client";

import { FileX2 } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { BlockedReason } from "../utils/blockedRun";
import { CheckActionButtons } from "./ReviewPanel";

/** Most unknowns listed before "+N more" (spec R10). */
const MAX_UNKNOWNS = 5;

/**
 * #1093: in place of the empty document of a blocked run. Says which model call stopped, lists its reasons in the
 * model's own words (code and path as a detail; codes are free text, so no wording depends on one), what the story
 * reading could not tell, one general hint, and "Write the script again" (the toolbar's run action, spec D5).
 */
export function BlockedRunPanel({
  reason,
  onRunAgain,
  runAgainDisabled = false,
}: {
  reason: BlockedReason;
  onRunAgain?: () => void;
  runAgainDisabled?: boolean;
}) {
  const { t } = useLanguage();
  const story = reason.step === "story";
  const unknowns = reason.unknowns.slice(0, MAX_UNKNOWNS);
  const moreUnknowns = reason.unknowns.length - unknowns.length;

  return (
    <section
      className="space-y-4 rounded-2xl border border-status-draft/30 bg-status-draft/[0.07] px-4 py-4"
      data-testid="rc3-blocked-panel"
      data-step={reason.step}
    >
      <div className="space-y-1.5">
        <h3 className="flex items-start gap-2 text-sm font-semibold text-status-draft">
          <FileX2 className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t(story ? "rc3_blocked_title_story" : "rc3_blocked_title_script")}
        </h3>
        <p className="text-sm leading-relaxed text-ink-muted">{t(story ? "rc3_blocked_body_story" : "rc3_blocked_body_script")}</p>
      </div>

      {reason.issues.length > 0 && (
        <div className="space-y-2">
          <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_blocked_reason")}</h4>
          <ul className="space-y-2">
            {reason.issues.map((issue, index) => (
              <li
                key={`${issue.code}-${index}`}
                className="space-y-1 rounded-xl border border-line bg-surface-raised/60 px-3 py-2.5"
                data-testid="rc3-blocked-issue"
              >
                {issue.message && <p className="text-sm leading-relaxed text-ink">{issue.message}</p>}
                <p className="font-mono text-[11px] text-ink-subtle">
                  {issue.code}
                  {issue.path ? ` · ${issue.path}` : ""}
                </p>
              </li>
            ))}
          </ul>
        </div>
      )}

      {unknowns.length > 0 && (
        <div className="space-y-2" data-testid="rc3-blocked-unknowns">
          <h4 className="text-xs font-semibold uppercase tracking-[0.08em] text-ink-subtle">{t("rc3_blocked_unknowns_title")}</h4>
          <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-ink">
            {unknowns.map((unknown, index) => (
              <li key={`${index}-${unknown}`}>{unknown}</li>
            ))}
          </ul>
          {moreUnknowns > 0 && (
            <p className="text-xs text-ink-subtle">{interpolate(t("rc3_blocked_unknowns_more"), { n: String(moreUnknowns) })}</p>
          )}
        </div>
      )}

      <p className="text-sm leading-relaxed text-ink-muted" data-testid="rc3-blocked-help">
        {t("rc3_blocked_help")}
      </p>

      <CheckActionButtons
        approveWithReason={false}
        runAgain
        actions={{ reasonCanApprove: false, everyErrorAllowsReason: true, onRunAgain, runAgainDisabled }}
      />
    </section>
  );
}
