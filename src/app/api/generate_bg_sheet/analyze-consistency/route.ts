import { NextRequest, NextResponse } from "next/server";
import { callGeminiText, normalizeGeminiError } from '@/lib/ai/gemini';
import { bgAnalyzeConsistencyV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
const STAGE = "bg-analyze-consistency";

interface AnalyzeConsistencyRequest {
  imageBase64: string;
}

export async function POST(request: NextRequest) {
  try {
    const body: AnalyzeConsistencyRequest = await request.json();
    const { imageBase64 } = body;

    if (!imageBase64 || typeof imageBase64 !== "string") {
      return NextResponse.json(
        { error: "imageBase64 is required and must be a string" },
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

    const prompt = bgAnalyzeConsistencyV1.render();

    const response = await callGeminiText({
      apiKey,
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
      },
      meta: {
        stage: STAGE,
        routeKind: 'direct',
        promptVersion: bgAnalyzeConsistencyV1.version,
      },
    });

    const analysis = response.text || "";

    return NextResponse.json({
      analysis,
      promptProvenance: buildPromptProvenance(bgAnalyzeConsistencyV1, MODEL, STAGE),
    });
  } catch (error: unknown) {
    console.error(
      "Error in generate_bg_sheet/analyze-consistency API:",
      error
    );
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
