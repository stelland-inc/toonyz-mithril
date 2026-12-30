/**
 * One entry point for every frontend text call (12-17, the OpenAI migration): `callText(task, request)`.
 *
 * The route still writes its request the way it did for Gemini (`model` = the Gemini model it used, `contents`,
 * `config.systemInstruction`, `config.responseSchema`, ...). The task's route (`routing.ts`) decides who answers:
 *
 * - Gemini: the same `callGeminiText` call as before, with its retries, so a Gemini server behaves exactly as it did.
 * - OpenAI: a Chat Completions call, retried on a rate limit or server error exactly as `callGeminiText` retries
 *   (`maxRetries` attempts, 2 s doubling), so a route's own loop multiplies no further than before. The request is
 *   translated (system and user messages, pictures as `image_url` data URLs, the schema as strict `json_schema`,
 *   reasoning effort, no temperature for reasoning models), and the answer comes back as a Gemini
 *   `GenerateContentResponse`, so the route reads `.text`, `.candidates` and `.usageMetadata` unchanged.
 *
 * Every attempt is reported (`attempts`, CONTRACTS §6) with the provider's own usage breakdown, so cost can be booked
 * per attempt. A provider never falls back to the other one.
 */
import { GenerateContentResponse, type GenerateContentParameters } from '@google/genai';

import { callGeminiText, normalizeGeminiError, type GeminiCallMeta } from '@/lib/ai/gemini';
import { dropOptionalNulls, ROOT_KEY, toOpenAISchema } from '@/lib/ai/jsonSchema';
import { generateCorrelationId, logAICall } from '@/lib/ai/logger';
import { keyEnvName, providerApiKey, resolveTextRoute, type AiProvider, type DrawProvider, type TextRoute } from '@/lib/ai/routing';

const CHAT_URL = 'https://api.openai.com/v1/chat/completions';

/** Token usage in the backend `Usage` shape (CONTRACTS §2). Cached and image tokens are parts of `input_tokens`;
 *  OpenAI reasoning tokens are part of `output_tokens`; Gemini `thinking_tokens` are billed on top. */
export interface AiUsage {
  input_tokens: number;
  output_tokens: number;
  total_tokens: number;
  thinking_tokens: number;
  cached_input_tokens: number;
  reasoning_tokens: number;
  /** Part of `input_tokens`; null when the provider gave no breakdown (never a guessed 0). */
  input_image_tokens: number | null;
  /** Images only: the text part of `input_tokens`, when the provider gave the breakdown. */
  input_text_tokens?: number | null;
  /** Images only: how many pictures were sent, for a model that bills them by count. */
  input_images?: number;
  provider: DrawProvider;
  model: string;
  request_id: string | null;
}

/** One provider attempt (CONTRACTS §6). */
export interface AiAttempt {
  attempt: number;
  provider: DrawProvider;
  model: string;
  status: 'completed' | 'failed';
  usage: AiUsage | null;
  error: string | null;
  http_status: number | null;
  request_id: string | null;
  started_at: string;
  ended_at: string;
}

export interface TextRequest {
  /** The request as written for Gemini; `model` is the Gemini model the route used before the migration. */
  params: GenerateContentParameters;
  /** A caller-supplied Gemini key. Used only when the task runs on Gemini (it is never sent to OpenAI). */
  geminiApiKey?: string | null;
  /** `callGeminiText`'s retry settings (attempts in all, default 3; first delay, default 2 s), honoured by both
   *  providers for rate limits and server errors. */
  maxRetries?: number;
  initialDelayMs?: number;
  meta?: GeminiCallMeta;
  correlationId?: string;
  /** When given, every attempt is appended here too. */
  attempts?: AiAttempt[];
}

export interface TextResult {
  /** Gemini's reply shape, whichever provider answered. */
  response: GenerateContentResponse;
  route: TextRoute;
  /** The usage of the attempt that answered. */
  usage: AiUsage;
  /** Every attempt this call made, in order (retries included). */
  attempts: AiAttempt[];
}

/** An OpenAI error, with the HTTP status in the message so the routes' existing checks ("429", "503") still read it. */
export class OpenAITextError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
    readonly code: string | null,
    readonly requestId: string | null
  ) {
    super(message);
    this.name = 'OpenAITextError';
  }
}

const QUOTA_CODES = ['insufficient_quota', 'credit_balance_exhausted', 'billing_hard_limit_reached'];

