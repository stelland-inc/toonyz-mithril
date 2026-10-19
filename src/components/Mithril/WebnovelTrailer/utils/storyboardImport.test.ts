import { describe, it, expect } from 'vitest';
import type { ClipDocument, DirectionAnalysis, SceneDocument } from '../../services/firestore/types';
import { assembleSeedanceVariantPrompt } from '../../VideoGenerator/utils/assembleSeedancePrompt';
import { attachDirectionAnalysis, buildFramesFromStoryboardClips } from './storyboardImport';
import { getEffectivePromptValue } from './effectivePrompt';
import { getVariantS3FileName, getVariantStatus, getVariantVideoUrl, usesPerVariantVideoState } from './variantVideoState';

const scene = { sceneIndex: 0 } as SceneDocument;
const clip = (over: Partial<ClipDocument>): ClipDocument => ({ clipIndex: 0, ...over }) as ClipDocument;
const build = (c: ClipDocument) => buildFramesFromStoryboardClips([scene], new Map([[0, [c]]]), 0)[0];

const da = (dynamic: string): DirectionAnalysis => ({
  archetypeCategory: 'general',
  sceneArchetype: 'atmosphere',
  styleMood: 'moody',
  dynamicDescriptionA: `${dynamic} A`,
  dynamicDescriptionB: `${dynamic} B`,
  dynamicDescriptionC: `${dynamic} C`,
  dynamicDescriptionD: `${dynamic} D`,
  staticDescription: 'a rainy street',
  lightingNotes: '',
  negativeConstraints: '',
});

describe('buildFramesFromStoryboardClips (#959)', () => {
  it('does not copy the storyboard videoPromptA-D onto the trailer clip', () => {
    const f = build(clip({ videoPromptA: 'old A', videoPromptB: 'old B', imagePromptA: 'img' }));
    expect(f.videoPromptA).toBeUndefined();
    expect(f.videoPromptB).toBeUndefined();
    expect(f.videoPromptC).toBeUndefined();
    expect(f.videoPromptD).toBeUndefined();
  });

  it('still keeps the storyboard text as the last fallback', () => {
    const f = build(clip({ videoPromptA: 'storyboard text' }));
    expect(f.veoPrompt).toBe('storyboard text');
    expect(getEffectivePromptValue(f, 'seedance', 'A')).toBe('storyboard text');
  });

  it('skips a clip with no prompts at all', () => {
    expect(buildFramesFromStoryboardClips([scene], new Map([[0, [clip({})]]]), 0)).toHaveLength(0);
  });

  it('an untouched built clip shows the latest DA run, not the DA text it was built from', () => {
    const firstDa = da('first run');
    const f = build(clip({ videoPromptA: assembleSeedanceVariantPrompt(firstDa, 'A'), directionAnalysis: firstDa }));
    expect(getEffectivePromptValue(f, 'seedance', 'A')).toBe(assembleSeedanceVariantPrompt(firstDa, 'A'));

    // DA re-runs; the load path re-attaches the storyboard clip's new directionAnalysis.
    const rerun = da('second run');
    const reloaded = { ...f, directionAnalysis: rerun };
    for (const v of ['A', 'B', 'C', 'D'] as const) {
      expect(getEffectivePromptValue(reloaded, 'seedance', v)).toBe(assembleSeedanceVariantPrompt(rerun, v));
    }
  });
});

describe('getEffectivePromptValue ordering', () => {
  it('an edited or imported videoPrompt wins over directionAnalysis', () => {
    const f = { ...build(clip({ videoPromptA: 'x' })), videoPromptA: 'manual edit', directionAnalysis: da('latest') };
    expect(getEffectivePromptValue(f, 'seedance', 'A')).toBe('manual edit');
    // Variants without their own edit still follow DA.
    expect(getEffectivePromptValue(f, 'seedance', 'B')).toBe(assembleSeedanceVariantPrompt(da('latest'), 'B'));
  });

  it('directionAnalysis wins over provider prompts and veoPrompt', () => {
    const f = { ...build(clip({ videoPromptA: 'sb', soraVideoPrompt: 'sora text' })), directionAnalysis: da('latest') };
    expect(getEffectivePromptValue(f, 'sora', 'A')).toBe(assembleSeedanceVariantPrompt(da('latest'), 'A'));
  });

  it('without DA, a provider prompt wins over veoPrompt', () => {
    const f = build(clip({ videoPromptA: 'sb', soraVideoPrompt: 'sora text' }));
    expect(getEffectivePromptValue(f, 'sora', 'A')).toBe('sora text');
    expect(getEffectivePromptValue(f, 'seedance', 'A')).toBe('sb');
  });
});

describe('usesPerVariantVideoState on a built clip (#959)', () => {
  it('a clip without a storyboard image no longer counts as per-variant, and reads the empty base fields', () => {
    const f = build(clip({ videoPromptA: 'sb' }));
    expect(usesPerVariantVideoState(f)).toBe(false);
    expect(getVariantStatus(f, 'A')).toBe('idle');
    expect(getVariantVideoUrl(f, 'A')).toBeNull();
    expect(getVariantS3FileName(f, 'A')).toBeNull();
  });

  it('a clip with a storyboard image is still per-variant', () => {
    const f = build(clip({ videoPromptA: 'sb', imageRef: 'https://cdn/x.png' }));
    expect(usesPerVariantVideoState(f)).toBe(true);
    expect(getVariantStatus(f, 'A')).toBeUndefined();
    expect(getVariantVideoUrl(f, 'A')).toBeUndefined();
  });

  it('switches to per-variant state once a variant job starts', () => {
    const f = { ...build(clip({ videoPromptA: 'sb' })), statusB: 'generating' as const };
    expect(usesPerVariantVideoState(f)).toBe(true);
    expect(getVariantStatus(f, 'B')).toBe('generating');
    expect(getVariantStatus(f, 'A')).toBeUndefined();
  });
});

describe('attachDirectionAnalysis', () => {
  it('uses the frame\'s own part clips when scene/clip indices repeat across parts', () => {
    const part0Frame = build(clip({ imagePromptA: 'img' }));
    const part4Frame = build(clip({ imagePromptA: 'img' }));
    attachDirectionAnalysis([part0Frame], [scene], [[clip({ directionAnalysis: da('part0') })]]);
    attachDirectionAnalysis([part4Frame], [scene], [[clip({ directionAnalysis: da('part4') })]]);
    expect(part0Frame.directionAnalysis?.dynamicDescriptionA).toBe('part0 A');
    expect(part4Frame.directionAnalysis?.dynamicDescriptionA).toBe('part4 A');
  });

  it('leaves a frame untouched when its clip has no analysis', () => {
    const f = build(clip({ imagePromptA: 'img' }));
    attachDirectionAnalysis([f], [scene], [[clip({})]]);
    expect(f.directionAnalysis).toBeUndefined();
  });
});
