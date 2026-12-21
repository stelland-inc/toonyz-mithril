/**
 * #1105 D16: what an approval was made from, named with the tags the lists show. Anything the data can't back
 * is left out (`null`); a cut is never called a version.
 */
import type { Timestamp } from 'firebase/firestore';
import type { Rc3Direction, Rc3FinalApproval, Rc3Frame, Rc3Run, Rc3Storyboard } from '../../services/firestore/types';
import { docVersions, drawOfKey, frameImages, versionOfDigest } from './revision';
import { formatRc3RunTag, type Rc3RunTag } from './runLabel';

export interface FinalApprovalMadeFrom {
  /** "Part 1 · #2", or `null` when the run isn't known. */
  scriptTag: string | null;
  scriptVersion: number | null;
  /** "#3" (the Direction step's number), or `null`. */
  directionTag: string | null;
  directionVersion: number | null;
  /** One per pinned frame whose image number is known. */
  frames: { shot: string; image: number }[];
}

export interface FinalApprovalMadeFromInputs {
  approval: Pick<Rc3FinalApproval, 'pins' | 'approvedAt'>;
  run: Rc3Run | null;
  direction: Rc3Direction | null;
  storyboard: Rc3Storyboard | null;
  frames: Rc3Frame[];
  runTags: Record<string, Rc3RunTag>;
  directionSeq: Record<string, number>;
  partLabel: (n: number) => string;
}

function versionOf(
  currentDigest: string | null | undefined,
  edits: Parameters<typeof docVersions>[1],
  pin: string | undefined,
  approvedAt: Timestamp | null | undefined
): number | null {
  if (!pin) return null;
  const versions = docVersions(currentDigest, edits);
  if (!versions) return null;
  return versionOfDigest(versions, pin, approvedAt, pin === currentDigest)?.n ?? null;
}

/** The shot's number: its place in the storyboard, else its id. */
export function shotNumber(storyboard: Rc3Storyboard | null, shotId: string): string {
  const index = (storyboard?.storyboard?.frames ?? []).findIndex((f) => f.shot_id === shotId);
  return index >= 0 ? String(index + 1) : shotId;
}

export function finalApprovalMadeFrom(input: FinalApprovalMadeFromInputs): FinalApprovalMadeFrom {
  const { approval, run, direction, storyboard } = input;
  const pin = (kind: string) => approval.pins.find((p) => p.kind === kind)?.pin;
  const directionSeq = direction ? input.directionSeq[direction.id] : undefined;
  const frames: FinalApprovalMadeFrom['frames'] = [];
  for (const p of approval.pins.filter((x) => x.kind === 'frame')) {
    const frame = input.frames.find((f) => f.shotId === p.id);
    const image = frame ? drawOfKey(frameImages(frame), p.pin) : null;
    if (image !== null) frames.push({ shot: shotNumber(storyboard, p.id), image });
  }
  return {
    scriptTag: run ? formatRc3RunTag(input.runTags[run.id], input.partLabel) : null,
    scriptVersion: run ? versionOf(run.views?.scriptDigest, run.edits, pin('script'), approval.approvedAt) : null,
    directionTag: direction && directionSeq !== undefined ? `#${directionSeq}` : null,
    directionVersion: direction
      ? versionOf(direction.directionDigest, direction.edits, pin('direction'), approval.approvedAt)
      : null,
    frames,
  };
}
