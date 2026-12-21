import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from "@/lib/ai/gemini";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { mangaDetectCharacterBboxV1 } from '@/lib/ai/prompts/manga';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "character_bbox";
const STAGE = "manga-detect-character-bbox";

interface DetectCharacterBboxRequest {
  image: string; // base64 jpeg of the panel crop
  character_name: string;
  character_description?: string;
  apiKey?: string;
}

interface DetectCharacterBboxResponse {
  success: boolean;
  box_2d: number[] | null;
  error?: string;
}

const bboxSchema = {
  type: Type.OBJECT,
  properties: {
    found: {
      type: Type.BOOLEAN,
      description: "Whether the character was found in the image",
    },
    box_2d: {
      type: Type.ARRAY,
      description: "Bounding box [ymin, xmin, ymax, xmax] in 0-1000 scale",
      items: { type: Type.NUMBER },
    },
  },
  required: ["found", "box_2d"],
};

export async function POST(request: NextRequest): Promise<NextResponse<DetectCharacterBboxResponse>> {
  try {
    const body: DetectCharacterBboxRequest = await request.json();
    const { image, character_name, character_description, apiKey: customApiKey } = body;

    // description is optional — manually added (custom) characters may have none.
    if (!image || !character_name) {
      return NextResponse.json(
        { success: false, box_2d: null, error: "image and character_name are required" },
        { status: 400 }
      );
    }

    const apiKey = textApiKey(TASK, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { success: false, box_2d: null, error: textKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const prompt = mangaDetectCharacterBboxV1.render({
      characterName: character_name,
      characterDescription: character_description,
    });

    const { response, route, usage, attempts } = await callText(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: {
          parts: [
            { inlineData: { data: image, mimeType: "image/jpeg" } },
            { text: prompt },
          ],
        },
        config: {
          responseMimeType: "application/json",
          responseSchema: bboxSchema,
          temperature: 0.1,
        },
      },
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: mangaDetectCharacterBboxV1.version,
      },
    });

    void recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: "manga_detect_character_bbox",
    });

    const responseText = response.text?.trim();
    if (!responseText) {
      return NextResponse.json({ success: false, box_2d: null, error: "No response from AI" }, { status: 500 });
    }

    const result = JSON.parse(responseText.replace(/```json|```/g, "").trim()) as {
      found: boolean;
      box_2d: number[];
    };

    if (!result.found || !Array.isArray(result.box_2d) || result.box_2d.length !== 4) {
      return NextResponse.json({
        success: true,
        box_2d: null,
        promptProvenance: buildPromptProvenance(mangaDetectCharacterBboxV1, route.model, STAGE),
      });
    }

    return NextResponse.json({
      success: true,
      box_2d: result.box_2d,
      promptProvenance: buildPromptProvenance(mangaDetectCharacterBboxV1, route.model, STAGE),
    });
  } catch (error: unknown) {
    console.error("[detect-character-bbox] Error:", error);
    return NextResponse.json(
      { success: false, box_2d: null, error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
