"use client";

import { CircleStop, FileX2 } from "lucide-react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { CheckActionButtons } from "./ReviewPanel";

/**
 * #1100: in place of the empty document of a run that didn't finish, beside #1093's `BlockedRunPanel`. A failed run
 * says in one plain sentence that the error was on our side, offers "Write the script again" and keeps the raw error
 * under a closed "Details" for support. A run the PD stopped says so, with the same action and no details (spec D9).
 */
export function FailedRunPanel({
  stopped,
  errorText,
  errorStage,
  onRunAgain,
  runAgainDisabled = false,
}: {
  stopped: boolean;
  errorText: string;
  errorStage: string | null;
  onRunAgain?: () => void;
  runAgainDisabled?: boolean;
}) {
  const { t } = useLanguage();
  const Icon = stopped ? CircleStop : FileX2;

  return (
    <section
      className={cn(
        "space-y-4 rounded-2xl border px-4 py-4",
        stopped ? "border-line bg-surface-raised/40" : "border-status-draft/30 bg-status-draft/[0.07]"
      )}
      data-testid="rc3-failed-panel"
      data-kind={stopped ? "stopped" : "failed"}
    >
      <div className="space-y-1.5">
        <h3 className={cn("flex items-start gap-2 text-sm font-semibold", stopped ? "text-ink" : "text-status-draft")}>
          <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
          {t(stopped ? "rc3_stopped_title" : "rc3_failed_title")}
        </h3>
        <p className="text-sm leading-relaxed text-ink-muted">{t(stopped ? "rc3_stopped_body" : "rc3_failed_body")}</p>
      </div>

      <CheckActionButtons
        approveWithReason={false}
        runAgain
        actions={{ reasonCanApprove: false, everyErrorAllowsReason: true, onRunAgain, runAgainDisabled }}
      />

      {!stopped && errorText && (
        <details className="group text-xs" data-testid="rc3-failed-details">
          <summary className="cursor-pointer select-none font-medium text-ink-subtle outline-none hover:text-ink-muted focus-visible:text-ink">
            {t("rc3_failed_details")}
          </summary>
          <div className="mt-2 space-y-1 rounded-xl border border-line bg-surface-raised/60 px-3 py-2.5">
            {errorStage && <p className="font-mono text-[11px] text-ink-subtle">{errorStage}</p>}
            <p className="break-words font-mono text-ink-muted">{errorText}</p>
          </div>
        </details>
      )}
    </section>
  );
}
