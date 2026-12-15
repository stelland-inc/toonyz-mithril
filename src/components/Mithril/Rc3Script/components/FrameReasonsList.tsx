"use client";

import { useState } from "react";
import { AlertTriangle } from "lucide-react";
import { cn } from "@/ui";
import { useLanguage } from "@/contexts/LanguageContext";
import type { Rc3FrameReason } from "../../services/firestore/types";
import { reasonKey } from "../utils/frameReasons";

/**
 * #1120 D10: why a frame needs a look, one plain sentence per reason, with the raw check text behind "Details" and a
 * line on what going on costs.
 */
export function FrameReasonsList({ reasons, testId }: { reasons: Rc3FrameReason[]; testId?: string }) {
  const { t } = useLanguage();
  const [open, setOpen] = useState(false);
  if (reasons.length === 0) return null;
  const keys = [...new Set(reasons.map(reasonKey))];
  return (
    <div className="space-y-1 text-xs" data-testid={testId}>
      <ul className="space-y-0.5 text-status-pending">
        {keys.map((key) => (
          <li key={key} className="flex items-start gap-1">
            <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
            <span>{t(key)}</span>
          </li>
        ))}
      </ul>
      <p className="text-ink-muted">{t("rc3_frame_reasons_cost")}</p>
      <button
        type="button"
        className={cn("text-ink-muted underline underline-offset-2", open && "text-ink")}
        onClick={() => setOpen((value) => !value)}
        aria-expanded={open}
      >
        {t("rc3_frame_reasons_details")}
      </button>
      {open && (
        <ul className="space-y-0.5 break-words font-mono text-ink-muted">
          {reasons.map((reason, index) => (
            <li key={index}>{reason.detail}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
