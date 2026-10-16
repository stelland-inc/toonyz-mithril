"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { AdaptedScene } from "../../services/firestore/types";

type DirectionArchetype = NonNullable<AdaptedScene["directionArchetype"]>;

// Same nine-value taxonomy the DirectionAnalysis stage badges, so the labels reuse
// its keys rather than carrying a second Korean translation of the same words.
const ARCHETYPE_CONFIG: Record<DirectionArchetype, { labelKey: TranslationKey; className: string }> = {
  pursuit:       { labelKey: "direction_analysis_archetype_pursuit",       className: "border-orange-200 bg-orange-50 text-orange-700 dark:border-orange-900 dark:bg-orange-950/60 dark:text-orange-300" },
  duel:          { labelKey: "direction_analysis_archetype_duel",          className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300" },
  impact:        { labelKey: "direction_analysis_archetype_impact",        className: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300" },
  journey:       { labelKey: "direction_analysis_archetype_journey",       className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300" },
  atmosphere:    { labelKey: "direction_analysis_archetype_atmosphere",    className: "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/60 dark:text-violet-300" },
  reveal:        { labelKey: "direction_analysis_archetype_reveal",        className: "border-purple-200 bg-purple-50 text-purple-700 dark:border-purple-900 dark:bg-purple-950/60 dark:text-purple-300" },
  confrontation: { labelKey: "direction_analysis_archetype_confrontation", className: "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300" },
  interrogation: { labelKey: "direction_analysis_archetype_interrogation", className: "border-yellow-200 bg-yellow-50 text-yellow-700 dark:border-yellow-900 dark:bg-yellow-950/60 dark:text-yellow-300" },
  negotiation:   { labelKey: "direction_analysis_archetype_negotiation",   className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300" },
};

const FALLBACK_CLASSNAME =
  "border-gray-200 bg-gray-50 text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300";

interface DirectionArchetypeBadgeProps {
  /** Optional only in edit mode (`onChange`), where a scene with no archetype can be given one. */
  archetype?: DirectionArchetype;
  conformant?: boolean;
  title?: string;
  /** #945: when given, the badge is a select over the nine archetypes. */
  onChange?: (archetype: DirectionArchetype) => void;
}

export function DirectionArchetypeBadge({ archetype, conformant, title, onChange }: DirectionArchetypeBadgeProps) {
  const { t } = useLanguage();
  const config = archetype ? ARCHETYPE_CONFIG[archetype] : undefined;

  if (onChange) {
    return (
      <select
        aria-label={t("story_adaptation_archetype_select_label")}
        title={title}
        value={archetype ?? ""}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.stopPropagation()}
        onChange={(e) => onChange(e.target.value as DirectionArchetype)}
        className={`cursor-pointer rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${config?.className ?? FALLBACK_CLASSNAME} ${conformant ? "ring-1 ring-inset ring-current" : ""}`}
      >
        {!archetype && <option value="" disabled>{t("story_adaptation_archetype_select_label")}</option>}
        {archetype && !config && <option value={archetype}>{archetype}</option>}
        {(Object.keys(ARCHETYPE_CONFIG) as DirectionArchetype[]).map((value) => (
          <option key={value} value={value} className="bg-white text-gray-900 dark:bg-gray-900 dark:text-gray-100">
            {t(ARCHETYPE_CONFIG[value].labelKey)}
          </option>
        ))}
      </select>
    );
  }
  if (!archetype) return null;
  // Unknown archetype (backend added one the UI has no key for): show the raw
  // enum value rather than an empty badge.
  const label = config ? t(config.labelKey) : archetype;

  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${config?.className ?? FALLBACK_CLASSNAME} ${conformant ? "ring-1 ring-inset ring-current" : ""}`}
    >
      {label}
      {conformant && <span aria-hidden className="text-[9px] leading-none opacity-70">✓</span>}
    </span>
  );
}
