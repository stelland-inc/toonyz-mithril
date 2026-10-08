import { writeBatch } from 'firebase/firestore';
import { db } from '@/lib/firestore';
import { getAvailablePartIndices, getPartScenes, getPartClips } from './storyboard';
import { getImageGenFrames, getImageGenFrameRef } from './imageGen';
import {
  planImageGenPartRepair,
  findUnattributedFrames,
  type RepairFrame,
  type RepairPart,
  type RepairAction,
} from './imageGenRepairMatch';
import type { ImageGenFrameDocument } from './types';

async function loadRepairParts(projectId: string): Promise<RepairPart[]> {
  const partIndices = await getAvailablePartIndices(projectId);
  return Promise.all(
    partIndices.map(async (partIndex) => {
      const scenes = await getPartScenes(projectId, partIndex);
      const clipsPerScene = await Promise.all(
        scenes.map(async (s) => (await getPartClips(projectId, partIndex, s.sceneIndex)).map((c) => ({ ...c, sceneIndex: s.sceneIndex }))),
      );
      return {
        partIndex,
        clips: clipsPerScene.flat().map((c) => ({
          sceneIndex: c.sceneIndex,
          clipIndex: c.clipIndex,
          clipUid: c.clipUid,
          sceneUid: c.sceneUid,
          prompts: [c.imagePrompt, c.imagePromptEnd, c.imagePromptA, c.imagePromptB, c.imagePromptC, c.imagePromptD].filter(
            (p): p is string => !!p,
          ),
          backgroundIds: [c.backgroundId, c.backgroundIdA, c.backgroundIdB, c.backgroundIdC, c.backgroundIdD].filter(
            (b): b is string => !!b,
          ),
          suffixes: [], // unknown -> neutral for label matching
        })),
      };
    }),
  );
}

const toRepairFrame = (f: ImageGenFrameDocument): RepairFrame => ({
  id: f.id,
  sceneIndex: f.sceneIndex,
  clipIndex: f.clipIndex,
  partIndex: f.partIndex,
  frameLabel: f.frameLabel,
  prompt: f.prompt,
  backgroundId: f.backgroundId,
  clipUid: f.clipUid,
  sceneUid: f.sceneUid,
});

async function applyActions(projectId: string, actions: RepairAction[]): Promise<void> {
  if (actions.length === 0) return;
  for (let i = 0; i < actions.length; i += 400) {
    const batch = writeBatch(db);
    for (const a of actions.slice(i, i + 400)) {
      batch.set(
        getImageGenFrameRef(projectId, a.frameId),
        {
          partIndex: a.newPartIndex,
          ...(a.clipUid && { clipUid: a.clipUid }),
          ...(a.sceneUid && { sceneUid: a.sceneUid }),
        },
        { merge: true },
      );
    }
    await batch.commit();
  }
}

/**
 * Repairs Stage 7 frames that were saved with a wrong partIndex (old saves defaulted to 0).
 * Only unambiguous matches are moved (see planImageGenPartRepair). Returns the moved count
 * and the ids of part-0 frames that look like they belong to `selectedPart` but could not be
 * attributed automatically (for the manual "assign to this part" banner).
 */
export async function repairImageGenFramePartIndex(
  projectId: string,
  selectedPart: number,
): Promise<{ moved: number; unattributed: string[] }> {
  const parts = await loadRepairParts(projectId);
  if (parts.length < 2) return { moved: 0, unattributed: [] };
  const frames = (await getImageGenFrames(projectId)).filter((f) => f.imageRef).map(toRepairFrame);
  const actions = planImageGenPartRepair(frames, parts);
  await applyActions(projectId, actions);

  const moved = new Map(actions.map((a) => [a.frameId, a.newPartIndex]));
  const after = frames.map((f) => (moved.has(f.id) ? { ...f, partIndex: moved.get(f.id) } : f));
  return { moved: actions.length, unattributed: findUnattributedFrames(after, parts, selectedPart) };
}

/** Manual repair: assign the given frames to `partIndex`. */
export async function assignImageGenFramesToPart(
  projectId: string,
  frameIds: string[],
  partIndex: number,
): Promise<void> {
  await applyActions(
    projectId,
    frameIds.map((frameId) => ({ frameId, newPartIndex: partIndex, reason: 'collision' as const })),
  );
}
