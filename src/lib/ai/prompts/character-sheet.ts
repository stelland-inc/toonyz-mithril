import type { PromptTemplate } from './types';

export interface CharacterAnalyzeVars {
  text: string;
}

export interface CharacterDetectModesVars {
  characterName: string;
  text: string;
}

export interface CharacterMasterSheetVars {
  characterName: string;
  characterDetails: string;
}

export interface CharacterAnimationSheetVars {
  characterName: string;
  characterDetails: string;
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
  version: '2.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ characterName, characterDetails }) => `Create a white background character IDENTITY SHEET for "${characterName}", using the reference image as the exact visual anchor.

This is a series-wide identity anchor — it must lock the character's design once, not compose a scene. Do not invent a pose or outfit beyond what the reference shows.

Arrange a clean 16:9 grid with clearly separated panels, each panel labeled in both Korean and English (예: "정면 / Front", "측면 / Side"):

TURNAROUND (7 panels, full body, same outfit and proportions in every panel):
1. 정면 / Front
2. 3/4 정면 / 3/4 Front
3. 측면 / Side
4. 3/4 후면 / 3/4 Back
5. 후면 / Back
6. 위에서 본 모습 / High Angle
7. 아래에서 본 모습 / Low Angle

EXPRESSIONS (6 panels, face closeup only):
1. 무표정 / Neutral
2. 미소 / Smile
3. 놀람 / Surprised
4. 분노 / Angry
5. 슬픔 / Sad
6. 걱정 / Worried

Stamp a legible "[DO NOT CHANGE / 변경 금지]" text block into a corner of the sheet, listing:
- Name / 이름: ${characterName}
- Hair (length + color) / 헤어 (길이/색상)
- Eye color / 눈동자 색
- Core outfit / 기본 의상
- Proportions / 체형 비율
(fill these in from the reference image and the character details below — do not leave placeholders)

CRITICAL REQUIREMENTS:
- Maintain EXACT consistency with the reference image for: hair length/style/color, eye color, facial features, core outfit, body proportions, across every panel
- Do NOT invent props, bags, accessories, or objects that are not in the reference image or character details
- White or clean neutral background, no scene/environment
- High detail on facial features in the expression panels

Character details: ${characterDetails}`,
};

export const characterAnimationSheetV1: PromptTemplate<CharacterAnimationSheetVars> = {
  id: 'character-animation-sheet-v1',
  version: '1.0.0',
  model: 'gemini-3-pro-image-preview',
  render: ({ characterName, characterDetails }) => `Create a white background character ANIMATION SHEET for "${characterName}", using the reference identity sheet image as the exact visual anchor for face, hair, and outfit.

This sheet documents motion/expression states for video generation — it must not alter the locked identity from the reference sheet.

Arrange a clean 16:9 grid with clearly separated panels, each panel labeled in both Korean and English:

MOUTH SHAPES (7 panels, face closeup only):
1. 입모양 A / Mouth A
2. 입모양 E / Mouth E
3. 입모양 I / Mouth I
4. 입모양 O / Mouth O
5. 입모양 U / Mouth U
6. 말하는 중 / Talking
7. 다문 입 / Closed

HAIR/OUTFIT MOTION (4 panels, full body):
1. 정지 / Idle
2. 걷기 / Walk
3. 달리기 / Run
4. 바람 / Wind

LIGHTING (3 panels, full body, neutral pose):
1. 주간광 / Daylight
2. 역광 / Backlit
3. 야간 또는 마법광 / Night or Magic Light

CRITICAL REQUIREMENTS:
- Maintain EXACT consistency with the reference identity sheet for: hair length/style/color, eye color, facial features, core outfit, body proportions, across every panel
- Do NOT invent props, bags, accessories, or objects that are not in the reference image or character details
- White or clean neutral background, no scene/environment
- Hair and clothing motion should read clearly against the pose (flowing, bouncing, streaming)

Character details: ${characterDetails}`,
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
