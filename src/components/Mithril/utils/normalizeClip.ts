import type { Scene } from "../StoryboardGenerator/types/index";

/**
 * Loose input type covering all clip shapes from Firestore (per-part, flat-path,
 * subscription updates, and startStoryboardGeneration Firestore reads).
 * All fields optional except `story` so the function handles every site.
 */
export interface RawClip {
  clipUid?: string;
  sceneUid?: string;
  provider?: string;
  providerModelVersion?: string;
  generationParams?: import("../services/firestore/types").ClipGenerationParams;
  story: string;
  attentionDevice?: string;
  attentionAction?: string;
  attentionExpression?: string;
  attentionMood?: string;
  imagePromptA?: string;
  imagePromptB?: string;
  imagePromptC?: string;
  imagePromptD?: string;
  imagePrompt?: string;
  imagePromptEnd?: string;
  videoPrompt?: string;
  videoPromptA?: string;
  videoPromptB?: string;
  videoPromptC?: string;
  videoPromptD?: string;
  soraVideoPrompt?: string;
  veoVideoPrompt?: string;
  pixAiPrompt?: string;
  backgroundPrompt?: string;
  backgroundId?: string;
  backgroundIdA?: string;
  backgroundIdB?: string;
  backgroundIdC?: string;
  backgroundIdD?: string;
  characterInfo?: string;
  dialogue?: string;
  dialogueEn?: string;
  speaker?: string;
  glossaryIdLeaks?: import("../services/firestore/types").StoryboardGlossaryIdLeaks;
  narration?: string;
  narrationEn?: string;
  sfx?: string;
  sfxEn?: string;
  bgm?: string;
  bgmEn?: string;
  length?: string;
  accumulatedTime?: string;
  imageRef?: string;
  trailerScriptKo?: string;
  trailerScriptEn?: string;
  directionAnalysis?: import("../services/firestore/types").DirectionAnalysis;
  promptSourceKo?: Record<string, string>;
  patternBeat?: string | null;
  patternBeatIndex?: number | null;
  directionRuleIds?: string[] | null;
}

/**
 * Normalize a raw clip from any Firestore source into a typed `Continuity` value.
 * Uses `|| ""` for optional string fields — covers per-part, flat-path, subscription,
 * and startStoryboardGeneration paths. Required fields in Continuity get coerced to
 * strings to satisfy the type. `imageRef` uses `|| ""` to match the majority
 * of call sites (flat-path loader uses `clip.imageRef` directly but "" is safe there too).
 */
export function normalizeClip(clip: RawClip): Scene["clips"][number] {
  return {
    // #807: pass the stage-05 identities straight through — `undefined` when the clip
    // predates them, which the save path then omits rather than writing as null.
    clipUid: clip.clipUid,
    sceneUid: clip.sceneUid,
    // #809: same pass-through for generation provenance, so a re-save keeps the producer
    // identity the handler stamped instead of blanking it.
    provider: clip.provider,
    providerModelVersion: clip.providerModelVersion,
    generationParams: clip.generationParams,
    story: clip.story,
    attentionDevice: clip.attentionDevice || "",
    attentionAction: clip.attentionAction || "",
    attentionExpression: clip.attentionExpression || "",
    attentionMood: clip.attentionMood || "",
    imagePromptA: clip.imagePromptA || "",
    imagePromptB: clip.imagePromptB || "",
    imagePromptC: clip.imagePromptC || "",
    imagePromptD: clip.imagePromptD || "",
    imagePrompt: clip.imagePrompt || "",
    imagePromptEnd: clip.imagePromptEnd,
    videoPrompt: clip.videoPrompt || "",
    videoPromptA: clip.videoPromptA || "",
    videoPromptB: clip.videoPromptB || "",
    videoPromptC: clip.videoPromptC || "",
    videoPromptD: clip.videoPromptD || "",
    soraVideoPrompt: clip.soraVideoPrompt || "",
    veoVideoPrompt: clip.veoVideoPrompt || "",
    pixAiPrompt: clip.pixAiPrompt || "",
    backgroundPrompt: clip.backgroundPrompt || "",
    backgroundId: clip.backgroundId || "",
    backgroundIdA: clip.backgroundIdA || "",
    backgroundIdB: clip.backgroundIdB || "",
    backgroundIdC: clip.backgroundIdC || "",
    backgroundIdD: clip.backgroundIdD || "",
    characterInfo: clip.characterInfo,
    dialogue: clip.dialogue || "",
    dialogueEn: clip.dialogueEn || "",
    // #938: pass-through like the provenance above — `undefined` on older clips, which
    // the save path omits instead of writing an empty speaker.
    speaker: clip.speaker || undefined,
    glossaryIdLeaks: clip.glossaryIdLeaks || undefined,
    narration: clip.narration || "",
    narrationEn: clip.narrationEn || "",
    sfx: clip.sfx || "",
    sfxEn: clip.sfxEn || "",
    bgm: clip.bgm || "",
    bgmEn: clip.bgmEn || "",
    length: clip.length || "",
    accumulatedTime: clip.accumulatedTime || "",
    imageRef: clip.imageRef || "",
    trailerScriptKo: clip.trailerScriptKo || "",
    trailerScriptEn: clip.trailerScriptEn || "",
    directionAnalysis: clip.directionAnalysis || undefined,
    promptSourceKo: clip.promptSourceKo || undefined,
    patternBeat: clip.patternBeat || undefined,
    patternBeatIndex: clip.patternBeatIndex ?? undefined,
    directionRuleIds: clip.directionRuleIds || undefined,
  };
}
