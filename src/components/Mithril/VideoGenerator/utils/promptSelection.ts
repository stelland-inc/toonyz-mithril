import type { CameraComposition, ImpliedMovement } from "../../ImageToVideo/ImageToScriptWriter/types";

interface ProviderPromptClip {
  videoPrompt?: string;
  soraVideoPrompt?: string;
  veoVideoPrompt?: string;
  customPrompt?: string;
  cameraComposition?: CameraComposition;
}

const CAMERA_MOVEMENT_PHRASES: Record<ImpliedMovement, string> = {
  static: "camera fixed, locked-off",
  "push-in": "camera slow push-in",
  "pull-out": "camera slow pull-out",
  "pan-left": "camera pans left",
  "pan-right": "camera pans right",
  "tilt-up": "camera tilts up",
  "tilt-down": "camera tilts down",
  handheld: "subtle handheld camera movement",
  "whip-pan": "camera whip pan",
  crane: "camera crane movement",
};

export function buildCameraPhraseFromComposition(composition: CameraComposition): string {
  return CAMERA_MOVEMENT_PHRASES[composition.impliedMovement] ?? "";
}

const CAMERA_KEYWORDS = [
  "camera",
  "push-in",
  "pull-out",
  "pan ",
  "tilt",
  "handheld",
  "whip pan",
  "crane",
  "close up",
  "close-up",
  "wide shot",
  "medium shot",
  "dolly",
  "tracking",
];

function appendCameraPhrase(prompt: string, clip: ProviderPromptClip): string {
  if (!clip.cameraComposition) return prompt;

  const lower = prompt.toLowerCase();
  if (CAMERA_KEYWORDS.some((kw) => lower.includes(kw))) return prompt;

  const phrase = buildCameraPhraseFromComposition(clip.cameraComposition);
  if (!phrase) return prompt;

  const base = prompt.trim().replace(/[.,]+$/, "");
  return base ? `${base}, ${phrase}` : phrase;
}

export function getProviderPrompt(
  clip: ProviderPromptClip,
  providerId: string
): string {
  let prompt: string;
  if (providerId === "veo3") {
    prompt = clip.veoVideoPrompt || clip.videoPrompt || "";
  } else if (providerId === "sora") {
    prompt = clip.soraVideoPrompt || clip.videoPrompt || "";
  } else {
    prompt = clip.videoPrompt || "";
  }

  return appendCameraPhrase(prompt, clip);
}

export function getProviderPromptSource(
  clip: ProviderPromptClip,
  providerId: string
): "veoVideoPrompt" | "soraVideoPrompt" | "videoPrompt" {
  if (providerId === "veo3" && clip.veoVideoPrompt) {
    return "veoVideoPrompt";
  }

  if (providerId === "sora" && clip.soraVideoPrompt) {
    return "soraVideoPrompt";
  }

  return "videoPrompt";
}
