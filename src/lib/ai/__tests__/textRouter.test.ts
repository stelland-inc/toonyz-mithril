/**
 * 12-17 (OpenAI migration): the frontend text router. No network: fetch and the Gemini wrapper are stand-ins.
 */
import { Type } from '@google/genai';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const gemini = vi.hoisted(() => ({ callGeminiText: vi.fn() }));
vi.mock('@/lib/ai/gemini', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/ai/gemini')>()),
  callGeminiText: gemini.callGeminiText,
}));
vi.mock('@/lib/ai/logger', () => ({ logAICall: vi.fn(), generateCorrelationId: () => 'cid' }));

import { dropOptionalNulls, toOpenAISchema } from '@/lib/ai/jsonSchema';
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { AiRoutingConfigError, isAdultRequest, resolveImageRoute, resolveTextRoute, TEXT_TASKS } from '@/lib/ai/routing';
import {
  acceptsSampling,
  buildChatBody,
  callText,
  OpenAITextError,
  textApiKey,
  textKeyMissingMessage,
  toChatMessages,
  type AiAttempt,
} from '@/lib/ai/textRouter';

const PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const GEMINI_MODEL = 'gemini-3.5-flash-lite';

/** A Chat Completions reply as the live probe saw it (API_PROBE.md). */
function chatReply(content: string | null, extra: Record<string, unknown> = {}) {
  return {
    id: 'chatcmpl-1',
    model: 'gpt-6.2-sol',
    choices: [{ message: { content, refusal: null }, finish_reason: 'stop' }],
    usage: {
      prompt_tokens: 120,
      completion_tokens: 40,
      total_tokens: 160,
      prompt_tokens_details: { cached_tokens: 20, image_tokens: 0 },
      completion_tokens_details: { reasoning_tokens: 12 },
    },
    ...extra,
  };
}

