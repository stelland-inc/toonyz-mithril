/**
 * Pure async loader functions for each Mithril pipeline stage.
 * No React, no useState — only Firestore reads.
 * Called by loadFromFirestore() in MithrilContext via Promise.all.
 */

import type { CharacterSheetResultMetadata } from "../CharacterSheetGenerator/types";
import type { BgSheetResultMetadata } from "../BgSheetGenerator/types";
import type { PropDesignerResultMetadata } from "../PropDesigner/types";
import type { StoryAdaptationDocument } from "../services/firestore/types";
import {
  getCharacterSheetSettings,
  getCharacters,
  getBgSheetSettings,
  getBackgrounds,
  getPropDesignerSettings,
  getProps,
  getDetectedIds,
  getImageGenMeta,
  getImageGenFrames,
  getImageSplitterMeta,
  getMangaPages,
  getMangaPanels,
  getStoryboardMeta,
  getAvailablePartIndices,
  loadStoryboardPart,
} from "../services/firestore";
import {
  getStoryAdaptation,
  getStoryAdaptations,
} from "../services/firestore/storyAdaptation";
import type { StoryboardDocument } from "../services/firestore/types";
import { normalizeClip } from "../utils/normalizeClip";
import type { StoryboardPartData } from "./types";

// ============================================================
// Character Sheet (Stage 3)
// ============================================================

export async function loadCharacterSheet(
  projectId: string
): Promise<CharacterSheetResultMetadata | null> {
  const charSettings = await getCharacterSheetSettings(projectId);
  const characters = await getCharacters(projectId);
  if (!charSettings && characters.length === 0) return null;

  const result: CharacterSheetResultMetadata = {
    styleKeyword: charSettings?.styleKeyword || "",
    characterBasePrompt: charSettings?.characterBasePrompt || "",
    genre: charSettings?.genre || "fantasy",
    styleSlots:
      charSettings?.styleSlots?.map((slot) => ({
        id: slot.id,
        name: slot.name,
        imageBase64: "",
        imageUrl: slot.imageRef,
      })) || [],
    activeStyleIndex: charSettings?.activeStyleIndex ?? null,
    characters: characters.map((char) => ({
      id: char.id,
      name: char.name,
      role: char.role || "unknown",
      isProtagonist: char.isProtagonist || false,
      age: char.age || "",
      gender: char.gender || "",
      traits: char.traits || "",
      appearance: char.appearance,
      clothing: char.clothing,
      personality: char.personality,
      backgroundStory: char.backgroundStory,
      profileImageId: char.profileImageRef || "",
      profileImagePrompt: char.profileImagePrompt || "",
      masterSheetImageId: char.masterSheetImageRef || char.imageRef || "",
      masterSheetImagePrompt: char.masterSheetImagePrompt || char.imagePrompt || "",
      imageId: char.imageRef,
      imagePrompt: char.imagePrompt,
      referenceImages: char.referenceImageRefs || [],
      templateImages: char.templateImages || [],
      masterCharacterId: char.masterCharacterId,
      identitySheetSource: char.identitySheetSource,
    })),
  };
  return result;
}

// ============================================================
// Background Sheet (Stage 6)
// ============================================================

export async function loadBgSheet(
  projectId: string
): Promise<BgSheetResultMetadata | null> {
  const bgSettings = await getBgSheetSettings(projectId);
  const backgrounds = await getBackgrounds(projectId);
  if (!bgSettings && backgrounds.length === 0) return null;

  const result: BgSheetResultMetadata = {
    styleKeyword: bgSettings?.styleKeyword || "",
    backgroundBasePrompt: bgSettings?.backgroundBasePrompt || "",
    backgrounds: backgrounds.map((bg) => ({
      id: bg.id,
      name: bg.name,
      description: bg.description,
      partIndex: bg.partIndex,
      locationNumber: bg.locationNumber,
      referenceImageUrl: bg.referenceImageRef,
      referenceAnalysis: bg.referenceAnalysis,
      plannedPrompts: bg.plannedPrompts,
      pushedToAssets: bg.pushedToAssets,
      pushedAngles: bg.pushedAngles,
      images: bg.angles.map((angle) => ({
        angle: angle.angle,
        prompt: angle.prompt,
        imageId: angle.imageRef,
      })),
    })),
  };
  return result;
}

