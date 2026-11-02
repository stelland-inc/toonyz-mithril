import { describe, expect, it } from 'vitest';
import {
  collectFrameReferences,
  findAdaptedClip,
  missingSheetsForFrame,
  type CollectFrameReferencesInput,
  type FrameLike,
} from './collectFrameReferences';
import type { MasterCharacterDocument } from '../services/firestore/types';

const frame = (over: Partial<FrameLike> = {}): FrameLike => ({
  id: 'f1',
  prompt: 'Elisa at the window',
  imageUrl: null,
  frameLabel: '1A',
  refFrame: '',
  partIndex: 0,
  sceneIndex: 0,
  clipIndex: 0,
  ...over,
});

const input = (over: Partial<CollectFrameReferencesInput> = {}): CollectFrameReferencesInput => ({
  frame: frame(),
  frames: [],
  localAssets: [],
  characterAssets: [],
  masters: [],
  background: null,
  clip: null,
  policy: 'legacy',
  ...over,
});

const master = (over: Partial<MasterCharacterDocument> = {}) =>
  ({ id: 'C_ELISA', name: 'Elisa', aliases: [], referenceImagePath: 'https://cdn/master.png', ...over }) as MasterCharacterDocument;

describe('findAdaptedClip', () => {
  const scenes = {
    0: [
      { clips: [{ clipUid: 'a', charactersFeatured: ['C_A'] }] },
      { clips: [{ clipUid: 'b', charactersFeatured: ['C_B'] }, { clipUid: 'c', charactersFeatured: ['C_C'] }] },
    ],
  };

  it('joins by clipUid across the part, even when the scene moved', () => {
    expect(findAdaptedClip(scenes, { partIndex: 0, sceneIndex: 0, clipIndex: 0, clipUid: 'c' })?.charactersFeatured).toEqual(['C_C']);
  });

  it('returns null when the uid no longer exists (adaptation regenerated), instead of guessing by position', () => {
    expect(findAdaptedClip(scenes, { partIndex: 0, sceneIndex: 0, clipIndex: 0, clipUid: 'gone' })).toBeNull();
  });

  it('falls back to position for a frame saved before clipUid', () => {
    expect(findAdaptedClip(scenes, { partIndex: 0, sceneIndex: 1, clipIndex: 1 })?.clipUid).toBe('c');
  });

  it('returns null for an unknown part or position', () => {
    expect(findAdaptedClip(scenes, { partIndex: 3, sceneIndex: 0, clipIndex: 0 })).toBeNull();
    expect(findAdaptedClip(scenes, { partIndex: 0, sceneIndex: 9, clipIndex: 0 })).toBeNull();
  });
});