function stubFetch(status: number, body: unknown, headers: Record<string, string> = { 'x-request-id': 'req_1' }) {
  const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => new Response(JSON.stringify(body), { status, headers }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
}

function sentBody(fetchMock: ReturnType<typeof vi.fn>): Record<string, unknown> {
  const [, init] = fetchMock.mock.calls[0] as [string, RequestInit];
  return JSON.parse(String(init.body)) as Record<string, unknown>;
}

const ENV_KEYS = [
  'AI_DEFAULT_PROVIDER',
  'OPENAI_API_KEY',
  'GEMINI_API_KEY',
  'IMAGE_DRAW_PROVIDER',
  'NSFW_IMAGE_PROVIDER',
  'KEYFRAME_IMAGE_PROVIDER',
  'BACKGROUND_IMAGE_PROVIDER',
  'BACKGROUND_IMAGE_MODEL',
];

beforeEach(() => {
  for (const key of ENV_KEYS) vi.stubEnv(key, '');
  for (const task of Object.keys(TEXT_TASKS)) {
    const t = task.toUpperCase();
    vi.stubEnv(`${t}_PROVIDER`, '');
    vi.stubEnv(`${t}_MODEL`, '');
    vi.stubEnv(`${t}_REASONING_EFFORT`, '');
  }
  gemini.callGeminiText.mockReset();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('resolveTextRoute', () => {
  it('auto: OpenAI with the owner model when the key is set, else Gemini with the route model', () => {
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toEqual({
      task: 'storyboard_writing',
      provider: 'gemini',
      model: GEMINI_MODEL,
    });
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toEqual({
      task: 'storyboard_writing',
      provider: 'openai',
      model: 'gpt-6.2-sol',
      reasoningEffort: 'medium',
    });
    expect(resolveTextRoute('direction_analysis', GEMINI_MODEL)).toEqual({
      task: 'direction_analysis', provider: 'gemini', model: 'gemini-4-neon',
    });
    expect(resolveTextRoute('visual_qa_location', GEMINI_MODEL)).toMatchObject({
      model: 'gpt-6.1-terra',
      reasoningEffort: 'low',
    });
    expect(resolveTextRoute('visual_qa_critical', GEMINI_MODEL)).toMatchObject({ provider: 'gemini', model: 'gemini-4-neon' });
    expect(resolveTextRoute('prompt_translation', GEMINI_MODEL)).toMatchObject({ model: 'gpt-6.2-sol', reasoningEffort: 'low' });
  });

  it('12-18: Direction, Story Reasoning and Critical QA always run on Gemini 4 Neon, never Astra or another Gemini', () => {
    for (const task of ['direction_analysis', 'story_reasoning', 'visual_qa_critical']) {
      for (const env of [{}, { OPENAI_API_KEY: 'sk-test-not-real' }, { AI_DEFAULT_PROVIDER: 'openai' }]) {
        vi.unstubAllEnvs();
        for (const [k, v] of Object.entries(env)) vi.stubEnv(k, v);
        expect(resolveTextRoute(task, 'gemini-3.8-flash')).toEqual({ task, provider: 'gemini', model: 'gemini-4-neon' });
      }
      vi.unstubAllEnvs();
      vi.stubEnv(`${task.toUpperCase()}_MODEL`, 'gemini-4-hydrogen');
      expect(() => resolveTextRoute(task, 'gemini-3.8-flash')).toThrow(AiRoutingConfigError);
      vi.unstubAllEnvs();
      vi.stubEnv(`${task.toUpperCase()}_PROVIDER`, 'openai');
      expect(() => resolveTextRoute(task, 'gemini-3.8-flash')).toThrow(AiRoutingConfigError);
      vi.unstubAllEnvs();
      vi.stubEnv(`${task.toUpperCase()}_MODEL`, 'gemini-4-neon');
      expect(resolveTextRoute(task, 'gemini-3.8-flash').model).toBe('gemini-4-neon');
    }
  });

  it('AI_DEFAULT_PROVIDER and <TASK>_PROVIDER override auto; the task setting wins', () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'gemini');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('gemini');
    vi.stubEnv('JUDGE_PROVIDER', 'OpenAI');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('openai');
    vi.stubEnv('JUDGE_PROVIDER', 'auto');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('gemini');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    vi.stubEnv('OPENAI_API_KEY', '');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('openai');
  });

  it('<TASK>_MODEL applies to the chosen provider; with an explicit provider of another family it is an error', () => {
    vi.stubEnv('STORYBOARD_WRITING_MODEL', 'gemini-3.8-flash');
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL).model).toBe('gemini-3.8-flash');
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('STORYBOARD_WRITING_PROVIDER', 'openai');
    expect(() => resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toThrow(AiRoutingConfigError);
    vi.stubEnv('STORYBOARD_WRITING_PROVIDER', '');
    vi.stubEnv('STORYBOARD_WRITING_MODEL', 'gpt-6.3-astra');
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toMatchObject({ model: 'gpt-6.3-astra', reasoningEffort: 'medium' });
  });

  it('reasoning effort: env value checked against the model; unknown models get none unless env names one', () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('VISUAL_QA_REASONING_EFFORT', 'none');
    expect(resolveTextRoute('visual_qa', GEMINI_MODEL).reasoningEffort).toBe('none'); // Terra takes none
    vi.stubEnv('STORYBOARD_WRITING_REASONING_EFFORT', 'none');
    expect(() => resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toThrow(/not accepted by gpt-6.2-sol/);
    vi.stubEnv('STORYBOARD_WRITING_REASONING_EFFORT', 'max');
    expect(() => resolveTextRoute('storyboard_writing', GEMINI_MODEL)).toThrow(AiRoutingConfigError);
    vi.stubEnv('STORYBOARD_WRITING_REASONING_EFFORT', '');
    vi.stubEnv('STORYBOARD_WRITING_MODEL', 'gpt-6-luna');
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL).reasoningEffort).toBeUndefined();
    vi.stubEnv('STORYBOARD_WRITING_REASONING_EFFORT', 'minimal');
    expect(resolveTextRoute('storyboard_writing', GEMINI_MODEL).reasoningEffort).toBe('minimal');
  });

  it('pinned tasks stay on Gemini under auto, and move only by their own setting', () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    expect(resolveTextRoute('character_bbox', GEMINI_MODEL).provider).toBe('gemini');
    expect(resolveTextRoute('nsfw_prompt_rewrite', GEMINI_MODEL).provider).toBe('gemini');
    vi.stubEnv('CHARACTER_BBOX_PROVIDER', 'openai');
    expect(resolveTextRoute('character_bbox', GEMINI_MODEL)).toMatchObject({ provider: 'openai', model: 'gpt-6.1-terra' });
  });

  it('unknown tasks and providers are errors', () => {
    expect(() => resolveTextRoute('nope', GEMINI_MODEL)).toThrow(/Unknown AI text task/);
    vi.stubEnv('JUDGE_PROVIDER', 'mistral');
    expect(() => resolveTextRoute('judge', GEMINI_MODEL)).toThrow(/not a frontend provider/);
    vi.stubEnv('JUDGE_PROVIDER', 'anthropic');
    expect(() => resolveTextRoute('judge', GEMINI_MODEL)).toThrow(/no Anthropic client/);
  });

  it('textApiKey: OpenAI uses the server key only; a caller key goes to Gemini only', () => {
    vi.stubEnv('GEMINI_API_KEY', 'g-server');
    expect(textApiKey('judge', GEMINI_MODEL, 'g-caller')).toBe('g-caller');
    expect(textApiKey('judge', GEMINI_MODEL)).toBe('g-server');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    expect(textApiKey('judge', GEMINI_MODEL, 'g-caller')).toBeUndefined();
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(textApiKey('judge', GEMINI_MODEL, 'g-caller')).toBe('sk-test-not-real');
  });
});

