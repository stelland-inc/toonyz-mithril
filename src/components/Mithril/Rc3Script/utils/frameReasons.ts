import type { TranslationKey } from "@/lib/i18n";
import type { Rc3FrameReason, Rc3ShotReasons } from "../../services/firestore/types";

/**
 * #1120: the sentence for each reason code of the keyframe gate
 * (`mithril-backend/app/core/rc3_keyframe_acceptance.py`), and of the video step's refusal.
 */
const REASON_KEYS: Record<string, TranslationKey> = {
  KEYFRAME_NOT_DRAWN: "rc3_sheets_not_drawn",
  KEYFRAME_DRAW_ERROR: "rc3_storyboard_frame_status_failed",
  VISUAL_QA_HARD_FINDING: "rc3_frame_reason_qa_hard",
  VISUAL_QA_UNANSWERED: "rc3_frame_reason_qa_unanswered",
  SPEC_PERSON_ADDED: "rc3_frame_reason_person_added",
  SPEC_PERSON_DROPPED: "rc3_frame_reason_sheet_missing",
  REFERENCE_SHEETS_MISSING: "rc3_frame_reason_sheet_missing",
  BACKGROUND_PEOPLE_CHECK_FAILED: "rc3_frame_reason_background_people",
  VISUAL_QA_SOFT_FINDING: "rc3_frame_reason_qa_soft",
  VISUAL_QA_UNSURE: "rc3_frame_reason_qa_unsure",
  VISUAL_QA_OVERRULED: "rc3_frame_reason_qa_overruled",
  VISUAL_QA_NOT_RECORDED: "rc3_frame_reason_qa_not_recorded",
  VISUAL_QA_ERROR: "rc3_frame_reason_qa_error",
  PROVIDER_TEXT_FLAGGED: "rc3_frame_reason_korean_text",
  FAR_SIDE_HAS_NO_PICTURE: "rc3_room_warning_far_side",
  DOOR_SWING_UNKNOWN: "rc3_frame_reason_door_swing",
  STAGING_NOT_SENT: "rc3_room_warning_staging",
  CLOSE_UP_PARTNER_NOT_READ: "rc3_frame_reason_partner",
  ENV_TRACE_ERROR: "rc3_frame_reason_record",
  ENV_TRACE_WARNING: "rc3_frame_reason_record",
  NOT_APPROVED: "rc4_room_status_not_approved",
};

/** The codes no approval can accept: the frame has to be drawn again. */
const FACT_CODES = new Set(["KEYFRAME_NOT_DRAWN", "KEYFRAME_DRAW_ERROR"]);

export function reasonKey(reason: Pick<Rc3FrameReason, "code" | "kind">): TranslationKey {
  if (reason.code === "VISUAL_QA_HARD_FINDING" && reason.kind === "crowd") return "rc3_frame_reason_crowd";
  return REASON_KEYS[reason.code] ?? "rc3_frame_reason_record";
}

/** True while the frame has a reason its approval has not accepted. */
export function needsLook(frame: Pick<Rc3ShotReasons, "reasons" | "acknowledged"> | undefined): boolean {
  return Boolean(frame?.reasons.some((r) => !frame.acknowledged.includes(r.code)));
}

/** True when an approval can accept every one of the reasons. */
export function canAccept(reasons: Array<Pick<Rc3FrameReason, "code">>): boolean {
  return reasons.every((r) => !FACT_CODES.has(r.code));
}
