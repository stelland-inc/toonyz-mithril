import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI, Type } from "@google/genai";

interface AnalyzeGlossaryRequest {
  text?: string;
  fileUri?: string;
  apiKey?: string;
}

interface Variant {
  id: string;
  description: string;
  tags: string[];
}

interface Entity {
  name: string;
  type: 'CHARACTER' | 'ITEM' | 'LOCATION';
  role: 'main' | 'supporting' | 'extra';
  variants: Variant[];
}

interface AnalysisResponse {
  entities: Entity[];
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

async function analyzeGlossary(
  input: { fileUri?: string; text?: string },
  apiKey: string
): Promise<Entity[]> {
  const ai = new GoogleGenAI({ apiKey });

  const systemInstruction = `
You are a professional storyboard script analyzer for Webnovels.
Read the provided webnovel text/file.

Your goal is to identify all narratively significant entities and classify each one by role.

## What to Extract

1. **Characters** — all named characters who have any narrative significance (see role criteria below)
2. **Recurrent/Symbolic Items** — specific named objects with narrative weight (weapons, artifacts, heirlooms, e.g. 'Crystal Ball', 'Demon Sword')
3. **Locations** — named places that recur or matter to the plot

For each entity, identify its **Variants** based on persistent, storyboard-relevant visual appearance changes that are clearly supported by the text.

## Variant Rules (CRITICAL)

A variant = a stable visual design bucket that a storyboard artist must draw differently and consistently across scenes.

ONLY create a new variant for:
- Age change (child vs. adult, before/after time-skip)
- Distinct recurring outfit/uniform mode (school uniform vs. battle armor, police uniform vs. casual clothes)
- Major physical transformation (human vs. undead, before/after curse)
- Regression/reincarnation split (before death vs. after return)
- Clearly separated life eras or status phases that the text repeatedly distinguishes visually

DO NOT create variants for:
- Emotions (angry, crying, happy)
- Actions or poses (running, fighting, sitting)
- Scene-specific states (drunk, tired, scared)
- Temporary injuries (bleeding, bruised) unless the injury is a permanent defining trait
- One-off wardrobe changes that are not reused and do not define a stable visual mode

## CRITICAL SPLITTING RULE

- If the text clearly supports two recurring present-day looks for the same character, keep them as separate variants instead of collapsing them into a generic PRESENT bucket.
- Example: if a character repeatedly appears in police uniform and also repeatedly appears in casual clothes, create both \`C_NAME_PRESENT_POLICE\` and \`C_NAME_PRESENT_CASUAL\`.
- Use a generic PRESENT/base variant only when the text does NOT support a reliable, recurring subdivision.

If evidence is weak or only appears once, map back to the nearest persistent variant. Temporary contextual states always collapse to the nearest persistent variant.

Examples of CORRECT behavior:
- "Angry John" → JOHN (base variant, not a new ID)
- "Running Elisa" → ELISA_PRESENT (base variant, not a new ID)
- "John as a child" → JOHN_CHILD (new variant: age is persistent)
- "Elisa before execution" → ELISA_BEFORE (new variant: different life-phase)

## Role Classification (CRITICAL — use narrative relevance, NOT appearance frequency)

Assign a \`role\` to every CHARACTER entity:

- **main**: Protagonist, central antagonist, or primary POV character. The story revolves around them.
- **supporting**: Named character who meaningfully affects the plot, relationships, or character development — even if they appear infrequently. Includes: mentors, key allies, rivals, love interests, catalysts for major events, characters with speaking roles who drive scenes.
- **extra**: Truly interchangeable background figures — unnamed guards, anonymous crowd members, one-line servants with zero narrative impact.

**IMPORTANT**: Low appearance frequency does NOT make a character an extra. A character who appears only once but delivers a pivotal revelation, triggers a regression, or is the target of the protagonist's quest MUST be classified as \`supporting\` or \`main\`. When in doubt, prefer \`supporting\` over \`extra\`.

The \`role\` field only applies to CHARACTER entities. Omit it for ITEM and LOCATION.

## ID & Description Format

For each variant, assign a CAPITALIZED_SNAKE_CASE_ID with an entity type prefix:
- Characters → C_ prefix (e.g. C_ELISA_PRESENT)
- Items/Props → I_ prefix (e.g. I_DEMON_SWORD)
- Locations → L_ prefix (e.g. L_CAPITAL_CITY)

CRITICAL INSTRUCTION:
The 'description' field for each variant MUST be written in KOREAN (Hangul).
Keep the Korean description concise and summarized.

Example:
- Character: Elisa (role: main)
  - Variant: 30 years old, before death -> C_ELISA_BEFORE_30 (description: "30세, 처형 직전, 후회로 가득 찬 모습")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습")
- Item: Demon Sword
  - Variant: base form -> I_DEMON_SWORD (description: "마검, 기본 형태")
- Location: Capital City
  - Variant: present -> L_CAPITAL_CITY (description: "제국 수도, 현재")

Return a JSON object containing a list of entities.
`;

  const parts: Array<{ text: string } | { fileData: { fileUri: string; mimeType: string } }> = [
    { text: systemInstruction }
  ];

  if (input.fileUri) {
    parts.push({ fileData: { fileUri: input.fileUri, mimeType: 'text/plain' } });
  } else if (input.text) {
    // Limit to ~800k characters to be safe (approx 200k tokens)
    parts.push({ text: `TEXT CONTENT:\n${input.text.substring(0, 800000)}` });
  } else {
    throw new Error("No input provided for analysis");
  }

  const response = await generateContentWithRetry(ai, {
    model: MODEL_NAME,
    contents: [{ role: 'user', parts }],
    config: {
      responseMimeType: "application/json",
      responseSchema: {
        type: Type.OBJECT,
        properties: {
          entities: {
            type: Type.ARRAY,
            items: {
              type: Type.OBJECT,
              properties: {
                name: { type: Type.STRING },
                type: { type: Type.STRING, enum: ['CHARACTER', 'ITEM', 'LOCATION'] },
                role: { type: Type.STRING, enum: ['main', 'supporting', 'extra'] },
                variants: {
                  type: Type.ARRAY,
                  items: {
                    type: Type.OBJECT,
                    properties: {
                      id: { type: Type.STRING, description: "Capitalized Unique ID like ELISA_PRESENT" },
                      description: { type: Type.STRING, description: "Description in Korean" },
                      tags: { type: Type.ARRAY, items: { type: Type.STRING } }
                    },
                    required: ['id', 'description']
                  }
                }
              },
              required: ['name', 'type', 'variants']
            }
          }
        },
        required: ['entities']
      }
    }
  });

  const responseText = response.text?.trim();
  if (!responseText) {
    throw new Error("Empty response from Gemini API");
  }

  const result = JSON.parse(responseText) as AnalysisResponse;
  return result.entities || [];
}

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeGlossaryRequest = await request.json();
    const { text, fileUri, apiKey } = body;

    const effectiveApiKey = apiKey || process.env.GEMINI_API_KEY;
    if (!effectiveApiKey) {
      return NextResponse.json(
        { error: "API key is required. Please provide an API key or configure GEMINI_API_KEY." },
        { status: 400 }
      );
    }

    if (!text && !fileUri) {
      return NextResponse.json(
        { error: "Either text or fileUri is required" },
        { status: 400 }
      );
    }

    const entities = await analyzeGlossary({ text, fileUri }, effectiveApiKey);

    return NextResponse.json({ entities });
  } catch (error: unknown) {
    console.error("Error in analyze-glossary API:", error);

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
