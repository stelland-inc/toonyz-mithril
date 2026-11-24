"use client";

import { useAccountBalance } from "../hooks/useAccountBalance";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import { balanceLevel, formatSpendLabel, type BalanceLevel } from "@/lib/credits/format";
import { interpolate } from "@/lib/i18n";
import { useLanguage } from "@/contexts/LanguageContext";
import { ChargesPanel } from "./ChargesPanel";

const LEVEL_CLASSES: Record<BalanceLevel, string> = {
  ok: "border-gray-300 text-gray-700 dark:border-gray-700 dark:text-gray-200",
  low: "border-amber-400 bg-amber-50 text-amber-800 dark:border-amber-700 dark:bg-amber-950/40 dark:text-amber-300",
  empty: "border-red-400 bg-red-50 text-red-700 dark:border-red-800 dark:bg-red-950/40 dark:text-red-300",
  no_grant: "border-gray-300 text-gray-500 dark:border-gray-700 dark:text-gray-400",
  not_limited: "border-gray-300 text-gray-500 dark:border-gray-700 dark:text-gray-400",
};

/**
 * Live balance chip for the stage title row (#1053 S13). Shows what is left (or "no credits
 * granted" / "not limited" for an admin with no grant) and what this project has spent;
 * clicking opens this project's charges (S14). It listens to Firestore, so it never polls.
 */
export function BalanceChip({ projectId }: { projectId: string | null }) {
  const { t } = useLanguage();
  const balance = useAccountBalance(projectId);
  if (!balance.loaded) return null;

  const unit = t("credit_unit");
  const level = balanceLevel(balance.remainingUsd, balance.grantedUsd, balance.isAdmin);
  const main =
    balance.remainingUsd !== null
      ? interpolate(t("credit_chip_remaining"), { amount: formatSpendLabel(balance.remainingUsd, unit) })
      : level === "not_limited"
        ? t("credit_chip_not_limited")
        : t("credit_chip_no_grant");

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-level={level}
          title={t("credit_chip_open")}
          aria-label={t("credit_chip_open")}
          className={`flex flex-col items-end rounded-lg border px-3 py-1 text-xs leading-tight transition-colors hover:bg-gray-50 dark:hover:bg-gray-800 ${LEVEL_CLASSES[level]}`}
        >
          <span className="font-semibold">{main}</span>
          <span className="opacity-80">
            {interpolate(t("credit_chip_project_spent"), {
              amount: formatSpendLabel(balance.projectSpentUsd, unit),
            })}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-96 w-96 overflow-y-auto">
        <h3 className="mb-1 text-sm font-bold text-gray-900 dark:text-gray-100">{t("credit_panel_title")}</h3>
        <ChargesPanel charges={balance.charges} error={balance.chargesError} />
      </PopoverContent>
    </Popover>
  );
}
