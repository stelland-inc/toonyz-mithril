import { describe, expect, it } from 'vitest';
import { activeCaptionCue, captionAt, mapCaptionCues } from './captionCues';
import type { TimelineClip } from './mockClips';

const clip = (extra: Partial<TimelineClip> = {}): TimelineClip => ({
  id: 'c1',
  s3ClipUrl: 'https://cdn/c1.mp4',
  label: 'SH1',
  accentColor: '#fff',
  sourceDuration: 10,
  trimIn: 0,
  trimOut: 10,
  ...extra,
});

describe('mapCaptionCues', () => {
  it('keeps cue times when there is no trim and rate 1', () => {
    const cues = [{ startSec: 1, endSec: 3, text: '안녕' }];
    expect(mapCaptionCues(clip({ captionCues: cues }))).toEqual(cues);
  });

  it('shifts by trimIn', () => {
    expect(mapCaptionCues(clip({ trimIn: 2, captionCues: [{ startSec: 3, endSec: 5, text: 'a' }] }))).toEqual([
      { startSec: 1, endSec: 3, text: 'a' },
    ]);
  });

  it('drops a cue fully outside the trim', () => {
    const c = clip({
      trimIn: 2,
      trimOut: 6,
      captionCues: [
        { startSec: 0, endSec: 2, text: 'before' },
        { startSec: 6, endSec: 8, text: 'after' },
        { startSec: 3, endSec: 4, text: 'in' },
      ],
    });
    expect(mapCaptionCues(c).map((m) => m.text)).toEqual(['in']);
  });

  it('clips a cue cut by the trim', () => {
    const c = clip({ trimIn: 2, trimOut: 6, captionCues: [{ startSec: 1, endSec: 3, text: 'a' }, { startSec: 5, endSec: 9, text: 'b' }] });
    expect(mapCaptionCues(c)).toEqual([
      { startSec: 0, endSec: 1, text: 'a' },
      { startSec: 3, endSec: 4, text: 'b' },
    ]);
  });

  it('divides by the playback rate', () => {
    const c = clip({ playbackRate: 2, captionCues: [{ startSec: 2, endSec: 6, text: 'a' }] });
    expect(mapCaptionCues(c)).toEqual([{ startSec: 1, endSec: 3, text: 'a' }]);
  });

  it('drops empty text and clips with no cues', () => {
    expect(mapCaptionCues(clip({ captionCues: [{ startSec: 0, endSec: 1, text: '  ' }] }))).toEqual([]);
    expect(mapCaptionCues(clip())).toEqual([]);
  });
});

describe('captionAt', () => {
  const cues = [
    { startSec: 1, endSec: 2, text: 'one' },
    { startSec: 4, endSec: 5, text: 'two' },
  ];

  it('shows the active cue, start inclusive and end exclusive', () => {
    const c = clip({ captionCues: cues });
    expect(captionAt(c, 1)).toBe('one');
    expect(captionAt(c, 1.99)).toBe('one');
    expect(captionAt(c, 2)).toBeNull();
    expect(captionAt(c, 4.5)).toBe('two');
  });

  it('shows nothing between cues, even if a joined caption exists', () => {
    expect(captionAt(clip({ captionCues: cues, caption: 'joined' }), 3)).toBeNull();
  });

  it('a clip without captionCues keeps its single caption (A path unchanged)', () => {
    expect(captionAt(clip({ caption: 'whole clip' }), 7)).toBe('whole clip');
    expect(captionAt(clip(), 7)).toBeNull();
  });

  it('an empty cue list shows nothing', () => {
    expect(captionAt(clip({ captionCues: [], caption: 'joined' }), 1)).toBeNull();
  });

  it('no clip, no caption', () => {
    expect(captionAt(undefined, 0)).toBeNull();
  });
});

describe('activeCaptionCue', () => {
  it('skips blank text', () => {
    expect(activeCaptionCue([{ startSec: 0, endSec: 2, text: ' ' }], 1)).toBeNull();
  });
});
