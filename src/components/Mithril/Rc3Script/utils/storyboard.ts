import {
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  isRc3StoryboardCurrent,
  type Rc3SheetDocsLike,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3Direction,
  Rc3Run,
  Rc3Storyboard,
  Rc3VideoPlan,
} from '../../services/firestore/types';

/**
 * Whether the PD may edit this storyboard's frame text (#997 D1, D7). Mirrors the backend
 * route: ready, clean, with a digest and a provider profile, current against the script and
 * the direction, and no video plan running on it.
 */
export function isRc3StoryboardEditable(
  storyboard: Rc3Storyboard,
  direction: Rc3Direction,
  run: Rc3Run,
  plans: Rc3VideoPlan[],
  sheetDocs?: Rc3SheetDocsLike
): boolean {
  return (
    storyboard.status === 'ready' &&
    storyboard.storyboard !== null &&
    Boolean(storyboard.storyboardDigest) &&
    storyboard.providerProfile !== null &&
    typeof (storyboard.providerProfile as unknown as Record<string, unknown>).reference_limit === 'number' &&
    storyboard.checkErrors.length === 0 &&
    isRc3DirectionCurrent(direction, run) &&
    isRc3DirectionSheetsCurrent(direction, sheetDocs) &&
    isRc3StoryboardCurrent(storyboard, direction) &&
    !plans.some((plan) => plan.status === 'running')
  );
}

/** True when the frame's text differs from the frozen model copy (#997 O8). False before any edit. */
export function frameDiffersFromModel(storyboard: Rc3Storyboard, shotId: string): boolean {
  const model = storyboard.modelStoryboard?.frames.find((f) => f.shot_id === shotId);
  const live = storyboard.storyboard?.frames.find((f) => f.shot_id === shotId);
  if (!model || !live) return false;
  return model.start_state !== live.start_state || model.visual_instruction !== live.visual_instruction;
}
