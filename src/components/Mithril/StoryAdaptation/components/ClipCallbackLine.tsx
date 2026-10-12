"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n/translations.generated";
import type { AdaptedClip } from "../../services/firestore/types";
import { resolveCallback, type ClipPosition } from "../utils/clipCallback";

const KIND_LABEL_KEYS: Record<string, TranslationKey> = {
  repeat: "story_adaptation_callback_kind_repeat",
  echo: "story_adaptation_callback_kind_echo",
  mirror: "story_adaptation_callback_kind_mirror",
};

interface ClipCallbackLineProps {
  clip: Pick<AdaptedClip, "callback">;
  positions: Map<string, ClipPosition>;
}

/** Read-only bookend line (#929): where this clip deliberately returns to. */
export function ClipCallbackLine({ clip, positions }: ClipCallbackLineProps) {
  const { t } = useLanguage();
  const resolved = resolveCallback(clip, positions);
  if (!resolved) return null;

  // Keep `change` on a missing target: it is the only record of what the bookend was, and
  // the director needs it to restore or retarget the callback.
  if (resolved.state === "missing") {
    return (
      <p className="text-[11px] text-amber-600 dark:text-amber-400">
        ↩ {t("story_adaptation_callback_missing")}
        {resolved.change ? ` — ${resolved.change}` : ""}
      </p>
    );
  }

  const kind = t(KIND_LABEL_KEYS[resolved.kind] ?? "story_adaptation_callback_kind_other");
  return (
    <p className="text-[11px] text-gray-500 dark:text-gray-400">
      ↩{" "}
      {interpolate(t("story_adaptation_callback_target"), {
        scene: resolved.target.scene,
        clip: resolved.target.clip,
        kind,
      })}
      {resolved.change ? ` — ${resolved.change}` : ""}
    </p>
  );
}