/**
 * Whether a call may carry a custom temperature / top_p. OpenAI's reasoning models reject them (gpt-6* per the live
 * probe; gpt-5* and the o-series the same way), and so does any call that sends a reasoning effort.
 */
export function acceptsSampling(model: string, reasoningEffort?: string): boolean {
  if (reasoningEffort) return false;
  return !/^(gpt-5|gpt-6|o\d)/i.test(model);
}

/** The key the task's provider would use, or undefined when it is missing (the routes check this before calling). */
export function textApiKey(task: string, geminiModel: string, customGeminiKey?: string | null): string | undefined {
  return providerApiKey(resolveTextRoute(task, geminiModel).provider, customGeminiKey);
}

/** "<KEY> is not configured" for the provider the task runs on, for a route's missing-key answer. */
export function textKeyMissingMessage(task: string, geminiModel: string): string {
  return `${keyEnvName(resolveTextRoute(task, geminiModel).provider)} is not configured`;
}

/** Send one text task to the provider its route names. Throws the provider's error, as `callGeminiText` did. */
export async function callText(task: string, request: TextRequest): Promise<TextResult> {
  const route = resolveTextRoute(task, request.params.model);
  const attempts: AiAttempt[] = [];
  const record = (attempt: AiAttempt) => {
    attempts.push(attempt);
    request.attempts?.push(attempt);
  };
  if (route.provider === 'gemini') return callGemini(route, request, record, attempts);
  return callOpenAI(route, request, record, attempts);
}

// ---------------------------------------------------------------------------------------------------------------
// Gemini
// ---------------------------------------------------------------------------------------------------------------

/** The backend `Usage` for a Gemini reply. */
export function geminiUsage(response: GenerateContentResponse | undefined, model: string): AiUsage {
  const meta = response?.usageMetadata;
  const input = meta?.promptTokenCount ?? 0;
  const output = meta?.candidatesTokenCount ?? 0;
  const thinking = meta?.thoughtsTokenCount ?? 0;
  return {
    input_tokens: input,
    output_tokens: output,
    total_tokens: meta?.totalTokenCount ?? input + output + thinking,
    thinking_tokens: thinking,
    cached_input_tokens: meta?.cachedContentTokenCount ?? 0,
    reasoning_tokens: 0,
    input_image_tokens: 0,
    provider: 'gemini',
    model: response?.modelVersion || model,
    request_id: response?.responseId ?? null,
  };
}

/** The HTTP status in a provider error, when it carries one (a `status` field, or "429"-style text in its message). */
export function errorStatus(error: unknown): number | null {
  const status = (error as { status?: unknown })?.status;
  if (typeof status === 'number') return status;
  const match = /\b(4\d\d|5\d\d)\b/.exec(String((error as { message?: unknown })?.message ?? error));
  return match ? Number(match[1]) : null;
}

async function callGemini(
  route: TextRoute,
  request: TextRequest,
  record: (a: AiAttempt) => void,
  attempts: AiAttempt[]
): Promise<TextResult> {
  const apiKey = providerApiKey('gemini', request.geminiApiKey);
  if (!apiKey) throw new Error('GEMINI_API_KEY is not set: Gemini cannot answer this request.');
  // The same params object when the model is the route's own, so the request is byte-for-byte what it was.
  const params = route.model === request.params.model ? request.params : { ...request.params, model: route.model };
  const response = await callGeminiText({
    apiKey,
    params,
    maxRetries: request.maxRetries,
    initialDelayMs: request.initialDelayMs,
    meta: request.meta,
    correlationId: request.correlationId,
    onAttempt: ({ attempt, response: reply, error, startedAt, endedAt }) =>
      record({
        attempt,
        provider: 'gemini',
        model: route.model,
        status: error ? 'failed' : 'completed',
        usage: error ? null : geminiUsage(reply, route.model),
        error: error ? normalizeGeminiError(error) : null,
        http_status: error ? errorStatus(error) : 200,
        request_id: reply?.responseId ?? null,
        started_at: startedAt.toISOString(),
        ended_at: endedAt.toISOString(),
      }),
  });
  const usage = geminiUsage(response, route.model);
  if (!attempts.length) {
    // A stand-in `callGeminiText` (tests) does not report attempts; the answer it gave is the one attempt.
    const now = new Date().toISOString();
    record({
      attempt: 1,
      provider: 'gemini',
      model: route.model,
      status: 'completed',
      usage,
      error: null,
      http_status: 200,
      request_id: usage.request_id,
      started_at: now,
      ended_at: now,
    });
  }
  return { response, route, usage, attempts };
}

