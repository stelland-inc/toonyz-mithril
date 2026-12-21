"use client";

import { useState } from "react";
import { ArrowRight } from "lucide-react";
import { Button, Field, Textarea } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { isRc3ReviewOverrideEnabled } from "@/lib/rc3/rc3ReviewOverride";
import { useRc3Config } from "@/lib/rc3/useRc3Config";
import type { Rc3ReviewOverride } from "../../services/firestore/types";

/** Shortest reason the backend accepts (`rc3_review.MIN_REASON_CHARS`). */
const MIN_REASON_CHARS = 5;

export interface ReviewContinueProps {
  kind: "direction" | "storyboard" | "video";
  status: string;
  /** Check errors that make it not continuable (for a direction, those an approval cannot clear with a reason). */
  checkErrorCount: number;
  /** True when the document holds a result (direction, storyboard, or plan + generation). */
  hasResult: boolean;
  override?: Rc3ReviewOverride | null;
  projectId: string;
  runId: string;
  directionId: string;
  storyboardId?: string;
  planId?: string;
  testId: string;
}

/**
 * Continue an RC3 document the model marked "review" (batch 1, intent rc3-review-is-a-dead-end).
 * Shows the recorded decision once made. The button appears only behind the gate, only for a
 * "review" document with a result and no check errors; the backend re-checks all of it.
 * Firestore pushes the new status, so the stage updates by itself after a success.
 */
export function ReviewContinue(props: ReviewContinueProps) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // Audit P0.3 (UX-07): the server's switch decides; the env flag only while the server can't say.
  const config = useRc3Config();
  const enabled = config ? config.reviewOverride : isRc3ReviewOverrideEnabled();

  if (props.override) {
    return (
      <p className="text-xs text-status-draft" data-testid={`${props.testId}-recorded`}>
        {interpolate(t("rc3_review_continued"), {
          name: props.override.by?.name || props.override.by?.id || "?",
          reason: props.override.reason,
        })}
      </p>
    );
  }
  if (props.status !== "review" || !props.hasResult) {
    return null;
  }
  if (props.checkErrorCount > 0 || !enabled) {
    // Audit P0.3 (UX-12): say why there is no way on, instead of hiding it.
    return (
      <p className="text-xs text-status-draft" data-testid={`${props.testId}-unavailable`}>
        {props.checkErrorCount > 0
          ? interpolate(t("rc3_review_fix_errors_first"), { n: String(props.checkErrorCount) })
          : t("rc3_review_override_off")}
      </p>
    );
  }

  const trimmed = reason.trim();
  const submit = async () => {
    if (trimmed.length < MIN_REASON_CHARS) {
      setError(interpolate(t("rc3_review_reason_short"), { n: String(MIN_REASON_CHARS) }));
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const response = await fetch("/api/rc3-review/orchestrator/continue", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          kind: props.kind,
          projectId: props.projectId,
          runId: props.runId,
          directionId: props.directionId,
          storyboardId: props.storyboardId,
          planId: props.planId,
          reason: trimmed,
        }),
      });
      if (!response.ok) {
        const data = (await response.json().catch(() => ({}))) as { error?: string; code?: string };
        setError(interpolate(t("rc3_review_error"), { message: data.error || data.code || String(response.status) }));
        return;
      }
      setOpen(false);
    } catch (err) {
      setError(interpolate(t("rc3_review_error"), { message: err instanceof Error ? err.message : String(err) }));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 rounded-2xl border border-status-draft/30 bg-status-draft/[0.08] p-4" data-testid={props.testId}>
      <p className="text-small leading-relaxed text-status-draft">{t("rc3_review_continue_hint")}</p>
      {props.kind === "storyboard" && (
        <p className="text-xs text-ink-muted" data-testid={`${props.testId}-no-pictures`}>{t("rc3_review_storyboard_no_pictures")}</p>
      )}
      {!open ? (
        <Button variant="secondary" size="sm" onClick={() => setOpen(true)} data-testid={`${props.testId}-open`}>
          {t("rc3_review_continue")}
          <ArrowRight aria-hidden />
        </Button>
      ) : (
        <div className="space-y-3">
          <Field label={t("rc3_review_reason_label")}>
            <Textarea
              autoGrow
              rows={3}
              maxRows={8}
              className="px-3.5 py-2.5 text-small"
              placeholder={t("rc3_review_reason_placeholder")}
              value={reason}
              onChange={(event) => setReason(event.target.value)}
              disabled={busy}
              data-testid={`${props.testId}-reason`}
            />
          </Field>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button variant="ghost" size="sm" onClick={() => setOpen(false)} disabled={busy}>
              {t("rc3_review_cancel")}
            </Button>
            <Button size="sm" onClick={submit} loading={busy} data-testid={`${props.testId}-submit`}>
              {t("rc3_review_submit")}
            </Button>
          </div>
        </div>
      )}
      {error && (
        <p className="text-xs text-status-failed" role="alert" data-testid={`${props.testId}-error`}>
          {error}
        </p>
      )}
    </div>
  );
}
