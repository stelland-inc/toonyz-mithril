import {
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  isRc3StoryboardCurrent,
  type Rc3SheetDocsLike,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3Direction,
  Rc3FrameMovement,
  Rc3MovementField,
  Rc3Run,
  Rc3Shot,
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

const oneLine = (text: unknown) => String(text ?? '').trim().split(/\s+/).join(' ');
const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

export interface ShotMovement {
  acting?: string[];
  exit_state?: string;
  camera_movement?: string;
}

/** The Direction's own words for what happens during a shot; a field it leaves empty is not there. Mirrors `movement_of`. */
export function movementOf(shot: Rc3Shot | undefined): ShotMovement {
  const acting = (shot?.acting ?? []).map((a) => oneLine(a.instruction));
  const exit = oneLine(shot?.exit_state);
  const camera = oneLine(shot?.camera_movement);
  return {
    ...(acting.length > 0 && acting.every(Boolean) ? { acting } : {}),
    ...(exit ? { exit_state: exit } : {}),
    ...(camera ? { camera_movement: camera } : {}),
  };
}

/**
 * What happens during a shot as its card shows it: a person's words where they replaced the very words the Direction has
 * now, else the Direction's. Null where the frames do not carry the Direction's own words.
 */
export function shotMovement(storyboard: Rc3Storyboard, shot: Rc3Shot | undefined): ShotMovement | null {
  if (storyboard.frameWords !== 'direction' || !shot) return null;
  const own = movementOf(shot);
  const edits: Rc3FrameMovement = storyboard.frameMovement?.[shot.shot_id] ?? {};
  const now = <F extends Rc3MovementField>(field: F): ShotMovement =>
    own[field] === undefined ? {} : { [field]: same(edits[field]?.of, own[field]) ? edits[field]?.now : own[field] };
  const out = { ...now('acting'), ...now('exit_state'), ...now('camera_movement') };
  return Object.keys(out).length > 0 ? out : null;
}

/** True when the frame's text differs from the frozen model copy (#997 O8), or what happens during it was edited. */
export function frameDiffersFromModel(storyboard: Rc3Storyboard, shotId: string): boolean {
  if (Object.keys(storyboard.frameMovement?.[shotId] ?? {}).length > 0) return true;
  const model = storyboard.modelStoryboard?.frames.find((f) => f.shot_id === shotId);
  const live = storyboard.storyboard?.frames.find((f) => f.shot_id === shotId);
  if (!model || !live) return false;
  return model.start_state !== live.start_state || model.visual_instruction !== live.visual_instruction;
}
