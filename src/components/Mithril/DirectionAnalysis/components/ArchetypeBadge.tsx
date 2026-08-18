"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { SceneArchetype } from "../../services/firestore/types";

const ARCHETYPE_CONFIG: Record<SceneArchetype, { labelKey: TranslationKey; className: string }> = {
  pursuit: { labelKey: "direction_analysis_archetype_pursuit", className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  duel: { labelKey: "direction_analysis_archetype_duel", className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  impact: { labelKey: "direction_analysis_archetype_impact", className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  journey: { labelKey: "direction_analysis_archetype_journey", className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300" },
  atmosphere: { labelKey: "direction_analysis_archetype_atmosphere", className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300" },
  reveal: { labelKey: "direction_analysis_archetype_reveal", className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300" },
  confrontation: { labelKey: "direction_analysis_archetype_confrontation", className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300" },
  interrogation: { labelKey: "direction_analysis_archetype_interrogation", className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300" },
  negotiation: { labelKey: "direction_analysis_archetype_negotiation", className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300" },
};

const FALLBACK_CLASSNAME =
  "border-gray-200 bg-gray-50 text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300";

interface ArchetypeBadgeProps {
  archetype: SceneArchetype;
}

export function ArchetypeBadge({ archetype }: ArchetypeBadgeProps) {
  const { t } = useLanguage();
  const config = ARCHETYPE_CONFIG[archetype];
  // Unknown archetype (backend added one the UI has no key for): show the raw
  // enum value rather than an empty badge.
  const label = config ? t(config.labelKey) : archetype;

  return (
    <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${config?.className ?? FALLBACK_CLASSNAME}`}>
      {label}
    </span>
  );
}
