"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3JoinCheck } from "../../services/firestore/types";

const CHANGED: Record<Rc3JoinCheck["changed"][number], TranslationKey> = {
  person: "rc3_video_join_person",
  hands: "rc3_video_join_hands",
  side: "rc3_video_join_side",
  door: "rc3_video_join_door",
  things: "rc3_video_join_things",
  light: "rc3_video_join_light",
};

/**
 * Step 6 story audit (warn-only): what changed over the cut from the clip before. Nothing is shown when the clip before
 * was made again since: the answer was about another picture.
 */
export function ClipJoinLine({
  check,
  beforeFrameKey,
  testId,
}: {
  check: Rc3JoinCheck | null | undefined;
  beforeFrameKey?: string | null;
  testId: string;
}) {
  const { t } = useLanguage();
  if (!check || (check.previousFrameKey ?? null) !== (beforeFrameKey ?? null)) return null;
  const what = check.changed.map((kind) => t(CHANGED[kind])).join(", ");
  const warn = !check.error && what !== "";
  return (
    <p className={`text-xs ${warn ? "text-status-draft" : "text-ink-muted"}`} data-testid={testId}>
      {check.error ? t("rc3_video_join_not_checked") : warn ? interpolate(t("rc3_video_join_changed"), { what }) : t("rc3_video_join_ok")}
    </p>
  );
}
