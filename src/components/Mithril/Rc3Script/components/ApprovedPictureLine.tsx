"use client";

import { useLanguage } from "@/contexts/LanguageContext";
import { interpolate, type TranslationKey } from "@/lib/i18n";
import { Button } from "@/features/studio/StudioButton";
import type { Rc3ApprovedPicture, Rc3ApprovedPictureFinding } from "../../services/firestore/types";

/** The backend's code of a drawing stopped because its picture would not show the positions approved in Step 4. */
export const APPROVED_POSITIONS = "APPROVED_POSITIONS";
/** The same drawing stopped by a technical fault: nobody's position is wrong. */
export const APPROVED_POSITIONS_FAULT = "APPROVED_POSITIONS_FAULT";

/** The page's sentence for a stopped drawing, from its code or from a message that starts with it; null for any other. */
export function approvedPictureError(said: string | null | undefined): TranslationKey | null {
  if (said?.startsWith(APPROVED_POSITIONS_FAULT)) return "rc4_picture_fault";
  return said?.startsWith(APPROVED_POSITIONS) ? "rc4_picture_held" : null;
}

const FOUND: Record<string, TranslationKey> = {
  person_missing: "rc4_picture_found_missing",
  person_not_in_it: "rc4_picture_found_not_in_it",
  wrong_room: "rc4_picture_found_room",
  far_from_spot: "rc4_picture_found_far",
  not_in_doorway: "rc4_picture_found_not_in_doorway",
  in_a_doorway: "rc4_picture_found_in_doorway",
  door_state: "rc4_picture_found_door",
  sides_swapped: "rc4_picture_found_swapped",
  one_step_aside: "rc4_picture_found_aside",
  partly_missing: "rc4_picture_found_partly",
  not_touching: "rc4_picture_found_touch",
  not_shown: "rc4_picture_found_not_shown",
  thing_left_out: "rc4_picture_found_thing_left_out",
  thing_alone: "rc4_picture_found_thing_alone",
  cannot_be_planned: "rc4_picture_found_unplanned",
};

const NOT_USED: Record<string, TranslationKey> = {
  no_position_data: "rc4_picture_not_used_no_data",
  no_current_staging: "rc4_picture_not_used_no_staging",
  no_place_plan: "rc4_picture_not_used_no_plan",
};

const VALUES: Record<string, TranslationKey> = {
  left: "rc3_stage_screen_left",
  center: "rc4_picture_center",
  right: "rc4_picture_right",
  open: "rc4_positions_door_open",
  ajar: "rc4_positions_door_ajar",
  closed: "rc4_positions_door_closed",
};

/** What of a first picture would differ from the positions approved in Step 4, one sentence for each thing. */
function Found({ found, testId }: { found: Rc3ApprovedPictureFinding[]; testId: string }) {
  const { t } = useLanguage();
  const value = (said?: string) => (said && VALUES[said] ? t(VALUES[said]) : "");
  const lines = [
    ...new Set(
      found.map((f) =>
        interpolate(t(FOUND[f.code] ?? "rc4_picture_found_other"), {
          who: f.whoName || t("rc4_picture_somebody"),
          door: f.doorName || t("rc4_picture_door"),
          thing: f.thingName || t("rc4_picture_thing"),
          approved: value(f.approved),
          planned: value(f.planned),
        })
      )
    ),
  ];
  return (
    <ul className="list-disc space-y-0.5 pl-4" data-testid={testId}>
      {lines.map((line) => (
        <li key={line}>{line}</li>
      ))}
    </ul>
  );
}

/** Why a shot was stopped before it was drawn, and the way to where it is put right. */
export function ApprovedPictureHeld({ picture, shotId, onGoToDirection }: { picture: Rc3ApprovedPicture | null | undefined; shotId: string; onGoToDirection?: () => void }) {
  const { t } = useLanguage();
  const found = (picture?.found ?? []).filter((f) => f.hold);
  return (
    <section className="space-y-2 text-sm text-ink" data-testid={`frame-approved-held-${shotId}`}>
      {found.length > 0 && <Found found={found} testId={`frame-approved-found-${shotId}`} />}
      <p className="text-ink-muted">{t(found.length > 0 && found.every((f) => f.code === "not_shown") ? "rc4_picture_held_camera" : "rc4_picture_held_next")}</p>
      {onGoToDirection && (
        <Button variant="outline" size="sm" onClick={onGoToDirection}>
          {t("rc3_step_go_direction")}
        </Button>
      )}
    </section>
  );
}

/** On a drawn picture: whether it was asked for as approved in Step 4. Nothing for a picture drawn before that was compared. */
export function ApprovedPictureLine({ picture, imageKey, shotId }: { picture: Rc3ApprovedPicture | null | undefined; imageKey?: string | null; shotId: string }) {
  const { t } = useLanguage();
  if (!picture?.imageKey || picture.imageKey !== imageKey) return null; // of another picture, or of one that was not drawn
  if (picture.status === "not_used") {
    const why = picture.why ? NOT_USED[picture.why] : undefined;
    return (
      <p className="text-xs text-ink-muted" data-testid={`frame-approved-${shotId}`}>
        {picture.why === "no_place_plan" ? "" : `${t("rc4_picture_not_used")} `}
        {why ? t(why) : ""}
      </p>
    );
  }
  if (picture.status !== "as_approved") return null;
  const found = picture.found ?? [];
  return (
    <div className="space-y-1 text-xs text-ink-muted" data-testid={`frame-approved-${shotId}`}>
      <p>{t(found.length > 0 ? "rc4_picture_as_approved_small" : "rc4_picture_as_approved")}</p>
      {found.length > 0 && <Found found={found} testId={`frame-approved-found-${shotId}`} />}
    </div>
  );
}
