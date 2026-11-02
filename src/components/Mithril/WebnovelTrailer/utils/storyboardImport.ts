import type { ClipDocument, SceneDocument } from '../../services/firestore/types';
import type { WebnovelTrailerFrame } from '../types';
import { detectApiForPrompt, stripBgmFromPrompt } from './apiSelector';

/**
 * Attach each frame's directionAnalysis from ITS OWN part's storyboard clips.
 * Scene/clip indices restart at 0 in every part, so the match must be made inside one
 * part's clips — the legacy global `scenes/scene_N/clips` path only holds the last
 * generated part and would hand part N's analysis to every other part.
 */
export function attachDirectionAnalysis(
  frames: WebnovelTrailerFrame[],
  scenes: SceneDocument[],
  clipsByScenePosition: ClipDocument[][],
): void {
  const byCoords = new Map<string, ClipDocument>();
  scenes.forEach((scene, i) => {
    (clipsByScenePosition[i] ?? []).forEach((clip) => {
      byCoords.set(`${scene.sceneIndex}_${clip.clipIndex}`, clip);
    });
  });
  frames.forEach((frame) => {
    const da = byCoords.get(`${frame.sceneIndex}_${frame.clipIndex}`)?.directionAnalysis;
    if (da) frame.directionAnalysis = da;
  });
}

/**
 * Build WebnovelTrailerFrame[] directly from persisted Storyboard scenes/clips,
 * mirroring the field mapping applyMapping() produces for CSV rows.
 * Lets a trailer part be started without an external CSV import.
 */
export function buildFramesFromStoryboardClips(
  scenes: SceneDocument[],
  clipsByScene: Map<number, ClipDocument[]>,
  partIndex: number,
): WebnovelTrailerFrame[] {
  const now = Date.now();
  const frames: WebnovelTrailerFrame[] = [];
  let shotGroup = 1;
  let rowIndex = 0;

  const orderedScenes = [...scenes].sort((a, b) => a.sceneIndex - b.sceneIndex);

  for (const scene of orderedScenes) {
    const clips = [...(clipsByScene.get(scene.sceneIndex) ?? [])].sort((a, b) => a.clipIndex - b.clipIndex);

    for (const clip of clips) {
      const imagePromptA = clip.imagePromptA || clip.imagePrompt || '';
      const imagePromptB = clip.imagePromptB || '';
      const imagePromptC = clip.imagePromptC || '';
      const imagePromptD = clip.imagePromptD || '';
      const videoPromptA = stripBgmFromPrompt(clip.videoPromptA || clip.videoPrompt || '');
      const videoPromptB = stripBgmFromPrompt(clip.videoPromptB || '');
      const videoPromptC = stripBgmFromPrompt(clip.videoPromptC || '');
      const videoPromptD = stripBgmFromPrompt(clip.videoPromptD || '');

      if (!videoPromptA && !videoPromptB && !videoPromptC && !videoPromptD && !imagePromptA && !imagePromptB && !imagePromptC && !imagePromptD) {
        continue;
      }

      const dialogue = clip.dialogueEn || clip.dialogue || undefined;
      const sfx = clip.sfxEn || clip.sfx || undefined;
      const clipLength = clip.length?.replace(/[^0-9.]/g, '') || '5';
      const videoApi = detectApiForPrompt(videoPromptA || imagePromptA);
      const frameNumber = `${scene.sceneIndex + 1}-${clip.clipIndex + 1}`;

      const frame: WebnovelTrailerFrame = {
        id:                `frame-${partIndex}-${rowIndex}-${now}`,
        rowIndex,
        partIndex,
        frameNumber,
        veoPrompt:         videoPromptA || imagePromptA || '',
        referenceFilename: '',
        dialogue,
        sfx,
        clipLength,
        videoApi,
        imageData:         null,
        endFrameData:      null,
        imageUrl:          clip.imageRef || null,
        videoUrl:          null,
        jobId:             null,
        s3FileName:        null,
        status:            'idle',
        shotGroup,
        sceneIndex:        scene.sceneIndex,
        clipIndex:         clip.clipIndex,
        selectedVariant:   'A',
        imageUrlA:         clip.imageRef || null,
        imageUrlB:         null,
        imageUrlC:         null,
        imageUrlD:         null,
        imagePromptA:      imagePromptA || undefined,
        imagePromptB:      imagePromptB || undefined,
        imagePromptC:      imagePromptC || undefined,
        imagePromptD:      imagePromptD || undefined,
        backgroundIdA:     clip.backgroundIdA || clip.backgroundId || undefined,
        backgroundIdB:     clip.backgroundIdB || undefined,
        backgroundIdC:     clip.backgroundIdC || undefined,
        backgroundIdD:     clip.backgroundIdD || undefined,
        attentionDevice:   clip.attentionDevice || undefined,
        attentionAction:   clip.attentionAction || undefined,
        attentionExpression: clip.attentionExpression || undefined,
        attentionMood:     clip.attentionMood || undefined,
        soraPrompt:        clip.soraVideoPrompt || undefined,
        veoPromptOverride: clip.veoVideoPrompt || undefined,
        pixaiPrompt:       clip.pixAiPrompt || undefined,
        story:             clip.story || undefined,
        dialogueKo:        clip.dialogue || undefined,
        narrationKo:       clip.narration || undefined,
        narrationEn:       clip.narrationEn || undefined,
        sfxKo:             clip.sfx || undefined,
        bgmKo:             clip.bgm || undefined,
        bgmEn:             clip.bgmEn || undefined,
        // videoPromptA-D stay unset: they are DA's output, and a copy here would outrank later DA runs (#959).
        directionAnalysis: clip.directionAnalysis,
      };

      frames.push(frame);
      shotGroup++;
      rowIndex++;
    }
  }

  return frames;
}
