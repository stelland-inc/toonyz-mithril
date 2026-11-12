import { describe, it, expect } from 'vitest';
import type { WebnovelTrailerClipDocument } from '../../services/firestore';
import { parseSceneCoords, restoreFrameFromClip } from './restoreFrame';

// A saved clip as the trailer writes it: flat row `clipIndex`, coordinates only in `sceneTitle`,
// the pre-#598 `sceneIndex: 0`, and a variant B edited on the trailer stage.
const saved = {
  clipIndex: 7,
  sceneIndex: 0,
  partIndex: 1,
  sceneTitle: 'Clip 3-2',
  videoPrompt: 'Base prompt\nBGM: soft piano',
  soraPrompt: 'sora text',
  veoPromptOverride: null,
  pixaiPrompt: null,
  length: '8 sec',
  videoApi: 'seedance',
  imageUrl: 'https://cdn/legacy.png',
  imageUrlA: 'https://cdn/a.png',
  imageUrlB: null,
  selectedVariant: 'B',
  shotGroup: 4,
  imagePromptA: 'image A',
  videoPromptB: 'edited B',
  videoPromptOriginB: 'manual',
  dialogueDelivery: '[tearful]',
  lipsyncB: { status: 'applied', reason: null, attempts: [] },
  videoRef: 'videos/a.mp4',
  videoRefB: 'videos/b.mp4',
  jobId: 'job-a',
  jobIdB: 'job-b',
  status: 'completed',
  statusB: 'completed',
  s3FileNameB: 'b.mp4',
  dialogueAudioHashB: 'hash-b',
  dialogueAudioS3KeyB: 'audio/b.mp3',
  silentS3FileNameB: 'b-silent.mp4',
  backgroundIdA: 'BG_01',
  attentionMood: 'tense',
  providerId: 'seedance',
} as unknown as WebnovelTrailerClipDocument;

// Pinned from the inline restore map in WebnovelTrailer/index.tsx before the #989 move.
const expected = {
  id: 'frame-1-7-restored',
  rowIndex: 7,
  partIndex: 1,
  frameNumber: '3-2',
  veoPrompt: 'Base prompt',
  referenceFilename: '',
  clipLength: '8',
  videoApi: 'seedance',
  imageData: null,
  endFrameData: null,
  imageUrl: 'https://cdn/a.png',
  videoUrl: 'videos/a.mp4',
  jobId: 'job-a',
  s3FileName: null,
  status: 'completed',
  error: undefined,
  providerId: 'seedance',
  shotGroup: 4,
  sceneIndex: 2,
  clipIndex: 1,
  selectedVariant: 'B',
  imageUrlA: 'https://cdn/a.png',
  imageUrlB: null,
  imageUrlC: null,
  imageUrlD: null,
  videoUrlA: null,
  videoUrlB: 'videos/b.mp4',
  videoUrlC: null,
  videoUrlD: null,
  jobIdA: null,
  jobIdB: 'job-b',
  jobIdC: null,
  jobIdD: null,
  statusA: undefined,
  statusB: 'completed',
  statusC: undefined,
  statusD: undefined,
  s3FileNameA: null,
  s3FileNameB: 'b.mp4',
  s3FileNameC: null,
  s3FileNameD: null,
  extraReferenceUrls: undefined,
  videoHistoryA: undefined,
  videoHistoryB: undefined,
  videoHistoryC: undefined,
  videoHistoryD: undefined,
  dialogueAudioHashA: null,
  dialogueAudioHashB: 'hash-b',
  dialogueAudioHashC: null,
  dialogueAudioHashD: null,
  dialogueAudioS3KeyA: null,
  dialogueAudioS3KeyB: 'audio/b.mp3',
  dialogueAudioS3KeyC: null,
  dialogueAudioS3KeyD: null,
  silentS3FileNameA: null,
  silentS3FileNameB: 'b-silent.mp4',
  silentS3FileNameC: null,
  silentS3FileNameD: null,
  dialogueDelivery: '[tearful]',
  lipsyncA: null,
  lipsyncB: { status: 'applied', reason: null, attempts: [] },
  lipsyncC: null,
  lipsyncD: null,
  imagePromptA: 'image A',
  imagePromptB: undefined,
  imagePromptC: undefined,
  imagePromptD: undefined,
  videoPromptA: undefined,
  videoPromptB: 'edited B',
  videoPromptC: undefined,
  videoPromptD: undefined,
  videoPromptOriginA: undefined,
  videoPromptOriginB: 'manual',
  videoPromptOriginC: undefined,
  videoPromptOriginD: undefined,
  backgroundIdA: 'BG_01',
  backgroundIdB: undefined,
  backgroundIdC: undefined,
  backgroundIdD: undefined,
  attentionDevice: undefined,
  attentionAction: undefined,
  attentionExpression: undefined,
  attentionMood: 'tense',
  soraPrompt: 'sora text',
  veoPromptOverride: undefined,
  pixaiPrompt: undefined,
};

describe('restoreFrameFromClip (#989)', () => {
  it('maps a saved clip to the frame the trailer restored before the move', () => {
    const frame = restoreFrameFromClip(saved, 3, 1);
    expect(frame).toStrictEqual(expected);
    // Same key set: a field dropped or added by the move fails here.
    expect(Object.keys(frame).sort()).toEqual(Object.keys(expected).sort());
  });

  it('takes coordinates from sceneTitle, not the flat stored clipIndex', () => {
    const frame = restoreFrameFromClip(saved, 3, 1);
    expect(`${frame.sceneIndex}_${frame.clipIndex}`).toBe('2_1');
    expect(frame.rowIndex).toBe(7);
  });

  it('falls back to the stored indices and the list position when sceneTitle is missing', () => {
    const bare = { clipIndex: 4, sceneIndex: 0 } as WebnovelTrailerClipDocument;
    const frame = restoreFrameFromClip(bare, 2, 0);
    expect(frame.frameNumber).toBe('5');
    expect(frame.sceneIndex).toBe(0);
    expect(frame.clipIndex).toBe(4);
    expect(frame.shotGroup).toBe(3);
    expect(frame.clipLength).toBe('5');
    expect(frame.status).toBe('idle');
    expect(frame.selectedVariant).toBe('A');
  });

  it('a non-zero stored sceneIndex wins over sceneTitle', () => {
    const frame = restoreFrameFromClip({ ...saved, sceneIndex: 5 }, 0, 1);
    expect(frame.sceneIndex).toBe(5);
    expect(frame.clipIndex).toBe(1);
  });
});

describe('parseSceneCoords', () => {
  it('reads "S-C" as zero-based coordinates', () => {
    expect(parseSceneCoords('3-2')).toEqual({ sceneIndex: 2, clipIndex: 1 });
    expect(parseSceneCoords(' 1-1 ')).toEqual({ sceneIndex: 0, clipIndex: 0 });
  });

  it('returns null for anything that is not "S-C"', () => {
    expect(parseSceneCoords('5')).toBeNull();
    expect(parseSceneCoords(5)).toBeNull();
    expect(parseSceneCoords('Clip 3-2')).toBeNull();
    expect(parseSceneCoords(null)).toBeNull();
    expect(parseSceneCoords(undefined)).toBeNull();
  });
});