// ---------------------------------------------------------------------------------------------------------------
// OpenAI
// ---------------------------------------------------------------------------------------------------------------

type ChatPart = { type: 'text'; text: string } | { type: 'image_url'; image_url: { url: string } };
interface ChatMessage {
  role: 'system' | 'user' | 'assistant';
  content: string | ChatPart[];
}

interface GeminiPart {
  text?: string;
  thought?: boolean;
  inlineData?: { data?: string; mimeType?: string };
  fileData?: { fileUri?: string; mimeType?: string };
  [key: string]: unknown;
}

/** A Gemini part as Chat Completions content; a part OpenAI cannot take is an error, not a silent drop. */
function toChatPart(part: GeminiPart): ChatPart | null {
  if (part.thought) return null;
  if (typeof part.text === 'string') return { type: 'text', text: part.text };
  if (part.inlineData?.data) {
    const mime = part.inlineData.mimeType || 'image/png';
    if (!mime.startsWith('image/')) throw new Error(`OpenAI text cannot take a ${mime} input part.`);
    return { type: 'image_url', image_url: { url: `data:${mime};base64,${part.inlineData.data}` } };
  }
  const uri = part.fileData?.fileUri;
  if (uri && /^https?:\/\//.test(uri) && (part.fileData?.mimeType || 'image/').startsWith('image/')) {
    return { type: 'image_url', image_url: { url: uri } };
  }
  throw new Error(`OpenAI text cannot take this input part (${Object.keys(part).join(', ') || 'empty'}).`);
}

function partsOf(value: unknown): GeminiPart[] {
  if (value == null) return [];
  if (typeof value === 'string') return [{ text: value }];
  if (Array.isArray(value)) return value.flatMap((item) => partsOf(item));
  const v = value as { parts?: unknown };
  if (Array.isArray(v.parts)) return partsOf(v.parts);
  return [value as GeminiPart];
}

/** One message's content: plain text when there are no pictures (assistant turns take text only). */
function messageContent(parts: GeminiPart[], textOnly: boolean): string | ChatPart[] {
  const converted = parts.map(toChatPart).filter((p): p is ChatPart => p !== null);
  if (textOnly || converted.every((p) => p.type === 'text')) {
    return converted.map((p) => (p.type === 'text' ? p.text : '')).join('\n\n');
  }
  return converted;
}

/** Gemini `contents` + `systemInstruction` as Chat Completions messages, in order. */
export function toChatMessages(contents: unknown, systemInstruction?: unknown): ChatMessage[] {
  const messages: ChatMessage[] = [];
  const system = partsOf(systemInstruction)
    .filter((p) => typeof p.text === 'string')
    .map((p) => p.text as string)
    .join('\n\n');
  if (system) messages.push({ role: 'system', content: system });

  // A list of turns ({role, parts}) keeps its turns; anything else (a string, parts, one content) is one user turn.
  const turns = Array.isArray(contents) && contents.some((c) => c && typeof c === 'object' && 'parts' in c)
    ? (contents as unknown[])
    : [contents];
  for (const turn of turns) {
    const role = (turn as { role?: string })?.role === 'model' ? 'assistant' : 'user';
    const parts = partsOf(turn);
    if (!parts.length) continue;
    messages.push({ role, content: messageContent(parts, role === 'assistant') });
  }
  return messages;
}

function mentionsJson(messages: ChatMessage[]): boolean {
  return messages.some((m) =>
    typeof m.content === 'string'
      ? /json/i.test(m.content)
      : m.content.some((p) => p.type === 'text' && /json/i.test(p.text))
  );
}

interface GeminiConfig {
  systemInstruction?: unknown;
  responseMimeType?: string;
  responseSchema?: unknown;
  responseJsonSchema?: unknown;
  temperature?: number;
  topP?: number;
  maxOutputTokens?: number;
  [key: string]: unknown;
}

