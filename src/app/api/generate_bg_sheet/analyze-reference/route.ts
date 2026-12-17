import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { bgAnalyzeReferenceV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "image_analysis";
const STAGE = "bg-analyze-reference";

interface AnalyzeReferenceRequest {
  imageBase64: string;
  customApiKey?: string;
}

// Schema for structured reference analysis output
const referenceAnalysisSchema = {
  type: Type.OBJECT,
  properties: {
    floorType: {
      type: Type.STRING,
      description: "Material of floor (interior) or ground (exterior). E.g., 'wooden floor', 'grassy ground', 'marble tiles'."
    },
    rightObject: {
      type: Type.STRING,
      description: "Primary object visible on the RIGHT side (e.g., window, door, bookshelf, tree)."
    },
    leftObject: {
      type: Type.STRING,
      description: "Primary object visible on the LEFT side."
    },
    rearObject: {
      type: Type.STRING,
      description: "Primary object visible in the REAR (center back)."
    },
    ceilingObject: {
      type: Type.STRING,
      description: "Prominent object in CEILING or SKY (e.g., chandelier, clouds, beams)."
    },
    topLeftObject: {
      type: Type.STRING,
      description: "Prominent object in TOP LEFT diagonal (high up)."
    },
    topRightObject: {
      type: Type.STRING,
      description: "Prominent object in TOP RIGHT diagonal (high up)."
    },
  },
  required: ["floorType", "rightObject", "leftObject", "rearObject", "ceilingObject", "topLeftObject", "topRightObject"]
};

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeReferenceRequest = await request.json();
    const { imageBase64, customApiKey } = body;

    if (!imageBase64 || typeof imageBase64 !== "string") {
      return NextResponse.json(
        { error: "imageBase64 is required and must be a string" },
        { status: 400 }
      );
    }

    const apiKey = textApiKey(TASK, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: textKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const prompt = bgAnalyzeReferenceV1.render();

    const { response, route } = await callText(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: [
          {
            inlineData: {
              mimeType: "image/jpeg",
              data: imageBase64,
            },
          },
          { text: prompt },
        ],
        config: {
          responseMimeType: "application/json",
          responseSchema: referenceAnalysisSchema,
        },
      },
      meta: {
        stage: STAGE,
        routeKind: 'direct',
        promptVersion: bgAnalyzeReferenceV1.version,
      },
    });

    const text = response.text;
    if (!text) {
      throw new Error("No analysis returned from AI");
    }

    const analysis = JSON.parse(text);

    return NextResponse.json({
      analysis,
      promptProvenance: buildPromptProvenance(bgAnalyzeReferenceV1, route.model, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/analyze-reference API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}