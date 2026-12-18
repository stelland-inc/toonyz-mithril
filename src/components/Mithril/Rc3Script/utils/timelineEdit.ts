import type { Rc3TimelineEdit, Rc3TimelineEditEntry } from '../../services/firestore/types';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import type { Rc3CutSubmitClip } from '../hooks/useRc3CutOrchestrator';

/**
 * The Step 7 timeline the PD edited, saved on the video plan and restored on load (pure logic).
 *
 * The editor's clips carry the shot id as their id, with `#a`/`#b` for a split half and `#copy…` for a copy. Each
 * saved entry keeps the draw (S3 key) it was edited on: when a shot's clip changes draw (a redraw, a new pick), that
 * shot's entries are dropped, the fresh clip goes in their place, and the shot is reported so the page can say so.
 * Every other shot keeps its edits.
 */

/** The shot of a timeline clip: its id up to the first `#` (`SH1#a`, `SH1#copy17#b` are SH1). */
export function shotIdOf(clipId: string): string {
  return clipId.split('#')[0];
}

const finite = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value);

/** The saved form of the editor's clips. Never writes `undefined` (Firestore refuses it). */
export function timelineEditFrom(
  clips: TimelineClip[],
  videoKeyByShot: Record<string, string>,
  baseClips: TimelineClip[]
): Rc3TimelineEdit {
  const entries: Rc3TimelineEditEntry[] = [];
  for (const clip of clips) {
    const shotId = shotIdOf(clip.id);
    const videoKey = videoKeyByShot[shotId];
    if (!videoKey) continue;
    const entry: Rc3TimelineEditEntry = { id: clip.id, shotId, videoKey, trimIn: clip.trimIn, trimOut: clip.trimOut };
    if (finite(clip.playbackRate) && clip.playbackRate !== 1) entry.playbackRate = clip.playbackRate;
    if (finite(clip.volume) && clip.volume !== 1) entry.volume = clip.volume;
    if (finite(clip.fadeIn) && clip.fadeIn > 0) entry.fadeIn = clip.fadeIn;
    if (finite(clip.fadeOut) && clip.fadeOut > 0) entry.fadeOut = clip.fadeOut;
    if (clip.musicMuted) entry.musicMuted = true;
    entries.push(entry);
  }
  const shots = baseClips
    .filter((clip) => videoKeyByShot[clip.id])
    .map((clip) => ({ shotId: clip.id, videoKey: videoKeyByShot[clip.id] }));
  return { version: 1, entries, shots };
}

/** The same timeline: compared as data, never by reference. */
export function sameTimelineEdit(a: Rc3TimelineEdit | null | undefined, b: Rc3TimelineEdit | null | undefined): boolean {
  return JSON.stringify(a ?? null) === JSON.stringify(b ?? null);
}

/** The timeline that has forgotten these shots, so `restoreTimeline` adds each one again, whole, in plan order. */
export function withoutRemoved(edit: Rc3TimelineEdit, shotIds: string[]): Rc3TimelineEdit {
  return { ...edit, shots: (edit.shots ?? []).filter((shot) => !shotIds.includes(shot.shotId)) };
}

/** True when the editor holds the plan's own timeline: same clips, same order, nothing changed. */
export function isUntouchedTimeline(clips: TimelineClip[], baseClips: TimelineClip[]): boolean {
  if (clips.length !== baseClips.length) return false;
  return clips.every((clip, i) => {
    const base = baseClips[i];
    return (
      clip.id === base.id &&
      clip.trimIn === base.trimIn &&
      clip.trimOut === base.trimOut &&
      (clip.playbackRate ?? 1) === (base.playbackRate ?? 1) &&
      (clip.volume ?? 1) === (base.volume ?? 1) &&
      (clip.fadeIn ?? 0) === (base.fadeIn ?? 0) &&
      (clip.fadeOut ?? 0) === (base.fadeOut ?? 0) &&
      Boolean(clip.musicMuted) === Boolean(base.musicMuted)
    );
  });
}

function validEntry(entry: unknown): entry is Rc3TimelineEditEntry {
  const e = entry as Partial<Rc3TimelineEditEntry> | null;
  return (
    !!e &&
    typeof e.id === 'string' &&
    typeof e.shotId === 'string' &&
    typeof e.videoKey === 'string' &&
    shotIdOf(e.id) === e.shotId &&
    finite(e.trimIn) &&
    finite(e.trimOut)
  );
}

export interface RestoredTimeline {
  /** The clips to seed the editor with. */
  clips: TimelineClip[];
  /** Shots whose saved edits were dropped because their clip now uses another draw, in timeline order. */
  reset: string[];
  /** A saved timeline was applied. */
  restored: boolean;
}

