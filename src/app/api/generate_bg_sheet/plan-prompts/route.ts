import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callText, textApiKey, textKeyMissingMessage } from '@/lib/ai/textRouter';
import { recordTextCredit } from '@/lib/ai/recordCredit';
import { findPersonAssoc, personAssocMessage } from '@/lib/ai/personExclusion';
import { bgPlanPromptsV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-3.5-flash-lite";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model.
const TASK = "image_analysis";
const STAGE = "bg-plan-prompts";

const MAX_PLAN_ATTEMPTS = 3;

interface PlanPromptsRequest {
  imageBase64: string;
  backgroundDesc: string;
  customApiKey?: string;
}

// Schema for structured prompt list output
const promptListSchema = {
  type: Type.ARRAY,
  items: { type: Type.STRING },
  description: "Array of 9 prompts for each camera angle",
};

export async function POST(request: NextRequest) {
  try {
    const body: PlanPromptsRequest = await request.json();
    const { imageBase64, backgroundDesc, customApiKey } = body;

    if (!imageBase64 || typeof imageBase64 !== "string") {
      return NextResponse.json(
        { error: "imageBase64 is required and must be a string" },
        { status: 400 }
      );
    }

    if (!backgroundDesc || typeof backgroundDesc !== "string") {
      return NextResponse.json(
        { error: "backgroundDesc is required and must be a string" },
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

    const masterPrompt = bgPlanPromptsV1.render({ backgroundDesc });

    // Regenerate from the planner when any prompt slips a person-associated
    // word past the master-prompt instruction (PD person-exclusion principle).
    let prompts: string[] | null = null;
    let lastViolation: string | null = null;
    let resolvedModel = MODEL;

    for (let attempt = 1; attempt <= MAX_PLAN_ATTEMPTS; attempt++) {
      const correction = lastViolation
        ? `\n\nYour previous attempt included the banned word "${lastViolation}" in a prompt. Regenerate all 9 prompts with pure physical description only — no person-associated words.`
        : "";

      const { response, route, usage, attempts } = await callText(TASK, {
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
            { text: masterPrompt + correction },
          ],
          config: {
            responseMimeType: "application/json",
            responseSchema: promptListSchema,
          },
        },
        meta: {
          stage: STAGE,
          routeKind: 'direct',
          promptVersion: bgPlanPromptsV1.version,
        },
      });

      await recordTextCredit({
        model: route.model,
        providerId: route.provider,
        usage,
        attempts,
        usageMetadata: response.usageMetadata,
        jobType: "bg_plan_prompts",
      });
      resolvedModel = route.model;

      const text = response.text;
      if (!text) {
        throw new Error("No prompts returned from AI");
      }

      const parsed = JSON.parse(text) as string[];

      // Ensure we have exactly 9 prompts
      if (!Array.isArray(parsed) || parsed.length !== 9) {
        throw new Error("Expected exactly 9 prompts from AI");
      }

      const violation = parsed.map((p) => findPersonAssoc(p)).find(Boolean) ?? null;
      if (!violation) {
        prompts = parsed;
        break;
      }
      lastViolation = violation;
      console.warn(
        `[bg-plan-prompts] attempt ${attempt}/${MAX_PLAN_ATTEMPTS} rejected — person-associated keyword: ${violation}`
      );
    }

    if (!prompts) {
      console.warn(
        `[bg-plan-prompts] gave up after ${MAX_PLAN_ATTEMPTS} attempts — last person-associated keyword: ${lastViolation}`
      );
      // lastViolation is always set when prompts is null (loop only leaves it
      // unset on success, which breaks out with prompts populated).
      throw new Error(personAssocMessage(lastViolation ?? "person"));
    }

    return NextResponse.json({
      prompts,
      promptProvenance: buildPromptProvenance(bgPlanPromptsV1, resolvedModel, STAGE),
    });
  } catch (error: unknown) {
    console.error("Error in generate_bg_sheet/plan-prompts API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}