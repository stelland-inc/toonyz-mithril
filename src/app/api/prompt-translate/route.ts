import { NextRequest, NextResponse } from "next/server";
import { callText, textApiKey } from "@/lib/ai/textRouter";
import { promptTranslateV1, promptTranslateEnKoV1 } from "@/lib/ai/prompts/prompt-translate";
import {
  containsHangul,
  buildTokenList,
  maskVerbatimTokens,
  restoreVerbatimTokens,
  sha256Hex,
} from "@/lib/promptTranslate";
import { getIdConverter } from "@/components/Mithril/services/firestore/idConverter";
import {
  getCachedPromptTranslation,
  setCachedPromptTranslation,
} from "@/components/Mithril/services/firestore/promptTranslationCache";

// 12-17 (OpenAI migration): both directions are one AI task; src/lib/ai/routing.ts picks its provider and model.
// The templates' `model` stays the Gemini model this route used before the move.
const TASK = "prompt_translation";
const STAGE = "prompt-translate";
const STAGE_EN_KO = "prompt-translate-en-ko";

/** Max simultaneous Gemini calls per EN->KO batch. See `mapWithConcurrency`. */
const EN_KO_MAX_CONCURRENCY = 4;

interface RequestBody {
  projectId: string;
  text: string;
  kind: "image" | "video";
  direction?: "ko-en" | "en-ko";
}

interface EnKoRequestBody {
  projectId: string;
  direction: "en-ko";
  texts: string[];
  kind: "image" | "video";
}

/**
 * Why a response came back untranslated. `safety_blocked` is an expected
 * outcome on NSFW project types, not a failure — the client must be able to
 * tell it apart so it does not raise an error toast on every save.
 */
export type PromptTranslateSkipReason =
  | "not_korean"
  | "safety_blocked"
  | "glossary_unavailable"
  | "no_api_key"
  | "provider_error";

interface SuccessResponse {
  text: string;
  translated: boolean;
  maskedTokens: string[];
  reason?: PromptTranslateSkipReason;
}

function isValidBody(body: unknown): body is RequestBody {
  if (!body || typeof body !== "object") return false;
  const b = body as Record<string, unknown>;
  return (
    typeof b.projectId === "string" &&
    b.projectId.length > 0 &&
    typeof b.text === "string" &&
    (b.kind === "image" || b.kind === "video") &&
    b.direction !== "en-ko"
  );
}