describe('resolveImageRoute', () => {
  it('<TASK>_PROVIDER, then IMAGE_DRAW_PROVIDER, then AI_DEFAULT_PROVIDER, then the key', () => {
    expect(resolveImageRoute('thumbnail_image', 'gemini-2.5-flash-image')).toEqual({
      task: 'thumbnail_image',
      provider: 'gemini',
      model: 'gemini-2.5-flash-image',
    });
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(resolveImageRoute('thumbnail_image', 'x')).toMatchObject({ provider: 'openai', model: 'gpt-image-2.6-sunburst' });
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'gemini');
    expect(resolveImageRoute('thumbnail_image', 'x').provider).toBe('gemini');
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'openai');
    expect(resolveImageRoute('thumbnail_image', 'x').provider).toBe('openai');
    vi.stubEnv('THUMBNAIL_IMAGE_PROVIDER', 'gemini');
    expect(resolveImageRoute('thumbnail_image', 'x').provider).toBe('gemini');
    vi.stubEnv('THUMBNAIL_IMAGE_MODEL', 'gpt-image-2.6-flare');
    expect(() => resolveImageRoute('thumbnail_image', 'x')).toThrow(AiRoutingConfigError);
  });
});

describe('Gemini schema → strict JSON schema', () => {
  const schema = {
    type: Type.OBJECT,
    properties: {
      name: { type: Type.STRING },
      mood: { type: Type.STRING, enum: ['calm', 'tense'] },
      note: { type: Type.STRING, nullable: true },
      tags: { type: Type.ARRAY, items: { type: Type.STRING }, minItems: '1' },
      place: {
        type: Type.OBJECT,
        properties: { label: { type: Type.STRING }, floor: { type: Type.INTEGER } },
        required: ['label'],
        propertyOrdering: ['label', 'floor'],
      },
    },
    required: ['name', 'note'],
  };

  it('lists every property as required, closes objects, makes optional ones nullable, keeps optional lists lists', () => {
    const { schema: out, strict, wrapped } = toOpenAISchema(schema);
    expect(strict).toBe(true);
    expect(wrapped).toBe(false);
    expect(out).toEqual({
      type: 'object',
      properties: {
        name: { type: 'string' },
        mood: { type: ['string', 'null'], enum: ['calm', 'tense', null] },
        note: { type: ['string', 'null'] },
        // An optional list is a required, non-null list: the model answers [] (a missing list crashes a reader's map).
        tags: { type: 'array', items: { type: 'string' }, minItems: 1 },
        place: {
          type: ['object', 'null'],
          properties: { label: { type: 'string' }, floor: { type: ['integer', 'null'] } },
          required: ['label', 'floor'],
          additionalProperties: false,
        },
      },
      required: ['name', 'mood', 'note', 'tags', 'place'],
      additionalProperties: false,
    });
  });

  it('drops the nulls strict mode forced on optional fields, keeps a null the schema allows', () => {
    const answer = { name: 'Bora', mood: null, note: null, tags: null, place: { label: 'pier', floor: null } };
    expect(dropOptionalNulls(answer, schema)).toEqual({ name: 'Bora', note: null, place: { label: 'pier' } });
  });

  it('wraps a non-object root and sends a free-form object non-strict', () => {
    const list = toOpenAISchema({ type: Type.ARRAY, items: { type: Type.STRING } });
    expect(list).toEqual({
      schema: {
        type: 'object',
        properties: { result: { type: 'array', items: { type: 'string' } } },
        required: ['result'],
        additionalProperties: false,
      },
      strict: true,
      wrapped: true,
    });
    expect(toOpenAISchema({ type: Type.OBJECT, properties: { extra: { type: Type.OBJECT } } }).strict).toBe(false);
  });
});

