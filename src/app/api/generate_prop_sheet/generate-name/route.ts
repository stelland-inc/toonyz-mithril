import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from "@/lib/ai/gemini";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { propNameV1 } from "@/lib/ai/prompts/prop-name";

const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "prompt_rewrite";
const STAGE = "generate-prop-name";
const MAX_LENGTH = 10;

interface GenerateNameRequest {
  description: string;
  category: "character" | "object" | "background";
  language?: "ko" | "en";
  customApiKey?: string;
}

// Server-side safety net in case the model doesn't follow the length
// instruction — the caller must never receive a name over MAX_LENGTH.
function hardTruncate(text: string): string {
  const trimmed = text.trim().replace(/^["'“”‘’]|["'“”‘’]$/g, "");
  return trimmed.length > MAX_LENGTH ? trimmed.slice(0, MAX_LENGTH) : trimmed;
}

export async function POST(request: NextRequest) {
  try {
    const body: GenerateNameRequest = await request.json();
    const { description, category, language, customApiKey } = body;

    if (!description || typeof description !== "string") {
      return NextResponse.json({ error: "description is required" }, { status: 400 });
    }
    if (category !== "character" && category !== "object" && category !== "background") {
      return NextResponse.json({ error: "category must be 'character', 'object' or 'background'" }, { status: 400 });
    }

    const apiKey = textApiKey(TASK, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json({ error: textKeyMissingMessage(TASK, MODEL) }, { status: 500 });
    }

    const prompt = propNameV1.render({ description, category, language: language === "ko" || language === "en" ? language : undefined });

    const { response, route, usage, attempts } = await callText(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: { parts: [{ text: prompt }] },
        config: { temperature: 0.6 },
      },
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: propNameV1.version,
      },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: category === "background" ? "bg_generate_name" : "prop_generate_name",
    });

    const text = response.text?.trim();
    if (!text) throw new Error("Empty response from AI");

    return NextResponse.json({ success: true, name: hardTruncate(text) });
  } catch (error: unknown) {
    console.error("Error generating prop name:", error);
    return NextResponse.json(
      { error: "Failed to generate name", details: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
