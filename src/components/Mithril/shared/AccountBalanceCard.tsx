"use client";

import { useEffect, useMemo, useState } from "react";
import { useMithrilAuth } from "../auth/MithrilAuthContext";
import { subscribeToUserCharges, subscribeToUserCredits } from "../services/firestore/credits";
import type { CreditTransaction, UserCredits } from "../services/firestore/types";
import { balanceLevel, formatSpendLabel, groupChargesByJob, remainingUsd } from "@/lib/credits/format";
import { useLanguage } from "@/contexts/LanguageContext";
import { ChargesPanel } from "./ChargesPanel";

/**
 * Credits page balance card (#1053 S15): granted, spent since the first grant and remaining,
 * above the user's charges across all projects. An account with no grant says so.
 */
export function AccountBalanceCard() {
  const { t } = useLanguage();
  const { user, isAdmin } = useMithrilAuth();
  const userId = user?.id ?? null;

  const [credits, setCredits] = useState<UserCredits | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [rows, setRows] = useState<CreditTransaction[]>([]);
  const [chargesError, setChargesError] = useState(false);

  useEffect(() => {
    setCredits(null);
    setLoaded(false);
    setRows([]);
    setChargesError(false);
    if (!userId) return;
    const offCredits = subscribeToUserCredits(
      userId,
      (next) => {
        setCredits(next);
        setLoaded(true);
      },
      () => setLoaded(true),
    );
    const offCharges = subscribeToUserCharges(
      userId,
      (next) => {
        setRows(next);
        setChargesError(false);
      },
      () => setChargesError(true),
    );
    return () => {
      offCredits();
      offCharges();
    };
  }, [userId]);

  const charges = useMemo(() => groupChargesByJob(rows), [rows]);
  if (!loaded) return null;

  const unit = t("credit_unit");
  const money = (usd: number) => formatSpendLabel(usd, unit);
  const remaining = remainingUsd(credits);
  const granted = typeof credits?.granted_usd === "number" ? credits.granted_usd : null;
  const level = balanceLevel(remaining, granted, isAdmin);
  const spentSinceGrant = (credits?.total_used_usd ?? 0) - (credits?.baseline_used_usd ?? 0);
  const remainingTone =
    level === "empty" ? "text-red-400" : level === "low" ? "text-amber-400" : "text-[#E8E8E8]";

  return (
    <section data-testid="account-balance-card" className="mx-12 mb-4 rounded-xl border border-[#272727] bg-[#211F21]">
      <div className="border-b border-[#272727] px-6 py-4 text-[15px] font-semibold">{t("credit_card_title")}</div>
      <div className="px-6 py-4">
        {remaining === null ? (
          <p className="text-sm text-gray-400">
            {level === "not_limited" ? t("credit_card_not_limited") : t("credit_card_no_grant")}
          </p>
        ) : (
          <dl className="grid grid-cols-3 gap-4">
            <div>
              <dt className="text-xs text-gray-500">{t("credit_card_granted")}</dt>
              <dd className="text-lg font-semibold">{money(granted ?? 0)}</dd>
            </div>
            <div>
              <dt className="text-xs text-gray-500">{t("credit_card_spent")}</dt>
              <dd className="text-lg font-semibold">{money(spentSinceGrant)}</dd>
            </div>
            <div>
              <dt className="text-xs text-gray-500">{t("credit_card_remaining")}</dt>
              <dd className={`text-lg font-semibold ${remainingTone}`}>{money(remaining)}</dd>
            </div>
          </dl>
        )}
      </div>
      <div className="border-t border-[#272727] px-6 py-4">
        <h3 className="mb-1 text-sm font-semibold text-gray-300">{t("credit_card_charges_title")}</h3>
        <ChargesPanel charges={charges} error={chargesError} />
      </div>
    </section>
  );
}
