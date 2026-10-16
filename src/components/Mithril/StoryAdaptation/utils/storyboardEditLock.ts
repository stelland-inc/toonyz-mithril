import type { EditableClipField } from "../../MithrilContext";

/** Fields direction analysis rewrites when it finishes (`update_clip_direction_analysis`). */
const VIDEO_FIELDS: ReadonlySet<EditableClipField> = new Set([
  "videoPrompt", "soraVideoPrompt", "veoVideoPrompt", "videoPromptA", "videoPromptB", "videoPromptC", "videoPromptD",
]);

export const isVideoField = (field: EditableClipField) => VIDEO_FIELDS.has(field);

/**
 * i18n key explaining why `field` can't be edited right now, or null when it can.
 * A storyboard run rewrites every field; direction analysis rewrites only the video ones.
 */
export function editLockKey(
  field: EditableClipField,
  isStoryboardGenerating: boolean,
  isDirectionAnalysisRunning: boolean
): "sbv_edit_locked_generating" | "sbv_edit_locked_da" | null {
  if (isStoryboardGenerating) return "sbv_edit_locked_generating";
  if (isDirectionAnalysisRunning && isVideoField(field)) return "sbv_edit_locked_da";
  return null;
}
