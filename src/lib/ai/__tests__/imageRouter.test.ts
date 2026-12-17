/**
 * 12-17 (OpenAI migration): the per-task picture switch. No network: fetch and the Gemini wrapper are stand-ins.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const gemini = vi.hoisted(() => ({ callGeminiImage: vi.fn() }));
vi.mock('@/lib/ai/gemini', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/ai/gemini')>()),
  callGeminiImage: gemini.callGeminiImage,
}));
vi.mock('@/lib/ai/logger', () => ({ logAICall: vi.fn(), generateCorrelationId: () => 'cid' }));

import { callImage, imageApiKey } from '@/lib/ai/imageRouter';
import type { AiAttempt } from '@/lib/ai/textRouter';

const PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const PARAMS = {
  model: 'gemini-2.5-flash-image',
  contents: { parts: [{ text: 'A quiet harbour at dawn' }, { inlineData: { data: PNG_B64, mimeType: 'image/png' } }] },
  config: { imageConfig: { aspectRatio: '16:9' } },
};

beforeEach(() => {
  for (const key of ['AI_DEFAULT_PROVIDER', 'IMAGE_DRAW_PROVIDER', 'OPENAI_API_KEY', 'GEMINI_API_KEY', 'KEYFRAME_IMAGE_PROVIDER', 'KEYFRAME_IMAGE_MODEL']) {
    vi.stubEnv(key, '');
  }
  gemini.callGeminiImage.mockReset();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('callImage', () => {
  it('auto with the OpenAI key: one edits call with the owner model, a Gemini-shaped reply and the usage', async () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    const fetchMock = vi.fn(async (_url: string, _init?: RequestInit) =>
      new Response(
        JSON.stringify({
          data: [{ b64_json: PNG_B64 }],
          usage: { input_tokens: 900, output_tokens: 4000, total_tokens: 4900, input_tokens_details: { text_tokens: 100, image_tokens: 800 } },
        }),
        { status: 200, headers: { 'x-request-id': 'req_img' } }
      )
    );
    vi.stubGlobal('fetch', fetchMock);
    const attempts: AiAttempt[] = [];
    const { response, route, usage } = await callImage('keyframe_image', { params: PARAMS, geminiApiKey: 'g-caller', attempts });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0][0]).toBe('https://api.openai.com/v1/images/edits');
    const form = fetchMock.mock.calls[0][1]?.body as FormData;
    expect(form.get('model')).toBe('gpt-image-2.6-sunburst');
    expect(form.get('size')).toBe('1376x768');
    expect(route).toEqual({ task: 'keyframe_image', provider: 'openai', model: 'gpt-image-2.6-sunburst' });
    expect(response.candidates?.[0]?.content?.parts?.[0]?.inlineData?.data).toBe(PNG_B64);
    expect(usage).toMatchObject({ input_tokens: 900, input_image_tokens: 800, output_tokens: 4000, provider: 'openai', request_id: 'req_img' });
    expect(attempts).toEqual([expect.objectContaining({ status: 'completed', provider: 'openai', model: 'gpt-image-2.6-sunburst' })]);
    expect(gemini.callGeminiImage).not.toHaveBeenCalled();
  });

  it('Gemini when the switch says so: the same request, the caller key, one attempt', async () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('KEYFRAME_IMAGE_PROVIDER', 'gemini');
    const reply = { candidates: [{ content: { parts: [{ inlineData: { data: PNG_B64, mimeType: 'image/png' } }] } }], usageMetadata: { promptTokenCount: 5 } };
    gemini.callGeminiImage.mockResolvedValue(reply);
    const meta = { stage: 'nano-banana-primary', routeKind: 'direct' as const };
    const { response, route, attempts } = await callImage('keyframe_image', { params: PARAMS, geminiApiKey: 'g-caller', meta });
    expect(response).toBe(reply);
    expect(route.provider).toBe('gemini');
    expect(gemini.callGeminiImage.mock.calls[0][0]).toEqual({ apiKey: 'g-caller', params: PARAMS, meta, correlationId: undefined });
    expect(gemini.callGeminiImage.mock.calls[0][0].params).toBe(PARAMS);
    expect(attempts).toHaveLength(1);
  });

  it('an OpenAI error is reported and rethrown, with no Gemini fallback', async () => {
    vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
    vi.stubEnv('GEMINI_API_KEY', 'g-server');
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ error: { code: 'moderation_blocked', message: 'no' } }), { status: 400 })));
    const attempts: AiAttempt[] = [];
    await expect(callImage('keyframe_image', { params: PARAMS, attempts })).rejects.toThrow('OpenAI image 400 moderation_blocked: no');
    expect(attempts).toEqual([expect.objectContaining({ status: 'failed', http_status: 400, usage: null })]);
    expect(gemini.callGeminiImage).not.toHaveBeenCalled();
  });

  it('imageApiKey: the routed provider’s key; a caller key only ever goes to Gemini', () => {
    vi.stubEnv('GEMINI_API_KEY', 'g-server');
    expect(imageApiKey('thumbnail_image', 'm', 'g-caller')).toBe('g-caller');
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'openai');
    expect(imageApiKey('thumbnail_image', 'm', 'g-caller')).toBeUndefined();
  });
});
