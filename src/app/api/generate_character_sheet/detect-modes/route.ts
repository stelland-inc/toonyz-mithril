import { NextRequest, NextResponse } from "next/server";
import { GoogleGenAI, Type } from "@google/genai";
import { characterDetectModesV1 } from "@/lib/ai/prompts/character-sheet";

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

    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const ai = new GoogleGenAI({ apiKey });

    const prompt = characterDetectModesV1.render({ characterName, text });

    const response = await ai.models.generateContent({
      model: "gemini-2.5-flash",
      contents: prompt,
      config: {
        responseMimeType: "application/json",
        responseSchema: modesSchema,
      },
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      throw new Error("No response text from AI");
    }

    // Clean up markdown code blocks if present
    const jsonText = responseText.replace(/```json|```/g, "").trim();
    const result = JSON.parse(jsonText);

    return NextResponse.json(result);
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/detect-modes API:", error);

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