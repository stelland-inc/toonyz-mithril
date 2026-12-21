"use client";

import { useId, useState } from "react";
import { Input, cn } from "@/ui";
import { Button } from "@/features/studio/StudioButton";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import { actionFailureText } from "@/lib/credits/refusal";
import { formatUsd, suggestedLimit } from "../utils/clipCost";

interface PlanCostLimitProps {
  budgetUsd: number;
  spentUsd: number;
  /** Clips still to make (none yet, or failed) and what they are estimated at; null when the rate is unknown. */
  remaining: { count: number; usd: number | null };
  onSave: (budgetUsd: number) => Promise<void>;
}

/**
 * The plan's cost limit, changed in place (step 6 check, 2026-12-18). Clips stop at the limit, and the only way on was
 * a new plan. Saving is free: nothing is made, and every clip still asks first.
 */
export function PlanCostLimit({ budgetUsd, spentUsd, remaining, onSave }: PlanCostLimitProps) {
  const { t } = useLanguage();
  const inputId = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const needed = remaining.count > 0 && remaining.usd !== null ? spentUsd + remaining.usd : null;
  const short = needed !== null && needed > budgetUsd;
  const value = Number(draft);
  const valid = draft !== null && Number.isFinite(value) && value > 0;

  const open = () => {
    setError(null);
    setDraft(String(short ? suggestedLimit(needed) : budgetUsd));
  };
  const save = async () => {
    if (!valid || saving) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(value);
      setDraft(null);
    } catch (err) {
      setError(actionFailureText(err));
    }
    setSaving(false);
  };

  return (
    <div className="space-y-2" data-testid="plan-cost-limit">
      {short && (
        <p className="text-xs leading-relaxed text-status-draft" role="status" data-testid="plan-limit-short">
          {interpolate(t("rc3_video_limit_short"), {
            count: remaining.count,
            need: formatUsd(remaining.usd ?? 0),
            left: formatLeft(budgetUsd - spentUsd),
          })}
        </p>
      )}
      {draft === null ? (
        <Button variant="outline" className={cn("h-8 px-3 text-xs", short && "border-status-draft/40 text-status-draft")} data-fix-id="plan-cost-limit" onClick={open}>
          {short ? interpolate(t("rc3_video_limit_raise"), { amount: formatUsd(suggestedLimit(needed)) }) : t("rc3_video_limit_change")}
        </Button>
      ) : (
        <form
          className="flex flex-wrap items-center gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <label htmlFor={inputId} className="text-xs text-ink-muted">
            {t("rc3_video_limit_new")}
          </label>
          <Input
            id={inputId}
            type="number"
            min="0"
            step="0.01"
            autoFocus
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            wrapperClassName="w-24"
            className="h-8 rounded-lg px-3 text-xs tabular-nums [color-scheme:dark]"
            aria-invalid={valid ? undefined : true}
          />
          <Button type="submit" className="h-8 px-3 text-xs" disabled={!valid || saving}>
            {t("rc3_video_limit_save")}
          </Button>
          <Button type="button" variant="outline" className="h-8 px-3 text-xs" onClick={() => setDraft(null)} disabled={saving}>
            {t("rc3_video_limit_cancel")}
          </Button>
          <p className="basis-full text-xs text-ink-subtle">{t("rc3_video_limit_note")}</p>
        </form>
      )}
      {error && (
        <p role="alert" className="text-xs text-status-failed">
          {error}
        </p>
      )}
    </div>
  );
}

const formatLeft = (usd: number) => (usd > 0 ? formatUsd(usd) : "$0.00");