function isValidEnKoBody(body: unknown): body is EnKoRequestBody {
  if (!body || typeof body !== "object") return false;
  const b = body as Record<string, unknown>;
  return (
    typeof b.projectId === "string" &&
    b.projectId.length > 0 &&
    b.direction === "en-ko" &&
    Array.isArray(b.texts) &&
    b.texts.every((t) => typeof t === "string") &&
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

  if (
    body &&
    typeof body === "object" &&
    (body as Record<string, unknown>).direction === "en-ko"
  ) {
    if (!isValidEnKoBody(body)) {
      return NextResponse.json(
        { error: "Missing or invalid projectId/texts/kind" },
        { status: 400 }
      );
    }
    return handleEnKoBatch(body);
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
      reason: "not_korean",
    });
  }

  const passthrough = (reason: PromptTranslateSkipReason): SuccessResponse => ({
    text,
    translated: false,
    maskedTokens: [],
    reason,
  });

  try {
    if (!textApiKey(TASK, promptTranslateV1.model)) {
      // No key configured — treat as a translation-layer failure, never 500.
      return NextResponse.json(passthrough("no_api_key"));
    }

    // A failed glossary read must NOT fall through to an unmasked
    // translation: an empty token list is not an error state further down, so
    // the call would proceed with every ID and character name exposed to the
    // model and come back with them romanized — silently, into the canonical
    // prompt field. Distinguish "load failed" from "project has no glossary";
    // only the latter is safe to translate.
    let glossaryDoc: Awaited<ReturnType<typeof getIdConverter>> | null;
    try {
      glossaryDoc = await getIdConverter(projectId);
    } catch (err) {
      console.error("[prompt-translate] glossary load failed, skipping translation", err);
      return NextResponse.json(passthrough("glossary_unavailable"));
    }

    const tokens = buildTokenList(glossaryDoc?.glossary, text);
    const { masked, placeholders, skipped } = maskVerbatimTokens(text, tokens);
    const maskedTokens = Array.from(placeholders.values());

    if (skipped.length > 0) {
      // Single-syllable Hangul names cannot be masked safely — see
      // `isMaskable`. Worth knowing about, since they will be translated.
      console.warn("[prompt-translate] unmaskable tokens present:", skipped.join(", "));
    }

    const { response } = await callText(TASK, {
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
      return NextResponse.json(passthrough("safety_blocked"));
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
    return NextResponse.json(passthrough("provider_error"));
  }
}

interface EnKoResultItem {
  text: string;
  cached: boolean;
  translated: boolean;
  reason?: PromptTranslateSkipReason;
}

/**
 * Reading-layer EN->KO batch (#804). One Gemini call per uncached text (no
 * batch-in-one-call API), but the Firestore cache means a repeated string —
 * across cells, across sessions — is free after the first translation. A
 * per-text failure degrades that one entry to English; it never fails the
 * whole batch.
 */
async function handleEnKoBatch(body: EnKoRequestBody) {
  const { projectId, texts, kind } = body;

  if (!textApiKey(TASK, promptTranslateEnKoV1.model)) {
    return NextResponse.json({
      results: texts.map<EnKoResultItem>((text) => ({
        text,
        cached: false,
        translated: false,
        reason: "no_api_key",
      })),
    });
  }

  let glossaryDoc: Awaited<ReturnType<typeof getIdConverter>> | null;
  try {
    glossaryDoc = await getIdConverter(projectId);
  } catch (err) {
    console.error("[prompt-translate-en-ko] glossary load failed, skipping batch", err);
    return NextResponse.json({
      results: texts.map<EnKoResultItem>((text) => ({
        text,
        cached: false,
        translated: false,
        reason: "glossary_unavailable",
      })),
    });
  }

  const results = await mapWithConcurrency(EN_KO_MAX_CONCURRENCY, texts, (text) =>
    translateOneEnKo(projectId, text, kind, glossaryDoc)
  );

  return NextResponse.json({ results });
}

/**
 * Bounded-concurrency map. The client batches a viewport's worth of cells into
 * one request, but there is no batch-in-one-call translation API, so the route
 * still makes one model call per uncached text. Firing all ~20 at once is the
 * rate-limit burst the client-side batching exists to avoid — each 429 silently
 * degrades a cell to English, and `callText` makes one attempt (`maxRetries: 1`).
 * A small pool keeps the burst flat without serializing the batch.
 */
async function mapWithConcurrency<T, R>(
  limit: number,
  items: T[],
  fn: (item: T) => Promise<R>
): Promise<R[]> {
  const results = new Array<R>(items.length);
  let next = 0;

  const worker = async () => {
    while (true) {
      const i = next++;
      if (i >= items.length) return;
      results[i] = await fn(items[i]);
    }
  };

  await Promise.all(
    Array.from({ length: Math.min(limit, items.length) }, worker)
  );
  return results;
}

async function translateOneEnKo(
  projectId: string,
  text: string,
  kind: "image" | "video",
  glossaryDoc: Awaited<ReturnType<typeof getIdConverter>> | null
): Promise<EnKoResultItem> {
  if (!text.trim()) {
    return { text, cached: false, translated: false };
  }

  const hash = await sha256Hex(text);

  try {
    const cached = await getCachedPromptTranslation(projectId, hash);
    if (cached) {
      return { text: cached.ko, cached: true, translated: true };
    }
  } catch (err) {
    // Cache read failure is not fatal — fall through and translate fresh.
    console.error("[prompt-translate-en-ko] cache read failed", err);
  }

  try {
    const tokens = buildTokenList(glossaryDoc?.glossary, text);
    const { masked, placeholders } = maskVerbatimTokens(text, tokens);

    const { response, route } = await callText(TASK, {
      params: {
        model: promptTranslateEnKoV1.model,
        contents: [
          {
            role: "user",
            parts: [{ text: promptTranslateEnKoV1.render({ text: masked, kind }) }],
          },
        ],
      },
      maxRetries: 1,
      meta: {
        stage: STAGE_EN_KO,
        routeKind: "direct",
        promptVersion: promptTranslateEnKoV1.version,
        projectId,
      },
    });

    const translatedRaw =
      response.candidates?.[0]?.content?.parts?.[0]?.text?.trim() ?? "";

    if (!translatedRaw) {
      return { text, cached: false, translated: false, reason: "safety_blocked" };
    }

    const restored = restoreVerbatimTokens(translatedRaw, placeholders);

    try {
      await setCachedPromptTranslation(projectId, hash, {
        en: text,
        ko: restored,
        model: route.model,
        promptVersion: promptTranslateEnKoV1.version,
      });
    } catch (err) {
      // Cache write failure does not invalidate the translation result.
      console.error("[prompt-translate-en-ko] cache write failed", err);
    }

    return { text: restored, cached: false, translated: true };
  } catch (err) {
    console.error("[prompt-translate-en-ko]", err);
    return { text, cached: false, translated: false, reason: "provider_error" };
  }
}
