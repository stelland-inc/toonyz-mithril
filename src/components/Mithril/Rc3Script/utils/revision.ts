/**
 * #1104: which version of a script run or direction, and which image of a frame, an approval
 * names. Pure display helper: the numbers are derived on the page from the append-only edit log
 * and the frame's draw times, and any number the data can't back is withheld (`null`).
 */
import type { Timestamp } from 'firebase/firestore';
import type { Rc3Frame } from '../../services/firestore/types';

export interface DocVersion {
  n: number;
  digest: string;
  /** Null for v1: what the model wrote, before any time. */
  at: Date | null;
}

interface EditStamp {
  baseDigest: string;
  newDigest: string;
  at: Timestamp | null;
}

/** Like `approvedAtLabel`: anything without `toDate` (an unsettled server time, an old shape) is no time. */
const millis = (at: Timestamp | null | undefined): number | null =>
  at && typeof at.toDate === 'function' ? at.toDate().getTime() : null;

/**
 * The versions of a script run or direction. One save is a group of consecutive records with the
 * same base digest, new digest and time; a save that leaves the digest where it was is not a
 * version. Numbers are never reused when a reset brings an old digest back. `null` when the log
 * doesn't lead to `currentDigest`.
 */
export function docVersions(
  currentDigest: string | null | undefined,
  edits: ReadonlyArray<EditStamp> | undefined
): DocVersion[] | null {
  if (!currentDigest) return null;
  if (!edits || edits.length === 0) return [{ n: 1, digest: currentDigest, at: null }];

  const versions: DocVersion[] = [{ n: 1, digest: edits[0].baseDigest, at: null }];
  let i = 0;
  while (i < edits.length) {
    const first = edits[i];
    const at = millis(first.at);
    let j = i + 1;
    while (
      j < edits.length &&
      edits[j].baseDigest === first.baseDigest &&
      edits[j].newDigest === first.newDigest &&
      millis(edits[j].at) === at
    ) {
      j += 1;
    }
    i = j;
    if (first.newDigest === first.baseDigest) continue;
    const last = versions[versions.length - 1];
    if (first.baseDigest !== last.digest) return null;
    versions.push({
      n: last.n + 1,
      digest: first.newDigest,
      at: at === null ? null : new Date(at),
    });
  }
  return versions[versions.length - 1].digest === currentDigest ? versions : null;
}

/**
 * The version an approval named. `counts` (the approval still matches the current text) names the
 * current version. Otherwise the newest version with that digest saved at or before `approvedAt`
 * (v1 counts as before any time). `null` when it can't be told.
 */
export function versionOfDigest(
  versions: DocVersion[],
  digest: string,
  approvedAt: Timestamp | null | undefined,
  counts: boolean
): DocVersion | null {
  if (versions.length === 0) return null;
  if (counts) return versions[versions.length - 1];
  const approvedMs = millis(approvedAt);
  if (approvedMs === null) return null;
  const same = versions.filter((v) => v.digest === digest);
  if (same.some((v) => v.n !== 1 && v.at === null)) return null;
  const candidates = same.filter((v) =>
    v.at === null ? v.n === 1 : v.at.getTime() <= approvedMs
  );
  return candidates.length ? candidates[candidates.length - 1] : null;
}

export interface FrameImage {
  n: number;
  imageKey: string;
}

/**
 * Every image of a frame, current and history, numbered by draw time (Image 1 is the first draw).
 * A restore keeps `drawnAt`, so numbers stay put; equal times are ordered by key, so a restore can't
 * swap them. `null` when any draw has no time or two share a key.
 */
export function frameImages(
  frame: Pick<Rc3Frame, 'imageKey' | 'drawnAt' | 'history'>
): FrameImage[] | null {
  const all: { imageKey: string; drawnAt: string | null }[] = [];
  if (frame.imageKey) all.push({ imageKey: frame.imageKey, drawnAt: frame.drawnAt });
  for (const e of frame.history ?? []) all.push({ imageKey: e.imageKey, drawnAt: e.drawnAt });
  if (all.some((e) => !e.drawnAt)) return null;
  if (new Set(all.map((e) => e.imageKey)).size !== all.length) return null;
  return all
    .slice()
    .sort(
      (a, b) =>
        (a.drawnAt as string).localeCompare(b.drawnAt as string) || a.imageKey.localeCompare(b.imageKey)
    )
    .map((e, idx) => ({ n: idx + 1, imageKey: e.imageKey }));
}

export function drawOfKey(
  images: FrameImage[] | null,
  key: string | null | undefined
): number | null {
  if (!images || !key) return null;
  return images.find((i) => i.imageKey === key)?.n ?? null;
}

/** `approved`: the version the approval names; `current`: the one on screen. Each `null` when unknown. */
export function approvalLabels(
  versions: DocVersion[] | null,
  approvalDigest: string | null | undefined,
  approvedAt: Timestamp | null | undefined,
  counts: boolean
): { approved: number | null; current: number | null } {
  if (!versions || versions.length === 0) return { approved: null, current: null };
  const current = versions[versions.length - 1].n;
  if (!approvalDigest) return { approved: null, current };
  const approved = versionOfDigest(versions, approvalDigest, approvedAt, counts);
  return { approved: approved?.n ?? null, current };
}

export function frameApprovalLabels(
  frame: Pick<Rc3Frame, 'imageKey' | 'drawnAt' | 'history' | 'approval'>,
  counts: boolean
): { approved: number | null; current: number | null; sameImage: boolean } {
  const images = frameImages(frame);
  const current = drawOfKey(images, frame.imageKey);
  const approvedKey = frame.approval?.imageKey ?? null;
  const approved = counts ? current : drawOfKey(images, approvedKey);
  return {
    approved,
    current,
    sameImage: approvedKey !== null && approvedKey === frame.imageKey,
  };
}