describe('collectFrameReferences', () => {
  const sheet = { id: 'C_ELISA_PRESENT', name: 'C_ELISA_PRESENT', imageUrl: 'https://cdn/elisa.png' };

  it('attaches the roster sheet for a plain-name prompt', () => {
    const refs = collectFrameReferences(input({
      characterAssets: [sheet],
      clip: { charactersFeatured: ['C_ELISA_PRESENT'] },
    }));
    expect(refs.map((r) => r.role)).toEqual(['sheet']);
  });

  it('treats a local upload as a replacement and a removed one as a block', () => {
    const local = { id: 'C_ELISA_PRESENT', name: 'C_ELISA_PRESENT', category: 'character', imageUrl: 'https://cdn/mine.png' };
    expect(collectFrameReferences(input({ frame: frame({ prompt: 'C_ELISA_PRESENT' }), characterAssets: [sheet], localAssets: [local] }))[0].url)
      .toBe('https://cdn/mine.png');
    expect(collectFrameReferences(input({
      frame: frame({ prompt: 'C_ELISA_PRESENT' }),
      characterAssets: [sheet],
      localAssets: [{ ...local, imageUrl: null, isRemoved: true }],
    }))).toEqual([]);
  });

  it('ignores local non-character assets', () => {
    expect(collectFrameReferences(input({
      frame: frame({ prompt: 'C_ELISA_PRESENT' }),
      localAssets: [{ id: 'C_ELISA_PRESENT', name: 'x', category: 'background', imageUrl: 'https://cdn/bg.png' }],
    }))).toEqual([]);
  });

  it('adds master references and earlier frames of the referenced master, newest first', () => {
    const earlier = [
      frame({ id: 'f0', prompt: 'Elisa runs', imageUrl: 'https://cdn/old.png', frameLabel: '0A' }),
      frame({ id: 'f9', prompt: 'Elisa sits', imageUrl: 'https://cdn/newer.png', frameLabel: '0B' }),
    ];
    const refs = collectFrameReferences(input({ masters: [master({ aliases: ['Elisa'] })], frames: earlier }));
    expect(refs.map((r) => [r.role, r.url])).toEqual([
      ['master', 'https://cdn/master.png'],
      ['prior_frame', 'https://cdn/newer.png'],
      ['prior_frame', 'https://cdn/old.png'],
    ]);
  });

  it('drops earlier frames when the policy is off', () => {
    const earlier = [frame({ id: 'f0', prompt: 'Elisa runs', imageUrl: 'https://cdn/old.png' })];
    const refs = collectFrameReferences(input({ masters: [master({ aliases: ['Elisa'] })], frames: earlier, policy: 'off' }));
    expect(refs.some((r) => r.role === 'prior_frame')).toBe(false);
  });

  it('adds the chosen reference frame from the same part', () => {
    const refs = collectFrameReferences(input({
      frame: frame({ refFrame: '2A' }),
      frames: [
        frame({ id: 'p1', frameLabel: '2A', imageUrl: 'https://cdn/part1.png', partIndex: 1 }),
        frame({ id: 'p0', frameLabel: '2A', imageUrl: 'https://cdn/part0.png', partIndex: 0 }),
      ],
    }));
    expect(refs.map((r) => [r.role, r.url])).toEqual([['ref_frame', 'https://cdn/part0.png']]);
  });

  it('puts the background after the sheets', () => {
    const refs = collectFrameReferences(input({
      characterAssets: [sheet],
      clip: { charactersFeatured: ['C_ELISA_PRESENT'] },
      background: { url: 'https://cdn/bg.png', name: 'Throne room' },
    }));
    expect(refs.map((r) => r.role)).toEqual(['sheet', 'background']);
    expect(refs[1].label).toBe('Background: Throne room');
  });
});

describe('missingSheetsForFrame', () => {
  const elisa = { id: 'C_ELISA_PRESENT', name: 'C_ELISA_PRESENT', imageUrl: 'https://cdn/elisa.png' };

  it('flags a prompt token with no sheet', () => {
    expect(missingSheetsForFrame({ prompt: 'C_ELISA_PRESENT at the window', characterAssets: [], localAssets: [] })).toEqual([
      'C_ELISA_PRESENT',
    ]);
  });

  it('flags a roster character even when the prompt only uses the plain name', () => {
    expect(
      missingSheetsForFrame({
        prompt: 'Elisa at the window',
        clip: { charactersFeatured: ['C_ELISA_PRESENT'] },
        characterAssets: [],
        localAssets: [],
      }),
    ).toEqual(['C_ELISA_PRESENT']);
  });

  it('is quiet when a sheet covers the token, including under another state tag', () => {
    expect(missingSheetsForFrame({ prompt: 'C_ELISA_PAST at the window', characterAssets: [elisa], localAssets: [] })).toEqual([]);
  });

  it('does not count a sheet that has no image', () => {
    expect(
      missingSheetsForFrame({ prompt: 'C_ELISA_PRESENT', characterAssets: [{ ...elisa, imageUrl: null }], localAssets: [] }),
    ).toEqual(['C_ELISA_PRESENT']);
  });

  it('counts a local upload, and a removed one blocks the PropDesigner sheet', () => {
    const local = { id: 'C_ELISA_PRESENT', name: 'Elisa', category: 'character', imageUrl: 'https://cdn/up.png' };
    expect(missingSheetsForFrame({ prompt: 'C_ELISA_PRESENT', characterAssets: [], localAssets: [local] })).toEqual([]);
    expect(
      missingSheetsForFrame({ prompt: 'C_ELISA_PRESENT', characterAssets: [elisa], localAssets: [{ ...local, imageUrl: null, isRemoved: true }] }),
    ).toEqual(['C_ELISA_PRESENT']);
  });

  it('ignores roster entries that are not character tokens', () => {
    expect(missingSheetsForFrame({ prompt: 'x', clip: { charactersFeatured: ['Elisa', 'I_SWORD'] }, characterAssets: [], localAssets: [] })).toEqual([]);
  });
});