// ============================================================
// Story Adaptation (Stage 4a)
// ============================================================

export async function loadStoryAdaptation(
  projectId: string
): Promise<{ parts: Record<number, StoryAdaptationDocument>; activePartIndex: number } | null> {
  // Two-level fallback: multi-part first, then single doc
  const adaptationParts = await getStoryAdaptations(projectId);
  const adaptationPartIndices = Object.keys(adaptationParts)
    .map(Number)
    .sort((a, b) => a - b);

  if (adaptationPartIndices.length > 0) {
    const activePartIndex = adaptationPartIndices[0];
    return { parts: adaptationParts, activePartIndex };
  }

  // Single-doc fallback
  const adaptationData = await getStoryAdaptation(projectId);
  if (adaptationData) {
    const partIndex = adaptationData.partIndex ?? 0;
    const normalized = { ...adaptationData, partIndex };
    return { parts: { [partIndex]: normalized }, activePartIndex: partIndex };
  }

  return null;
}

// ============================================================
// Prop Designer (Stage 5)
// ============================================================

export async function loadPropDesigner(
  projectId: string
): Promise<PropDesignerResultMetadata | null> {
  const propSettings = await getPropDesignerSettings(projectId);
  const props = await getProps(projectId);
  const detectedIds = await getDetectedIds(projectId);

  if (!propSettings && props.length === 0) return null;

  const propEntries = props.map((prop) => ({
    id: prop.id,
    name: prop.name,
    category: prop.category,
    description: prop.description,
    descriptionKo: prop.descriptionKo,
    csvDescription: prop.csvDescription,
    appearingClips: prop.appearingClips,
    contextPrompts: prop.contextPrompts,
    designSheetPrompt: prop.designSheetPrompt,
    designSheetImageRef: prop.designSheetImageRef,
    referenceImageRef: prop.referenceImageRef,
    referenceImageRefs: prop.referenceImageRefs,
    age: prop.age,
    gender: prop.gender,
    hairColor: prop.hairColor,
    hairStyle: prop.hairStyle,
    eyeColor: prop.eyeColor,
    dominantOutfitColor: prop.dominantOutfitColor,
    expression: prop.expression,
    personality: prop.personality,
    role: prop.role,
    isVariant: prop.isVariant,
    variantDetails: prop.variantDetails,
    variantVisuals: prop.variantVisuals,
    pushedToAssets: prop.pushedToAssets,
    masterCharacterId: prop.masterCharacterId,
    identitySheetSource: prop.identitySheetSource,
    descriptionBeforeMaster: prop.descriptionBeforeMaster,
  }));

  const reconstructedSessions: PropDesignerResultMetadata["sessions"] = [];
  const characterProps = propEntries.filter((p) => p.category === "character");
  const objectProps = propEntries.filter((p) => p.category === "object");

  if (characterProps.length > 0) {
    reconstructedSessions.push({
      id: `restored-character-${projectId}`,
      name: "Character Sheet #1",
      type: "character",
      timestamp: Date.now(),
      props: characterProps,
    });
  }
  if (objectProps.length > 0) {
    reconstructedSessions.push({
      id: `restored-object-${projectId}`,
      name: "Object Sheet #1",
      type: "object",
      timestamp: Date.now(),
      props: objectProps,
    });
  }

  return {
    settings: {
      styleKeyword: propSettings?.styleKeyword || "",
      propBasePrompt: propSettings?.propBasePrompt || "",
      genre: propSettings?.genre || "Modern",
    },
    props: propEntries,
    detectedIds: detectedIds.map((d) => ({
      id: d.id,
      category: d.category,
      clipIds: d.clipIds,
      contexts: d.contexts,
      occurrences: d.occurrences,
    })),
    sessions: reconstructedSessions,
  };
}

// ============================================================
// Image Generation (Stage 7)
// ============================================================

