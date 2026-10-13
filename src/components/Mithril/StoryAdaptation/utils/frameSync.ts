/**
 * #934 — find the Image Gen frame a Storyboard-tab `imagePromptX` edit maps to.
 * Frames are created from the context's positional scene/clip indices
 * (`loadFramesFromStoryboard`), not Firestore doc indices.
 */
export interface SyncableFrame {
  id: string;
  sceneIndex: number;
  clipIndex: number;
  partIndex?: number;
  frameLabel?: string;
  imageRef?: string | null;
  editedImageRef?: string | null;
  inpaintImageRef?: string | null;
}

export type ImagePromptVariant = 'A' | 'B' | 'C' | 'D';

export function imagePromptVariant(field: string): ImagePromptVariant | null {
  const m = /^imagePrompt([ABCD])$/.exec(field);
  return m ? (m[1] as ImagePromptVariant) : null;
}

/** Whether any of imagePromptA–D has text, i.e. Image Gen will create at least one frame for the clip. */
export function hasImageVariants(clip: {
  imagePromptA?: string | null;
  imagePromptB?: string | null;
  imagePromptC?: string | null;
  imagePromptD?: string | null;
}): boolean {
  return [clip.imagePromptA, clip.imagePromptB, clip.imagePromptC, clip.imagePromptD].some((p) => !!p?.trim());
}

export function frameHasImage(frame: SyncableFrame): boolean {
  return !!(frame.imageRef || frame.editedImageRef || frame.inpaintImageRef);
}

/**
 * Append `task` to `queue`: it runs after every earlier task, and only if `saved`
 * resolves true. Order follows call order even when later `saved` promises settle
 * first. Never rejects, so one failed task cannot stall the queue.
 */
export function enqueueAfterSave(
  queue: Promise<void>,
  saved: Promise<boolean>,
  task: () => Promise<void>
): Promise<void> {
  return queue.then(async () => {
    if (!(await saved)) return;
    await task().catch(() => {});
  });
}

export function findFrameForPrompt<F extends SyncableFrame>(
  frames: readonly F[],
  partIndex: number,
  pos: { scene: number; clip: number },
  variant: ImagePromptVariant
): { frame: F; hasImage: boolean } | null {
  const frame = frames.find(
    (f) =>
      (f.partIndex ?? 0) === partIndex &&
      f.sceneIndex === pos.scene &&
      f.clipIndex === pos.clip &&
      (f.frameLabel ?? '').endsWith(variant)
  );
  return frame ? { frame, hasImage: frameHasImage(frame) } : null;
}
