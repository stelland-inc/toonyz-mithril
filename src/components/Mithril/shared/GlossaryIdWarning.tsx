"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { findGlossaryIds } from "./glossaryIds";

/**
 * Inline warning naming the glossary IDs still in `text` (#939). Computed from the live
 * value, so editing an ID out clears it at once. Warn-only: nothing is blocked or rewritten.
 */
export function GlossaryIdWarning({ text, className = "" }: { text: string | null | undefined; className?: string }) {
  const { t } = useLanguage();
  const ids = findGlossaryIds(text);
  if (ids.length === 0) return null;
  return (
    <p role="status" className={`mt-1 text-xs text-amber-600 dark:text-amber-400 ${className}`}>
      {t("glossary_id_warning")} <span className="font-mono">{ids.join(", ")}</span>
    </p>
  );
}
