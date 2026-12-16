import { describe, expect, it } from "vitest";
import { canAccept, needsLook, reasonKey } from "./frameReasons";

// Every code of FAILED_CODES and REVIEW_CODES in mithril-backend/app/core/rc3_keyframe_acceptance.py, listed by hand.
const CODES: Array<[string, string]> = [
  ["KEYFRAME_NOT_DRAWN", "rc3_sheets_not_drawn"],
  ["KEYFRAME_DRAW_ERROR", "rc3_storyboard_frame_status_failed"],
  ["VISUAL_QA_HARD_FINDING", "rc3_frame_reason_qa_hard"],
  ["VISUAL_QA_UNANSWERED", "rc3_frame_reason_qa_unanswered"],
  ["SPEC_PERSON_ADDED", "rc3_frame_reason_person_added"],
  ["SPEC_PERSON_DROPPED", "rc3_frame_reason_sheet_missing"],
  ["REFERENCE_SHEETS_MISSING", "rc3_frame_reason_sheet_missing"],
  ["BACKGROUND_PEOPLE_CHECK_FAILED", "rc3_frame_reason_background_people"],
  ["VISUAL_QA_SOFT_FINDING", "rc3_frame_reason_qa_soft"],
  ["VISUAL_QA_UNSURE", "rc3_frame_reason_qa_unsure"],
  ["VISUAL_QA_OVERRULED", "rc3_frame_reason_qa_overruled"],
  ["VISUAL_QA_NOT_RECORDED", "rc3_frame_reason_qa_not_recorded"],
  ["VISUAL_QA_ERROR", "rc3_frame_reason_qa_error"],
  ["PROVIDER_TEXT_FLAGGED", "rc3_frame_reason_korean_text"],
  ["FAR_SIDE_HAS_NO_PICTURE", "rc3_room_warning_far_side"],
  ["DOOR_SWING_UNKNOWN", "rc3_frame_reason_door_swing"],
  ["STAGING_NOT_SENT", "rc3_room_warning_staging"],
  ["CLOSE_UP_PARTNER_NOT_READ", "rc3_frame_reason_partner"],
  ["ENV_TRACE_ERROR", "rc3_frame_reason_record"],
  ["ENV_TRACE_WARNING", "rc3_frame_reason_record"],
];

describe("#1120: reason sentences", () => {
  it.each(CODES)("%s reads %s", (code, key) => {
    expect(reasonKey({ code })).toBe(key);
  });

  it("gives a crowd finding its own sentence, and an unknown code the record one", () => {
    expect(reasonKey({ code: "VISUAL_QA_HARD_FINDING", kind: "crowd" })).toBe("rc3_frame_reason_crowd");
    expect(reasonKey({ code: "SOMETHING_NEW" })).toBe("rc3_frame_reason_record");
  });

  it("needs a look only for a reason that was not accepted", () => {
    const reasons = [{ code: "DOOR_SWING_UNKNOWN", detail: "", source: "envTrace" }];
    expect(needsLook({ reasons, acknowledged: [] })).toBe(true);
    expect(needsLook({ reasons, acknowledged: ["DOOR_SWING_UNKNOWN"] })).toBe(false);
    expect(needsLook({ reasons: [], acknowledged: [] })).toBe(false);
    expect(needsLook(undefined)).toBe(false);
  });

  it("cannot accept a missing or failed picture", () => {
    expect(canAccept([{ code: "DOOR_SWING_UNKNOWN" }])).toBe(true);
    expect(canAccept([{ code: "DOOR_SWING_UNKNOWN" }, { code: "KEYFRAME_DRAW_ERROR" }])).toBe(false);
  });
});
