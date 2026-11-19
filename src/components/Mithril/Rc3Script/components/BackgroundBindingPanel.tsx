"use client";

import { useState } from "react";
import { ImageOff } from "lucide-react";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3BindingDetail } from "../../services/firestore/types";
import type { Rc3BindingAction, Rc3BindingResult } from "../hooks/useRc3StoryboardBinding";
import { shotLabel } from "../utils/shotLabels";

/**
 * R0.3 of the room audit (owner decisions D3, D4): shots whose frame does not use its scene's background.
 *
 * Plain language only (owner rule): each row says what is wrong in words and offers the two explicit repairs, the
 * scene's own background or "no background on purpose" with a reason. The check code is kept for the technical fold.
 * A shot whose place has no background at all is listed for information, with nothing to repair here.
 */

const MESSAGE: Record<string, TranslationKey> = {
  FRAME_BACKGROUND_MISSING: "rc3_binding_missing",
  FRAME_BACKGROUND_FOREIGN: "rc3_binding_foreign",
  FRAME_BACKGROUND_EXTRA: "rc3_binding_extra",
  PLACE_WITHOUT_BACKGROUND: "rc3_binding_no_sheet",
};
const REPAIRABLE = new Set(["FRAME_BACKGROUND_MISSING", "FRAME_BACKGROUND_FOREIGN", "FRAME_BACKGROUND_EXTRA"]);
const REASON_MIN = 10;

interface BackgroundBindingPanelProps {
  details: Rc3BindingDetail[];
  exceptions: Record<string, { reason: string }>;
  pendingShotId: string | null;
  errorCode: string | null;
  onRepair: (shotId: string, action: Rc3BindingAction, reason?: string) => Promise<Rc3BindingResult>;
}

export function BackgroundBindingPanel({ details, exceptions, pendingShotId, errorCode, onRepair }: BackgroundBindingPanelProps) {
  const { t } = useLanguage();
  const [reasonFor, setReasonFor] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const rows = details.filter((d) => MESSAGE[d.code]);
  const marked = Object.entries(exceptions);
  if (rows.length === 0 && marked.length === 0) return null;

  return (
    <section className="space-y-2" data-testid="background-binding-panel">
      <h5 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-[0.08em] text-muted-foreground">
        <ImageOff className="size-3.5" aria-hidden />
        {t("rc3_binding_title")}
      </h5>
      <ul className="space-y-1.5">
        {rows.map((d) => (
          <li key={`${d.shotId}-${d.code}`} className="rounded-lg border border-border/60 px-3 py-2 text-sm" data-testid={`binding-${d.shotId}`}>
            <p>
              <span className="font-medium">{shotLabel(t, d.shotId)}</span>: {t(MESSAGE[d.code])}
            </p>
            {REPAIRABLE.has(d.code) && (
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                <Button
                  variant="outline"
                  size="sm"
                  disabled={pendingShotId !== null}
                  onClick={() => void onRepair(d.shotId, "use_scene_background")}
                >
                  {t("rc3_binding_use_scene")}
                </Button>
                {reasonFor === d.shotId ? (
                  <span className="flex flex-wrap items-center gap-2">
                    <input
                      className="h-8 min-w-[16rem] rounded-md border border-border bg-background px-2 text-sm"
                      value={reason}
                      onChange={(e) => setReason(e.target.value)}
                      placeholder={t("rc3_binding_reason_placeholder")}
                      aria-label={t("rc3_binding_reason_placeholder")}
                    />
                    <Button
                      variant="outline"
                      size="sm"
                      disabled={pendingShotId !== null || reason.trim().length < REASON_MIN}
                      onClick={async () => {
                        const result = await onRepair(d.shotId, "mark_no_background", reason.trim());
                        if (result.success) {
                          setReasonFor(null);
                          setReason("");
                        }
                      }}
                    >
                      {t("rc3_binding_mark_confirm")}
                    </Button>
                  </span>
                ) : (
                  <Button variant="outline" size="sm" disabled={pendingShotId !== null} onClick={() => setReasonFor(d.shotId)}>
                    {t("rc3_binding_mark_none")}
                  </Button>
                )}
              </div>
            )}
            <details className="mt-1 text-xs text-muted-foreground">
              <summary className="cursor-pointer">{t("rc3_binding_technical")}</summary>
              <span className="font-mono">{d.code}</span>
            </details>
          </li>
        ))}
        {marked.map(([shotId, mark]) => (
          <li key={`marked-${shotId}`} className="rounded-lg border border-border/40 px-3 py-2 text-sm text-muted-foreground">
            <span className="font-medium">{shotLabel(t, shotId)}</span>: {t("rc3_binding_marked")} ({mark.reason})
          </li>
        ))}
      </ul>
      {errorCode && <p className="text-xs text-status-failed">{t("rc3_binding_failed")}</p>}
    </section>
  );
}
