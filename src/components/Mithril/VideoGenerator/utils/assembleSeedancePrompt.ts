import type { DirectionAnalysis } from "../../services/firestore/types";

export interface SeedanceBilingualPrompt {
  lang: "en" | "ko";
  prompt: string;
}

/**
 * Assembles the Seedance director prompt from discrete DirectionAnalysis fields.
 * When narrativeAction is present (#633), it leads: Action → Camera → Setting → Style & Mood → (Audio for dialogue only).
 * Legacy clips without narrativeAction keep the original order: Style & Mood → Dynamic Description → Static Description → (Audio).
 * Returns [{lang:'en',prompt},{lang:'ko',prompt}]
 */
export function assembleSeedancePrompt(da: DirectionAnalysis): SeedanceBilingualPrompt[] {
  const dynamic = [da.dynamicDescriptionA, da.dynamicDescriptionB, da.dynamicDescriptionC, da.dynamicDescriptionD]
    .filter(Boolean)
    .join(" ");
  const enParts: string[] = da.narrativeAction
    ? [
        `Action: ${da.narrativeAction}`,
        `Camera: ${dynamic}`,
        `Setting: ${da.staticDescription}`,
        `Style & Mood: ${da.styleMood}`,
      ]
    : [
        `Style & Mood: ${da.styleMood}`,
        `Dynamic Description: ${dynamic}`,
        `Static Description: ${da.staticDescription}`,
      ];
  if (da.archetypeCategory === "dialogue" && da.audioNotes) {
    enParts.push(`Audio: ${da.audioNotes}`);
  }
  const enPrompt = enParts.join(" ");

  // KO slot mirrors EN. The model no longer emits a separate KO rewrite
  // (seedance_prompt_ko removed — it was generated + stored but never submitted;
  // only the EN prompt at index [0] reaches the video provider).
  return [
    { lang: "en", prompt: enPrompt },
    { lang: "ko", prompt: enPrompt },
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
  const parts: string[] = da.narrativeAction
    ? [
        `Action: ${da.narrativeAction}`,
        `Camera: ${dynamic}`,
        `Setting: ${da.staticDescription}`,
        `Style & Mood: ${da.styleMood}`,
      ]
    : [
        `Style & Mood: ${da.styleMood}`,
        `Dynamic Description: ${dynamic}`,
        `Static Description: ${da.staticDescription}`,
      ];
  if (da.archetypeCategory === "dialogue" && da.audioNotes) {
    parts.push(`Audio: ${da.audioNotes}`);
  }
  return parts.join(" ");
}
