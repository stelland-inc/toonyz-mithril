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

/** Apply one field edit to a clip, recomputing `soraVideoPrompt` unless it is the edited field. */
export function applyClipFieldEdit(
  clip: StoryboardClip,
  field: string,
  value: string
): StoryboardClip {
  const next = { ...clip, [field]: value } as StoryboardClip;
  if (field !== "soraVideoPrompt") next.soraVideoPrompt = buildSoraVideoPrompt(next);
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
  edited: StoryboardClip
): { fields: Record<string, string>; writeFlat: boolean } {
  const fields: Record<string, string> = {
    [field]: (edited as unknown as Record<string, string>)[field] ?? "",
  };
  if (field !== "soraVideoPrompt") fields.soraVideoPrompt = edited.soraVideoPrompt ?? "";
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
