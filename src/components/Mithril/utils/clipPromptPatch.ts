import type { Scene } from "../StoryboardGenerator/types";
import type { StoryboardGeneratorState } from "../MithrilContext";

type StoryboardClip = Scene["clips"][number];

/** Join the pieces the video model reads into the combined Sora prompt. */
export function buildSoraVideoPrompt(
  clip: Pick<StoryboardClip, "imagePrompt" | "videoPrompt" | "dialogueEn" | "sfxEn" | "bgmEn">
): string {
  return [clip.imagePrompt, clip.videoPrompt, clip.dialogueEn, clip.sfxEn, clip.bgmEn]
    .filter((part) => part && part.trim() !== "")
    .join("\n");
}

/**
 * Fields the saved final shot (#969) is read from: the start/end frame prompts and the video
 * prompt variants. Editing any of them makes `directionAnalysis.finalShot` stale.
 */
const FINAL_SHOT_SOURCE_FIELDS: ReadonlySet<string> = new Set([
  "imagePrompt",
  "imagePromptEnd",
  "imagePromptA",
  "imagePromptB",
  "imagePromptC",
  "imagePromptD",
  "videoPrompt",
  "videoPromptA",
  "videoPromptB",
  "videoPromptC",
  "videoPromptD",
]);

/** Firestore field path of the final shot inside a clip doc. */
export const FINAL_SHOT_FIELD_PATH = "directionAnalysis.finalShot";

/**
 * True when editing `field` leaves a saved final shot stale. False for a clip with no final
 * shot: writing the nested path there would create a `directionAnalysis` stub, and the app
 * reads a truthy `directionAnalysis` as "analysis done".
 */
export function invalidatesFinalShot(field: string, clip: StoryboardClip | undefined): boolean {
  return FINAL_SHOT_SOURCE_FIELDS.has(field) && !!clip?.directionAnalysis?.finalShot;
}

/** Apply one field edit to a clip, recomputing `soraVideoPrompt` unless it is the edited field. */
export function applyClipFieldEdit(
  clip: StoryboardClip,
  field: string,
  value: string
): StoryboardClip {
  const next = { ...clip, [field]: value } as StoryboardClip;
  if (field !== "soraVideoPrompt") next.soraVideoPrompt = buildSoraVideoPrompt(next);
  if (invalidatesFinalShot(field, clip)) {
    next.directionAnalysis = { ...clip.directionAnalysis!, finalShot: null };
  }
  return next;
}

/**
 * Which Firestore fields one prompt edit writes, and whether the flat legacy
 * path gets them too. The edited field and the recomputed `soraVideoPrompt`
 * go in one write. The flat path is part 0's old layout, so writing it for a
 * later part would clobber part 0's clip (#935).
 */
export function planClipWrites(
  partIndex: number,
  field: string,
  edited: StoryboardClip,
  before?: StoryboardClip
): { fields: Record<string, string | null>; writeFlat: boolean } {
  const fields: Record<string, string | null> = {
    [field]: (edited as unknown as Record<string, string>)[field] ?? "",
  };
  if (field !== "soraVideoPrompt") fields.soraVideoPrompt = edited.soraVideoPrompt ?? "";
  // Same write as the edit, so the prompt and the shot read from it never disagree on disk.
  if (invalidatesFinalShot(field, before)) fields[FINAL_SHOT_FIELD_PATH] = null;
  return { fields, writeFlat: partIndex === 0 };
}

/** Set or clear one `promptSourceKo` entry on a clip. */
export function applySourceKoEdit(
  clip: StoryboardClip,
  field: string,
  value: string | null
): StoryboardClip {
  const nextSourceKo = { ...(clip.promptSourceKo || {}) };
  if (value === null) delete nextSourceKo[field];
  else nextSourceKo[field] = value;
  return { ...clip, promptSourceKo: nextSourceKo };
}

/**
 * Replace one clip inside `parts[partIndex]` (and the `scenes` convenience
 * accessor when that part is active). Returns `prev` unchanged if the
 * position does not exist.
 */
export function patchPartClip(
  prev: StoryboardGeneratorState,
  partIndex: number,
  pos: { scene: number; clip: number },
  update: (clip: StoryboardClip) => StoryboardClip
): StoryboardGeneratorState {
  const part = prev.parts[partIndex];
  const scene = part?.scenes[pos.scene];
  const clip = scene?.clips[pos.clip];
  if (!part || !scene || !clip) return prev;

  const clips = [...scene.clips];
  clips[pos.clip] = update(clip);
  const scenes = [...part.scenes];
  scenes[pos.scene] = { ...scene, clips };

  return {
    ...prev,
    scenes: partIndex === prev.activePartIndex ? scenes : prev.scenes,
    parts: { ...prev.parts, [partIndex]: { ...part, scenes } },
  };
}
