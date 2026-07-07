import type { PromptTemplate } from './types';

export interface CharacterAnalyzeVars {
  text: string;
}

export interface CharacterDetectModesVars {
  characterName: string;
  text: string;
}

export interface CharacterMasterSheetVars {
  prompt: string;
}

export interface CharacterEditProfileVars {
  editPrompt: string;
  hasStyleReference: boolean;
}

export interface CharacterFromSketchVars {
  prompt: string;
}

export const characterAnalyzeV1: PromptTemplate<CharacterAnalyzeVars> = {
  id: 'character-analyze-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash',
  render: ({ text }) => `
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about characters for character design purposes.

      For each character, extract:
      - name: Character's name (use "Name_Situation" format for different appearances)
      - role: One of "protagonist", "antagonist", "supporting", or "minor"
      - isProtagonist: TRUE only for the main hero/protagonist (usually just one character)
      - age: Age or age range (e.g., "25", "early 20s", "teenager", "toddler")
      - gender: Character's gender (e.g., "male", "female", "non-binary")
      - traits: Physical traits focusing on hair (style, color), eye color, distinctive features
      - appearance: Detailed physical description (face shape, body type, height, skin tone)
      - clothing: Attire description with colors, style, and era
      - personality: Key traits (4-5 words, e.g., "brave, kind, impulsive, loyal")
      - backgroundStory: Relevant history, occupation, or role in the story

      Rules:
      1. Identify every character who has at least one line of dialogue.
      2. Only ONE character should have isProtagonist: true (the main hero/protagonist).
      3. If a character's appearance changes significantly (e.g., time skip, costume change), create separate entries using "Name_Situation" format.
      4. For traits, focus on visual features useful for character art: hair style, hair color, eye color, scars, tattoos, etc.
      5. Output the result in the specified JSON format only.

      Examples for role assignment:
      - protagonist: The main character the story follows
      - antagonist: Main villain or opposing force
      - supporting: Important recurring characters
      - minor: Characters with few appearances

      Novel Text:
      ---
      ${text.substring(0, 30000)}
      ---
      (Text truncated if too long)
    `,
};

export const characterDetectModesV1: PromptTemplate<CharacterDetectModesVars> = {
  id: 'character-detect-modes-v1',
  version: '1.0.0',
  model: 'gemini-2.5-flash',
  render: ({ characterName, text }) => `
      Analyze the following text for the character "${characterName}".
      Identify specific "modes", "ages", "outfits", or "occasions" where this character appears differently.

      Look for:
      1. Costume/outfit changes (e.g., formal wear, battle armor, casual clothes)
      2. Age variations (e.g., flashback scenes, time skips, childhood memories)
      3. Transformation scenes (e.g., powered up forms, disguises)
      4. Different settings that affect appearance (e.g., ball gown for a banquet, swimwear at beach)

      Try to identify the chapter number from the text if available (e.g., "Chapter 5", "Episode 3").
      If the chapter number is not found, use "?" in the name.

      For each detected mode, provide:
      - name: Use format "${characterName}-Ch[Number]-[ModeName]" (e.g., "${characterName}-Ch8-Banquet")
      - description: What makes this mode different from the default
      - prompt: A visual prompt for generating this mode (describe the outfit, pose, setting)

      Only include modes that are explicitly described in the text. Do not invent modes.

      TEXT SEGMENT:
      ---
      ${text.substring(0, 30000)}
      ---
      (Text truncated if too long)
    `,
};

export const characterMasterSheetV1: PromptTemplate<CharacterMasterSheetVars> = {
  id: 'character-master-sheet-v1',
  version: '1.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ prompt }) => `Create a white background character sheet for the character shown in the reference image.

The character sheet MUST contain these 4 views arranged in a 16:9 layout:
1. Full body front view (showing complete outfit and pose)
2. Face closeup front view (detailed facial features)
3. Face closeup side view (profile view of face)
4. Face closeup 3/4 view (extreme low angle or back of head)

CRITICAL REQUIREMENTS:
- Maintain EXACT consistency with the reference image for: hair style, hair color, eye color, facial features
- White or clean neutral background
- Clear separation between views
- High detail on facial features in closeup views

Additional character details: ${prompt}`,
};

export interface MangaCharacterSheetVars {
  name: string;
  description?: string;
  artDirection?: string;
  colors?: { role: string; hex: string }[];
}

export const mangaCharacterSheetV1: PromptTemplate<MangaCharacterSheetVars> = {
  id: 'manga-character-sheet-v1',
  version: '1.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ name, description, artDirection, colors }) => {
    const palette = colors?.length
      ? colors.map((c) => `${c.role} ${c.hex}`).join(', ')
      : '';
    const lines = [
      `Character turnaround sheet for "${name}" on a clean white background.`,
      'Use the reference image as the identity anchor; keep the same face, hair, and outfit.',
      'Show four full-body views in one row: front, side, back, and 3/4.',
    ];
    if (description) lines.push(`Character: ${description}.`);
    if (artDirection) lines.push(`Style: ${artDirection}.`);
    if (palette) lines.push(`Colors: ${palette}.`);
    lines.push('Consistent proportions and colors across all views.');
    return lines.join('\n');
  },
};

export const characterEditProfileV1: PromptTemplate<CharacterEditProfileVars> = {
  id: 'character-edit-profile-v1',
  version: '1.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ editPrompt, hasStyleReference }) => `[IMAGE EDITING TASK]

You are an expert digital artist performing precise image editing.

INPUT: A character portrait that needs a specific edit.
${hasStyleReference ? 'STYLE REFERENCE: Match the art style of the second image.' : ''}

EDITING INSTRUCTIONS:
${editPrompt}

CRITICAL RULES:
1. Make ONLY the requested change - preserve everything else exactly as it appears
2. Keep the same character identity, pose, and composition
3. Maintain the same art style, lighting, and quality throughout
4. The result should look natural and cohesive
5. Do NOT add any extra elements, watermarks, or borders

Generate the edited image now.`,
};

export const characterFromSketchV1: PromptTemplate<CharacterFromSketchVars> = {
  id: 'character-from-sketch-v1',
  version: '1.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ prompt }) => `
        [SYSTEM INSTRUCTION]
        You are an expert digital artist.

        INPUTS:
        - Image 1 (First image provided): Content/Structure Reference. Maintain the pose, composition, and objects from this image exactly.
        - Image 2 (Second image provided): Style Reference. Use the color palette, art style, lighting, and texture from this image.

        TASK:
        Redraw Image 1 using the art style of Image 2.

        RULES:
        1. **IGNORE Image 2's Content**: Do NOT copy the background, characters, or scene details from Image 2. Only copy the *aesthetic*.
        2. **PRESERVE Image 1's Layout**: The output must look like Image 1 in terms of composition.
        3. **Sketch Cleanup**: If Image 1 contains rough sketch lines, refine them into finished art.

        User Description: ${prompt}
      `,
};

export const ACTIVE_CHARACTER_SHEET_PROMPT = characterAnalyzeV1;
