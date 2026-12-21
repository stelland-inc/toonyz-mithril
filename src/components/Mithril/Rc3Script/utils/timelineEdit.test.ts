import { describe, expect, it } from 'vitest';
import type { TimelineClip } from '../../VideoTimeline/mockClips';
import {
  isUntouchedTimeline,
  rc3CutSubmitClips,
  restoreTimeline,
  sameTimelineEdit,
  shotIdOf,
  timelineEditFrom,
} from './timelineEdit';

const base = (id: string, extra: Partial<TimelineClip> = {}): TimelineClip => ({
  id,
  s3ClipUrl: `https://cdn/${id}.mp4`,
  label: `#${id.slice(2)}`,
  accentColor: '#fff',
  sourceDuration: 5,
  trimIn: 0,
  trimOut: 5,
  ...extra,
});

const BASE = [base('SH1', { caption: 'Hello' }), base('SH2'), base('SH3')];
const KEYS = { SH1: 'k/SH1-v1.mp4', SH2: 'k/SH2-v1.mp4', SH3: 'k/SH3-v1.mp4' };

/** The editor after: SH1 split at 2 s, SH2 deleted, SH3 copied and faded, SH3 at half volume, SH1#b muted. */
const EDITED: TimelineClip[] = [
  { ...BASE[2], volume: 0.5 },
  { ...BASE[0], id: 'SH1#a', trimOut: 2 },
  { ...BASE[0], id: 'SH1#b', trimIn: 2, musicMuted: true },
  { ...BASE[2], id: 'SH3#copy1', fadeIn: 0.5, fadeOut: 0.5, playbackRate: 1.5 },
];

describe('shotIdOf', () => {
  it('reads the shot before the first #', () => {
    expect(shotIdOf('SH1')).toBe('SH1');
    expect(shotIdOf('SH1#a')).toBe('SH1');
    expect(shotIdOf('SH1#copy17#b')).toBe('SH1');
  });
});

describe('timelineEditFrom', () => {
  it('saves order, trims, splits, copies and the draw of each entry, and every shot it knew', () => {
    const edit = timelineEditFrom(EDITED, KEYS, BASE);
    expect(edit.version).toBe(1);
    expect(edit.entries).toEqual([
      { id: 'SH3', shotId: 'SH3', videoKey: 'k/SH3-v1.mp4', trimIn: 0, trimOut: 5, volume: 0.5 },
      { id: 'SH1#a', shotId: 'SH1', videoKey: 'k/SH1-v1.mp4', trimIn: 0, trimOut: 2 },
      { id: 'SH1#b', shotId: 'SH1', videoKey: 'k/SH1-v1.mp4', trimIn: 2, trimOut: 5, musicMuted: true },
      {
        id: 'SH3#copy1', shotId: 'SH3', videoKey: 'k/SH3-v1.mp4', trimIn: 0, trimOut: 5,
        playbackRate: 1.5, fadeIn: 0.5, fadeOut: 0.5,
      },
    ]);
    expect(edit.shots).toEqual([
      { shotId: 'SH1', videoKey: 'k/SH1-v1.mp4' },
      { shotId: 'SH2', videoKey: 'k/SH2-v1.mp4' },
      { shotId: 'SH3', videoKey: 'k/SH3-v1.mp4' },
    ]);
    // Firestore refuses undefined: no key is ever set to it.
    expect(JSON.stringify(edit)).not.toContain('undefined');
    for (const entry of edit.entries) expect(Object.values(entry).every((v) => v !== undefined)).toBe(true);
  });

  it('compares as data', () => {
    expect(sameTimelineEdit(timelineEditFrom(EDITED, KEYS, BASE), timelineEditFrom([...EDITED], { ...KEYS }, BASE))).toBe(true);
    expect(sameTimelineEdit(timelineEditFrom(EDITED, KEYS, BASE), timelineEditFrom(BASE, KEYS, BASE))).toBe(false);
    expect(sameTimelineEdit(null, undefined)).toBe(true);
  });
});

