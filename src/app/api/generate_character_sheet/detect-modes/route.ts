import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { characterDetectModesV1 } from "@/lib/ai/prompts/character-sheet";
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "character_analysis";
const STAGE = "character-detect-modes";

interface DetectModesRequest {
  text: string;
  characterName: string;
}

interface DetectedMode {
  name: string;
  description: string;
  prompt: string;
}

const modesSchema = {
  type: Type.OBJECT,
  properties: {
    modes: {
      type: Type.ARRAY,
      description: "List of detected modes/variations for the character",
      items: {
        type: Type.OBJECT,
        properties: {
          name: {
            type: Type.STRING,
            description:
              'Mode name in format "CharacterName-Ch[Number]-[ModeName]" (e.g., "Elara-Ch8-Banquet", "Kael-Ch?-Childhood")',
          },
          description: {
            type: Type.STRING,
            description: "What makes this mode different from the default appearance",
          },
          prompt: {
            type: Type.STRING,
            description:
              "Visual prompt description for generating this mode (outfit, pose, setting details)",
          },
        },
        required: ["name", "description", "prompt"],
      },
    },
  },
};

/**
 * Detect character modes/variations from text
 *
 * Analyzes text to find:
 * - Costume/outfit changes
 * - Age variations (time skips)
 * - Transformation scenes
 * - Different emotional states with visual impact
 */
export async function POST(request: NextRequest) {
  try {
    const body: DetectModesRequest = await request.json();
    const { text, characterName } = body;

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
        { status: 400 }
      );
    }

    if (!characterName || typeof characterName !== "string") {
      return NextResponse.json(
        { error: "characterName is required and must be a string" },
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

    const prompt = characterDetectModesV1.render({ characterName, text });

    const { response, route } = await callText(TASK, {
      params: {
        model: MODEL,
        contents: prompt,
        config: {
          responseMimeType: "application/json",
          responseSchema: modesSchema,
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: characterDetectModesV1.version },
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("No response text from AI");
    }

    // Clean up markdown code blocks if present
    const jsonText = responseText.replace(/```json|```/g, "").trim();
    const result = JSON.parse(jsonText);

    return NextResponse.json({
      ...result,
      promptProvenance: buildPromptProvenance(characterDetectModesV1, route.model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/detect-modes API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}