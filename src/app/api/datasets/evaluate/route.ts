import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callText, textApiKey, textKeyMissingMessage } from "@/lib/ai/textRouter";
import type { CharacterEvaluation } from "@/components/Mithril/services/datasets/types";
import { recordTextCredit } from "@/lib/ai/recordCredit";

import * as Sentry from "@sentry/nextjs";

const MODEL = "gemini-3.8-flash";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "judge";

interface EvaluateRequest {
  sourceText: string;
  adaptedScenes: { sceneTitle: string; narrativeBeat: string; charactersFeatured: string[] }[];
  characters: { name: string; description: string; want: string; need: string }[];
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

  const body: EvaluateRequest = await request.json();
  const { sourceText, adaptedScenes, characters } = body;

  if (characters.length === 0) {
    return NextResponse.json({ perCharacter: [] });
  }

  const systemInstruction = `You are a dataset quality evaluator for AI-generated storyboard scripts. Your job is to check whether character arc fields (want, need) accurately reflect the source text.

Scoring rules:
- wantScore 1: want is empty, completely wrong, or unrelated to what the character actually does in the source
- wantScore 2: want is plausible but vague, generic, or only partially correct
- wantScore 3: want is accurate, specific, and grounded in what the character actively pursues in the source text
- needScore 1: need is empty, a synonym of want, or completely wrong
- needScore 2: need represents a psychological gap but is vague or weakly supported by the source
- needScore 3: need is clearly different from want, represents a real internal flaw or growth area, grounded in the source`;

  const scenesSummary = adaptedScenes
    .map(
      s =>
        `- ${s.sceneTitle}: ${s.narrativeBeat}${s.charactersFeatured.length ? ` (characters: ${s.charactersFeatured.join(", ")})` : ""}`,
    )
    .join("\n") || "(none)";

  const charactersList = characters
    .map(c => `Name: ${c.name}\nDescription: ${c.description}\nGenerated want: "${c.want}"\nGenerated need: "${c.need}"`)
    .join("\n\n");

  const contents = `SOURCE TEXT (excerpt):
${sourceText.slice(0, 2500)}

ADAPTED SCENES SUMMARY:
${scenesSummary}

CHARACTERS TO EVALUATE:
${charactersList}

Evaluate each character's want and need fields. Return JSON.`;

  const responseSchema = {
    type: Type.OBJECT,
    properties: {
      perCharacter: {
        type: Type.ARRAY,
        items: {
          type: Type.OBJECT,
          properties: {
            name: { type: Type.STRING },
            wantScore: { type: Type.INTEGER, description: "1, 2, or 3" },
            needScore: { type: Type.INTEGER, description: "1, 2, or 3" },
            issues: { type: Type.ARRAY, items: { type: Type.STRING } },
          },
          required: ["name", "wantScore", "needScore", "issues"],
        },
      },
    },
    required: ["perCharacter"],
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
      meta: { stage: "dataset_evaluate", routeKind: "direct" },
    });

    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: "dataset_evaluate",
    });

    const text = response.text?.trim();
    if (!text) {
      return NextResponse.json({ error: "Empty response from Gemini API" }, { status: 500 });
    }

    const data = JSON.parse(text) as { perCharacter: CharacterEvaluation[] };
    return NextResponse.json({ perCharacter: data.perCharacter ?? [] });
  } catch (err) {
    Sentry.captureException(err);
    console.error("[datasets/evaluate] AI error:", err);
    return NextResponse.json({ error: "Evaluation failed" }, { status: 500 });
  }
}
