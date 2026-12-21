/**
 * #1105 R10: the `now` the final-approval rule (`finalApprovalChanges`) reads, built from what the page holds for
 * one approved chain. The server builds its own `now` with its own readers (`rc3_final_approval_inputs.py`); this
 * one uses the page's helpers (`isRc3FrameApproved`, `isRc3DirectionApproved`, ...), so both ask the same questions.
 */
import {
  isRc3DirectionApproved,
  isRc3DirectionCurrent,
  isRc3FrameApproved,
  isRc3ScriptApproved,
  isRc3StoryboardCurrent,
} from '../../services/firestore/rc3Runs';
import type {
  Rc3AssetSource,
  Rc3Clip,
  Rc3Cut,
  Rc3Direction,
  Rc3Frame,
  Rc3Run,
  Rc3Storyboard,
} from '../../services/firestore/types';
import type { Rc3SceneTexts } from '@/lib/rc3/sceneText';
import type { FinalApprovalNow } from './finalApproval';

export interface FinalApprovalChain {
  run: Rc3Run | null;
  direction: Rc3Direction | null;
  storyboard: Rc3Storyboard | null;
  frames: Rc3Frame[];
  clips: Rc3Clip[];
  cut: Rc3Cut | null;
}

export interface FinalApprovalNowInputs extends FinalApprovalChain {
  /** The run's story is still the current one. `true` when it can't be told (the server fails open the same way). */
  sourceCurrent: boolean;
  /** The direction's pinned sheets still match (`isRc3DirectionSheetsCurrent`); `true` while unknown. */
  sheetsCurrent?: boolean;
  assetSources?: Record<string, Rc3AssetSource>;
  sceneTexts?: Record<string, Rc3SceneTexts>;
}

/** Every draw the clip holds: the current one and the older ones. */
export function clipDrawKeys(clip: Pick<Rc3Clip, 'videoKey' | 'history'>): string[] {
  const keys: string[] = [];
  if (clip.videoKey) keys.push(clip.videoKey);
  for (const entry of clip.history ?? []) if (entry.videoKey) keys.push(entry.videoKey);
  return keys;
}

export function buildFinalApprovalNow(input: FinalApprovalNowInputs): FinalApprovalNow {
  const { run, direction, storyboard, cut } = input;
  const frames: NonNullable<FinalApprovalNow['frames']> = {};
  if (storyboard) {
    for (const frame of input.frames) {
      frames[frame.shotId] = {
        imageKey: frame.imageKey,
        approved: isRc3FrameApproved(frame, storyboard, input.assetSources, input.sceneTexts),
      };
    }
  }
  const clips: NonNullable<FinalApprovalNow['clips']> = {};
  for (const clip of input.clips) clips[clip.shotId] = { drawKeys: clipDrawKeys(clip), drawnAt: clip.drawnAt };
  return {
    cut: { exists: cut !== null, status: cut?.status ?? null, videoKey: cut?.videoKey ?? null },
    sourceCurrent: input.sourceCurrent,
    script: { digest: run?.views?.scriptDigest ?? null, approved: run ? isRc3ScriptApproved(run) : false },
    direction: {
      digest: direction?.directionDigest ?? null,
      approved: direction ? isRc3DirectionApproved(direction) : false,
      current:
        direction !== null && run !== null && isRc3DirectionCurrent(direction, run) && (input.sheetsCurrent ?? true),
    },
    storyboard: {
      digest: storyboard?.storyboardDigest ?? null,
      current: storyboard !== null && direction !== null && isRc3StoryboardCurrent(storyboard, direction),
    },
    frames,
    clips,
  };
}
