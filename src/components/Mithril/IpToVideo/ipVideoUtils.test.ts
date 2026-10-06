import { describe, it, expect } from 'vitest';
import { buildClipSubmission, mentionedCharacters, visibleEntry, MAX_REFERENCE_IMAGES } from './ipVideoUtils';
import type { IpVideoClipDocument } from '../services/firestore/ipVideoClips';
import type { PropDocument } from '../services/firestore/types';

const char = (o: Partial<PropDocument> & { id: string; name: string }) => ({ category: 'character', ...o }) as unknown as PropDocument;

const clip = (o: Partial<IpVideoClipDocument> = {}): IpVideoClipDocument => ({
  id: 'c1',
  seq: 0,
  order: 0,
  prompt: '',
  providerId: 'seedance',
  duration: 5,
  aspectRatio: '16:9',
  characterIds: [],
  referenceImageUrls: [],
  history: [],
  selectedJobId: null,
  createdAt: 0,
  updatedAt: 0,
  ...o,
});

const hero = char({ id: 'h', name: '설용호', designSheetImageRef: 'https://x/hero.png', description: 'a warrior' });
const villain = char({ id: 'v', name: 'Kai', description: 'a cold assassin' }); // no sheet image

describe('mentionedCharacters', () => {
  it('matches Korean and Latin @names', () => {
    expect(mentionedCharacters('@설용호 가 걷는다', [hero, villain]).map((c) => c.id)).toEqual(['h']);
    expect(mentionedCharacters('@Kai appears', [hero, villain]).map((c) => c.id)).toEqual(['v']);
    expect(mentionedCharacters('설용호 without at', [hero])).toEqual([]);
  });
});

describe('buildClipSubmission', () => {
  it('puts picked and mentioned character images first, then uploads, without duplicates', () => {
    const s = buildClipSubmission(
      clip({ characterIds: ['h'], prompt: '@설용호 runs', referenceImageUrls: ['https://x/up.png', 'https://x/hero.png'] }),
      [hero, villain],
    );
    expect(s.referenceImageUrls).toEqual(['https://x/hero.png', 'https://x/up.png']);
    expect(s.imageUrl).toBe('https://x/hero.png');
  });
  it('folds the description of an image-less character into the prompt', () => {
    const s = buildClipSubmission(clip({ prompt: '@Kai watches' }), [hero, villain]);
    expect(s.prompt).toBe('@Kai watches (Kai: a cold assassin)');
    expect(s.referenceImageUrls).toEqual([]);
  });
  it('names the slot of an @image tag in the final reference list (character sheets come first)', () => {
    const s = buildClipSubmission(
      clip({ characterIds: ['h'], prompt: '@설용호 stands in front of @이미지2, near @image1', referenceImageUrls: ['https://x/a.png', 'https://x/b.png'] }),
      [hero],
    );
    expect(s.referenceImageUrls).toEqual(['https://x/hero.png', 'https://x/a.png', 'https://x/b.png']);
    expect(s.prompt).toBe('@설용호 stands in front of [Image 3], near [Image 2]');
  });
  it('leaves a tag alone when that image does not exist', () => {
    expect(buildClipSubmission(clip({ prompt: 'look at @image4' }), []).prompt).toBe('look at @image4');
  });
  it('caps the reference images', () => {
    const urls = Array.from({ length: 12 }, (_, i) => `https://x/${i}.png`);
    expect(buildClipSubmission(clip({ referenceImageUrls: urls }), []).referenceImageUrls).toHaveLength(MAX_REFERENCE_IMAGES);
  });
});

describe('visibleEntry', () => {
  it('returns the chosen run, else the latest', () => {
    const h = (jobId: string) => ({ jobId, status: 'completed' as const, videoUrl: null, createdAt: 0, prompt: '', providerId: 'seedance', duration: 5, aspectRatio: '16:9' as const });
    expect(visibleEntry(clip())).toBeNull();
    expect(visibleEntry(clip({ history: [h('a'), h('b')] }))?.jobId).toBe('b');
    expect(visibleEntry(clip({ history: [h('a'), h('b')], selectedJobId: 'a' }))?.jobId).toBe('a');
  });
});
