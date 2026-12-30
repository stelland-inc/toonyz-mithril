import sharp from 'sharp';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { callImage, imageApiKey, imageRouteFor } from '@/lib/ai/imageRouter';
import { resolveImageRoute, resolveTextRoute } from '@/lib/ai/routing';
import { callSeedreamImage, seedreamSizeFor } from '@/lib/ai/seedreamImage';
import { withAdultHeader } from '@/lib/ai/adultRequest';
import { isAdultProject } from '@/components/Mithril/config/projectTypes';

const incoming = vi.hoisted(() => ({ headers: new Headers() }));
vi.mock('next/headers', () => ({ headers: () => incoming.headers }));

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

const params = { model: 'gemini-x', contents: 'a house', config: { imageConfig: { aspectRatio: '16:9' } } };

async function answer(status: number, body?: unknown) {
  const drawn = await sharp({ create: { width: 2560, height: 1440, channels: 3, background: 'red' } }).jpeg().toBuffer();
  const fetch = vi.fn(async () =>
    Response.json(body ?? { data: [{ b64_json: drawn.toString('base64') }] }, { status })
  );
  vi.stubGlobal('fetch', fetch);
  vi.stubEnv('ARK_API_KEY', 'k');
  return fetch;
}

describe('Seedream routing', () => {
  it('draws pictures when the setting names it, and no text', () => {
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'seedream');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'gemini');
    expect(resolveImageRoute('keyframe_image', 'g')).toMatchObject({ provider: 'seedream', model: 'seedream-4-5-251128' });
    expect(resolveTextRoute('storyboard_writing', 'g').provider).toBe('gemini');
    expect(resolveImageRoute('keyframe_image', 'g', true).provider).toBe('gemini');
  });

  it("a caller's own Gemini key keeps the picture on Gemini", async () => {
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'seedream');
    const fetch = await answer(200);
    expect(imageRouteFor('prop_image', 'g', 'own')).toEqual({ task: 'prop_image', provider: 'gemini', model: 'g' });
    expect(imageRouteFor('prop_image', 'g').provider).toBe('seedream');
    expect(imageApiKey('prop_image', 'g', 'own')).toBe('own');
    await callImage('prop_image', { params, geminiApiKey: 'own' }).catch(() => {});
    expect(fetch.mock.calls.flat().join()).not.toContain('bytepluses');
  });

  it('a request an adult project marks stays on Gemini, in every picture route', () => {
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'seedream');
    expect(imageRouteFor('prop_image', 'g').provider).toBe('seedream');
    incoming.headers = new Headers(withAdultHeader({}, isAdultProject({ projectType: 'text-to-video-nsfw' })));
    expect(imageRouteFor('prop_image', 'g').provider).toBe('gemini');
    incoming.headers = new Headers(withAdultHeader({}, isAdultProject({ projectType: 'text-to-video' })));
    expect(imageRouteFor('prop_image', 'g').provider).toBe('seedream');
  });

  it('is not turned on by the Ark key alone', () => {
    vi.stubEnv('ARK_API_KEY', 'k');
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'auto');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'auto');
    vi.stubEnv('OPENAI_API_KEY', 'o');
    expect(resolveImageRoute('keyframe_image', 'g').provider).toBe('openai');
  });
});

describe('callSeedreamImage', () => {
  it('asks large', () => {
    expect([seedreamSizeFor('16:9'), seedreamSizeFor('9:16'), seedreamSizeFor('1:1')]).toEqual([
      '2560x1440', '1440x2560', '1920x1920',
    ]);
  });

  it('keeps our size as PNG, reported as seedream', async () => {
    await answer(200);
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'seedream');
    const result = await callImage('keyframe_image', { params });
    const data = result.response.candidates?.[0]?.content?.parts?.[0]?.inlineData?.data as string;
    expect(await sharp(Buffer.from(data, 'base64')).metadata()).toMatchObject({ format: 'png', width: 1376, height: 768 });
    expect(result.usage).toMatchObject({ provider: 'seedream', model: 'seedream-4-5-251128', output_tokens: 0 });
    expect(result.attempts.map((a) => a.status)).toEqual(['completed']);
  });

  it.each([
    [400, 'OutputImageSensitiveContentDetected', 'content policy'],
    [429, 'QuotaExceeded', 'quota exceeded'],
    [404, 'ModelNotOpen', 'Seedream image 404 ModelNotOpen'],
  ])('throws on %i %s', async (status, code, message) => {
    await answer(status, { error: { code, message: 'no' } });
    await expect(callSeedreamImage(params)).rejects.toThrow(message);
  });
});

describe('Seedream 5.5', () => {
  it('is drawn for the project that picks it, in its cheapest size tier, with its input pictures counted', async () => {
    const fetch = await answer(200);
    const picture = { inlineData: { data: 'eA==', mimeType: 'image/png' } };
    const result = await callImage('location_image', {
      params: { ...params, contents: { parts: [{ text: 'a house' }, picture, picture] } },
      imageModel: 'seedream_5_5',
    });
    const [, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(JSON.parse(init.body as string)).toMatchObject({
      model: 'dola-seedream-5-5-261028', size: '2048x1152', background: 'opaque',
    });
    expect(result.attempts[0].usage).toMatchObject({ provider: 'seedream', input_images: 2 });
  });

  it('refuses an eleventh input picture without a call', async () => {
    const fetch = await answer(200);
    const parts = [{ text: 'x' }, ...Array(11).fill({ inlineData: { data: 'eA==', mimeType: 'image/png' } })];
    await expect(callSeedreamImage({ contents: { parts } }, 'dola-seedream-5-5-261028')).rejects.toThrow('max 10');
    expect(fetch).not.toHaveBeenCalled();
  });
});

describe('the project choice (#1200 D5)', () => {
  it('outranks the server setting, and the task setting outranks it', () => {
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'seedream');
    expect(resolveImageRoute('location_image', 'g', false, 'nano_banana')).toMatchObject({ provider: 'gemini', model: 'gemini-3-pro-image' });
    vi.stubEnv('IMAGE_DRAW_PROVIDER', 'gemini');
    expect(resolveImageRoute('location_image', 'g', false, 'seedream').provider).toBe('seedream');
    expect(resolveImageRoute('location_image', 'g', false, 'openai')).toMatchObject({ provider: 'openai', model: 'gpt-image-2.6-sunburst' });
    expect(resolveImageRoute('location_image', 'g', true, 'openai').provider).toBe('gemini');
    expect(resolveImageRoute('location_image', 'g', false, 'dall-e').provider).toBe('gemini');
    vi.stubEnv('LOCATION_IMAGE_PROVIDER', 'openai');
    expect(resolveImageRoute('location_image', 'g', false, 'seedream').provider).toBe('openai');
    vi.unstubAllEnvs();
  });
});
