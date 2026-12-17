import { NextRequest, NextResponse } from "next/server";
import { Type } from "@google/genai";
import { callText, textApiKey } from "@/lib/ai/textRouter";
import { recordTextCredit } from "@/lib/ai/recordCredit";
import { rc3BackgroundSetV1 } from "@/lib/ai/prompts/bg-sheet";
import {
  characterNames,
  checkSetOutput,
  findCharacterName,
  type SetFallbackReason,
} from "@/lib/ai/backgroundSet";
import { getIdConverter } from "@/components/Mithril/services/firestore/idConverter";

/**
 * #1121: rewrites a background's description into a set-only description (place, fixed objects, light; no people,
 * names, actions or story), with a Korean rendering for the card. Like /api/prompt-translate it has no session check
 * of its own: it reads the project's glossary and calls the model, and writes nothing. Every fallback is a 200.
 */
const STAGE = "rc3_background_set";
// 12-17 (OpenAI migration): the AI task this route runs; src/lib/ai/routing.ts picks its provider and model
// (`rc3BackgroundSetV1.model` stays the Gemini model this route used before the move).
const TASK = "location_analysis";

type Fallback =
  | SetFallbackReason
  | "no_api_key"
  | "glossary_unavailable"
  | "provider_error"
  | "safety_blocked";

const responseSchema = {
  type: Type.OBJECT,
  properties: { en: { type: Type.STRING }, ko: { type: Type.STRING } },
  required: ["en", "ko"],
};

function fallback(reason: Fallback) {
  return NextResponse.json({ fallback: reason });
}

export async function POST(req: NextRequest) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }
  const { projectId, description } = (body ?? {}) as Record<string, unknown>;
  if (
    typeof projectId !== "string" || !projectId.trim() ||
    typeof description !== "string" || !description.trim()
  ) {
    return NextResponse.json({ error: "Missing or invalid projectId/description" }, { status: 400 });
  }

  try {
    if (!textApiKey(TASK, rc3BackgroundSetV1.model)) return fallback("no_api_key");

    // A glossary that cannot be read means the output cannot be checked for names, so it is not used.
    // No glossary doc is no names.
    let names: ReturnType<typeof characterNames>;
    try {
      const doc = await getIdConverter(projectId);
      names = characterNames(doc?.glossary);
    } catch (err) {
      console.error("[rc3-background-set] glossary load failed", err);
      return fallback("glossary_unavailable");
    }

    const { response, route, usage, attempts } = await callText(TASK, {
      params: {
        model: rc3BackgroundSetV1.model,
        contents: [{ role: "user", parts: [{ text: rc3BackgroundSetV1.render({ description }) }] }],
        config: { responseMimeType: "application/json", responseSchema },
      },
      maxRetries: 1,
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: rc3BackgroundSetV1.version,
        projectId,
      },
    });

    // 12-17 (cost ledger): the call was paid whatever its reply turns out to be, so it is booked before any check.
    await recordTextCredit({
      model: route.model,
      providerId: route.provider,
      usage,
      attempts,
      usageMetadata: response.usageMetadata,
      jobType: STAGE,
      taskType: STAGE,
      projectId,
    });

    const raw = response.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "";
    if (!raw) return fallback("safety_blocked");

    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return fallback("invalid");
    }
    const { en, ko } = (parsed ?? {}) as Record<string, unknown>;
    if (typeof en !== "string" || typeof ko !== "string") return fallback("invalid");

    const out = { en: en.trim(), ko: ko.trim() };
    const reason = checkSetOutput(out, names);
    if (reason) {
      const found = reason === "character_name"
        ? findCharacterName(out.en, names) ?? findCharacterName(out.ko, names)
        : undefined;
      console.warn("[rc3-background-set]", projectId, reason, found);
      return fallback(reason);
    }
    return NextResponse.json({ ...out, mode: "set", promptVersion: rc3BackgroundSetV1.version });
  } catch (err) {
    console.error("[rc3-background-set] failed", err);
    return fallback("provider_error");
  }
}
