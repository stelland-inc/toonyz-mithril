/**
 * One entry point for the frontend picture tools (12-17, the OpenAI migration): `callImage(task, request)`.
 *
 * The route writes its Gemini request as before (`model` = its Gemini model). The task's switch (`routing.ts`:
 * `<TASK>_PROVIDER`, then `IMAGE_DRAW_PROVIDER`, then `AI_DEFAULT_PROVIDER`; "auto" = OpenAI when its key is set)
 * picks the provider:
 *
 * - Gemini: the same `callGeminiImage` call as before.
 * - OpenAI: `callOpenAIImage` (#1163) with the owner's gpt-image-2.6-sunburst; the reply has Gemini's shape.
 *
 * One attempt either way, never a fallback to the other provider. The attempt is reported for booking (CONTRACTS §6).
 */
import { GenerateContentResponse, type GenerateContentParameters } from '@google/genai';

import { callGeminiImage, normalizeGeminiError, type GeminiCallMeta } from '@/lib/ai/gemini';
import { callOpenAIImage, type OpenAIImageUsage } from '@/lib/ai/openaiImage';
import { providerApiKey, resolveImageRoute, type ImageRoute, type ImageTask } from '@/lib/ai/routing';
import { errorStatus, geminiUsage, type AiAttempt, type AiUsage } from '@/lib/ai/textRouter';

export interface ImageRequest {
  /** The request as written for Gemini; `model` is the Gemini model the route used before the migration. */
  params: GenerateContentParameters;
  /** A caller-supplied Gemini key; used only when the task runs on Gemini. */
  geminiApiKey?: string | null;
  meta?: GeminiCallMeta;
  correlationId?: string;
  attempts?: AiAttempt[];
}

export interface ImageResult {
  /** Gemini's reply shape, whichever provider drew: the routes read `candidates[0].content.parts[].inlineData`. */
  response: GenerateContentResponse;
  route: ImageRoute;
  usage: AiUsage;
  attempts: AiAttempt[];
}

/** The backend `Usage` for an Images API reply: picture input tokens are part of `input_tokens`. */
export function openaiImageUsage(usage: OpenAIImageUsage | undefined, model: string, requestId: string | null): AiUsage {
  const input = usage?.input_tokens ?? 0;
  const output = usage?.output_tokens ?? 0;
  return {
    input_tokens: input,
    output_tokens: output,
    total_tokens: usage?.total_tokens ?? input + output,
    thinking_tokens: 0,
    cached_input_tokens: 0,
    reasoning_tokens: 0,
    input_image_tokens: usage?.input_tokens_details?.image_tokens ?? 0,
    provider: 'openai',
    model,
    request_id: requestId,
  };
}

/** The key the picture task's provider would use, or undefined (the routes check this before calling). */
export function imageApiKey(task: ImageTask, geminiModel: string, customGeminiKey?: string | null): string | undefined {
  return providerApiKey(resolveImageRoute(task, geminiModel).provider, customGeminiKey);
}

/** The provider a picture task runs on now; the routes book the credit under it. */
export function imageProviderFor(task: ImageTask, geminiModel: string): ImageRoute {
  return resolveImageRoute(task, geminiModel);
}

/** Draw one picture with the provider the task's switch names. Throws the provider's error, as before. */
export async function callImage(task: ImageTask, request: ImageRequest): Promise<ImageResult> {
  const route = resolveImageRoute(task, request.params.model);
  const attempts: AiAttempt[] = [];
  const started = new Date();
  const record = (attempt: AiAttempt) => {
    attempts.push(attempt);
    request.attempts?.push(attempt);
  };
  const failed = (error: unknown, message: string): void =>
    record({
      attempt: 1,
      provider: route.provider,
      model: route.model,
      status: 'failed',
      usage: null,
      error: message,
      http_status: errorStatus(error),
      request_id: null,
      started_at: started.toISOString(),
      ended_at: new Date().toISOString(),
    });

  let response: GenerateContentResponse;
  let usage: AiUsage;
  if (route.provider === 'openai') {
    try {
      const reply = await callOpenAIImage(request.params as Parameters<typeof callOpenAIImage>[0], route.model);
      response = new GenerateContentResponse();
      response.candidates = reply.candidates as GenerateContentResponse['candidates'];
      response.usageMetadata = reply.usageMetadata;
      response.modelVersion = reply.modelVersion;
      usage = openaiImageUsage(reply.openaiUsage, route.model, reply.requestId ?? null);
    } catch (error) {
      failed(error, String((error as Error)?.message ?? error));
      throw error;
    }
  } else {
    const apiKey = providerApiKey('gemini', request.geminiApiKey);
    if (!apiKey) throw new Error('GEMINI_API_KEY is not set: Gemini cannot draw this picture.');
    const params = route.model === request.params.model ? request.params : { ...request.params, model: route.model };
    try {
      const reply = await callGeminiImage({ apiKey, params, meta: request.meta, correlationId: request.correlationId });
      response = reply;
      usage = geminiUsage(reply, route.model);
    } catch (error) {
      failed(error, normalizeGeminiError(error));
      throw error;
    }
  }
  record({
    attempt: 1,
    provider: route.provider,
    model: usage.model,
    status: 'completed',
    usage,
    error: null,
    http_status: 200,
    request_id: usage.request_id,
    started_at: started.toISOString(),
    ended_at: new Date().toISOString(),
  });
  return { response, route, usage, attempts };
}
