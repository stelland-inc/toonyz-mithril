"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import type { TranslationKey } from "@/lib/i18n";
import type { AdaptedScene } from "../../services/firestore/types";

type HookType = AdaptedScene["hookType"];

const HOOK_TYPE_CONFIG: Record<HookType, { labelKey: TranslationKey; className: string }> = {
  opening_hook: {
    labelKey: "story_adaptation_hook_opening_hook",
    className: "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300",
  },
  escalation: {
    labelKey: "story_adaptation_hook_escalation",
    className: "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300",
  },
  cliffhanger: {
    labelKey: "story_adaptation_hook_cliffhanger",
    className: "border-red-200 bg-red-50 text-red-700 dark:border-red-900 dark:bg-red-950/60 dark:text-red-300",
  },
  reveal: {
    labelKey: "story_adaptation_hook_reveal",
    className: "border-violet-200 bg-violet-50 text-violet-700 dark:border-violet-900 dark:bg-violet-950/60 dark:text-violet-300",
  },
  climax: {
    labelKey: "story_adaptation_hook_climax",
    className: "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300",
  },
  resolution: {
    labelKey: "story_adaptation_hook_resolution",
    className: "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300",
  },
};

const FALLBACK_CLASSNAME =
  "border-gray-200 bg-gray-50 text-gray-700 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-300";

interface HookTypeBadgeProps {
  hookType: HookType;
  conformant?: boolean;
  title?: string;
  /** #945: when given, the badge is a select over the six hook types. */
  onChange?: (hookType: HookType) => void;
}

export function HookTypeBadge({ hookType, conformant, title, onChange }: HookTypeBadgeProps) {
  const { t } = useLanguage();
  const config = HOOK_TYPE_CONFIG[hookType];
  // Unknown hook type (backend added one the UI has no key for): show the raw
  // enum value rather than an empty badge.
  const label = config ? t(config.labelKey) : hookType;

  if (onChange) {
    return (
      <select
        aria-label={t("story_adaptation_hook_select_label")}
        title={title}
        value={hookType}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.stopPropagation()}
        onChange={(e) => onChange(e.target.value as HookType)}
        className={`cursor-pointer rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${config?.className ?? FALLBACK_CLASSNAME} ${conformant ? "ring-1 ring-inset ring-current" : ""}`}
      >
        {!config && <option value={hookType}>{hookType}</option>}
        {(Object.keys(HOOK_TYPE_CONFIG) as HookType[]).map((value) => (
          <option key={value} value={value} className="bg-white text-gray-900 dark:bg-gray-900 dark:text-gray-100">
            {t(HOOK_TYPE_CONFIG[value].labelKey)}
          </option>
        ))}
      </select>
    );
  }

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
