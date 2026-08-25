import { NextRequest, NextResponse } from "next/server";
import { callGeminiText } from "@/lib/ai/gemini";
import { promptTranslateV1 } from "@/lib/ai/prompts/prompt-translate";
import {
  containsHangul,
  collectVerbatimTokens,
  maskVerbatimTokens,
  restoreVerbatimTokens,
} from "@/lib/promptTranslate";
import { getIdConverter } from "@/components/Mithril/services/firestore/idConverter";

const STAGE = "prompt-translate";

interface RequestBody {
  projectId: string;
  text: string;
  kind: "image" | "video";
}

interface SuccessResponse {
  text: string;
  translated: boolean;
  maskedTokens: string[];
}

function isValidBody(body: unknown): body is RequestBody {
  if (!body || typeof body !== "object") return false;
  const b = body as Record<string, unknown>;
  return (
    typeof b.projectId === "string" &&
    b.projectId.length > 0 &&
    typeof b.text === "string" &&
    (b.kind === "image" || b.kind === "video")
  );
}

export async function POST(req: NextRequest) {
  let body: unknown;
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body" }, { status: 400 });
  }

  if (!isValidBody(body)) {
    return NextResponse.json(
      { error: "Missing or invalid projectId/text/kind" },
      { status: 400 }
    );
  }

  const { projectId, text, kind } = body;

  // English-only input: zero network calls, byte-identical passthrough.
  if (!containsHangul(text)) {
    return NextResponse.json<SuccessResponse>({
      text,
      translated: false,
      maskedTokens: [],
    });
  }

  const passthrough: SuccessResponse = { text, translated: false, maskedTokens: [] };

  try {
    const apiKey = process.env.GEMINI_API_KEY;
    if (!apiKey) {
      // No key configured — treat as a translation-layer failure, never 500.
      return NextResponse.json(passthrough);
    }

    const glossaryDoc = await getIdConverter(projectId).catch(() => null);
    const tokens = collectVerbatimTokens(glossaryDoc?.glossary);
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);
    const maskedTokens = Array.from(placeholders.values());

    const response = await callGeminiText({
      apiKey,
      params: {
        model: promptTranslateV1.model,
        contents: [
          {
            role: "user",
            parts: [{ text: promptTranslateV1.render({ text: masked, kind }) }],
          },
        ],
      },
      maxRetries: 1,
      meta: {
        stage: STAGE,
        routeKind: "direct",
        promptVersion: promptTranslateV1.version,
        projectId,
      },
    });

    const translatedRaw =
      response.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "";

    // Empty candidate text is the expected path for safety-blocked / NSFW
    // content — not an error to log loudly. Fall back to the original text.
    if (!translatedRaw) {
      return NextResponse.json(passthrough);
    }

    const restored = restoreVerbatimTokens(translatedRaw, placeholders);

    return NextResponse.json<SuccessResponse>({
      text: restored,
      translated: true,
      maskedTokens,
    });
  } catch (err: unknown) {
    // Translation is a nice-to-have layer, never a hard dependency of save.
    // Any thrown error (timeout, provider error, etc.) degrades to the
    // original Korean text rather than failing the request.
    console.error("[prompt-translate]", err);
    return NextResponse.json(passthrough);
  }
}
