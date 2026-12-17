import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";

import * as Sentry from "@sentry/nextjs";

const MODEL = "gemini-3.8-flash";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "character_analysis";

interface RepairRequest {
  sourceText: string;
  adaptedScenes: { sceneTitle: string; narrativeBeat: string; charactersFeatured: string[] }[];
  characters: { name: string; description: string }[];
}

export async function POST(request: NextRequest) {
  // Routing and the key are checked inside a try, so a routing setting that cannot be followed answers JSON 500.
  try {
    if (!textApiKey(TASK, MODEL)) {
      return NextResponse.json({ error: textKeyMissingMessage(TASK, MODEL) }, { status: 500 });
    }
  } catch (err) {
    Sentry.captureException(err);
    console.error("[datasets] AI routing error:", err);
    return NextResponse.json({ error: err instanceof Error ? err.message : "AI routing error" }, { status: 500 });
  }

  const body: RepairRequest = await request.json();
  const { sourceText, adaptedScenes, characters } = body;

  if (characters.length === 0) {
    return NextResponse.json({ repairs: [] });
  }

  const systemInstruction = `You are fixing character arc fields in a storyboard dataset.

For each character, provide corrected values for:
- want: The character's primary external goal — what they are actively trying to achieve in this story. One concise sentence, specific and grounded in the source text.
- need: The character's psychological gap or internal flaw — what they truly need to grow, meaningfully different from their want. One concise sentence.

If there is not enough information in the source text to determine a field, return an empty string.`;

  const scenesSummary = adaptedScenes
    .map(
      s =>
        `- ${s.sceneTitle}: ${s.narrativeBeat}${s.charactersFeatured.length ? ` (characters: ${s.charactersFeatured.join(", ")})` : ""}`,
    )
    .join("\n") || "(none)";

  const charactersList = characters
    .map(c => `Name: ${c.name}\nDescription: ${c.description}`)
    .join("\n\n");

  const contents = `SOURCE TEXT (excerpt):
${sourceText.slice(0, 2500)}

ADAPTED SCENES SUMMARY:
${scenesSummary}

CHARACTERS TO REPAIR:
${charactersList}

Return corrected want and need for each character.`;

  const responseSchema = {
    type: Type.OBJECT,
    properties: {
      repairs: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            name: { type: Type.STRING },
            want: { type: Type.STRING },
            need: { type: Type.STRING },
          },
          required: ["name", "want", "need"],
        },
      },
    },
    required: ["repairs"],
  };

  try {
    // One attempt, as the direct SDK call made before the move.
    const { response, route, usage, attempts } = await callText(TASK, {
      params: {
        model: MODEL,
        contents,
        config: {
          systemInstruction,
          responseMimeType: "application/json",
          responseSchema,
        },
      },
      maxRetries: 1,
      meta: { stage: "dataset_repair", routeKind: "direct" },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: "dataset_repair",
    });

    const text = response.text?.trim();
    if (!text) {
      return NextResponse.json({ error: "Empty response from Gemini API" }, { status: 500 });
    }

    const data = JSON.parse(text) as { repairs: { name: string; want: string; need: string }[] };
    return NextResponse.json({ repairs: data.repairs ?? [] });
  } catch (err) {
    Sentry.captureException(err);
    console.error("[datasets/repair] AI error:", err);
    return NextResponse.json({ error: "Repair failed" }, { status: 500 });
  }
}
