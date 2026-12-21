import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { resolveTextRoute } from "@/lib/ai/routing";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { propDetectCharactersV1, propDetectCharactersV2, propDetectObjectsV1 } from "@/lib/ai/prompts/prop-detect";
import { buildPromptProvenance, type PromptProvenance } from "@/lib/ai/prompts/provenance";
import { ensureFamilyHasBase, VariantFlaggedCharacter } from "./variantBase";
import { applySourceGender, sanitizeSourceFacts, type CharacterSourceFacts, type GenderedCharacter } from "./sourceFacts";

// Single-sourced so the model in `params` and the model reported as resolved in
// provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI tasks this route runs; src/lib/ai/routing.ts picks their provider and model.
const OBJECT_TASK = "prop_analysis";
const CHARACTER_TASK = "character_analysis";
const STAGE = "prop_detect";

interface Clip {
  story: string;
  imagePrompt: string;
  imagePromptEnd?: string;
  videoPrompt: string;
  dialogue: string;
  backgroundId: string;
  refFileName?: string;
}

interface Scene {
  sceneTitle?: string;
  clips: Clip[];
}

interface DetectRequest {
  scenes: Scene[];
  objectIds?: string[]; // Object IDs to analyze
  characterIds?: string[]; // Character IDs to analyze
  characterDescriptions?: Record<string, string>; // Character ID -> description from storyboard generator
  characterSourceFacts?: unknown; // #968: glossary gender facts; validated by sanitizeSourceFacts before use
  targetIds?: string[]; // Legacy: treated as objectIds for backward compatibility
  genre: string;
  customApiKey?: string;
}

const JSON_OUTPUT_RETRY_INSTRUCTION = `
[CRITICAL JSON OUTPUT RULES]
- Return ONLY valid JSON. No markdown, no explanations, no trailing text.
- Escape all double quotes inside string values.
- Escape line breaks inside string values as \\n (do not output raw newlines inside strings).
- Use null for missing nullable values.
`;

function stripJsonCodeFences(text: string): string {
  return text.replace(/```json|```/g, "").trim();
}

function escapeControlCharsInJsonStrings(input: string): string {
  let result = "";
  let inString = false;
  let escaped = false;

  for (let i = 0; i < input.length; i += 1) {
    const ch = input[i];

    if (!inString) {
      result += ch;
      if (ch === '"') {
        inString = true;
      }
      continue;
    }

    if (escaped) {
      result += ch;
      escaped = false;
      continue;
    }

    if (ch === "\\") {
      result += ch;
      escaped = true;
      continue;
    }

    if (ch === '"') {
      result += ch;
      inString = false;
      continue;
    }

    if (ch === "\n") {
      result += "\\n";
      continue;
    }

    if (ch === "\r") {
      result += "\\r";
      continue;
    }

    if (ch === "\t") {
      result += "\\t";
      continue;
    }

    result += ch;
  }

  return result;
}

function parseJsonArrayResponse(responseText: string, label: string): unknown[] {
  const cleaned = stripJsonCodeFences(responseText);

  try {
    const parsed = JSON.parse(cleaned) as unknown;
    if (!Array.isArray(parsed)) {
      throw new Error(`${label} response is not a JSON array`);
    }
    return parsed;
  } catch (firstError) {
    const sanitized = escapeControlCharsInJsonStrings(cleaned);
    try {
      const reparsed = JSON.parse(sanitized) as unknown;
      if (!Array.isArray(reparsed)) {
        throw new Error(`${label} response is not a JSON array`);
      }
      return reparsed;
    } catch {
      throw firstError;
    }
  }
}

async function generateStructuredArrayWithRetry(
  task: string,
  geminiApiKey: string | undefined,
  prompt: string,
  responseSchema: object,
  label: string,
  template: { version: string }
): Promise<unknown[]> {
  const maxAttempts = 2;
  let lastError: unknown = null;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const contents = attempt === 1 ? prompt : `${prompt}\n\n${JSON_OUTPUT_RETRY_INSTRUCTION}`;
    // maxRetries: 1 is a single attempt (it counts total attempts), so the 2-attempt JSON
    // repair loop below stays the only retry layer, as before the move.
    const { response, route, usage, attempts } = await callText(task, {
      geminiApiKey,
      params: {
        model: MODEL,
        contents,
        config: {
          responseMimeType: "application/json",
          responseSchema,
        },
      },
      maxRetries: 1,
      meta: { stage: STAGE, routeKind: "direct", promptVersion: template.version },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: STAGE,
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      lastError = new Error(`No response text from AI for ${label}`);
      continue;
    }

    try {
      return parseJsonArrayResponse(responseText, label);
    } catch (error) {
      lastError = error;
      console.warn(`[generate_prop_sheet/detect] Failed to parse ${label} JSON on attempt ${attempt}`);
    }
  }

  throw lastError instanceof Error
    ? new Error(`Failed to parse valid ${label} JSON after retries: ${lastError.message}`)
    : new Error(`Failed to parse valid ${label} JSON after retries`);
}