describe('Gemini request → Chat Completions body', () => {
  const route = { task: 'image_analysis', provider: 'openai' as const, model: 'gpt-6.1-terra', reasoningEffort: 'low' };

  it('keeps order, sends pictures as data URLs, and the system instruction first', () => {
    const messages = toChatMessages(
      [{ inlineData: { mimeType: 'image/jpeg', data: PNG_B64 } }, { text: 'Describe the room.' }],
      { parts: [{ text: 'You are a set designer.' }] }
    );
    expect(messages).toEqual([
      { role: 'system', content: 'You are a set designer.' },
      {
        role: 'user',
        content: [
          { type: 'image_url', image_url: { url: `data:image/jpeg;base64,${PNG_B64}` } },
          { type: 'text', text: 'Describe the room.' },
        ],
      },
    ]);
    expect(toChatMessages([{ role: 'user', parts: [{ text: 'a' }] }, { role: 'model', parts: [{ text: 'b' }] }])).toEqual([
      { role: 'user', content: 'a' },
      { role: 'assistant', content: 'b' },
    ]);
    expect(() => toChatMessages([{ fileData: { fileUri: 'files/abc', mimeType: 'application/pdf' } }])).toThrow(/cannot take/);
  });

  it('omits temperature for gpt-6*, sends reasoning effort and strict json_schema', () => {
    expect(acceptsSampling('gpt-6.2-sol')).toBe(false);
    expect(acceptsSampling('gpt-5.4-mini')).toBe(false);
    expect(acceptsSampling('o4-mini')).toBe(false);
    expect(acceptsSampling('gpt-4.1')).toBe(true);
    expect(acceptsSampling('gpt-4.1', 'low')).toBe(false); // any call that sends a reasoning effort
    const body = buildChatBody(route, {
      model: GEMINI_MODEL,
      contents: 'List the rooms as JSON.',
      config: {
        temperature: 0.1,
        topP: 0.9,
        responseMimeType: 'application/json',
        responseSchema: { type: Type.OBJECT, properties: { rooms: { type: Type.ARRAY, items: { type: Type.STRING } } } },
      },
    });
    expect(body).toEqual({
      model: 'gpt-6.1-terra',
      messages: [{ role: 'user', content: 'List the rooms as JSON.' }],
      reasoning_effort: 'low',
      response_format: {
        type: 'json_schema',
        json_schema: {
          name: 'response',
          strict: true,
          schema: {
            type: 'object',
            properties: { rooms: { type: 'array', items: { type: 'string' } } },
            required: ['rooms'],
            additionalProperties: false,
          },
        },
      },
    });
    const older = buildChatBody({ ...route, model: 'gpt-4.1', reasoningEffort: undefined }, {
      model: GEMINI_MODEL,
      contents: 'x',
      config: { temperature: 0.6 },
    });
    expect(older.temperature).toBe(0.6);
  });

  it('JSON mode without a schema says "JSON" when the prompt does not', () => {
    const body = buildChatBody(route, { model: GEMINI_MODEL, contents: 'Name it.', config: { responseMimeType: 'application/json' } });
    expect(body.response_format).toEqual({ type: 'json_object' });
    expect((body.messages as { content: string }[])[0]).toEqual({ role: 'system', content: 'Reply with one JSON object.' });
  });
});

