"use client";

import { AlertTriangle } from "lucide-react";
import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate } from "@/lib/i18n";
import type { TranslationKey } from "@/lib/i18n";
import type { Rc3EnvTrace } from "../../services/firestore/types";

/**
 * R0 of the room audit: what a keyframe or clip draw got that a person should know, in plain words (owner rule): its
 * planned positions were not sent, its background picture had people drawn in, its room list was read from an older
 * picture, a picture of the undamaged room replaced the damaged one, or the space on the far side of a door has no
 * picture of its own (CD-105). Reference images left out to fit the model's
 * limit are counted. Nothing shows for a draw made before R0 or with nothing to say.
 */

const WARNING: Record<string, TranslationKey> = {
  STAGING_NOT_SENT: "rc3_room_warning_staging",
  BACKGROUND_PEOPLE_CHECK_FAILED: "rc3_room_warning_people",
  PLACE_RECORD_FROM_OLD_PICTURE: "rc3_room_warning_old_record",
  STATE_SHEET_REPLACED: "rc3_room_warning_state_sheet",
  // CD-105 F-5a: the shot shows, or looks through a door into, a space beyond a place without a room picture of it.
  FAR_SIDE_HAS_NO_PICTURE: "rc3_room_warning_far_side",
};

export function RoomWarningsLine({
  trace,
  testId,
  hide,
}: {
  trace?: Rc3EnvTrace | null;
  testId?: string;
  /** #1120: warnings another list on the card answers for (the server may have dropped or accepted them). */
  hide?: readonly string[];
}) {
  const { t } = useLanguage();
  const warnings = (trace?.warnings ?? []).filter((w) => WARNING[w] && !hide?.includes(w));
  const omitted = trace?.references?.omitted?.length ?? 0;
  if (warnings.length === 0 && omitted === 0) return null;
  return (
    <ul className="space-y-0.5 text-xs text-status-pending" data-testid={testId}>
      {warnings.map((w) => (
        <li key={w} className="flex items-start gap-1">
          <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
          <span>{t(WARNING[w])}</span>
        </li>
      ))}
      {omitted > 0 && (
        <li className="flex items-start gap-1">
          <AlertTriangle className="mt-0.5 size-3 shrink-0" aria-hidden />
          <span>{interpolate(t("rc3_room_warning_omitted"), { count: String(omitted) })}</span>
        </li>
      )}
    </ul>
  );
}