const objectDetectionSchema = {
  type: Type.ARRAY,
  description: "Array of detected props/objects with their details",
  items: {
    type: Type.OBJECT,
    properties: {
      name: {
        type: Type.STRING,
        description: "The UPPERCASE_ID exactly as provided in the target list",
      },
      description: {
        type: Type.STRING,
        description:
          "English visual description focusing on appearance, material, color, size. Use keywords and short phrases.",
      },
      descriptionKo: {
        type: Type.STRING,
        description:
          "Korean description of the object's purpose, role, and significance in the story.",
      },
      appearingClips: {
        type: Type.ARRAY,
        items: { type: Type.STRING },
        description: "Array of clip IDs where this object appears (e.g., '1-1', '2-3')",
      },
      contextPrompts: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            clipId: { type: Type.STRING, description: "Clip ID (e.g., '1-1')" },
            text: {
              type: Type.STRING,
              description:
                "Verbatim text snippet from the clip where the object appears. Copy exactly as written.",
            },
            refFileName: {
              type: Type.STRING,
              nullable: true,
              description: "Reference image filename from the clip's refFileName field. Copy exactly if present, null otherwise.",
            },
          },
          required: ["clipId", "text"],
        },
        description: "Context snippets showing how the object appears in each clip",
      },
      productSheetPrompt: {
        type: Type.STRING,
        description:
          "Image generation prompt for a product/design sheet. Format: '2d anime white background product sheet. Infer and maintain the object's exact visual features, shape, material, color palette, and overall art style from the provided reference images (manga panels). Include front view, side view, top view, detail close-ups, high quality, character design sheet style, shading detail, no text. Colors should match exact hexcolor. Object: [OBJECT NAME] in [GENRE] setting. [DETAILED VISUAL DESCRIPTION]'",
      },
    },
    required: [
      "name",
      "description",
      "descriptionKo",
      "appearingClips",
      "contextPrompts",
      "productSheetPrompt",
    ],
  },
};