describe('callText on OpenAI', () => {
  beforeEach(() => vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real'));

  it('makes one Chat Completions call and answers in Gemini shape with the full usage', async () => {
    const fetchMock = stubFetch(200, chatReply('{"en":"an empty pier","ko":null}'));
    const attempts: AiAttempt[] = [];
    const schema = { type: Type.OBJECT, properties: { en: { type: Type.STRING }, ko: { type: Type.STRING } }, required: ['en'] };
    const { response, route, usage } = await callText('location_analysis', {
      params: { model: GEMINI_MODEL, contents: 'Rewrite as JSON.', config: { responseMimeType: 'application/json', responseSchema: schema } },
      geminiApiKey: 'g-caller-key',
      attempts,
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit];
    expect(url).toBe('https://api.openai.com/v1/chat/completions');
    expect((init.headers as Record<string, string>).Authorization).toBe('Bearer sk-test-not-real');
    expect(sentBody(fetchMock)).toMatchObject({ model: 'gpt-6.2-sol', reasoning_effort: 'low' });
    expect(route).toEqual({ task: 'location_analysis', provider: 'openai', model: 'gpt-6.2-sol', reasoningEffort: 'low' });
    expect(response.text).toBe('{"en":"an empty pier"}'); // the optional null is gone, as Gemini would omit it
    expect(response.candidates?.[0]?.content?.parts?.[0]?.text).toBe('{"en":"an empty pier"}');
    expect(response.usageMetadata).toMatchObject({ promptTokenCount: 120, candidatesTokenCount: 40, cachedContentTokenCount: 20 });
    expect(usage).toEqual({
      input_tokens: 120,
      output_tokens: 40,
      total_tokens: 160,
      thinking_tokens: 0,
      cached_input_tokens: 20,
      reasoning_tokens: 12,
      input_image_tokens: 0,
      provider: 'openai',
      model: 'gpt-6.2-sol',
      request_id: 'req_1',
    });
    expect(attempts).toHaveLength(1);
    expect(attempts[0]).toMatchObject({ attempt: 1, provider: 'openai', status: 'completed', http_status: 200, request_id: 'req_1' });
    expect(gemini.callGeminiText).not.toHaveBeenCalled();
  });

  it('unwraps a list answer', async () => {
    stubFetch(200, chatReply('{"result":["a","b"]}'));
    const { response } = await callText('image_analysis', {
      params: { model: GEMINI_MODEL, contents: 'x', config: { responseSchema: { type: Type.ARRAY, items: { type: Type.STRING } } } },
    });
    expect(JSON.parse(response.text as string)).toEqual(['a', 'b']);
  });

  it('reads a refusal as Gemini’s safety block: no text', async () => {
    stubFetch(200, chatReply(null, { choices: [{ message: { content: null, refusal: 'no' }, finish_reason: 'stop' }] }));
    const { response } = await callText('prompt_rewrite', { params: { model: GEMINI_MODEL, contents: 'x' } });
    expect(response.text).toBeUndefined();
    expect(response.candidates?.[0]?.finishReason).toBe('SAFETY');
  });

  it('maps errors with the HTTP status in the message, reports the failed attempt, and never falls back', async () => {
    stubFetch(429, { error: { code: 'rate_limit_exceeded', message: 'slow down' } });
    const attempts: AiAttempt[] = [];
    // One attempt allowed here (maxRetries: 1); the retries themselves are covered under 'review fixes'.
    const error = await callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, attempts, maxRetries: 1 }).catch(
      (e) => e
    );
    expect(error).toBeInstanceOf(OpenAITextError);
    expect(error.message).toBe('OpenAI text 429 rate_limit_exceeded: slow down');
    expect(error.status).toBe(429);
    expect(attempts).toEqual([expect.objectContaining({ status: 'failed', http_status: 429, usage: null, request_id: 'req_1' })]);
    expect(gemini.callGeminiText).not.toHaveBeenCalled();

    stubFetch(429, { error: { code: 'insufficient_quota', message: 'pay' } });
    await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' } })).rejects.toThrow(/quota exceeded/);

    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('socket hang up'); }));
    await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' } })).rejects.toThrow(
      'OpenAI text network error: socket hang up'
    );
  });

  it('a missing OpenAI key is an error before any call', async () => {
    vi.stubEnv('OPENAI_API_KEY', '');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    const fetchMock = stubFetch(200, chatReply('x'));
    await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' } })).rejects.toThrow(/OPENAI_API_KEY/);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

describe('callText on Gemini', () => {
  beforeEach(() => vi.stubEnv('GEMINI_API_KEY', 'g-server'));

  it('passes the same request to callGeminiText, with the caller key and today’s retry settings', async () => {
    const reply = { text: 'ok', usageMetadata: { promptTokenCount: 10, candidatesTokenCount: 3, thoughtsTokenCount: 5 }, responseId: 'r9' };
    gemini.callGeminiText.mockResolvedValue(reply);
    const params = { model: GEMINI_MODEL, contents: 'x' };
    const meta = { stage: 's', routeKind: 'direct' as const, promptVersion: '1.0.0' };
    const { response, usage, attempts } = await callText('prompt_rewrite', { params, geminiApiKey: 'g-caller', maxRetries: 1, meta });
    expect(response).toBe(reply);
    const options = gemini.callGeminiText.mock.calls[0][0];
    expect(options.params).toBe(params); // the very object: the request is unchanged
    expect(options).toMatchObject({ apiKey: 'g-caller', maxRetries: 1, meta });
    expect(usage).toMatchObject({ input_tokens: 10, output_tokens: 3, thinking_tokens: 5, provider: 'gemini', model: GEMINI_MODEL, request_id: 'r9' });
    expect(attempts).toEqual([expect.objectContaining({ attempt: 1, provider: 'gemini', status: 'completed' })]);
  });

  it('reports every retry the wrapper makes', async () => {
    gemini.callGeminiText.mockImplementation(async (options) => {
      const now = new Date();
      options.onAttempt({ attempt: 1, error: new Error('503 UNAVAILABLE'), startedAt: now, endedAt: now });
      const reply = { text: 'ok', usageMetadata: { promptTokenCount: 1, candidatesTokenCount: 1 } };
      options.onAttempt({ attempt: 2, response: reply, startedAt: now, endedAt: now });
      return reply;
    });
    const { attempts } = await callText('prompt_rewrite', { params: { model: GEMINI_MODEL, contents: 'x' } });
    expect(attempts.map((a) => [a.attempt, a.status, a.http_status])).toEqual([
      [1, 'failed', 503],
      [2, 'completed', 200],
    ]);
  });

  it('<TASK>_MODEL replaces the Gemini model; a Gemini error is rethrown as is', async () => {
    vi.stubEnv('PROMPT_REWRITE_MODEL', 'gemini-3.8-flash');
    gemini.callGeminiText.mockRejectedValue(new Error('boom'));
    await expect(callText('prompt_rewrite', { params: { model: GEMINI_MODEL, contents: 'x' } })).rejects.toThrow('boom');
    expect(gemini.callGeminiText.mock.calls[0][0].params.model).toBe('gemini-3.8-flash');
  });
});

describe('review fixes (12-17)', () => {
  it('an optional top-level list (backgrounds, modes, characters) is required and non-null', () => {
    const { schema } = toOpenAISchema({
      type: Type.OBJECT,
      properties: { backgrounds: { type: Type.ARRAY, items: { type: Type.OBJECT, properties: { name: { type: Type.STRING } } } } },
    });
    expect(schema).toMatchObject({ required: ['backgrounds'], properties: { backgrounds: { type: 'array' } } });
    // A list the Gemini schema itself marks nullable may still be null.
    const nullable = toOpenAISchema({ type: Type.OBJECT, properties: { tags: { type: Type.ARRAY, nullable: true, items: { type: Type.STRING } } } });
    expect((nullable.schema.properties as Record<string, { type: unknown }>).tags.type).toEqual(['array', 'null']);
  });

  it('a call that sends a reasoning effort never carries temperature, whatever the model', () => {
    const body = buildChatBody(
      { task: 'judge', provider: 'openai', model: 'gpt-5.4-mini', reasoningEffort: 'low' },
      { model: GEMINI_MODEL, contents: 'x', config: { temperature: 0.2, topP: 0.5 } }
    );
    expect(body).not.toHaveProperty('temperature');
    expect(body).not.toHaveProperty('top_p');
  });

  describe('OpenAI retries like callGeminiText', () => {
    beforeEach(() => vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real'));

    function sequence(...replies: [number, unknown][]) {
      const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) => {
        const [status, body] = replies.shift() ?? [500, {}];
        return new Response(JSON.stringify(body), { status, headers: { 'x-request-id': `req_${replies.length}` } });
      });
      vi.stubGlobal('fetch', fetchMock);
      return fetchMock;
    }

    it('retries a rate limit and a server error up to maxRetries (default 3), recording each attempt', async () => {
      const fetchMock = sequence(
        [429, { error: { code: 'rate_limit_exceeded', message: 'slow' } }],
        [503, { error: { code: 'server_error', message: 'busy' } }],
        [200, chatReply('ok')]
      );
      const { response, attempts } = await callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, initialDelayMs: 0 });
      expect(fetchMock).toHaveBeenCalledTimes(3);
      expect(response.text).toBe('ok');
      expect(attempts.map((a) => [a.attempt, a.status, a.http_status])).toEqual([
        [1, 'failed', 429],
        [2, 'failed', 503],
        [3, 'completed', 200],
      ]);
    });

    it('stops at maxRetries and throws the last error', async () => {
      const fetchMock = sequence([503, {}], [503, {}], [503, {}]);
      const attempts: AiAttempt[] = [];
      await expect(
        callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, maxRetries: 2, initialDelayMs: 0, attempts })
      ).rejects.toThrow(/^OpenAI text 503/);
      expect(fetchMock).toHaveBeenCalledTimes(2);
      expect(attempts.map((a) => a.attempt)).toEqual([1, 2]);
    });

    it('does not retry an exhausted quota, a bad request or a network error', async () => {
      let fetchMock = sequence([429, { error: { code: 'insufficient_quota', message: 'pay' } }], [200, chatReply('ok')]);
      await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, initialDelayMs: 0 })).rejects.toThrow(/quota/);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      fetchMock = sequence([400, { error: { code: 'invalid_request_error', message: 'bad' } }], [200, chatReply('ok')]);
      await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, initialDelayMs: 0 })).rejects.toThrow(/400/);
      expect(fetchMock).toHaveBeenCalledTimes(1);
      const network = vi.fn(async () => { throw new TypeError('reset'); });
      vi.stubGlobal('fetch', network);
      await expect(callText('judge', { params: { model: GEMINI_MODEL, contents: 'x' }, initialDelayMs: 0 })).rejects.toThrow(/network/);
      expect(network).toHaveBeenCalledTimes(1);
    });
  });

  it('adult requests: the body flag or the header; their tasks and pictures stay on Gemini under auto', () => {
    expect(isAdultRequest(new Headers(), { isNsfw: true })).toBe(true);
    expect(isAdultRequest(new Headers({ 'X-Mithril-Adult': '1' }), {})).toBe(true);
    expect(isAdultRequest(new Headers(), { isNsfw: false })).toBe(false);
    expect(isAdultRequest(null, undefined)).toBe(false);
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(resolveTextRoute('nsfw_analysis', GEMINI_MODEL).provider).toBe('gemini');
    expect(resolveImageRoute('keyframe_image', 'g', true).provider).toBe('gemini');
    expect(resolveImageRoute('keyframe_image', 'g', false).provider).toBe('openai');
    vi.stubEnv('NSFW_IMAGE_PROVIDER', 'openai');
    expect(resolveImageRoute('keyframe_image', 'g', true).provider).toBe('openai');
  });

  it('the missing-key message names the provider chosen', () => {
    expect(textKeyMissingMessage('judge', GEMINI_MODEL)).toBe('GEMINI_API_KEY is not configured');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    expect(textKeyMissingMessage('judge', GEMINI_MODEL)).toBe('OPENAI_API_KEY is not configured');
  });

  it('normalizeGeminiError names OpenAI for an OpenAI server error', () => {
    expect(normalizeGeminiError(new Error('OpenAI text 500 server_error: boom'))).toBe('OpenAI service error. Please try again later.');
    expect(normalizeGeminiError(new Error('OpenAI image 503 x: y'))).toBe('The AI model is currently overloaded. Please try again later.');
    expect(normalizeGeminiError(new Error('OpenAI text 400 invalid_request_error: bad'))).toBe('OpenAI text 400 invalid_request_error: bad');
    expect(normalizeGeminiError(new Error('Internal error 500'))).toBe('Google AI Service Internal Error. Please try again later.');
  });
});

