import { describe, expect, it } from 'vitest';

import { toRc3Clip, toRc3Frame } from '../../services/firestore/rc3Runs';
import type { Rc3AssetSource } from '../../services/firestore/types';
import { rc3RedrawImpact } from './redrawImpact';

const sources: Record<string, Rc3AssetSource> = {
  'CHAR:A': { sheetType: 'prop', docId: 'pa', name: 'A', imageRef: 'a.png' },
  'ITEM:K': { sheetType: 'prop', docId: 'pk', name: 'K', imageRef: 'k.png' },
};
const ref = (assetId: string) => ({ assetId, imageRef: `${assetId}.png` });

const frame = (shotId: string, ids: string[], over = {}) =>
  toRc3Frame(shotId, { status: 'done', imageKey: `k-${shotId}`, references: ids.map(ref), ...over } as never);
const clip = (shotId: string, ids: string[], over = {}) =>
  toRc3Clip(shotId, { status: 'done', videoUrl: `https://cdn/${shotId}.mp4`, references: ids.map(ref), ...over } as never);

describe('rc3RedrawImpact (#1027 S16)', () => {
  it('counts the drawn frames and rendered clips whose references hold the sheet', () => {
    const impact = rc3RedrawImpact(
      'pa',
      sources,
      [frame('SH1', ['CHAR:A']), frame('SH2', ['ITEM:K']), frame('SH3', ['CHAR:A', 'ITEM:K'])],
      [clip('SH1', ['CHAR:A']), clip('SH2', ['ITEM:K'])]
    );
    expect(impact).toEqual({ frames: 2, clips: 1 });
  });

  it('counts a clip whose own references miss the sheet when its frame will be redrawn (R3)', () => {
    // SH1's frame used the sheet but its clip's list does not; SH2 is untouched.
    const impact = rc3RedrawImpact(
      'pa',
      sources,
      [frame('SH1', ['CHAR:A']), frame('SH2', ['ITEM:K'])],
      [clip('SH1', ['ITEM:K']), clip('SH2', ['ITEM:K'])]
    );
    expect(impact).toEqual({ frames: 1, clips: 1 });
  });

  it('leaves out frames not drawn, clips not rendered, and docs with no recorded list', () => {
    const impact = rc3RedrawImpact(
      'pa',
      sources,
      [frame('SH1', ['CHAR:A'], { status: 'drawing' }), frame('SH2', [], { references: undefined })],
      [clip('SH1', ['CHAR:A'], { status: 'generating' }), clip('SH2', ['CHAR:A'], { videoUrl: null })]
    );
    expect(impact).toEqual({ frames: 0, clips: 0 });
  });

  it('is zero for a sheet the direction does not use or with no doc', () => {
    expect(rc3RedrawImpact('other', sources, [frame('SH1', ['CHAR:A'])], [])).toEqual({ frames: 0, clips: 0 });
    expect(rc3RedrawImpact(null, sources, [frame('SH1', ['CHAR:A'])], [])).toEqual({ frames: 0, clips: 0 });
  });
});
