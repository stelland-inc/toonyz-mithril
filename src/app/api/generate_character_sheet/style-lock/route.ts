import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { characterStyleLockV1 } from "@/lib/ai/prompts/character-sheet";
import { normalizeStyleLock } from "@/lib/ai/styleLock";
import { recordTextCredit } from "@/lib/ai/recordCredit";

const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "prompt_rewrite";
const STAGE = "character-style-lock";

interface StyleLockRequest {
  text: string;
  customApiKey?: string;
}

/**
 * Derive hidden style-lock rules (genre / era feel / visual-world constraints)
 * from the story text. The client caches the result and the image routes
 * append it to their prompts; it is never rendered in the UI.
 */
export async function POST(request: NextRequest) {
  try {
    const body: StyleLockRequest = await request.json();
    const { text, customApiKey } = body;

    if (!text || typeof text !== "string") {
      return NextResponse.json(
        { error: "Text is required and must be a string" },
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

    const { response, route, usage, attempts } = await callText(TASK, {
      geminiApiKey: customApiKey,
      params: { model: MODEL, contents: characterStyleLockV1.render({ text }) },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: characterStyleLockV1.version },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: "character_style_lock",
    });

    const styleLock = normalizeStyleLock(response.text);
    if (!styleLock) {
      throw new Error("No style lock text from AI");
    }

    return NextResponse.json({ styleLock });
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/style-lock API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