export async function loadImageGen(
  projectId: string
): Promise<{
  settings: { stylePrompt: string; aspectRatio: string };
  frames: Array<{
    id: string;
    sceneIndex: number;
    clipIndex: number;
    frameLabel: string;
    frameNumber: string;
    shotGroup: number;
    prompt: string;
    backgroundId: string;
    refFrame: string;
    imageRef: string;
    status: string;
    remixPrompt: string;
    remixImageRef: string | null;
    editedImageRef: string | null;
  }>;
  createdAt: number;
} | null> {
  const imageGenMeta = await getImageGenMeta(projectId);
  const imageGenFrames = await getImageGenFrames(projectId);

  if (!imageGenMeta && imageGenFrames.length === 0) return null;

  return {
    settings: {
      stylePrompt: imageGenMeta?.stylePrompt || "",
      aspectRatio: imageGenMeta?.aspectRatio || "16:9",
    },
    frames: imageGenFrames.map((frame) => ({
      id: frame.id,
      sceneIndex: frame.sceneIndex,
      clipIndex: frame.clipIndex,
      frameLabel: frame.frameLabel,
      frameNumber: frame.frameNumber,
      shotGroup: frame.shotGroup,
      prompt: frame.prompt,
      backgroundId: frame.backgroundId,
      refFrame: frame.refFrame,
      imageRef: frame.imageRef,
      status: frame.status,
      remixPrompt: frame.remixPrompt,
      remixImageRef: frame.remixImageRef,
      editedImageRef: frame.editedImageRef,
    })),
    createdAt: imageGenMeta?.generatedAt?.toMillis() || Date.now(),
  };
}

// ============================================================
// Image Splitter (Image-to-Video Stage 1)
// ============================================================

export async function loadImageSplitter(
  projectId: string
): Promise<{ pages: Array<{
  id: string;
  pageIndex: number;
  previewUrl: string;
  fileName: string;
  panels: Array<{ id: string; box_2d: unknown; label: string; imageUrl: string }>;
  status: string;
  readingDirection: string;
}> } | null> {
  const imageSplitterMeta = await getImageSplitterMeta(projectId);
  if (!imageSplitterMeta) return null;

  const firestorePages = await getMangaPages(projectId);
  const loadedPages = [];

  for (const page of firestorePages) {
    const firestorePanels = await getMangaPanels(projectId, page.pageIndex);
    const panels = firestorePanels.map((p) => ({
      id: p.id,
      box_2d: p.box_2d,
      label: p.label,
      imageUrl: p.imageRef || "",
    }));

    loadedPages.push({
      id: page.originalPageId || page.id,
      pageIndex: page.pageIndex,
      previewUrl: page.imageRef,
      fileName: page.fileName,
      panels,
      status: page.status,
      readingDirection: page.readingDirection,
    });
  }

  if (loadedPages.length === 0) return null;
  return { pages: loadedPages };
}

// ============================================================
// Storyboard (Stage 4/5)
// ============================================================

export type StoryboardLoaderResult = {
  parts: Record<number, StoryboardPartData>;
  firstPartIdx: number | null;
  storyboardMeta: StoryboardDocument | null;
};

export async function loadStoryboard(
  projectId: string
): Promise<StoryboardLoaderResult | null> {
  const storyboardMeta = await getStoryboardMeta(projectId);
  const availablePartIndices = await getAvailablePartIndices(projectId);

  if (availablePartIndices.length === 0 && !storyboardMeta) return null;

  if (availablePartIndices.length > 0) {
    const loadedParts: Record<number, StoryboardPartData> = {};
    for (const partIdx of availablePartIndices) {
      const partData = await loadStoryboardPart(projectId, partIdx);
      if (partData.scenes.length > 0) {
        loadedParts[partIdx] = {
          scenes: partData.scenes.map((scene, si) => ({
            sceneTitle: scene.sceneTitle,
            // #807: the scene writers are setDoc without merge, so a loaded scene that
            // drops its uid clears the field on the next style edit.
            sceneUid: scene.sceneUid,
            clips: (partData.clips[si] || []).map((clip) => normalizeClip(clip)),
          })),
          voicePrompts: partData.voicePrompts.map((vp) => ({
            promptKo: vp.promptKo,
            promptEn: vp.promptEn,
          })),
          characterIdSummary:
            partData.meta?.characterIdSummary ||
            storyboardMeta?.characterIdSummary ||
            [],
          genre:
            partData.meta?.genre || storyboardMeta?.genre || undefined,
        };
      }
    }

    const firstPartIdx =
      availablePartIndices.length > 0 ? availablePartIndices[0] : null;
    return { parts: loadedParts, firstPartIdx, storyboardMeta };
  }

  // No per-part data — return meta so the coordinator can handle flat-path + active job restoration
  return { parts: {}, firstPartIdx: null, storyboardMeta };
}
