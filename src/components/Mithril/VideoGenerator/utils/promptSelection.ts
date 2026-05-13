interface ProviderPromptClip {
  videoPrompt?: string;
  soraVideoPrompt?: string;
  veoVideoPrompt?: string;
  customPrompt?: string;
}

export function getProviderPrompt(
  clip: ProviderPromptClip,
  providerId: string
): string {
  if (providerId === "veo3") {
    return clip.veoVideoPrompt || clip.videoPrompt || "";
  }

  if (providerId === "sora") {
    return clip.soraVideoPrompt || clip.videoPrompt || "";
  }

  return clip.videoPrompt || "";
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
