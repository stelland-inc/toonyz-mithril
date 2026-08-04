import type { Character } from "./types";

export interface PromptSettings {
  characterBasePrompt: string;
  genre: string;
  styleKeyword: string;
}

/**
 * The character-details block sent to /api/generate_character_sheet/generate-master-sheet
 * as the `prompt` field (the locked template wraps it as `characterDetails`).
 *
 * Lives here rather than inline in the generate handler so the card list can seed its
 * editable prompt box with exactly what generation would otherwise send — the same
 * split PropListView uses via computeSeededPrompt.
 */
export function buildMasterSheetDetails(
  character: Character,
  { characterBasePrompt, genre, styleKeyword }: PromptSettings
): string {
  return `${characterBasePrompt}

CHARACTER DETAILS:
Name: ${character.name}
${character.age ? `Age: ${character.age}` : ""}
${character.gender ? `Gender: ${character.gender}` : ""}
${character.traits ? `Features: ${character.traits}` : ""}
Appearance: ${character.appearance}
Clothing: ${character.clothing}
Personality: ${character.personality}

Genre: ${genre}
Style: ${styleKeyword}`;
}

/** The 1:1 headshot prompt used by profile generation. */
export function buildProfilePrompt(
  character: Character,
  { genre, styleKeyword }: Omit<PromptSettings, "characterBasePrompt">
): string {
  return `2d ${genre} anime screenshot white background. Headshot portrait of ${character.age ? character.age + " year old" : ""} ${character.gender || ""} ${character.name}.
${character.traits ? `Features: ${character.traits}` : ""}
${character.appearance ? `Appearance: ${character.appearance}` : ""}
${character.personality ? `Expression reflecting: ${character.personality}` : ""}
${character.clothing ? `Wearing: ${character.clothing}` : ""}
Style: ${styleKeyword}`;
}