/** The Chat Completions body for a routed Gemini request. */
export function buildChatBody(route: TextRoute, params: GenerateContentParameters): Record<string, unknown> {
  const config = (params.config || {}) as GeminiConfig;
  const messages = toChatMessages(params.contents, config.systemInstruction);
  const body: Record<string, unknown> = { model: route.model, messages };
  if (route.reasoningEffort) body.reasoning_effort = route.reasoningEffort;
  if (acceptsSampling(route.model, route.reasoningEffort)) {
    if (typeof config.temperature === 'number') body.temperature = config.temperature;
    if (typeof config.topP === 'number') body.top_p = config.topP;
  }
  // Reasoning tokens count against this limit on OpenAI; a route's small Gemini limit could cut the answer, so it
  // is carried over only when it leaves room (a limit under 2048 is dropped; the route's own checks still apply).
  if (typeof config.maxOutputTokens === 'number' && (!route.reasoningEffort || config.maxOutputTokens >= 2048)) {
    body.max_completion_tokens = config.maxOutputTokens;
  }
  if (config.responseSchema) {
    const { schema, strict } = toOpenAISchema(config.responseSchema);
    body.response_format = { type: 'json_schema', json_schema: { name: 'response', schema, strict } };
  } else if (config.responseJsonSchema) {
    body.response_format = {
      type: 'json_schema',
      json_schema: { name: 'response', schema: config.responseJsonSchema, strict: false },
    };
  } else if (config.responseMimeType === 'application/json') {
    // JSON mode needs the word "JSON" in the messages, or the API answers 400.
    if (!mentionsJson(messages)) messages.unshift({ role: 'system', content: 'Reply with one JSON object.' });
    body.response_format = { type: 'json_object' };
  }
  return body;
}

interface ChatReply {
  id?: string;
  model?: string;
  choices?: { message?: { content?: string | null; refusal?: string | null }; finish_reason?: string }[];
  usage?: {
    prompt_tokens?: number;
    completion_tokens?: number;
    total_tokens?: number;
    prompt_tokens_details?: { cached_tokens?: number; image_tokens?: number };
    completion_tokens_details?: { reasoning_tokens?: number };
  };
  error?: { code?: string; type?: string; message?: string };
}

/** The backend `Usage` for a Chat Completions reply (`Usage.from_openai`). */
export function openaiUsage(reply: ChatReply, model: string, requestId: string | null): AiUsage {
  const u = reply.usage || {};
  const input = u.prompt_tokens ?? 0;
  const output = u.completion_tokens ?? 0;
  return {
    input_tokens: input,
    output_tokens: output,
    total_tokens: u.total_tokens ?? input + output,
    thinking_tokens: 0,
    cached_input_tokens: u.prompt_tokens_details?.cached_tokens ?? 0,
    reasoning_tokens: u.completion_tokens_details?.reasoning_tokens ?? 0,
    input_image_tokens: u.prompt_tokens_details?.image_tokens ?? 0,
    provider: 'openai',
    model: reply.model || model,
    request_id: requestId,
  };
}

const FINISH: Record<string, string> = { stop: 'STOP', length: 'MAX_TOKENS', content_filter: 'SAFETY' };

/** The answer text as the route expects it: a wrapped root unwrapped, and the nulls strict mode forced on optional
 *  fields taken out again. */
function answerText(content: string, responseSchema: unknown): string {
  if (!responseSchema || !content) return content;
  try {
    let value = JSON.parse(content) as unknown;
    if (toOpenAISchema(responseSchema).wrapped && value && typeof value === 'object' && ROOT_KEY in value) {
      value = (value as Record<string, unknown>)[ROOT_KEY];
    }
    return JSON.stringify(dropOptionalNulls(value, responseSchema));
  } catch {
    return content; // not JSON: the route's own parse reports it, as it did for Gemini
  }
}

/** A Gemini `GenerateContentResponse` holding an OpenAI answer. A refusal reads as Gemini's safety block (no text). */
function geminiShaped(reply: ChatReply, usage: AiUsage, responseSchema: unknown): GenerateContentResponse {
  const choice = reply.choices?.[0];
  const refused = Boolean(choice?.message?.refusal);
  const text = refused ? '' : answerText(choice?.message?.content ?? '', responseSchema);
  const response = new GenerateContentResponse();
  response.candidates = [
    {
      content: { role: 'model', parts: text ? [{ text }] : [] },
      finishReason: (refused ? 'SAFETY' : FINISH[choice?.finish_reason || 'stop'] || 'OTHER') as never,
    },
  ];
  response.usageMetadata = {
    promptTokenCount: usage.input_tokens,
    candidatesTokenCount: usage.output_tokens,
    totalTokenCount: usage.total_tokens,
    cachedContentTokenCount: usage.cached_input_tokens || undefined,
  };
  response.modelVersion = usage.model;
  response.responseId = usage.request_id ?? undefined;
  return response;
}

