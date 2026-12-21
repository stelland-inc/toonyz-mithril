/** 12-17: IMAGE_DRAW_PROVIDER=openai draws every frontend picture with OpenAI. No network: fetch is a stand-in. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { callOpenAIImage, drawProvider, drawsWithOpenAI, flattenParts, layoutRequest, sizeFor, TEXT_TO_VIDEO } from '@/lib/ai/openaiImage';

vi.mock('@/lib/ai/logger', () => ({ logAICall: vi.fn(), generateCorrelationId: () => 'cid' }));
vi.mock('@/lib/mithrilAuth', () => ({ getCurrentSession: vi.fn() }));

const PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';

describe('openaiImage', () => {
  const env = { ...process.env };
  beforeEach(() => {
    process.env.IMAGE_DRAW_PROVIDER = 'openai';
    process.env.OPENAI_API_KEY = 'sk-test-not-real';
  });
  afterEach(() => {
    process.env = { ...env };
    vi.unstubAllGlobals();
  });

  it('reads the switch; by default OpenAI when its key is set', () => {
    expect(drawProvider()).toBe('openai');
    delete process.env.IMAGE_DRAW_PROVIDER;
    expect(drawProvider()).toBe('openai');
    delete process.env.OPENAI_API_KEY;
    expect(drawProvider()).toBe('gemini');
    process.env.IMAGE_DRAW_PROVIDER = 'auto';
    expect(drawProvider()).toBe('gemini');
    process.env.IMAGE_DRAW_PROVIDER = 'OpenAI';
    expect(drawProvider()).toBe('openai');
    process.env.OPENAI_API_KEY = 'sk-test-not-real';
    process.env.IMAGE_DRAW_PROVIDER = 'gemini';
    expect(drawProvider()).toBe('gemini');
  });

  it('draws with OpenAI only for the text-to-video flow', () => {
    expect(drawsWithOpenAI(TEXT_TO_VIDEO)).toBe(true);
    expect(drawsWithOpenAI(undefined)).toBe(false);
    expect(drawsWithOpenAI('manga')).toBe(false);
    process.env.IMAGE_DRAW_PROVIDER = 'gemini';
    expect(drawsWithOpenAI(TEXT_TO_VIDEO)).toBe(false);
  });

  it('flattens every contents shape in order', () => {
    expect(flattenParts('a')).toEqual([{ text: 'a' }]);
    expect(flattenParts({ parts: [{ text: 'a' }, { text: 'b' }] }).map((p) => p.text)).toEqual(['a', 'b']);
    expect(flattenParts([{ role: 'user', parts: [{ text: 'a' }] }, { text: 'b' }]).map((p) => p.text)).toEqual(['a', 'b']);
  });

  it('keeps texts in order and marks each picture after its label', () => {
    const { prompt, images } = layoutRequest({
      parts: [
        { text: 'Draw an invented person.' },
        { text: 'Face reference:' },
        { inlineData: { data: PNG_B64, mimeType: 'image/png' } },
        { text: 'Pose reference:' },
        { inlineData: { data: PNG_B64, mimeType: 'image/jpeg' } },
      ],
    });
    expect(images.map((i) => i.mimeType)).toEqual(['image/png', 'image/jpeg']);
    expect(prompt).toBe(
      'Draw an invented person.\n\nFace reference: [input image 1]\n\nPose reference: [input image 2]'
    );
  });

  it('sizes by the aspect ratio', () => {
    expect(sizeFor('16:9')).toBe('1376x768');
    expect(sizeFor('9:16')).toBe('768x1376');
    expect(sizeFor('1:1')).toBe('1024x1024');
    expect(sizeFor(undefined)).toBe('1024x1024');
  });

  it('sends to OpenAI and returns a Gemini-shaped reply, once', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ data: [{ b64_json: PNG_B64 }], usage: { input_tokens: 10, output_tokens: 20 } }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    const reply = await callOpenAIImage({
      contents: { parts: [{ text: 'x' }, { inlineData: { data: PNG_B64, mimeType: 'image/png' } }] },
      config: { imageConfig: { aspectRatio: '16:9' } },
    });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, { body: FormData; headers: Record<string, string> }];
    expect(url).toBe('https://api.openai.com/v1/images/edits');
    expect(init.headers.Authorization).toBe('Bearer sk-test-not-real');
    expect(init.body.get('size')).toBe('1376x768');
    expect(init.body.get('model')).toBe('gpt-image-2.6-sunburst');
    expect(init.body.getAll('image[]')).toHaveLength(1);
    expect(reply.candidates?.[0]?.content?.parts?.[0]?.inlineData?.data).toBe(PNG_B64);
  });

  it('a request with no pictures goes to generations as JSON, with n a number', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: true,
      status: 200,
      json: async () => ({ data: [{ b64_json: PNG_B64 }], usage: {} }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    await callOpenAIImage({ contents: 'a kitchen', config: {} });
    const [url, init] = fetchMock.mock.calls[0] as unknown as [string, { body: string }];
    expect(url).toBe('https://api.openai.com/v1/images/generations');
    const sent = JSON.parse(init.body);
    expect(sent.n).toBe(1);
    expect(sent.prompt).toBe('a kitchen');
  });

  it('an error names the status and is not retried', async () => {
    const fetchMock = vi.fn(async () => ({
      ok: false,
      status: 429,
      json: async () => ({ error: { code: 'insufficient_quota', message: 'no credit' } }),
    }));
    vi.stubGlobal('fetch', fetchMock);
    await expect(
      callOpenAIImage({ contents: 'x', config: {} })
    ).rejects.toThrow(/OpenAI image 429 insufficient_quota: quota exceeded/);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
