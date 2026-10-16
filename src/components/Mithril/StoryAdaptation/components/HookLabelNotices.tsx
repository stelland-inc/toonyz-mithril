"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { Button } from "@/components/shadcnUI/Button";
import type { AdaptedScene } from "../../services/firestore/types";
import type { HookHint, HookLabelWarnings } from "../utils/hookLabels";

/** #945: warn-only notice above the scene list when the opening-hook labels disagree. */
export function HookLabelWarning({ warnings }: { warnings: HookLabelWarnings }) {
  const { t } = useLanguage();
  if (!warnings.multiple && warnings.misplaced.length === 0) return null;
  return (
    <p role="status" className="bg-amber-50 px-3 py-1.5 text-xs text-amber-700 dark:bg-amber-950/30 dark:text-amber-400">
      {warnings.multiple ? t("story_adaptation_hook_warn_multiple") : t("story_adaptation_hook_warn_not_first")}
    </p>
  );
}

interface HookHintLineProps {
  hint: HookHint;
  onApply: (hookType: AdaptedScene["hookType"]) => void;
  onDismiss: () => void;
}

/** One click applies the suggested label; ignoring it is fine. Never changes a scene by itself. */
export function HookHintLine({ hint, onApply, onDismiss }: HookHintLineProps) {
  const { t } = useLanguage();
  const isSet = hint.kind === "set";
  return (
    <div role="status" className="flex flex-wrap items-center gap-2 bg-sky-50 px-3 py-1.5 text-xs text-sky-800 dark:bg-sky-950/30 dark:text-sky-300">
      <span>{isSet ? t("story_adaptation_hint_set_first") : t("story_adaptation_hint_unset_first")}</span>
      <Button type="button" size="sm" variant="outline" className="h-auto px-2 py-0.5 text-xs" onClick={() => onApply(hint.suggested)}>
        {isSet ? t("story_adaptation_hint_set_first_action") : t("story_adaptation_hint_unset_first_action")}
      </Button>
      <Button type="button" size="sm" variant="ghost" className="h-auto px-2 py-0.5 text-xs" onClick={onDismiss}>
        {t("story_adaptation_hint_dismiss")}
      </Button>
    </div>
  );
}
