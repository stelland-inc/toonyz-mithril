"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/shadcnUI/Button";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import {
  setRc3LedgerStatus,
  subscribeToRc3Ledger,
  type Rc3LedgerEntry,
  type Rc3LedgerStatus,
} from "../../services/firestore/rc3Ledger";

const ATTRIBUTE_KEYS: Record<Rc3LedgerEntry["attribute"], TranslationKey> = {
  outfit: "rc3_ledger_outfit",
  possession: "rc3_ledger_possession",
  condition: "rc3_ledger_condition",
};
const SCOPE_KEYS: Record<Rc3LedgerEntry["scope"], TranslationKey> = {
  scene: "rc3_ledger_scope_scene",
  arc: "rc3_ledger_scope_arc",
  series: "rc3_ledger_scope_series",
};
const STATUS_KEYS: Record<Rc3LedgerStatus, TranslationKey> = {
  proposed: "rc3_ledger_status_proposed",
  approved: "rc3_ledger_status_approved",
  retired: "rc3_ledger_status_retired",
};

/**
 * Batch 14: facts that may outlast a scene, proposed by code from the episode's staging. Only
 * approved ones reach the next episode. Renders nothing while there are none.
 */
export function LedgerPanel({ projectId, approver }: { projectId: string; approver: { id: string; name: string } | null }) {
  const { t } = useLanguage();
  const [entries, setEntries] = useState<Rc3LedgerEntry[]>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setEntries([]);
    return subscribeToRc3Ledger(projectId, setEntries);
  }, [projectId]);

  if (entries.length === 0) return null;

  const decide = async (entry: Rc3LedgerEntry, status: Rc3LedgerStatus) => {
    if (!approver) return;
    setError(null);
    try {
      await setRc3LedgerStatus(projectId, entry.entryId, status, approver.name);
    } catch (err) {
      console.error("Failed to save the ledger decision:", err);
      setError(t("rc3_ledger_save_failed"));
    }
  };

  return (
    <section className="space-y-2 rounded-lg border border-gray-200 p-4 dark:border-gray-700" data-testid="ledger">
      <h3 className="text-sm font-bold text-gray-700 dark:text-gray-300">{t("rc3_ledger_title")}</h3>
      <p className="text-xs text-gray-500 dark:text-gray-400">{t("rc3_ledger_note")}</p>
      <ul className="space-y-1 text-sm">
        {entries.map((entry) => (
          <li key={entry.entryId} className="flex flex-wrap items-center gap-2" data-testid={`ledger-${entry.entryId}`}>
            <span className="text-gray-800 dark:text-gray-200">
              {interpolate(t(ATTRIBUTE_KEYS[entry.attribute]), { name: entry.name, value: entry.value })}
            </span>
            <span className="font-mono text-xs text-gray-500">
              {entry.validFrom?.shotId} · {t(SCOPE_KEYS[entry.scope])}
            </span>
            <span className="text-xs text-gray-500" data-status={entry.status}>
              {t(STATUS_KEYS[entry.status])}
            </span>
            {approver && entry.status !== "approved" && (
              <Button variant="outline" className="h-auto px-2 py-0.5 text-xs" onClick={() => void decide(entry, "approved")}>
                {t("rc3_ledger_approve")}
              </Button>
            )}
            {approver && entry.status !== "retired" && (
              <Button variant="outline" className="h-auto px-2 py-0.5 text-xs" onClick={() => void decide(entry, "retired")}>
                {t("rc3_ledger_retire")}
              </Button>
            )}
          </li>
        ))}
      </ul>
      {error && <p className="text-xs text-red-600 dark:text-red-400">{error}</p>}
    </section>
  );
}
