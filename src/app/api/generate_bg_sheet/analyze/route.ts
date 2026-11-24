import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { recordTextCredit } from '@/lib/ai/recordCredit';
import { bgAnalyzeV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
const STAGE = "bg-analyze";

// One canonical location the model can match against.
// id = L_ prefixed variant id from the Stage-01 ID glossary.
interface GlossaryLocation {
  id: string;
  name: string;
  description?: string;
}

interface AnalyzeRequest {
  text: string;
  locationGlossary?: GlossaryLocation[];
}

const analysisSchema = {
  type: Type.OBJECT,
  properties: {
    backgrounds: {
      type: Type.ARRAY,
      description: "List of all distinct settings/locations.",
      items: {
        type: Type.OBJECT,
        properties: {
          name: {
            type: Type.STRING,
            description: "Name of the location or setting.",
          },
          description: {
            type: Type.STRING,
            description: "Detailed description of the setting.",
          },
          isNewLocation: {
            type: Type.BOOLEAN,
            description:
              "true if this background does NOT correspond to any entry in the existing location glossary; false if it matches one.",
          },
          matchedLocationId: {
            type: Type.STRING,
            description:
              "When isNewLocation is false, the L_ id of the matched glossary entry. Empty string when isNewLocation is true.",
          },
        },
        required: ["name", "description", "isNewLocation", "matchedLocationId"],
      },
    },
  },
};

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeRequest = await request.json();
    const { text, locationGlossary = [] } = body;

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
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

    const prompt = bgAnalyzeV1.render({ text, locationGlossary });

    const response = await callGeminiText({
      apiKey,
      params: {
        model: MODEL,
        contents: prompt,
        config: {
          responseMimeType: "application/json",
          responseSchema: analysisSchema,
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: bgAnalyzeV1.version },
    });

    await recordTextCredit({
      model: MODEL,
      usageMetadata: response.usageMetadata,
      jobType: "bg_analyze",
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
      promptProvenance: buildPromptProvenance(bgAnalyzeV1, MODEL, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/analyze API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