/**
 * The editor's clips from the plan's ready clips (`baseClips`, plan order, each whole) and the saved timeline.
 *
 * - An entry whose shot uses the same draw now is restored: its order, trim (kept inside the clip), speed (1 when
 *   `speedLocked`), volume, fades and music switch; captions and the file always come from the clip now.
 * - The entries of a shot whose draw changed are dropped; the fresh clip, whole, goes where the first of them was,
 *   and the shot is in `reset`. A changed shot the PD had deleted comes back the same way.
 * - A shot the PD deleted (listed in `shots`, no entry, same draw) stays deleted.
 * - A ready shot the saved timeline did not know is added, whole, in plan order.
 * - An entry whose shot is no longer ready is left out (the page lists that shot as left out).
 */
export function restoreTimeline(
  baseClips: TimelineClip[],
  videoKeyByShot: Record<string, string>,
  saved: Rc3TimelineEdit | null | undefined,
  options: { speedLocked?: boolean } = {}
): RestoredTimeline {
  const entries = Array.isArray(saved?.entries) ? saved.entries.filter(validEntry) : [];
  if (!saved || entries.length === 0) return { clips: baseClips, reset: [], restored: false };

  const baseByShot = new Map(baseClips.map((clip) => [clip.id, clip]));
  const planIndex = new Map(baseClips.map((clip, i) => [clip.id, i]));
  const known = new Map<string, string>();
  for (const shot of Array.isArray(saved.shots) ? saved.shots : []) {
    if (shot && typeof shot.shotId === 'string' && typeof shot.videoKey === 'string') known.set(shot.shotId, shot.videoKey);
  }
  for (const entry of entries) if (!known.has(entry.shotId)) known.set(entry.shotId, entry.videoKey);

  const out: TimelineClip[] = [];
  const usedIds = new Set<string>();
  const placed = new Set<string>();
  const reset: string[] = [];

  for (const entry of entries) {
    const base = baseByShot.get(entry.shotId);
    if (!base || usedIds.has(entry.id)) continue;
    if (videoKeyByShot[entry.shotId] !== entry.videoKey) {
      if (!reset.includes(entry.shotId)) {
        reset.push(entry.shotId);
        if (!usedIds.has(base.id)) {
          out.push(base);
          usedIds.add(base.id);
        }
      }
      placed.add(entry.shotId);
      continue;
    }
    const trimIn = Math.min(Math.max(0, entry.trimIn), base.sourceDuration);
    const trimOut = Math.min(Math.max(trimIn, entry.trimOut), base.sourceDuration);
    if (!(trimOut > trimIn)) continue;
    const clip: TimelineClip = { ...base, id: entry.id, trimIn, trimOut };
    delete clip.playbackRate;
    delete clip.volume;
    delete clip.fadeIn;
    delete clip.fadeOut;
    delete clip.musicMuted;
    if (!options.speedLocked && finite(entry.playbackRate) && entry.playbackRate !== 1) clip.playbackRate = entry.playbackRate;
    if (finite(entry.volume) && entry.volume !== 1) clip.volume = entry.volume;
    if (finite(entry.fadeIn) && entry.fadeIn > 0) clip.fadeIn = entry.fadeIn;
    if (finite(entry.fadeOut) && entry.fadeOut > 0) clip.fadeOut = entry.fadeOut;
    if (entry.musicMuted) clip.musicMuted = true;
    out.push(clip);
    usedIds.add(entry.id);
    placed.add(entry.shotId);
  }

  for (const base of baseClips) {
    if (placed.has(base.id)) continue;
    const savedKey = known.get(base.id);
    if (savedKey !== undefined && savedKey === videoKeyByShot[base.id]) continue; // deleted by the PD
    if (savedKey !== undefined) reset.push(base.id); // deleted on another draw: back, whole
    // In plan order: before the first clip whose shot comes later in the plan.
    const at = out.findIndex((clip) => (planIndex.get(shotIdOf(clip.id)) ?? -1) > (planIndex.get(base.id) ?? -1));
    if (at < 0) out.push(base);
    else out.splice(at, 0, base);
    usedIds.add(base.id);
  }

  if (out.length === 0) return { clips: baseClips, reset: [], restored: false };
  return { clips: out, reset, restored: true };
}

/**
 * The export's clips from the visible timeline: every entry (split halves and copies included), each with its own
 * trim, named by its shot and that shot's draw. An entry whose shot has no draw is left out.
 */
export function rc3CutSubmitClips(
  clips: TimelineClip[],
  videoKeyByShot: Record<string, string>,
  options: { speedLocked?: boolean } = {}
): Rc3CutSubmitClip[] {
  return clips.flatMap((clip) => {
    const shotId = shotIdOf(clip.id);
    const videoKey = videoKeyByShot[shotId];
    if (!videoKey) return [];
    return [
      {
        shotId,
        videoKey,
        trimIn: clip.trimIn,
        trimOut: clip.trimOut,
        playbackRate: options.speedLocked ? 1 : clip.playbackRate,
        volume: clip.volume,
        fadeIn: clip.fadeIn,
        fadeOut: clip.fadeOut,
        caption: clip.caption,
        captionCues: clip.captionCues,
      },
    ];
  });
}
