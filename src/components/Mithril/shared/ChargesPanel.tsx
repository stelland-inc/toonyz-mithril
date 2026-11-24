"use client";

import { formatSpendLabel } from "@/lib/credits/format";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { useLanguage } from "@/contexts/LanguageContext";
import type { GroupedCharge } from "../services/firestore/types";

const JOB_LABEL_KEYS: Record<string, TranslationKey> = {
  rc3_script: "credit_job_rc3_script",
  rc3_direction: "credit_job_rc3_direction",
  rc3_storyboard: "credit_job_rc3_storyboard",
  rc3_frame: "credit_job_rc3_frame",
  rc3_video_request: "credit_job_rc3_video_request",
  rc3_clip: "credit_job_rc3_clip",
  rc3_music: "credit_job_rc3_music",
};

interface ChargesPanelProps {
  charges: GroupedCharge[];
  /** The charges query failed (for example the composite index is missing). */
  error?: boolean;
  className?: string;
}

/**
 * A list of charges grouped per job (#1053 S6, S14): stage, amount deducted, balance before and
 * after, and an "estimated" mark. A job whose rows carry no balance shows its cost only.
 */
export function ChargesPanel({ charges, error = false, className = "" }: ChargesPanelProps) {
  const { t } = useLanguage();
  const unit = t("credit_unit");
  const money = (usd: number) => formatSpendLabel(usd, unit);

  if (error) {
    return <p className={`text-sm text-red-600 dark:text-red-400 ${className}`}>{t("credit_panel_error")}</p>;
  }
  if (charges.length === 0) {
    return <p className={`text-sm text-gray-500 dark:text-gray-400 ${className}`}>{t("credit_panel_empty")}</p>;
  }
  return (
    <ul className={`divide-y divide-gray-200 text-sm dark:divide-gray-800 ${className}`}>
      {charges.map((charge) => {
        const labelKey = JOB_LABEL_KEYS[charge.jobType];
        return (
          <li key={charge.jobId} className="flex items-start justify-between gap-3 py-2">
            <div className="min-w-0">
              <span className="font-medium text-gray-900 dark:text-gray-100">
                {labelKey ? t(labelKey) : charge.jobType}
              </span>
              {charge.estimated && (
                <span className="ml-2 rounded bg-gray-100 px-1.5 py-0.5 text-xs text-gray-600 dark:bg-gray-800 dark:text-gray-300">
                  {t("credit_panel_estimated")}
                </span>
              )}
            </div>
            <div className="shrink-0 text-right">
              <div className="font-mono text-gray-900 dark:text-gray-100">
                {interpolate(t("credit_panel_deducted"), { amount: money(charge.deductedUsd) })}
              </div>
              {charge.beforeUsd !== null && charge.afterUsd !== null && (
                <div className="font-mono text-xs text-gray-500 dark:text-gray-400">
                  {interpolate(t("credit_panel_balance_change"), {
                    before: money(charge.beforeUsd),
                    after: money(charge.afterUsd),
                  })}
                </div>
              )}
            </div>
          </li>
        );
      })}
    </ul>
  );
}