describe('round 3: the backend routing rules', () => {
  it('rule 1: AI_DEFAULT_PROVIDER=anthropic never throws; frontend text, vision and pictures follow the auto rule', () => {
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'anthropic');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('gemini'); // no OpenAI key
    expect(resolveImageRoute('background_image', 'gemini-3-pro-image').provider).toBe('gemini');
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(resolveTextRoute('judge', GEMINI_MODEL)).toMatchObject({ provider: 'openai', model: 'gpt-6.2-sol' });
    expect(resolveTextRoute('image_analysis', GEMINI_MODEL)).toMatchObject({ provider: 'openai', model: 'gpt-6.1-terra' });
    expect(resolveImageRoute('background_image', 'gemini-3-pro-image').provider).toBe('openai');
    // A pin still holds under anthropic.
    expect(resolveTextRoute('character_bbox', GEMINI_MODEL).provider).toBe('gemini');
    // Unknown values still throw.
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'mistral');
    expect(() => resolveTextRoute('judge', GEMINI_MODEL)).toThrow(/AI_DEFAULT_PROVIDER="mistral"/);
    expect(() => resolveImageRoute('background_image', 'g')).toThrow(AiRoutingConfigError);
  });

  it('rule 2: with <TASK>_PROVIDER unset or auto, <TASK>_MODEL picks the provider by its family', () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('JUDGE_MODEL', 'gemini-3.8-flash');
    expect(resolveTextRoute('judge', GEMINI_MODEL)).toEqual({ task: 'judge', provider: 'gemini', model: 'gemini-3.8-flash' });
    vi.stubEnv('JUDGE_PROVIDER', 'auto');
    expect(resolveTextRoute('judge', GEMINI_MODEL).provider).toBe('gemini');
    vi.stubEnv('OPENAI_API_KEY', '');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'gemini');
    vi.stubEnv('VISUAL_QA_MODEL', 'gpt-6.3-astra');
    expect(resolveTextRoute('visual_qa', GEMINI_MODEL)).toMatchObject({ provider: 'openai', model: 'gpt-6.3-astra' });
    // A model family moves a pinned task too (its own setting wins, as on the backend).
    vi.stubEnv('NSFW_ANALYSIS_MODEL', 'gpt-6.1-terra');
    expect(resolveTextRoute('nsfw_analysis', GEMINI_MODEL).provider).toBe('openai');
    // Pictures: the model's family comes before IMAGE_DRAW_PROVIDER.
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'openai');
    vi.stubEnv('BACKGROUND_IMAGE_MODEL', 'gemini-3.1-flash-image');
    expect(resolveImageRoute('background_image', 'gemini-3-pro-image')).toMatchObject({ provider: 'gemini', model: 'gemini-3.1-flash-image' });
    // A Claude model names a provider the frontend does not run: the auto rule picks one, and the mismatch is an error.
    vi.stubEnv('JUDGE_PROVIDER', '');
    vi.stubEnv('JUDGE_MODEL', 'claude-sonnet-5-5');
    expect(() => resolveTextRoute('judge', GEMINI_MODEL)).toThrow(/JUDGE_MODEL="claude-sonnet-5-5" is a anthropic model/);
  });

  it('rule 3: an explicit <TASK>_PROVIDER with a model of another family is a configuration error', () => {
    vi.stubEnv('JUDGE_PROVIDER', 'gemini');
    vi.stubEnv('JUDGE_MODEL', 'gpt-6.2-sol');
    expect(() => resolveTextRoute('judge', GEMINI_MODEL)).toThrow(
      'JUDGE_MODEL="gpt-6.2-sol" is a openai model, but JUDGE_PROVIDER=gemini. Set JUDGE_PROVIDER and JUDGE_MODEL to the same provider.'
    );
    vi.stubEnv('BACKGROUND_IMAGE_PROVIDER', 'openai');
    vi.stubEnv('BACKGROUND_IMAGE_MODEL', 'gemini-3-pro-image');
    expect(() => resolveImageRoute('background_image', 'g')).toThrow(/BACKGROUND_IMAGE_PROVIDER=openai/);
    // Same family is fine.
    vi.stubEnv('BACKGROUND_IMAGE_MODEL', 'gpt-image-2.6-sunburst');
    expect(resolveImageRoute('background_image', 'g')).toMatchObject({ provider: 'openai', model: 'gpt-image-2.6-sunburst' });
  });

  it('rule 4: picture order <TASK>_PROVIDER > IMAGE_DRAW_PROVIDER (unless auto) > AI_DEFAULT_PROVIDER > auto', () => {
    const p = () => resolveImageRoute('background_image', 'gemini-3-pro-image').provider;
    expect(p()).toBe('gemini'); // auto, no OpenAI key
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    expect(p()).toBe('openai'); // auto, key set
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'gemini');
    expect(p()).toBe('gemini'); // AI_DEFAULT_PROVIDER over auto
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'auto');
    expect(p()).toBe('gemini'); // IMAGE_DRAW_PROVIDER=auto falls through to AI_DEFAULT_PROVIDER
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'openai');
    expect(p()).toBe('openai'); // IMAGE_DRAW_PROVIDER over AI_DEFAULT_PROVIDER
    vi.stubEnv('BACKGROUND_IMAGE_PROVIDER', 'gemini');
    expect(p()).toBe('gemini'); // <TASK>_PROVIDER over everything
    vi.stubEnv('BACKGROUND_IMAGE_PROVIDER', 'auto');
    expect(p()).toBe('openai'); // <TASK>_PROVIDER=auto falls through
  });

  it('an adult picture ignores a task model of another family instead of throwing', () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('BACKGROUND_IMAGE_MODEL', 'gpt-image-2.6-sunburst');
    expect(resolveImageRoute('background_image', 'gemini-3-pro-image', true)).toEqual({
      task: 'background_image',
      provider: 'gemini',
      model: 'gemini-3-pro-image',
    });
  });
});

