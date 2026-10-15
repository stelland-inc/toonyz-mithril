"use client";

import { useLanguage } from "@/contexts/LanguageContext";

/** #944: "out of source order" badge on a scene the order lint found displaced. Warn-only. */
export function SourceOrderBadge() {
  const { t } = useLanguage();
  return (
    <span
      title={t("story_adaptation_order_displaced_title")}
      className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-400"
    >
      {t("story_adaptation_order_displaced")}
    </span>
  );
}

/** #951: on a scene whose source excerpt belongs to another part. `partIndex` is 0-based. Warn-only. */
export function OutOfPartBadge({ partIndex }: { partIndex: number }) {
  const { t } = useLanguage();
  const part = String(partIndex + 1);
  return (
    <span
      title={t("story_adaptation_out_of_part_title").replace("{part}", part)}
      className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-400"
    >
      {t("story_adaptation_out_of_part").replace("{part}", part)}
    </span>
  );
}

/** #950: on the hook scene when its return in the story has no callback adding new meaning. Warn-only. */
export function HookCallbackBadge() {
  const { t } = useLanguage();
  return (
    <span
      title={t("story_adaptation_hook_callback_missing_title")}
      className="inline-flex items-center rounded-full border border-amber-300 bg-amber-50 px-2 py-0.5 text-[10px] font-semibold text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-400"
    >
      {t("story_adaptation_hook_callback_missing")}
    </span>
  );
}

/** #944: count banner above the scene list; renders nothing when no scene is displaced. */
export function SourceOrderSummary({ count }: { count: number }) {
  const { t } = useLanguage();
  if (count <= 0) return null;
  return (
    <p role="status" className="bg-amber-50 px-3 py-1.5 text-xs text-amber-700 dark:bg-amber-950/30 dark:text-amber-400">
      {t("story_adaptation_order_count").replace("{count}", String(count))}
    </p>
  );
}