const characterDetectionSchema = {
  type: Type.ARRAY,
  description: "Array of detected characters with their details",
  items: {
    type: Type.OBJECT,
    properties: {
      name: {
        type: Type.STRING,
        description: "The UPPERCASE_ID exactly as provided in the target list",
      },
      description: {
        type: Type.STRING,
        description:
          "English visual description focusing on KEY visual features only: hair color, hair style, eye color. Use concise keywords and short phrases (e.g., 'Silver long hair, golden eyes'). Exclude clothing and personality.",
      },
      descriptionKo: {
        type: Type.STRING,
        description:
          "Korean description of the character's personality, role in the story, and relationships with other characters.",
      },
      appearingClips: {
        type: Type.ARRAY,
        items: { type: Type.STRING },
        description: "Array of clip IDs where this character appears (e.g., '1-1', '2-3')",
      },
      contextPrompts: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            clipId: { type: Type.STRING, description: "Clip ID (e.g., '1-1')" },
            text: {
              type: Type.STRING,
              description:
                "Verbatim text snippet from the clip where the character appears. Copy exactly as written.",
            },
            refFileName: {
              type: Type.STRING,
              nullable: true,
              description: "Reference image filename from the clip's refFileName field. Copy exactly if present, null otherwise.",
            },
          },
          required: ["clipId", "text"],
        },
        description: "Context snippets showing how the character appears in each clip",
      },
      characterSheetPrompt: {
        type: Type.STRING,
        description:
          "Image generation prompt for a character design sheet. Format: '2d anime white background character sheet. Infer and maintain the character's exact visual features, face, hair, outfit, color palette, and overall art style from the provided reference images (manga panels). Don't mistake strong manga shading on skin for innerwear. Include 1 full body close up, 1 full body back view, 1 face close up 3/4 view, hand close up (for hand design), high quality, character design sheet style, shading detail, no text. Hair color and eye colors should match exact hexcolor. Character: [CHARACTER NAME] in [GENRE] setting. [DETAILED VISUAL DESCRIPTION]'",
      },
      // Easy Mode metadata fields
      age: {
        type: Type.STRING,
        description: "Estimated age of the character as a number string (e.g., '25', '30')",
      },
      gender: {
        type: Type.STRING,
        description: "Gender of the character: 'Male' or 'Female'",
      },
      hairColor: {
        type: Type.STRING,
        description: "Hair color in 1-2 English words (e.g., 'Silver', 'Dark brown', 'Golden blonde', 'Black')",
      },
      hairStyle: {
        type: Type.STRING,
        description: "Hair style in 1-3 English words (e.g., 'Long straight', 'Short spiky', 'Wavy shoulder-length', 'Bob cut')",
      },
      eyeColor: {
        type: Type.STRING,
        description: "Eye color in 1-2 English words (e.g., 'Golden', 'Blue', 'Dark brown', 'Crimson red')",
      },
      dominantOutfitColor: {
        type: Type.STRING,
        description: "Dominant color of the character's outfit in 1-2 English words (e.g., 'Navy blue', 'Crimson red', 'Pure white', 'Jet black')",
      },
      expression: {
        type: Type.STRING,
        description: "Character's typical facial expression in 1-3 English words (e.g., 'Gentle smile', 'Cold stare', 'Fierce glare', 'Warm grin')",
      },
      personality: {
        type: Type.STRING,
        description: "Character personality in max 4 English words (e.g., 'Smart and calm', 'Brave and loyal')",
      },
      role: {
        type: Type.STRING,
        description: "Relationship to protagonist in English (e.g., 'Partner', 'Rival', 'Enemy', 'Sister', 'Mentor', 'Protagonist')",
      },
      // Variant detection fields
      isVariant: {
        type: Type.BOOLEAN,
        description: "True only if this character is a variant/alternate version of ANOTHER character that ALSO appears in this same detection set (e.g., future self, dark mode, transformed state). A present/current/main/default-state character is the BASE, never a variant — even if other time-states of them exist. If no base for this character appears in the set, this must be false.",
      },
      variantDetails: {
        type: Type.STRING,
        nullable: true,
        description: "If isVariant is true, describe what kind of variant (e.g., 'Future version', 'Dark mode', 'Transformed state'). Null if not a variant.",
      },
      variantVisuals: {
        type: Type.STRING,
        nullable: true,
        description: "If isVariant is true, describe visual changes from the original (e.g., 'Longer hair, darker outfit, scar on face'). Null if not a variant.",
      },
    },
    required: [
      "name",
      "description",
      "descriptionKo",
      "appearingClips",
      "contextPrompts",
      "characterSheetPrompt",
      "age",
      "gender",
      "hairColor",
      "hairStyle",
      "eyeColor",
      "dominantOutfitColor",
      "expression",
      "personality",
      "role",
      "isVariant",
    ],
  },
};

// #968: same schema, with the gender description changed (empty unless the request gave a fact).
const characterDetectionSchemaV2 = {
  ...characterDetectionSchema,
  items: {
    ...characterDetectionSchema.items,
    properties: {
      ...characterDetectionSchema.items.properties,
      gender: {
        type: Type.STRING,
        description:
          "'Male' or 'Female' only when given in the 원문 확정 사실 block, otherwise an empty string",
      },
    },
  },
};

async function detectObjects(
  geminiApiKey: string | undefined,
  allClips: { clipId: string; story: string; imagePrompt: string; refFileName?: string }[],
  targetIds: string[],
  genre: string
) {
  const prompt = propDetectObjectsV1.render({ allClips, targetIds, genre });
  return generateStructuredArrayWithRetry(
    OBJECT_TASK, geminiApiKey, prompt, objectDetectionSchema, "objects", propDetectObjectsV1
  );
}

async function detectCharacters(
  geminiApiKey: string | undefined,
  allClips: { clipId: string; story: string; imagePrompt: string; refFileName?: string }[],
  targetIds: string[],
  genre: string,
  characterDescriptions?: Record<string, string>,
  characterSourceFacts?: CharacterSourceFacts
) {
  // #968: V2 only when the gate is ON and the request carried facts; otherwise the
  // request is byte-identical to V1.
  if (characterSourceFacts) {
    const prompt = propDetectCharactersV2.render({
      allClips, targetIds, genre, characterDescriptions, characterSourceFacts,
    });
    return generateStructuredArrayWithRetry(
      CHARACTER_TASK, geminiApiKey, prompt, characterDetectionSchemaV2, "characters", propDetectCharactersV2
    );
  }
  const prompt = propDetectCharactersV1.render({ allClips, targetIds, genre, characterDescriptions });
  return generateStructuredArrayWithRetry(
    CHARACTER_TASK, geminiApiKey, prompt, characterDetectionSchema, "characters", propDetectCharactersV1
  );
}

