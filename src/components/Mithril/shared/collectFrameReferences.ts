/**
 * Glue between a scene-frame component's state and `buildFrameReferences` (#967).
 *
 * Every scene-image component holds the same pieces (the frame, its siblings, PropDesigner sheets, local
 * uploads, master characters) and differs only in how it finds a frame's background. They resolve that
 * themselves and pass it in; the rest is shared here.
 */

import {
  collectSuccessfulCharacterFrameRefs,
  findReferencedMasterCharacters,
} from '../services/firestore/characterPromptAssembly';
import type { MasterCharacterDocument } from '../services/firestore/types';
import {
  buildFrameReferences,
  type FrameReference,
  type FrameSheetInput,
  type MasterReferenceInput,
  type PriorFrameInput,
  type PriorFramePolicy,
} from './frameReferences';
import type { ClipCharacters } from './referenceSelection';
import { characterBaseKey, missingCharacterSheets } from './sheetMatching';

export interface FrameLike {
  id: string;
  prompt: string;
  imageUrl: string | null;
  frameLabel: string;
  refFrame: string;
  partIndex?: number;
  sceneIndex: number;
  clipIndex: number;
  clipUid?: string;
}

export interface AssetLike {
  id: string;
  name: string;
  imageUrl?: string | null;
}

export interface LocalAssetLike extends AssetLike {
  category: string;
  isRemoved?: boolean;
}

export interface AdaptedClipLike extends ClipCharacters {
  clipUid?: string;
}

export interface AdaptedSceneLike {
  clips?: AdaptedClipLike[];
}

/**
 * The adaptation clip a frame was drawn from, or null.
 *
 * With a `clipUid` the join is by identity across the part's scenes. A uid that matches nothing means the
 * adaptation was regenerated since the storyboard: null, and the prompt text decides (same rule as #964).
 * A frame saved before `clipUid` falls back to its position (storyboard scene N is adapted scene N).
 */
export function findAdaptedClip(
  adaptedScenesByPart: Record<number, AdaptedSceneLike[]>,
  frame: Pick<FrameLike, 'partIndex' | 'sceneIndex' | 'clipIndex' | 'clipUid'>,
): AdaptedClipLike | null {
  const scenes = adaptedScenesByPart[frame.partIndex ?? 0];
  if (!scenes) return null;
  if (frame.clipUid) {
    for (const scene of scenes) {
      const hit = scene?.clips?.find((clip) => clip?.clipUid === frame.clipUid);
      if (hit) return hit;
    }
    return null;
  }
  return scenes[frame.sceneIndex]?.clips?.[frame.clipIndex] ?? null;
}

const masterKey = (master: MasterCharacterDocument) =>
  (characterBaseKey(master.id) ?? characterBaseKey(master.name) ?? master.id).toUpperCase();

export interface CollectFrameReferencesInput {
  frame: FrameLike;
  /** Every frame of the stage, any order; the frame itself is excluded here. */
  frames: FrameLike[];
  localAssets: LocalAssetLike[];
  /** PropDesigner character/item sheets with an image. */
  characterAssets: AssetLike[];
  masters: MasterCharacterDocument[];
  background: { url: string; name: string } | null;
  clip: ClipCharacters | null;
  policy: PriorFramePolicy;
}

export function collectFrameReferences(input: CollectFrameReferencesInput): FrameReference[] {
  const { frame, localAssets } = input;
  const part = frame.partIndex ?? 0;
  const others = input.frames.filter((candidate) => candidate.id !== frame.id);

  const sheets: FrameSheetInput[] = [
    ...localAssets
      .filter((a) => a.category === 'character' && (a.imageUrl || a.isRemoved))
      .map((a) => ({ id: a.id, name: a.name, imageUrl: a.imageUrl ?? '', source: 'local' as const, isRemoved: a.isRemoved })),
    ...input.characterAssets
      .filter((a) => !!a.imageUrl)
      .map((a) => ({ id: a.id, name: a.name, imageUrl: a.imageUrl as string, source: 'propdesigner' as const })),
  ];

  const referenced = findReferencedMasterCharacters(frame.prompt, input.masters);
  const masterRefs: MasterReferenceInput[] = [];
  const priorFrames: PriorFrameInput[] = [];
  for (const master of referenced) {
    const characterKey = masterKey(master);
    const urls = [master.referenceImagePath, ...(master.promptAssemblies ?? []).map((a) => a.referenceImagePath).reverse()]
      .filter((u): u is string => !!u?.trim());
    for (const url of [...new Set(urls)]) masterRefs.push({ url, characterKey, name: master.name });

    const priorUrls = collectSuccessfulCharacterFrameRefs({
      prompt: frame.prompt,
      masters: [master],
      frames: others,
      getPrompt: (candidate) => candidate.prompt,
      getImageUrl: (candidate) => candidate.imageUrl,
    });
    for (const url of priorUrls) {
      const source = others.find((candidate) => candidate.imageUrl === url);
      priorFrames.push({ url, characterKey, partIndex: source?.partIndex ?? 0, frameLabel: source?.frameLabel ?? '' });
    }
  }

  const refName = frame.refFrame?.trim();
  const refSource = refName
    ? others.find((c) => (c.partIndex ?? 0) === part && c.frameLabel === refName) ?? others.find((c) => c.frameLabel === refName)
    : undefined;

  return buildFrameReferences({
    prompt: frame.prompt,
    clip: input.clip,
    sheets,
    background: input.background,
    masterRefs,
    priorFrames,
    refFrame: refSource?.imageUrl ? { url: refSource.imageUrl, label: `Frame ${refSource.frameLabel}` } : null,
    partIndex: part,
    policy: input.policy,
  });
}

export interface MissingSheetsInput {
  prompt: string;
  clip?: ClipCharacters | null;
  characterAssets: AssetLike[];
  localAssets: LocalAssetLike[];
}

/**
 * Character tokens a frame needs, in its prompt or its clip's roster, that no usable sheet covers (FR7).
 * A sheet is usable when it has an image; a local entry the user removed blocks the PropDesigner sheet with
 * the same id, the same rule the builder applies.
 */
export function missingSheetsForFrame(input: MissingSheetsInput): string[] {
  const removed = new Set(input.localAssets.filter((a) => a.category === 'character' && a.isRemoved).map((a) => a.id));
  const sheets = [
    ...input.localAssets.filter((a) => a.category === 'character' && !a.isRemoved && !!a.imageUrl),
    ...input.characterAssets.filter((a) => !!a.imageUrl && !removed.has(a.id)),
  ];
  const roster = [input.clip?.focusCharacter, ...(input.clip?.charactersFeatured ?? [])].filter(
    (id): id is string => !!id && /^C_/i.test(id),
  );
  return missingCharacterSheets([input.prompt, ...roster], sheets);
}
