import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI, Type } from "@google/genai";

interface AnalyzeEntityRequest {
  text: string;
  entityName: string;
  apiKey?: string;
}

type AgeCategory = 'young_child' | 'pre_teen' | 'teenager' | 'young_adult' | 'middle_aged' | 'elderly';

interface Variant {
  id: string;
  description: string;
  tags: string[];
  ageCategory?: AgeCategory;
}

interface Entity {
  name: string;
  type: 'CHARACTER' | 'ITEM' | 'LOCATION';
  role: 'main' | 'supporting' | 'extra';
  variants: Variant[];
}

const MODEL_NAME = 'gemini-2.5-flash';

async function generateContentWithRetry(
  ai: GoogleGenAI,
  params: Parameters<GoogleGenAI["models"]["generateContent"]>[0],
  maxRetries = 3,
  initialDelay = 2000
): Promise<Awaited<ReturnType<GoogleGenAI["models"]["generateContent"]>>> {
  let lastError: unknown;
  let delay = initialDelay;

  for (let i = 0; i < maxRetries; i++) {
    try {
      return await ai.models.generateContent(params);
    } catch (error: unknown) {
      lastError = error;
      const errorMessage = String(error);
      if (
        errorMessage.includes("503") ||
        errorMessage.includes("overloaded") ||
        errorMessage.includes("UNAVAILABLE")
      ) {
        if (i < maxRetries - 1) {
          console.warn(
            `Attempt ${i + 1} failed due to model overload. Retrying in ${delay}ms...`
          );
          await new Promise((resolve) => setTimeout(resolve, delay));
          delay *= 2;
        }
      } else {
        throw error;
      }
    }
  }
  console.error("All retry attempts failed.");
  throw lastError;
}

