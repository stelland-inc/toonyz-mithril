"use client";

import { useAccountBalance } from "../hooks/useAccountBalance";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/shadcnUI/Popover";
import { balanceLevel, formatSpendLabel, type BalanceLevel } from "@/lib/credits/format";
import { interpolate } from "@/lib/i18n";
import { useLanguage } from "@/contexts/LanguageContext";
import { ChargesPanel } from "./ChargesPanel";

const LEVEL_CLASSES: Record<BalanceLevel, string> = {
  ok: "border-line text-ink",
  low: "border-status-draft/40 bg-status-draft/10 text-status-draft",
  empty: "border-status-failed/40 bg-status-failed/10 text-status-failed",
  no_grant: "border-line text-ink-muted",
  not_limited: "border-line text-ink-muted",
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
          className={`flex flex-col items-end rounded-xl border bg-white/[0.04] px-3 py-1 font-ui text-xs leading-tight transition-colors hover:border-line-strong hover:bg-white/[0.07] outline-none focus-visible:ring-2 focus-visible:ring-brand-strong/70 ${LEVEL_CLASSES[level]}`}
        >
          <span className="font-semibold">{main}</span>
          <span className="text-ink-muted">
            {interpolate(t("credit_chip_project_spent"), {
              amount: formatSpendLabel(balance.projectSpentUsd, unit),
            })}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="end" className="max-h-96 w-96 overflow-y-auto border-line bg-surface font-ui text-ink">
        <h3 className="mb-1 text-sm font-semibold text-ink">{t("credit_panel_title")}</h3>
        <ChargesPanel charges={balance.charges} error={balance.chargesError} />
      </PopoverContent>
    </Popover>
  );
}
