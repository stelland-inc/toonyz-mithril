import { describe, expect, it } from 'vitest';
import { translate } from '@/lib/i18n';
import { formatFinalShot } from '../finalShotText';
import type { FinalShot } from '../../../services/firestore/types';

const en = (key: Parameters<typeof translate>[0]) => translate(key, 'en');
const base: FinalShot = { openingShot: 'close_up', closingShot: null, primaryMove: 'dolly', framingSource: 'start_frame', moveSource: 'camera_line' };

describe('formatFinalShot', () => {
  it('labels a single framing, the move and the source', () => {
    expect(formatFinalShot(base, 'en', en)).toEqual({ shot: 'Close-up', camera: 'Dolly', source: 'from the start frame' });
  });

  it('joins a two-stage framing', () => {
    expect(formatFinalShot({ ...base, closingShot: 'wide' }, 'en', en)?.shot).toBe('Close-up, then Wide shot');
  });

  it('names the video prompt as the source for non-beat clips', () => {
    expect(formatFinalShot({ ...base, framingSource: 'video_prompt' }, 'en', en)?.source).toBe('from the video prompt');
  });

  it('keeps a move when no framing was named, with no source line', () => {
    expect(formatFinalShot({ ...base, openingShot: null, framingSource: null }, 'en', en)).toEqual({
      shot: null,
      camera: 'Dolly',
      source: null,
    });
  });

  it('is null when nothing was decided', () => {
    expect(formatFinalShot(undefined, 'en', en)).toBeNull();
    expect(formatFinalShot(null, 'en', en)).toBeNull();
    expect(formatFinalShot({ ...base, openingShot: null, primaryMove: null, framingSource: null }, 'en', en)).toBeNull();
  });
});
