import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { ACTIVE_CHARACTER_SHEET_PROMPT, characterAnalyzeV2 } from "@/lib/ai/prompts/character-sheet";
import { enforceSourceGender } from "@/lib/ai/sourceGender";
import { findSourceFact, sanitizeSourceFacts } from "@/app/api/generate_prop_sheet/detect/sourceFacts";
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "character_analysis";
const STAGE = "character-analyze";

interface AnalyzeRequest {
  text: string;
  /** #968: variantId -> gender the glossary read from the raw source; validated before use. */
  characterSourceFacts?: unknown;
}

const analysisSchema = {
  type: Type.OBJECT,
  properties: {
    characters: {
      type: Type.ARRAY,
      description: "List of all characters with dialogue.",
      items: {
        type: Type.OBJECT,
        properties: {
          name: {
            type: Type.STRING,
            description:
              "Character's name. If appearance/clothing changes, use format 'Name_Situation'.",
          },
          // New v1.6 fields for role & identity
          role: {
            type: Type.STRING,
            description:
              "Character's role in the story: 'protagonist', 'antagonist', 'supporting', or 'minor'.",
          },
          isProtagonist: {
            type: Type.BOOLEAN,
            description:
              "True ONLY for the main protagonist/hero of the story. There should typically be only one protagonist.",
          },
          age: {
            type: Type.STRING,
            description:
              "Character's age or age range (e.g., '25', 'early 20s', 'teenager', 'toddler').",
          },
          gender: {
            type: Type.STRING,
            description: "Character's gender (e.g., 'male', 'female', 'non-binary').",
          },
          traits: {
            type: Type.STRING,
            description:
              "Physical traits focusing on hair style, hair color, eye color, and distinctive features.",
          },
          // Existing description fields
          appearance: {
            type: Type.STRING,
            description: "Detailed physical appearance including face, body type, and distinguishing features.",
          },
          clothing: {
            type: Type.STRING,
            description: "Description of their attire including colors, style, and era.",
          },
          personality: {
            type: Type.STRING,
            description: "Key personality traits (summarize in 4-5 words).",
          },
          backgroundStory: {
            type: Type.STRING,
            description: "Relevant background, history, or role in the story.",
          },
        },
        required: [
          "name",
          "role",
          "isProtagonist",
          "age",
          "gender",
          "traits",
          "appearance",
          "clothing",
          "personality",
          "backgroundStory",
        ],
      },
    },
  },
};

// #968: same schema, with gender restricted to what the text shows and a verbatim quote for it.
const analysisSchemaV2 = {
  ...analysisSchema,
  properties: {
    characters: {
      ...analysisSchema.properties.characters,
      items: {
        ...analysisSchema.properties.characters.items,
        properties: {
          ...analysisSchema.properties.characters.items.properties,
          gender: {
            type: Type.STRING,
            enum: ["female", "male", "unknown"],
            description:
              "Decided only from the text (그녀, gendered titles, kinship terms, 그 as a pronoun). 'unknown' when the text gives no cue.",
          },
          genderEvidence: {
            type: Type.STRING,
            description:
              "Shortest phrase from the text showing the gender, copied exactly, at most 40 characters. Empty when gender is unknown.",
          },
        },
        required: [...analysisSchema.properties.characters.items.required, "genderEvidence"],
      },
    },
  },
};

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeRequest = await request.json();
    const { text, characterSourceFacts } = body;

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
        { status: 400 }
      );
    }

    const apiKey = textApiKey(TASK, MODEL);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    // #968: source-grounded gender and lasting-look rules, behind the same gate as the
    // glossary facts. OFF = the V1 request, unchanged.
    const sourceFacts = process.env.NEXT_PUBLIC_USE_CHARACTER_SOURCE_FACTS === "true";
    const template = sourceFacts ? characterAnalyzeV2 : ACTIVE_CHARACTER_SHEET_PROMPT;
    const prompt = template.render({ text });

    const { response, route } = await callText(TASK, {
      params: {
        model: MODEL,
        contents: prompt,
        config: {
          responseMimeType: "application/json",
          responseSchema: sourceFacts ? analysisSchemaV2 : analysisSchema,
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: template.version },
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("No response text from AI");
    }

    // Clean up markdown code blocks if present
    const jsonText = responseText.replace(/```json|```/g, "").trim();
    const result = JSON.parse(jsonText);

    if (sourceFacts && Array.isArray(result.characters)) {
      // The chapter this route reads is IdConverter output: nearly every 그녀/그 was replaced
      // by an ID tag, so the glossary's facts (read from the raw source) are authoritative
      // and keyed by the same IDs the characters are named with. A glossary "unknown" means
      // the source has no cue, so it blanks the gender too. A character with no fact falls
      // back to the text: the gender survives only with a verbatim quote that holds a cue.
      // Unset is "" and the quote is dropped from the response.
      const raw = characterSourceFacts && typeof characterSourceFacts === "object" ? characterSourceFacts : {};
      const facts = sanitizeSourceFacts(raw, Object.keys(raw));
      for (const character of result.characters as Array<Record<string, unknown>>) {
        const fact = typeof character.name === "string" ? findSourceFact(facts, character.name) : undefined;
        character.gender = fact
          ? fact.gender === "female" || fact.gender === "male" ? fact.gender : ""
          : enforceSourceGender(character.gender, character.genderEvidence, text.substring(0, 30000));
        delete character.genderEvidence;
      }
    }

    return NextResponse.json({
      ...result,
      promptProvenance: buildPromptProvenance(template, route.model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/analyze API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