async function analyzeSpecificEntity(
  text: string,
  entityName: string,
  apiKey: string
): Promise<Entity | null> {
  const ai = new GoogleGenAI({ apiKey });

  const systemInstruction = `
Task: Search the provided Webnovel text for a SPECIFIC missing entity and analyze it.

Target Entity Name: "${entityName}"

1. Search the text for this character, item, or location.
2. Identify its type (CHARACTER, ITEM, or LOCATION).
3. If the entity is a CHARACTER, assign its narrative role:
   - main: protagonist or co-protagonist whose growth, goals, or fate the central narrative arc revolves around. Limit to 1-3 characters; central antagonists are supporting unless the story is told from their POV.
   - supporting: character who meaningfully affects the plot, relationships, or protagonist's development. Speaking lines count only when they drive scenes, reveal important information, or shape decisions.
   - extra: minor/background character with no lasting narrative consequence, such as a named servant, guard, classmate, attendant, clerk, messenger, crowd member, or one-scene bystander. If they could be replaced by any generic NPC with no story consequence, they are extra, even if named or given a short line.
   Do not promote a character to supporting merely because they are named, have dialogue, or appear near the protagonist.
   For ITEM and LOCATION entities, set role to "extra" as a schema placeholder; it will be ignored after parsing.
4. Identify "Variants" based on persistent, storyboard-relevant visual appearance changes that are clearly supported by the text.
   ONLY create a new variant for: age change across distinct life stages, distinct recurring outfit/uniform mode, major physical transformation (e.g. undead, curse), regression/reincarnation split, or clearly separated life/status phases that are repeatedly distinguished visually.
   Age life stages: young child (0–6), pre-teen (7–11), teenager (12–17), young adult (18–29), middle-aged (30–55), elderly (56+). Only split into a new variant if the character is clearly portrayed in a different life stage.
   DO NOT create variants for: emotions, actions/poses, scene-specific states (drunk, tired, scared), temporary injuries, or one-off wardrobe changes that do not define a stable visual mode.
   If the text clearly supports two recurring present-day looks for the same character, keep them separate instead of collapsing them into a generic PRESENT bucket.
   Example: recurring police-uniform scenes plus recurring off-duty scenes -> C_NAME_PRESENT_POLICE and C_NAME_PRESENT_CASUAL.
   Use a generic PRESENT/base variant only when the text does NOT support a reliable, recurring subdivision.
   If evidence is weak or appears only once, map back to the nearest persistent variant -> "Angry John" -> JOHN, "Running Elisa" -> ELISA_PRESENT.
5. Assign CAPITALIZED_SNAKE_CASE_ID for each variant with an entity type prefix:
   - Characters -> C_ prefix (e.g. C_ELISA_PRESENT)
   - Items/Props -> I_ prefix (e.g. I_DEMON_SWORD)
   - Locations -> L_ prefix (e.g. L_CAPITAL_CITY)
   For age-differentiated CHARACTER variants, use life-stage suffixes: _CHILD (0–6), _PRETEEN (7–11), _TEEN (12–17), _YOUNG (18–29), _ADULT/_PRESENT (30–55), _ELDER (56+).
6. Write descriptions in KOREAN (Hangul), concise and summarized.
7. For each CHARACTER variant, populate 'ageCategory' using exactly one of: "young_child", "pre_teen", "teenager", "young_adult", "middle_aged", "elderly". Omit for ITEM/LOCATION variants and when the character's age is genuinely unknown.

Return a JSON object containing the 'entity' details.
If the entity is not found in the text at all, return null for the entity field.
`;

  const response = await generateContentWithRetry(ai, {
    model: MODEL_NAME,
    contents: [
      {
        role: 'user',
        parts: [
          { text: systemInstruction },
          { text: `TEXT CONTENT:\n${text.substring(0, 800000)}` }
        ]
      }
    ],
    config: {
      responseMimeType: "application/json",
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          entity: {
            type: Type.OBJECT,
            nullable: true,
            properties: {
              name: { type: Type.STRING },
              type: { type: Type.STRING, enum: ['CHARACTER', 'ITEM', 'LOCATION'] },
              role: { type: Type.STRING, enum: ['main', 'supporting', 'extra'] },
              variants: {
                type: Type.ARRAY,
                items: {
                  type: Type.OBJECT,
                  properties: {
                    id: { type: Type.STRING },
                    description: { type: Type.STRING, description: "Description in Korean" },
                    tags: { type: Type.ARRAY, items: { type: Type.STRING } },
                    ageCategory: {
                      type: Type.STRING,
                      enum: ['young_child', 'pre_teen', 'teenager', 'young_adult', 'middle_aged', 'elderly'],
                      description: "Life stage of the character at this variant. Omit for ITEM/LOCATION."
                    }
                  },
                  required: ['id', 'description']
                }
              }
            },
            required: ['name', 'type', 'role', 'variants']
          }
        }
      }
    }
  });

  const responseText = response.text?.trim();
  if (!responseText) {
    throw new Error("Empty response from Gemini API");
  }

  const result = JSON.parse(responseText);
  const entity: Entity | null = result.entity || null;
  // Strip ageCategory from non-CHARACTER variants
  if (entity && entity.type !== 'CHARACTER') {
    delete (entity as Partial<Entity>).role;
    for (const variant of entity.variants) {
      delete (variant as Partial<Variant>).ageCategory;
    }
  }
  return entity;
}

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeEntityRequest = await request.json();
    const { text, entityName, apiKey } = body;

    const effectiveApiKey = apiKey || process.env.GEMINI_API_KEY;
    if (!effectiveApiKey) {
      return NextResponse.json(
        { error: "API key is required. Please provide an API key or configure GEMINI_API_KEY." },
        { status: 400 }
      );
    }

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
        { status: 400 }
      );
    }

    if (!entityName || typeof entityName !== "string") {
      return NextResponse.json(
        { error: "Entity name is required and must be a string" },
        { status: 400 }
      );
    }

    const entity = await analyzeSpecificEntity(text, entityName, effectiveApiKey);

    return NextResponse.json({ entity });
  } catch (error: unknown) {
    console.error("Error in analyze-entity API:", error);

    const errorMessage = String(error);
    if (
      errorMessage.includes("503") ||
      errorMessage.includes("overloaded") ||
      errorMessage.includes("UNAVAILABLE")
    ) {
      return NextResponse.json(
        { error: "The AI model is currently overloaded. Please try again later." },
        { status: 503 }
      );
    }

    const message = error instanceof Error ? error.message : "Unknown error";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
