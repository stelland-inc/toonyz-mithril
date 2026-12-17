import { GoogleGenAI } from "@google/genai";
import { logAICall, generateCorrelationId } from "@/lib/ai/logger";

export interface GeminiCallMeta {
  stage?: string;
  projectId?: string;
  sessionId?: string;
  promptVersion?: string;
  routeKind: 'direct' | 'orchestrated-proxy' | 'backend-worker';
}

export function isRetryableGeminiError(error: unknown): boolean {
  const str = String(error).toLowerCase();
  return (
    str.includes("429") ||
    str.includes("502") ||
    str.includes("503") ||
    str.includes("bad gateway") ||
    str.includes("overloaded") ||
    str.includes("unavailable") ||
    str.includes("resource_exhausted") ||
    str.includes("temporary error") ||
    str.includes("server error") ||
    str.includes("<!doctype html")
  );
}

export function normalizeGeminiError(error: unknown): string {
  const err = error as { message?: string };
  let message = err?.message || String(error) || "Unknown error";

  if (message.startsWith("{")) {
    try {
      const parsed = JSON.parse(message) as { error?: { message?: string } };
      message = parsed?.error?.message || message;
    } catch {
      // ignore parse errors, keep original message
    }
  }

  // 12-17 (migration): an OpenAI error ("OpenAI text 503 ...", "OpenAI image 500 ...") names OpenAI, not Google.
  const openai = /^OpenAI (text|image) (\d{3})\b/.exec(message);
  if (openai) {
    const status = Number(openai[2]);
    if (status === 429 || status === 502 || status === 503) {
      return "The AI model is currently overloaded. Please try again later.";
    }
    if (status >= 500) return "OpenAI service error. Please try again later.";
    return message;
  }

  if (message.includes("INVALID_ARGUMENT")) {
    return "The API rejected the request. Check prompt or image format.";
  }

  if (message.includes("Internal error") || message.includes("500")) {
    return "Google AI Service Internal Error. Please try again later.";
  }

  if (isRetryableGeminiError(error)) {
    return "The AI model is currently overloaded. Please try again later.";
  }

  return message || "Unknown error";
}

export interface CallGeminiTextOptions {
  apiKey: string;
  params: Parameters<InstanceType<typeof GoogleGenAI>['models']['generateContent']>[0];
  maxRetries?: number;
  initialDelayMs?: number;
  meta?: GeminiCallMeta;
  correlationId?: string;
  /** Told about every attempt, retries included, so each can be booked (12-17, CONTRACTS §6). */
  onAttempt?: (attempt: GeminiAttempt) => void;
}

/** One provider call inside `callGeminiText`: its 1-based number, the reply or the error, and when it ran. */
export interface GeminiAttempt {
  attempt: number;
  response?: Awaited<ReturnType<InstanceType<typeof GoogleGenAI>['models']['generateContent']>>;
  error?: unknown;
  startedAt: Date;
  endedAt: Date;
}

export async function callGeminiText(
  options: CallGeminiTextOptions
): Promise<Awaited<ReturnType<InstanceType<typeof GoogleGenAI>['models']['generateContent']>>> {
  const { apiKey, params, maxRetries = 3, initialDelayMs = 2000, meta, correlationId, onAttempt } = options;
  const ai = new GoogleGenAI({ apiKey });
  const callId = generateCorrelationId();
  const resolvedCorrelationId = correlationId ?? '';
  const startMs = Date.now();

  let lastError: unknown;
  let delay = initialDelayMs;

  for (let i = 0; i < maxRetries; i++) {
    const attemptStart = new Date();
    try {
      const response = await ai.models.generateContent(params);
      onAttempt?.({ attempt: i + 1, response, startedAt: attemptStart, endedAt: new Date() });
      logAICall({
        callId,
        correlationId: resolvedCorrelationId,
        projectId: meta?.projectId,
        sessionId: meta?.sessionId,
        stage: meta?.stage,
        promptVersion: meta?.promptVersion,
        model: typeof params.model === 'string' ? params.model : undefined,
        latencyMs: Date.now() - startMs,
        inputTokens: response.usageMetadata?.promptTokenCount ?? undefined,
        outputTokens: response.usageMetadata?.candidatesTokenCount ?? undefined,
        status: 'success',
      });
      return response;
    } catch (error: unknown) {
      lastError = error;
      onAttempt?.({ attempt: i + 1, error, startedAt: attemptStart, endedAt: new Date() });

      if (isRetryableGeminiError(error)) {
        if (i < maxRetries - 1) {
          const stageLabel = meta?.stage ? ` [${meta.stage}]` : "";
          console.warn(
            `Gemini${stageLabel}: attempt ${i + 1} failed (retryable). Retrying in ${delay}ms...`
          );
          await new Promise((resolve) => setTimeout(resolve, delay));
          delay *= 2;
        }
      } else {
        logAICall({
          callId,
          correlationId: resolvedCorrelationId,
          projectId: meta?.projectId,
          sessionId: meta?.sessionId,
          stage: meta?.stage,
          promptVersion: meta?.promptVersion,
          model: typeof params.model === 'string' ? params.model : undefined,
          latencyMs: Date.now() - startMs,
          status: 'error',
          error: normalizeGeminiError(error),
        });
        throw error;
      }
    }
  }

  logAICall({
    callId,
    correlationId: resolvedCorrelationId,
    projectId: meta?.projectId,
    sessionId: meta?.sessionId,
    stage: meta?.stage,
    promptVersion: meta?.promptVersion,
    model: typeof params.model === 'string' ? params.model : undefined,
    latencyMs: Date.now() - startMs,
    status: 'error',
    error: normalizeGeminiError(lastError),
  });
  const stageLabel = meta?.stage ? ` [${meta.stage}]` : "";
  console.error(`Gemini${stageLabel}: all ${maxRetries} retry attempts failed.`);
  throw lastError;
}

export interface CallGeminiImageOptions {
  apiKey: string;
  params: Parameters<InstanceType<typeof GoogleGenAI>['models']['generateContent']>[0];
  meta?: GeminiCallMeta;
  correlationId?: string;
}

export async function callGeminiImage(
  options: CallGeminiImageOptions
): Promise<Awaited<ReturnType<InstanceType<typeof GoogleGenAI>['models']['generateContent']>>> {
  const { apiKey, params, meta, correlationId } = options;
  const ai = new GoogleGenAI({ apiKey });
  const callId = generateCorrelationId();
  const resolvedCorrelationId = correlationId ?? '';
  const startMs = Date.now();

  // No retry, no error normalization — caller (nano_banana) handles fallback and error shaping.
  try {
    const response = await ai.models.generateContent(params);
    logAICall({
      callId,
      correlationId: resolvedCorrelationId,
      projectId: meta?.projectId,
      sessionId: meta?.sessionId,
      stage: meta?.stage,
      promptVersion: meta?.promptVersion,
      model: typeof params.model === 'string' ? params.model : undefined,
      latencyMs: Date.now() - startMs,
      inputTokens: response.usageMetadata?.promptTokenCount ?? undefined,
      outputTokens: response.usageMetadata?.candidatesTokenCount ?? undefined,
      status: 'success',
    });
    return response;
  } catch (error: unknown) {
    logAICall({
      callId,
      correlationId: resolvedCorrelationId,
      projectId: meta?.projectId,
      sessionId: meta?.sessionId,
      stage: meta?.stage,
      promptVersion: meta?.promptVersion,
      model: typeof params.model === 'string' ? params.model : undefined,
      latencyMs: Date.now() - startMs,
      status: 'error',
      error: normalizeGeminiError(error),
    });
    throw error;
  }
}
