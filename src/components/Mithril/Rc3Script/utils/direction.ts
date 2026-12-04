import {
  isRc3DirectionCurrent,
  isRc3DirectionSheetsCurrent,
  type Rc3SheetDocsLike,
} from '../../services/firestore/rc3Runs';
import type { Rc3Direction, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';
import { spellId } from './entityLabels';
import { isV4Direction, onlyShotRuleErrors } from './directionReading';

/**
 * Beat id -> beat text, read from the run's script. `script` is the package payload the page
 * otherwise treats as opaque JSON; only `scenes[].beats[].{beat_id,text}` is read here, and
 * anything that does not have that shape is skipped.
 */
export function beatTextById(script: Rc3Run['script']): Record<string, string> {
  const texts: Record<string, string> = {};
  const scenes = Array.isArray(script?.scenes) ? (script.scenes as unknown[]) : [];
  for (const scene of scenes) {
    const beats = (scene as { beats?: unknown })?.beats;
    if (!Array.isArray(beats)) continue;
    for (const beat of beats as Array<{ beat_id?: unknown; text?: unknown }>) {
      if (typeof beat?.beat_id === 'string' && typeof beat.text === 'string') {
        texts[beat.beat_id] = beat.text;
      }
    }
  }
  return texts;
}

/**
 * Badge label for a changed sheet: the sheet's name when the direction used it, else the ref of
 * a sheet that appeared for something it listed as missing (#1024), with the `CHAR:`, `ITEM:` or
 * `BG:` prefix removed.
 */
export function sheetChangeLabel(
  assetId: string,
  assetSources: Rc3Direction['assetSources'] | undefined
): string {
  const named = assetSources?.[assetId]?.name;
  if (named) return named;
  const colon = assetId.indexOf(':');
  return colon === -1 ? assetId : assetId.slice(colon + 1);
}

/**
 * S3-007 R-M1, R-M3: the changed sheets as the PD reads them, by the story's names (`storyLabels`): the character,
 * item or place each sheet is for, spelled out from its id when the story has no name for it; never an asset id
 * (`CHAR:C_MINA`) or an entity id (`C_MINA`). Each name once, in the order given; joined with ", ".
 */
export function sheetDisplayNames(assetIds: readonly string[], labels: Record<string, string>): string {
  const names: string[] = [];
  for (const assetId of assetIds) {
    const ref = assetId.replace(/^(CHAR|ITEM|BG):/, '');
    const name = labels[ref] ?? spellId(ref);
    if (name && !names.includes(name)) names.push(name);
  }
  return names.join(', ');
}

/** Beat ids whose `kind` is `dialogue`: the lines a shot speaks (#1009). */
export function dialogueBeatIds(script: Rc3Run['script']): Set<string> {
  const ids = new Set<string>();
  const scenes = Array.isArray(script?.scenes) ? (script.scenes as unknown[]) : [];
  for (const scene of scenes) {
    const beats = (scene as { beats?: unknown })?.beats;
    if (!Array.isArray(beats)) continue;
    for (const beat of beats as Array<{ beat_id?: unknown; kind?: unknown }>) {
      if (typeof beat?.beat_id === 'string' && beat.kind === 'dialogue') ids.add(beat.beat_id);
    }
  }
  return ids;
}

/** Link to a sheet image: the stored S3/CloudFront URL, served as is. */
export function sheetImageUrl(imageRef: string | undefined): string | null {
  return imageRef && /^https?:\/\//.test(imageRef) ? imageRef : null;
}

/**
 * The asset ids the auto-linker chose for a shot (#996 D5). That list is frozen in
 * `modelDirection` before the first edit, so it is read from there when it exists.
 */
/**
 * Intent rc3-redraws-run-out-of-order: the shots after `shotId` in its scene, in direction order
 * (the backend's `scene_neighbours`). "Redraw from here" redraws these one after another.
 */
export function laterShotsInScene(direction: Rc3Direction, shotId: string): string[] {
  const shots = direction.direction?.shots ?? [];
  const index = shots.findIndex((shot) => shot.shot_id === shotId);
  if (index < 0) return [];
  const later: string[] = [];
  for (const shot of shots.slice(index + 1)) {
    if (shot.scene_id !== shots[index].scene_id) break;
    later.push(shot.shot_id);
  }
  return later;
}

/**
 * R-2: the shots right before and right after `shotId` in its scene, in direction order (the backend's
 * `scene_neighbours`). A redraw is sent these, so it waits while one of them is being drawn.
 */
export function sceneNeighbours(direction: Rc3Direction, shotId: string): string[] {
  const shots = direction.direction?.shots ?? [];
  const index = shots.findIndex((shot) => shot.shot_id === shotId);
  if (index < 0) return [];
  const scene = shots[index].scene_id;
  return [shots[index - 1], shots[index + 1]]
    .filter((shot): shot is (typeof shots)[number] => Boolean(shot) && shot.scene_id === scene)
    .map((shot) => shot.shot_id);
}

export function autoLinkedAssetIds(direction: Rc3Direction, shotId: string): string[] {
  const source = direction.modelDirection ?? direction.direction;
  return source?.shots.find((shot) => shot.shot_id === shotId)?.asset_ids ?? [];
}

/** True when the shot differs from the frozen model copy (#996 O7). False before any edit. */
export function isRc3ShotEdited(direction: Rc3Direction, shotId: string): boolean {
  const model = direction.modelDirection?.shots.find((shot) => shot.shot_id === shotId);
  const live = direction.direction?.shots.find((shot) => shot.shot_id === shotId);
  if (!model || !live) return false;
  return JSON.stringify(model) !== JSON.stringify(live);
}

/**
 * Whether the PD may edit this direction (#996 D1, D10). Mirrors the backend route: ready,
 * clean, current against the script, and no storyboard run in progress on it. With `sheetDocs`
 * (#1000), also current against the sheets it pinned. Step 4 direction reading: the shot-rule
 * codes of a marked direction do not count as unclean, because the server accepts an edit that
 * adds no error and an edit is how a multi-framing or text-policy shot is fixed. Step 4 fix B3: a
 * v4 direction (`stateValidationSummary`) is never editable, as the server refuses every edit of it.
 */
export function isRc3DirectionEditable(
  direction: Rc3Direction,
  run: Rc3Run,
  storyboards: Rc3Storyboard[],
  sheetDocs?: Rc3SheetDocsLike
): boolean {
  return (
    direction.status === 'ready' &&
    direction.direction !== null &&
    Boolean(direction.directionDigest) &&
    !isV4Direction(direction) &&
    onlyShotRuleErrors(direction.checkErrors) &&
    isRc3DirectionCurrent(direction, run) &&
    isRc3DirectionSheetsCurrent(direction, sheetDocs) &&
    !storyboards.some((storyboard) => storyboard.status === 'running')
  );
}