export async function POST(request: NextRequest) {
  try {
    const body: DetectRequest = await request.json();
    const { scenes, objectIds, characterIds, characterDescriptions, characterSourceFacts, targetIds, genre, customApiKey } = body;

    if (!scenes || !Array.isArray(scenes)) {
      return NextResponse.json(
        { error: "scenes is required and must be an array" },
        { status: 400 }
      );
    }

    // Support both new format (objectIds/characterIds) and legacy format (targetIds)
    const finalObjectIds = objectIds || targetIds || [];
    const finalCharacterIds = characterIds || [];

    if (finalObjectIds.length === 0 && finalCharacterIds.length === 0) {
      return NextResponse.json(
        { error: "At least one of objectIds or characterIds must be provided" },
        { status: 400 }
      );
    }

    // Each task that will run needs its provider's key (a caller's key is a Gemini key).
    const tasks = [
      ...(finalObjectIds.length > 0 ? [OBJECT_TASK] : []),
      ...(finalCharacterIds.length > 0 ? [CHARACTER_TASK] : []),
    ];
    const keyless = tasks.find((task) => !textApiKey(task, MODEL, customApiKey));
    if (keyless) {
      return NextResponse.json(
        { error: textKeyMissingMessage(keyless, MODEL) },
        { status: 500 }
      );
    }

    // #968: source facts are honoured only with the gate ON and at least one valid entry.
    const sanitizedFacts = process.env.NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS === "true"
      ? sanitizeSourceFacts(characterSourceFacts, finalCharacterIds)
      : {};
    const sourceFacts = Object.keys(sanitizedFacts).length > 0 ? sanitizedFacts : undefined;

    // Prepare clip data for analysis
    const allClips = scenes.flatMap((scene, sIdx) =>
      scene.clips.map((clip, cIdx) => ({
        clipId: `${sIdx + 1}-${cIdx + 1}`,
        story: clip.story,
        imagePrompt: clip.imagePrompt,
        ...(clip.refFileName ? { refFileName: clip.refFileName } : {}),
      }))
    );

    // Run detection for objects and characters (in parallel if both exist)
    const results: { objects: unknown[]; characters: unknown[] } = {
      objects: [],
      characters: [],
    };

    const promises: Promise<void>[] = [];
    const promptProvenance: PromptProvenance[] = [];

    if (finalObjectIds.length > 0) {
      promptProvenance.push(buildPromptProvenance(propDetectObjectsV1, resolveTextRoute(OBJECT_TASK, MODEL).model, STAGE));
      promises.push(
        detectObjects(customApiKey, allClips, finalObjectIds, genre).then((objs) => {
          results.objects = objs;
        })
      );
    }

    if (finalCharacterIds.length > 0) {
      promptProvenance.push(
        buildPromptProvenance(
          sourceFacts ? propDetectCharactersV2 : propDetectCharactersV1,
          resolveTextRoute(CHARACTER_TASK, MODEL).model,
          STAGE
        )
      );
      promises.push(
        detectCharacters(customApiKey, allClips, finalCharacterIds, genre, characterDescriptions, sourceFacts).then((chars) => {
          results.characters = chars;
        })
      );
    }

    await Promise.all(promises);

    // #840 — guarantee every all-variant family gets exactly one base character.
    results.characters = ensureFamilyHasBase(results.characters as VariantFlaggedCharacter[]);

    // #968 (FR3): the glossary's fact wins over whatever the model returned; no fact leaves
    // gender empty. V2 path only, so V1 behaviour is unchanged.
    if (sourceFacts) {
      results.characters = applySourceGender(results.characters as GenderedCharacter[], sourceFacts);
    }

    return NextResponse.json({ ...results, promptProvenance });
  } catch (error: unknown) {
    console.error("Error in generate_prop_sheet/detect API:", error);

    const errorMessage = String(error);
    if (
      errorMessage.includes("503") ||
      errorMessage.includes("overloaded") ||
      errorMessage.includes("UNAVAILABLE")
    ) {
      return NextResponse.json(
        {
          error:
            "The AI model is currently overloaded. Please try again in a few moments.",
        },
        { status: 503 }
      );
    }

    if (error instanceof Error) {
      return NextResponse.json({ error: error.message }, { status: 500 });
    }

    return NextResponse.json(
      { error: "An unexpected error occurred" },
      { status: 500 }
    );
  }
}
