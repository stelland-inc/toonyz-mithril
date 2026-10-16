import type { DirectionAnalysis, DirectionBeat } from "../../services/firestore/types";

export interface SeedanceBilingualPrompt {
  lang: "en" | "ko";
  prompt: string;
}

/** Mirrors `ALWAYS_AVOID` in `app/core/direction_beats.py`: the fallback when a doc carries no avoid list. */
const ALWAYS_AVOID = ["cuts", "camera shake", "flickering light"];

const formatSeconds = (t: number): string => String(Number(t.toFixed(2)));

/** True when the clip carries usable timed beats and so uses the beat prompt format (#923). */
export function hasBeats(da: DirectionAnalysis): da is DirectionAnalysis & { beats: DirectionBeat[] } {
  return Array.isArray(da.beats) && da.beats.length > 0;
}

/**
 * PD's beat-format prompt (#923): header + `one continuous shot` -> beats -> Camera -> Light -> Style -> Avoid.
 * `[Ns]` is rendered only when the doc was generated with timestamps on (`beatTimestamps`, the #918 gate);
 * otherwise the beats are plain ordered sentences. Mirrors `app/core/direction_beats.py`.
 */
function assembleBeatPrompt(da: DirectionAnalysis & { beats: DirectionBeat[] }): string {
  const setting = (da.staticDescription ?? "").trim().replace(/[.,]+$/, "");
  const lines = [setting ? `${setting}, one continuous shot.` : "One continuous shot."];
  for (const beat of da.beats) {
    const action = beat.action.trim();
    lines.push(da.beatTimestamps ? `[${formatSeconds(beat.t)}s] ${action}` : action);
  }
  const labelled: Array<[string, string | undefined]> = [
    ["Camera", da.cameraMove],
    ["Light", da.lightingNotes],
    ["Style", da.styleMood],
  ];
  for (const [label, value] of labelled) {
    if (value?.trim()) lines.push(`${label}: ${value.trim()}`);
  }
  if (da.archetypeCategory === "dialogue" && da.audioNotes) {
    lines.push(`Audio: ${da.audioNotes}`);
  }
  const avoid = da.avoid?.length ? da.avoid : ALWAYS_AVOID;
  lines.push(`Avoid: ${avoid.join(", ")}`);
  return lines.join("\n");
}

/**
 * Assembles the Seedance director prompt from discrete DirectionAnalysis fields.
 * Clips with `beats` (#923) use the beat format (see assembleBeatPrompt); the rest of this comment
 * describes the legacy shape.
 * When narrativeAction is present (#633), it leads: Action → Camera → Setting → Style & Mood → (Audio for dialogue only).
 * Legacy clips without narrativeAction keep the original order: Style & Mood → Dynamic Description → Static Description → (Audio).
 * Returns [{lang:'en',prompt},{lang:'ko',prompt}]
 */
export function assembleSeedancePrompt(da: DirectionAnalysis): SeedanceBilingualPrompt[] {
  if (hasBeats(da)) {
    const beatPrompt = assembleBeatPrompt(da);
    return [
      { lang: "en", prompt: beatPrompt },
      { lang: "ko", prompt: beatPrompt },
    ];
  }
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
  // Beats are the clip's single truth, so every variant shares one prompt (#923).
  if (hasBeats(da)) return assembleBeatPrompt(da);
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
