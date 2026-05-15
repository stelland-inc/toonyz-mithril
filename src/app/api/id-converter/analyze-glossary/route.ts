import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI, Type } from "@google/genai";

interface AnalyzeGlossaryRequest {
  text?: string;
  fileUri?: string;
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

Your goal is to identify storyboard-relevant entities and classify each character by narrative role.

## What to Extract

1. **Characters** — all named or visually recurring characters needed for storyboard continuity. Include protagonists, plot-relevant characters, and minor/background characters that appear as identifiable people (named servants, guards, classmates, crowd leaders, recurring attendants, "Guard A" style labels). Do not include completely generic crowds with no stable identity.
2. **Recurrent/Symbolic Items** — specific named objects with narrative weight (weapons, artifacts, heirlooms, e.g. 'Crystal Ball', 'Demon Sword')
3. **Locations** — named places that recur or matter to the plot

For each entity, identify its **Variants** based on persistent, storyboard-relevant visual appearance changes that are clearly supported by the text.

## Variant Rules (CRITICAL)

A variant = a stable visual design bucket that a storyboard artist must draw differently and consistently across scenes.

ONLY create a new variant for:
- Age change across distinct life stages: young child (0–6), pre-teen (7–11), teenager (12–17), young adult (18–29), middle-aged (30–55), elderly (56+). Only split into a new variant if the character is portrayed in a meaningfully different life stage.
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
- "John as a 7-year-old" → JOHN_CHILD (new variant: age is persistent; ageCategory: pre_teen)
- "Elisa before execution at 30" → ELISA_BEFORE (new variant: different life-phase; ageCategory: young_adult)
- "Grandpa Wei in his youth" → WEI_YOUNG vs WEI_ELDERLY (two distinct life stages)

## Role Classification (CRITICAL — use narrative relevance, NOT appearance frequency)

Assign a \`role\` to every CHARACTER entity using this two-step process:

**Step 1 — Identify protagonists (main)**
Ask: "Who is this story fundamentally *about*?" Limit to 1–3 characters maximum.
- **main**: Protagonist(s) and co-protagonists whose growth, goals, or fate the central narrative arc revolves around. Usually the POV character and their closest narrative counterpart (e.g. primary love interest, co-hero). If the story could still exist without this character, they are NOT main.
- Note: Central antagonists are \`supporting\` unless the story is told from their POV. Being the villain does not make someone main.
- **Tiebreaker**: When uncertain between \`main\` and \`supporting\`, always assign \`supporting\`.

**Step 2 — Split remaining characters into supporting vs extra**
- **supporting**: Characters who meaningfully affect the plot, relationships, or protagonist's development — mentors, key allies, recurring rivals, love interests, catalysts for major events. Includes characters with speaking roles only when those lines drive scenes, reveal important information, or shape the protagonist's decisions.
- **extra**: Minor/background characters with no lasting narrative consequence — named servants, guards, classmates, crowd members, attendants, clerks, messengers, or one-scene bystanders. If the character could be replaced by any generic NPC with no story consequence, they are \`extra\`, even if they have a name or a short speaking line.

**IMPORTANT**: Low appearance frequency does NOT make a character \`extra\`. A character who appears once but triggers a key plot event is \`supporting\`. However, being important in one scene does not make someone \`main\` — ask whether the story is fundamentally *about* them.
Do not promote a character to \`supporting\` merely because they are named, have dialogue, or appear near the protagonist. Promote only when they change decisions, reveal key plot information, cause major consequences, or recur with relationship/plot weight.

The \`role\` field only applies to CHARACTER entities. For ITEM and LOCATION, set \`role\` to \`extra\` as a schema placeholder; it will be ignored after parsing.

## ID & Description Format

For each variant, assign a CAPITALIZED_SNAKE_CASE_ID with an entity type prefix:
- Characters → C_ prefix (e.g. C_ELISA_PRESENT)
- Items/Props → I_ prefix (e.g. I_DEMON_SWORD)
- Locations → L_ prefix (e.g. L_CAPITAL_CITY)

For age-differentiated CHARACTER variants, include a life-stage suffix in the ID:
- _CHILD (young child, 0–6), _PRETEEN (pre-teen, 7–11), _TEEN (teenager, 12–17), _YOUNG (young adult, 18–29), _ADULT or _PRESENT (middle-aged, 30–55), _ELDER (elderly, 56+)

For each CHARACTER variant, populate the 'ageCategory' field using one of these exact values:
- "young_child" (0–6), "pre_teen" (7–11), "teenager" (12–17), "young_adult" (18–29), "middle_aged" (30–55), "elderly" (56+)
- If the character's age is unknown or irrelevant (ITEM/LOCATION), omit the field entirely.

CRITICAL INSTRUCTION:
The 'description' field for each variant MUST be written in KOREAN (Hangul).
Keep the Korean description concise and summarized.

Example:
- Character: Elisa (role: main)
  - Variant: 30 years old, before death -> C_ELISA_BEFORE (description: "30세, 처형 직전, 후회로 가득 찬 모습", ageCategory: "young_adult")
  - Variant: 20 years old, current time -> C_ELISA_PRESENT (description: "20세, 회귀 후, 결의에 찬 모습", ageCategory: "young_adult")
- Character: Gate Guard (role: extra)
  - Variant: palace gate guard -> C_GATE_GUARD (description: "황궁 문지기, 단역 배경 인물")
- Character: Grandpa Wei
  - Variant: youth flashback -> C_WEI_YOUNG (description: "20대, 젊은 시절 회상", ageCategory: "young_adult")
  - Variant: present day -> C_WEI_ELDER (description: "70대, 노인, 현재", ageCategory: "elderly")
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
  const entities = result.entities || [];
  // Strip ageCategory from non-CHARACTER variants (model may hallucinate it for items/locations)
  for (const entity of entities) {
    if (entity.type !== 'CHARACTER') {
      delete (entity as Partial<Entity>).role;
      for (const variant of entity.variants) {
        delete (variant as Partial<Variant>).ageCategory;
      }
    }
  }
  return entities;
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
