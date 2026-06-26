import type { DirectionAnalysis } from "../../services/firestore/types";

export interface SeedanceBilingualPrompt {
  lang: "en" | "ko";
  prompt: string;
}

/**
 * Assembles the Seedance director prompt from discrete DirectionAnalysis fields.
 * Section order per spec §5.1: Style & Mood → Dynamic Description → Static Description → (Audio for dialogue only)
 * Returns [{lang:'en',prompt},{lang:'ko',prompt}]
 */
export function assembleSeedancePrompt(da: DirectionAnalysis): SeedanceBilingualPrompt[] {
  const enParts: string[] = [
    `Style & Mood: ${da.styleMood}`,
    `Dynamic Description: ${[da.dynamicDescriptionA, da.dynamicDescriptionB, da.dynamicDescriptionC, da.dynamicDescriptionD].filter(Boolean).join(" ")}`,
    `Static Description: ${da.staticDescription}`,
  ];
  if (da.archetypeCategory === "dialogue" && da.audioNotes) {
    enParts.push(`Audio: ${da.audioNotes}`);
  }
  const enPrompt = enParts.join(" ");

  const koPrompt = da.seedancePromptKo || enPrompt;

  return [
    { lang: "en", prompt: enPrompt },
    { lang: "ko", prompt: koPrompt },
  ];
}
