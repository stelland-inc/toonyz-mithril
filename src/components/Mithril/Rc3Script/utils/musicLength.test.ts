import { describe, expect, it } from 'vitest';

import { RC3_MUSIC_MAX_SEC, rc3MusicLengthSec } from './finalCut';

describe('rc3MusicLengthSec', () => {
  it('asks for the timeline length to one decimal', () => {
    expect(rc3MusicLengthSec(62.34)).toBe(62.3);
  });

  it('never asks for more than the server composes, so a 183 s timeline is not refused', () => {
    expect(RC3_MUSIC_MAX_SEC).toBe(180);
    expect(rc3MusicLengthSec(183.2)).toBe(180);
    expect(rc3MusicLengthSec(180)).toBe(180);
  });

  it('keeps a floor of 0.1 s for an empty or broken timeline', () => {
    expect(rc3MusicLengthSec(0)).toBe(0.1);
    expect(rc3MusicLengthSec(Number.NaN)).toBe(0.1);
  });
});
