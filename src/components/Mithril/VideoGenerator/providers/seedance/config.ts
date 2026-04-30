import type { ProviderConstraints, AspectRatio } from "../types";

export const SEEDANCE_CONSTRAINTS: ProviderConstraints = {
  durations: [5, 8, 10],

  aspectRatios: [
    { value: "16:9", label: "Landscape (16:9)" },
    { value: "9:16", label: "Portrait (9:16)" },
  ],

  sizes: {
    "16:9": "1280x720",
    "9:16": "720x1280",
  } as Record<AspectRatio, string>,

  polling: {
    intervalMs: 8000,
    maxAttempts: 150, // 20 minutes max
  },

  supportsImageToVideo: true,
};

export function getSeedanceImageDimensions(aspectRatio: AspectRatio): {
  width: number;
  height: number;
} {
  if (aspectRatio === "16:9") {
    return { width: 1280, height: 720 };
  }
  return { width: 720, height: 1280 };
}
