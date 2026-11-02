/**
 * i18n key explaining why a storyboard field can't be edited right now, or null when it can.
 * A storyboard run rewrites every field. Video prompts are not editable here at all (#989:
 * the trailer stage owns them), so direction analysis no longer locks anything on this tab.
 */
export function editLockKey(isStoryboardGenerating: boolean): "sbv_edit_locked_generating" | null {
  return isStoryboardGenerating ? "sbv_edit_locked_generating" : null;
}