describe('restoreTimeline', () => {
  it('without a saved timeline seeds the plan order, whole', () => {
    expect(restoreTimeline(BASE, KEYS, undefined)).toEqual({ clips: BASE, reset: [], restored: false });
    expect(restoreTimeline(BASE, KEYS, { version: 1, entries: [], shots: [] }).restored).toBe(false);
  });

  it('restores every edit when no draw changed, with captions and files from the clip now', () => {
    const saved = timelineEditFrom(EDITED, KEYS, BASE);
    const now = [base('SH1', { caption: 'Hello again' }), base('SH2'), base('SH3')];
    const { clips, reset, restored } = restoreTimeline(now, KEYS, saved);
    expect(restored).toBe(true);
    expect(reset).toEqual([]);
    expect(clips.map((c) => [c.id, c.trimIn, c.trimOut, c.volume, c.fadeIn, c.playbackRate, c.musicMuted])).toEqual([
      ['SH3', 0, 5, 0.5, undefined, undefined, undefined],
      ['SH1#a', 0, 2, undefined, undefined, undefined, undefined],
      ['SH1#b', 2, 5, undefined, undefined, undefined, true],
      ['SH3#copy1', 0, 5, undefined, 0.5, 1.5, undefined],
    ]);
    expect(clips[1].caption).toBe('Hello again');
    // The deleted SH2 stays deleted.
    expect(clips.some((c) => shotIdOf(c.id) === 'SH2')).toBe(false);
    // Round trip: the restored timeline saves as the same edit.
    expect(sameTimelineEdit(timelineEditFrom(clips, KEYS, now), saved)).toBe(true);
  });

  it('drops only the entries of a redrawn shot, puts its fresh clip where they were, and reports it', () => {
    const saved = timelineEditFrom(EDITED, KEYS, BASE);
    const keys = { ...KEYS, SH1: 'k/SH1-v2.mp4' };
    const { clips, reset } = restoreTimeline(BASE, keys, saved);
    expect(reset).toEqual(['SH1']);
    expect(clips.map((c) => [c.id, c.trimIn, c.trimOut])).toEqual([
      ['SH3', 0, 5],
      ['SH1', 0, 5],
      ['SH3#copy1', 0, 5],
    ]);
    expect(clips[0].volume).toBe(0.5);
  });

  it('brings back a deleted shot whose draw changed, in plan order, and reports it', () => {
    const saved = timelineEditFrom(EDITED, KEYS, BASE);
    const { clips, reset } = restoreTimeline(BASE, { ...KEYS, SH2: 'k/SH2-v2.mp4' }, saved);
    expect(reset).toEqual(['SH2']);
    // Before the first clip whose shot comes later in the plan (SH3).
    expect(clips.map((c) => c.id)).toEqual(['SH2', 'SH3', 'SH1#a', 'SH1#b', 'SH3#copy1']);
  });

  it('adds a shot that became ready after the save, in plan order, without a reset note', () => {
    const saved = timelineEditFrom([BASE[0], BASE[2]], { SH1: KEYS.SH1, SH3: KEYS.SH3 }, [BASE[0], BASE[2]]);
    const { clips, reset } = restoreTimeline(BASE, KEYS, saved);
    expect(reset).toEqual([]);
    expect(clips.map((c) => c.id)).toEqual(['SH1', 'SH2', 'SH3']);
  });

  it('leaves out an entry whose shot is no longer ready', () => {
    const saved = timelineEditFrom(EDITED, KEYS, BASE);
    const { clips } = restoreTimeline([BASE[0], BASE[1]], { SH1: KEYS.SH1, SH2: KEYS.SH2 }, saved);
    expect(clips.map((c) => c.id)).toEqual(['SH1#a', 'SH1#b']);
  });

  it('keeps a trim inside a clip that got shorter, and sets speed to 1 when it is locked', () => {
    const saved = timelineEditFrom(
      [{ ...BASE[0], trimIn: 1, trimOut: 5, playbackRate: 2 }],
      { SH1: KEYS.SH1 },
      [BASE[0]]
    );
    const { clips } = restoreTimeline([base('SH1', { sourceDuration: 4, trimOut: 4 })], { SH1: KEYS.SH1 }, saved, {
      speedLocked: true,
    });
    expect([clips[0].trimIn, clips[0].trimOut, clips[0].playbackRate]).toEqual([1, 4, undefined]);
  });

  it('ignores malformed saved entries', () => {
    const saved = {
      version: 1 as const,
      entries: [
        { id: 'SH9#a', shotId: 'SH1', videoKey: KEYS.SH1, trimIn: 0, trimOut: 1 },
        { id: 'SH1', shotId: 'SH1', videoKey: KEYS.SH1, trimIn: 'x', trimOut: 1 },
        null,
      ],
      shots: [],
    } as unknown as Parameters<typeof restoreTimeline>[2];
    expect(restoreTimeline(BASE, KEYS, saved)).toEqual({ clips: BASE, reset: [], restored: false });
  });
});

describe('isUntouchedTimeline', () => {
  it('is true only for the plan order with nothing changed', () => {
    expect(isUntouchedTimeline(BASE, BASE)).toBe(true);
    expect(isUntouchedTimeline([BASE[1], BASE[0], BASE[2]], BASE)).toBe(false);
    expect(isUntouchedTimeline([{ ...BASE[0], volume: 1 }, BASE[1], BASE[2]], BASE)).toBe(true);
    expect(isUntouchedTimeline([{ ...BASE[0], fadeIn: 0.5 }, BASE[1], BASE[2]], BASE)).toBe(false);
    expect(isUntouchedTimeline(EDITED, BASE)).toBe(false);
  });
});

describe('rc3CutSubmitClips', () => {
  it('sends every visible entry, split halves and copies included, each with its own trim and its shot\'s draw', () => {
    const clips = rc3CutSubmitClips(EDITED, KEYS);
    expect(clips.map((c) => [c.shotId, c.videoKey, c.trimIn, c.trimOut, c.playbackRate])).toEqual([
      ['SH3', 'k/SH3-v1.mp4', 0, 5, undefined],
      ['SH1', 'k/SH1-v1.mp4', 0, 2, undefined],
      ['SH1', 'k/SH1-v1.mp4', 2, 5, undefined],
      ['SH3', 'k/SH3-v1.mp4', 0, 5, 1.5],
    ]);
    expect(clips[1].caption).toBe('Hello');
  });

  it('sends speed 1 when it is locked, and leaves out an entry with no draw', () => {
    const clips = rc3CutSubmitClips(EDITED, { SH3: KEYS.SH3 }, { speedLocked: true });
    expect(clips.map((c) => [c.shotId, c.playbackRate])).toEqual([
      ['SH3', 1],
      ['SH3', 1],
    ]);
  });
});
