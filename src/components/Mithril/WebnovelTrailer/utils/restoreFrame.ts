import type { WebnovelTrailerClipDocument } from '../../services/firestore';
import type { WebnovelTrailerFrame } from '../types';
import { stripBgmFromPrompt } from './apiSelector';

/**
 * #598: every save path persisted `sceneIndex: 0`, so restored clips all claimed
 * to be scene 1 — which made the scene-number header and the hookType chip read scene 0
 * for every card. frameNumber ("N-M") still encodes the real coordinates, so
 * recover them on load for documents written before the save paths were fixed.
 */
export function parseSceneCoords(frameNumber: string | number | null | undefined): { sceneIndex: number; clipIndex: number } | null {
  const match = String(frameNumber ?? '').trim().match(/^(\d+)-(\d+)$/);
  if (!match) return null;
  return { sceneIndex: parseInt(match[1], 10) - 1, clipIndex: parseInt(match[2], 10) - 1 };
}

/**
 * Map one saved trailer clip back to the frame the trailer works on (#989: moved verbatim out
 * of the trailer's load path, so the Storyboard tab reads a saved clip exactly as the trailer does).
 * `idx` is the clip's position in the part's sorted list; it seeds `shotGroup` and `clipIndex` fallbacks.
 */
export function restoreFrameFromClip(clip: WebnovelTrailerClipDocument, idx: number, partIndex: number): WebnovelTrailerFrame {
  const frameNumber = clip.sceneTitle?.replace('Clip ', '') || String(clip.clipIndex + 1);
  const coords = parseSceneCoords(frameNumber);
  return {
    id: `frame-${partIndex}-${clip.clipIndex}-restored`,
    rowIndex: clip.clipIndex,
    partIndex,
    frameNumber,
    veoPrompt: stripBgmFromPrompt(clip.videoPrompt || ''),
    referenceFilename: '',
    clipLength: clip.length?.replace(/[^0-9]/g, '') || '5',
    videoApi: clip.videoApi ?? undefined,
    imageData: null,
    endFrameData: null,
    imageUrl: clip.imageUrlA ?? clip.imageUrl ?? null,
    videoUrl: clip.videoRef ?? null,
    jobId: clip.jobId ?? null,
    s3FileName: clip.s3FileName ?? null,
    status: (clip.status as WebnovelTrailerFrame['status']) || 'idle',
    error: clip.error,
    providerId: clip.providerId,
    shotGroup: clip.shotGroup ?? (idx + 1),
    // Stored 0 is ambiguous: it means both "scene 1" and "flattened by an
    // older save". frameNumber wins when it disagrees.
    sceneIndex: clip.sceneIndex || coords?.sceneIndex || 0,
    clipIndex: coords?.clipIndex ?? clip.clipIndex ?? idx,
    selectedVariant: clip.selectedVariant ?? 'A',
    imageUrlA: clip.imageUrlA ?? clip.imageUrl ?? null,
    imageUrlB: clip.imageUrlB ?? null,
    imageUrlC: clip.imageUrlC ?? null,
    imageUrlD: clip.imageUrlD ?? null,
    videoUrlA: clip.videoRefA ?? null,
    videoUrlB: clip.videoRefB ?? null,
    videoUrlC: clip.videoRefC ?? null,
    videoUrlD: clip.videoRefD ?? null,
    jobIdA: clip.jobIdA ?? null,
    jobIdB: clip.jobIdB ?? null,
    jobIdC: clip.jobIdC ?? null,
    jobIdD: clip.jobIdD ?? null,
    statusA: (clip.statusA as WebnovelTrailerFrame['statusA']) ?? undefined,
    statusB: (clip.statusB as WebnovelTrailerFrame['statusB']) ?? undefined,
    statusC: (clip.statusC as WebnovelTrailerFrame['statusC']) ?? undefined,
    statusD: (clip.statusD as WebnovelTrailerFrame['statusD']) ?? undefined,
    s3FileNameA: clip.s3FileNameA ?? null,
    s3FileNameB: clip.s3FileNameB ?? null,
    s3FileNameC: clip.s3FileNameC ?? null,
    s3FileNameD: clip.s3FileNameD ?? null,
    extraReferenceUrls: clip.extraReferenceUrls ?? undefined,
    videoHistoryA: clip.videoHistoryA ?? undefined,
    videoHistoryB: clip.videoHistoryB ?? undefined,
    videoHistoryC: clip.videoHistoryC ?? undefined,
    videoHistoryD: clip.videoHistoryD ?? undefined,
    dialogueAudioHashA: clip.dialogueAudioHashA ?? null,
    dialogueAudioHashB: clip.dialogueAudioHashB ?? null,
    dialogueAudioHashC: clip.dialogueAudioHashC ?? null,
    dialogueAudioHashD: clip.dialogueAudioHashD ?? null,
    dialogueAudioS3KeyA: clip.dialogueAudioS3KeyA ?? null,
    dialogueAudioS3KeyB: clip.dialogueAudioS3KeyB ?? null,
    dialogueAudioS3KeyC: clip.dialogueAudioS3KeyC ?? null,
    dialogueAudioS3KeyD: clip.dialogueAudioS3KeyD ?? null,
    silentS3FileNameA: clip.silentS3FileNameA ?? null,
    silentS3FileNameB: clip.silentS3FileNameB ?? null,
    silentS3FileNameC: clip.silentS3FileNameC ?? null,
    silentS3FileNameD: clip.silentS3FileNameD ?? null,
    dialogueDelivery: clip.dialogueDelivery ?? null,
    lipsyncA: clip.lipsyncA ?? null,
    lipsyncB: clip.lipsyncB ?? null,
    lipsyncC: clip.lipsyncC ?? null,
    lipsyncD: clip.lipsyncD ?? null,
    imagePromptA: clip.imagePromptA ?? undefined,
    imagePromptB: clip.imagePromptB ?? undefined,
    imagePromptC: clip.imagePromptC ?? undefined,
    imagePromptD: clip.imagePromptD ?? undefined,
    videoPromptA: clip.videoPromptA ?? undefined,
    videoPromptB: clip.videoPromptB ?? undefined,
    videoPromptC: clip.videoPromptC ?? undefined,
    videoPromptD: clip.videoPromptD ?? undefined,
    videoPromptOriginA: clip.videoPromptOriginA ?? undefined,
    videoPromptOriginB: clip.videoPromptOriginB ?? undefined,
    videoPromptOriginC: clip.videoPromptOriginC ?? undefined,
    videoPromptOriginD: clip.videoPromptOriginD ?? undefined,
    backgroundIdA: clip.backgroundIdA ?? undefined,
    backgroundIdB: clip.backgroundIdB ?? undefined,
    backgroundIdC: clip.backgroundIdC ?? undefined,
    backgroundIdD: clip.backgroundIdD ?? undefined,
    attentionDevice: clip.attentionDevice ?? undefined,
    attentionAction: clip.attentionAction ?? undefined,
    attentionExpression: clip.attentionExpression ?? undefined,
    attentionMood: clip.attentionMood ?? undefined,
    soraPrompt: clip.soraPrompt ?? undefined,
    veoPromptOverride: clip.veoPromptOverride ?? undefined,
    pixaiPrompt: clip.pixaiPrompt ?? undefined,
  };
}