/** Whether an OpenAI failure is worth another attempt on the same provider: a rate limit (not an exhausted quota) or
 *  a server error, the cases `callGeminiText` retries for Gemini. A network error is not retried: the request may
 *  have been processed, and a second one could be paid twice. */
export function isRetryableOpenAIError(error: OpenAITextError): boolean {
  if (error.status === null) return false;
  if (error.status === 429) return !QUOTA_CODES.includes(error.code || '');
  return error.status >= 500;
}

async function callOpenAI(
  route: TextRoute,
  request: TextRequest,
  record: (a: AiAttempt) => void,
  attempts: AiAttempt[]
): Promise<TextResult> {
  const key = providerApiKey('openai');
  if (!key) throw new Error('OPENAI_API_KEY is not set: OpenAI cannot answer this request.');
  const body = JSON.stringify(buildChatBody(route, request.params));
  const { meta } = request;
  const callId = generateCorrelationId();
  const callStart = Date.now();
  const log = (fields: { status: 'success' | 'error'; error?: string; inputTokens?: number; outputTokens?: number }) =>
    logAICall({
      callId,
      correlationId: request.correlationId ?? '',
      projectId: meta?.projectId,
      sessionId: meta?.sessionId,
      stage: meta?.stage,
      promptVersion: meta?.promptVersion,
      model: route.model,
      latencyMs: Date.now() - callStart,
      ...fields,
    });

  // The same attempts and backoff as `callGeminiText` (maxRetries counts every attempt, default 3; 2 s doubling), so
  // a route's own loop around this call multiplies to no more attempts than it made on Gemini.
  const maxAttempts = Math.max(1, request.maxRetries ?? 3);
  let delay = request.initialDelayMs ?? 2000;
  for (let attempt = 1; ; attempt += 1) {
    const started = new Date();
    const failed = (error: OpenAITextError): OpenAITextError => {
      record({
        attempt,
        provider: 'openai',
        model: route.model,
        status: 'failed',
        usage: null,
        error: error.message,
        http_status: error.status,
        request_id: error.requestId,
        started_at: started.toISOString(),
        ended_at: new Date().toISOString(),
      });
      return error;
    };

    let error: OpenAITextError;
    try {
      const reply = await fetch(CHAT_URL, {
        method: 'POST',
        headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
        body,
      });
      const requestId = reply.headers.get('x-request-id');
      const json = (await reply.json().catch(() => ({}))) as ChatReply;
      if (reply.ok) {
        const usage = openaiUsage(json, route.model, requestId || json.id || null);
        record({
          attempt,
          provider: 'openai',
          model: usage.model,
          status: 'completed',
          usage,
          error: null,
          http_status: reply.status,
          request_id: usage.request_id,
          started_at: started.toISOString(),
          ended_at: new Date().toISOString(),
        });
        log({ status: 'success', inputTokens: usage.input_tokens, outputTokens: usage.output_tokens });
        const config = (request.params.config || {}) as GeminiConfig;
        return { response: geminiShaped(json, usage, config.responseSchema), route, usage, attempts };
      }
      const code = json.error?.code || json.error?.type || String(reply.status);
      const quota = QUOTA_CODES.includes(code);
      error = failed(
        new OpenAITextError(
          `OpenAI text ${reply.status} ${code}: ${quota ? 'quota exceeded. ' : ''}${(json.error?.message || '').slice(0, 300)}`,
          reply.status,
          code,
          requestId
        )
      );
    } catch (thrown) {
      error = failed(
        new OpenAITextError(`OpenAI text network error: ${String((thrown as Error)?.message ?? thrown)}`, null, null, null)
      );
    }

    if (attempt >= maxAttempts || !isRetryableOpenAIError(error)) {
      log({ status: 'error', error: error.message });
      throw error;
    }
    const stageLabel = meta?.stage ? ` [${meta.stage}]` : '';
    console.warn(`OpenAI${stageLabel}: attempt ${attempt} failed (${error.status}). Retrying in ${delay}ms...`);
    await new Promise((resolve) => setTimeout(resolve, delay));
    delay *= 2;
  }
}
