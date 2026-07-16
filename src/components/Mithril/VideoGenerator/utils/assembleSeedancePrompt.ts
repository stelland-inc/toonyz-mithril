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

/**
 * Assembles the Seedance prompt for a single camera/attention variant (A/B/C/D)
 * from DirectionAnalysis. Each variant uses its own dynamicDescription
 * (A=device, B=action, C=expression, D=mood) over the shared style/static
 * context, so the four per-frame video slots each get a distinct, motion-rich
 * prompt authored by DirectionAnalysis. Falls back to the merged dynamic
 * description when that variant's field is empty.
 */
export function assembleSeedanceVariantPrompt(
  da: DirectionAnalysis,
  variant: "A" | "B" | "C" | "D"
): string {
  const dynamicByVariant: Record<"A" | "B" | "C" | "D", string | undefined> = {
    A: da.dynamicDescriptionA,
    B: da.dynamicDescriptionB,
    C: da.dynamicDescriptionC,
    D: da.dynamicDescriptionD,
  };
  const dynamic =
    dynamicByVariant[variant]?.trim() ||
    [da.dynamicDescriptionA, da.dynamicDescriptionB, da.dynamicDescriptionC, da.dynamicDescriptionD]
      .filter(Boolean)
      .join(" ");
  const parts: string[] = [
    `Style & Mood: ${da.styleMood}`,
    `Dynamic Description: ${dynamic}`,
    `Static Description: ${da.staticDescription}`,
  ];
  if (da.archetypeCategory === "dialogue" && da.audioNotes) {
    parts.push(`Audio: ${da.audioNotes}`);
  }
  return parts.join(" ");
}
