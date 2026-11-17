import { GEMINI_IMAGE_PRO_MODEL } from '../imageModels';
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

export interface CharacterModeVars {
  modeName: string;
  modeDescription: string;
  characterDetails: string;
}

export interface CharacterEditProfileVars {
  editPrompt: string;
  hasStyleReference: boolean;
}

export interface CharacterStyleLockVars {
  text: string;
}

export interface CharacterFromSketchVars {
  prompt: string;
}

export const characterAnalyzeV1: PromptTemplate<CharacterAnalyzeVars> = {
  id: 'character-analyze-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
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
      5. A character's name or nickname is often a metaphor or epithet (e.g. a person called "the Crocodile" or "Fox" for being ruthless or cunning), not a literal species. Only describe non-human physical features (scales, fur, animal ears, a literal animal body, etc.) in appearance/traits when the text explicitly states the character IS that creature or has that literal trait — never infer it from the name/nickname alone. When in doubt, describe the character as human.
      6. Output the result in the specified JSON format only.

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

export const characterAnalyzeV2: PromptTemplate<CharacterAnalyzeVars> = {
  id: 'character-analyze-v2',
  // 1.1.0 (#968): gender only from source cues (empty when the text gives none) with a
  // verbatim quote, and a lasting-look rule for traits/appearance/clothing. Used only when
  // NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS is on; otherwise V1 runs unchanged.
  version: '1.1.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ text }) => `
      You are a story analyst for a creative studio. Your task is to read the following novel text and extract structured information about characters for character design purposes.

      For each character, extract:
      - name: Character's name (use "Name_Situation" format for different appearances)
      - role: One of "protagonist", "antagonist", "supporting", or "minor"
      - isProtagonist: TRUE only for the main hero/protagonist (usually just one character)
      - age: Age or age range (e.g., "25", "early 20s", "teenager", "toddler")
      - gender: "female", "male", or "unknown", decided ONLY from the text (see Gender below)
      - genderEvidence: the shortest phrase from the text that shows the gender, copied exactly, at most 40 characters; empty when gender is "unknown"
      - traits: Physical traits focusing on hair (style, color), eye color, distinctive features
      - appearance: Detailed physical description (face shape, body type, height, skin tone)
      - clothing: Attire description with colors, style, and era
      - personality: Key traits (4-5 words, e.g., "brave, kind, impulsive, loyal")
      - backgroundStory: Relevant history, occupation, or role in the story

      Gender (decide from the text only, in this order):
      1. The text calls the character 그녀 -> "female".
      2. A gendered title or noun for the character: 아가씨, 공주, 황후, 영애 -> "female"; 왕자, 공자, 도련님 -> "male".
      3. A kinship term aimed at the character: 오빠, 형 -> "male"; 언니, 누나 -> "female".
      4. 그 used as a personal pronoun for the character (그는, 그가, 그의 ...) -> "male". "그 사람" or "그 남자" is 그 + noun, not a pronoun.
      그녀 outranks 그. If the cues conflict with no clear majority, or the text gives none, use "unknown" and leave genderEvidence empty. The quote itself must contain the cue: a first-person pronoun (나는), a name, or a gender-neutral job title (검사님, 박사, 대표) is not a cue. Do not guess gender from the name, role or genre.

      Rules:
      1. Identify every character who has at least one line of dialogue.
      2. Only ONE character should have isProtagonist: true (the main hero/protagonist).
      3. If a character's appearance changes significantly (e.g., time skip, costume change), create separate entries using "Name_Situation" format.
      4. For traits, focus on visual features useful for character art: hair style, hair color, eye color, scars, tattoos, etc.
      5. A character's name or nickname is often a metaphor or epithet (e.g. a person called "the Crocodile" or "Fox" for being ruthless or cunning), not a literal species. Only describe non-human physical features (scales, fur, animal ears, a literal animal body, etc.) in appearance/traits when the text explicitly states the character IS that creature or has that literal trait — never infer it from the name/nickname alone. When in doubt, describe the character as human.
      6. traits, appearance and clothing describe how the character ALWAYS looks: age, build, hair, eyes, lasting marks, usual outfit. Do not put emotions, poses, or scene states (sweat, tears, drunkenness, exhaustion, a haggard face, being hospitalized) or temporary injuries (blood, bruises, wounds, a cast) in them. A mark the text calls lasting (a scar, a prosthetic arm, blindness) stays.
      7. Output the result in the specified JSON format only.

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
  model: 'gemini-3.5-flash-lite',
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

/** `characterName` sometimes carries more than a name — an ID-converter glossary
 *  variant token (e.g. "C_SEOLYONGHO_YOUNG_AFTER_REGRESSION") plus a full English
 *  description glued on with ": ". None of that belongs on the sheet's "Name" stamp,
 *  so this strips it down to a short, readable label. `characterDetails` still
 *  carries the full context for the model. */
function toDisplayName(characterName: string): string {
  const beforeColon = characterName.split(':')[0].trim();
  if (/^[A-Z]_[A-Z0-9_]+$/.test(beforeColon)) {
    return beforeColon
      .replace(/^[A-Z]_/, '')
      .split('_')
      .filter(Boolean)
      .map((part) => part.charAt(0) + part.slice(1).toLowerCase())
      .join(' ');
  }
  return beforeColon;
}

export const characterMasterSheetV1: PromptTemplate<CharacterMasterSheetVars> = {
  id: 'character-master-sheet-v1',
  version: '3.0.0',
  model: GEMINI_IMAGE_PRO_MODEL,
  render: ({ characterName, characterDetails }) => `Create a neutral mid-grey background character IDENTITY SHEET for "${toDisplayName(characterName)}", using the reference image as the exact visual anchor.

This is a series-wide identity anchor — it must lock the character's design once, not compose a scene. Do not invent a pose or outfit beyond what the reference shows, except where a section below explicitly asks for a new pose.

Arrange a clean, well-organized grid with clearly separated panels, each panel labeled in both Korean and English (예: "정면 / Front", "측면 / Side"). Group panels by section, in this order:

TURNAROUND (7 panels, full body, same outfit and proportions in every panel, HEAD CROPPED OUT — frame from the neck down only, hands empty holding nothing):
1. 정면 / Front
2. 3/4 정면 / 3/4 Front
3. 측면 / Side
4. 3/4 후면 / 3/4 Back
5. 후면 / Back
6. 위에서 본 모습 / High Angle
7. 아래에서 본 모습 / Low Angle

SILHOUETTE (1 panel): solid black full-body silhouette in the same pose and proportions as the Front turnaround panel — outline only, no internal detail, no facial features.

EXPRESSIONS (6 panels, face closeup only):
1. 무표정 / Neutral
2. 미소 / Smile
3. 놀람 / Surprised
4. 분노 / Angry
5. 슬픔 / Sad
6. 걱정 / Worried

MOUTH SHAPES (5 panels, face closeup only, for lip-sync animation — same neutral expression and head angle in every panel; only the mouth shape changes):
1. 입모양 A / Mouth A (mouth wide open)
2. 입모양 E / Mouth E (mouth wide, slightly open)
3. 입모양 I / Mouth I (mouth narrow, teeth showing)
4. 입모양 O / Mouth O (lips rounded and pursed)
5. 입모양 U / Mouth U (lips small and rounded)

ACTION POSES (4 panels, full body, same outfit as the turnaround panels, HEAD CROPPED OUT — frame from the neck down only):
1. 걷기 / Walking
2. 뛰기 / Running
3. 앉기 / Sitting
4. 점프 / Jumping

LIGHTING VARIANTS (3 panels, full body, same pose and outfit as the Front turnaround panel — vary only the lighting):
1. 주간 / Daylight (bright, neutral daylight)
2. 역광 / Backlit (light source behind the character; rim light along the silhouette edge)
3. 야간 / Night (cool, dim ambient lighting)

Stamp a legible "[DO NOT CHANGE / 변경 금지]" text block into a corner of the sheet, listing:
- Name / 이름: ${toDisplayName(characterName)}
- Hair (length + color) / 헤어 (길이/색상)
- Eye color / 눈동자 색
- Core outfit / 기본 의상
- Proportions / 체형 비율
(fill these in from the reference image and the character details below — do not leave placeholders)

CRITICAL REQUIREMENTS:
- Maintain EXACT consistency with the reference image for: hair length/style/color, eye color, facial features, core outfit, body proportions, across every panel
- Do NOT invent props, bags, accessories, or objects that are not in the reference image or character details
- Hands empty in every panel unless a pose explicitly requires otherwise — no held props
- Neutral mid-grey background for every section except Lighting Variants, which differentiate by lighting rather than background
- No studio, no equipment, no visible walls. No rim light except in the Backlit lighting panel.
- High detail on facial features in the Expressions and Mouth Shapes panels
- Every panel legibly labeled in both Korean and English exactly as named above

Character details: ${characterDetails}`,
};

export const characterModeV1: PromptTemplate<CharacterModeVars> = {
  id: 'character-mode-v1',
  version: '1.1.0',
  model: GEMINI_IMAGE_PRO_MODEL,
  render: ({ modeName, modeDescription, characterDetails }) => `
Create an alternate character design sheet for mode: "${modeName}"

Mode Description: ${modeDescription}

REQUIREMENTS:
1. MAINTAIN the character's facial features from the reference (hair, eyes, face shape)
2. Show the character in this new mode/outfit/situation
3. Include: Full body view (head cropped out, framed from the neck down, hands empty) + Close-up view
4. Neutral mid-grey background, soft directional light, no hard shadows, no blown highlights
5. No studio, no equipment, no visible walls. No rim light.

Character Details: ${characterDetails}

This is a variation of the character, NOT a different character. The face must be recognizably the same person.
    `.trim(),
};

export interface MangaCharacterSheetVars {
  name: string;
  description?: string;
  artDirection?: string;
  colors?: { role: string; hex: string }[];
}

export const mangaCharacterSheetV1: PromptTemplate<MangaCharacterSheetVars> = {
  id: 'manga-character-sheet-v1',
  version: '1.1.0',
  model: GEMINI_IMAGE_PRO_MODEL,
  render: ({ name, description, artDirection, colors }) => {
    const palette = colors?.length
      ? colors.map((c) => `${c.role} ${c.hex}`).join(', ')
      : '';
    const lines = [
      `Character turnaround sheet for "${name}" on a neutral mid-grey background, soft directional light, no hard shadows.`,
      'Use the reference image as the identity anchor; keep the same face, hair, and outfit.',
      'Show four full-body views in one row: front, side, back, and 3/4 — heads cropped out on all four, hands empty in all four.',
      'No studio, no equipment, no rim light.',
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
  model: GEMINI_IMAGE_PRO_MODEL,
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
  model: GEMINI_IMAGE_PRO_MODEL,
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

/** Hidden style-lock: story text -> short world/genre/era rules appended to image prompts. */
export const characterStyleLockV1: PromptTemplate<CharacterStyleLockVars> = {
  id: 'character-style-lock-v1',
  version: '1.0.0',
  model: 'gemini-3.5-flash-lite',
  render: ({ text }) => `
      You are a visual development lead. Read the following webnovel text and write STYLE LOCK rules that an image model must obey when drawing any character from this story.

      Cover only visual-world constraints:
      - genre and tone (e.g. modern romance, dark fantasy, martial arts, sci-fi)
      - era / period feel (clothing, architecture, technology level that fits the story)
      - setting and culture cues (region, season, materials, color mood)
      - things that must NOT appear (anachronisms, mismatched genres, wrong cultural styling)

      Output rules:
      1. Plain English text, 3-6 short rules separated by semicolons or line breaks, at most 500 characters total.
      2. Describe the world, not individual characters (no names, no plot summary).
      3. Only state what the text supports; do not invent a setting the story does not imply.
      4. No markdown, no headings, no preamble.

      Novel Text:
      ---
      ${text.substring(0, 30000)}
      ---
      (Text truncated if too long)
    `,
};

export const ACTIVE_CHARACTER_SHEET_PROMPT = characterAnalyzeV1;
