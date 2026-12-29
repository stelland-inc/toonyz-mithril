/**
 * 12-17 (OpenAI migration): moved routes answered by OpenAI. Each route keeps its request and response shape; the
 * provider call is a mocked fetch (no network, no paid call), and so is the credit booking to the backend.
 * Invented story material only.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

const genai = vi.hoisted(() => ({ generateContent: vi.fn() }));
vi.mock('@google/genai', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@google/genai')>();
  function GoogleGenAI() {
    return { models: { generateContent: genai.generateContent } };
  }
  return { ...actual, GoogleGenAI };
});
// 12-17: no network for host checks: an invented CDN host resolves to a public address, anything else does not.
vi.mock('node:dns/promises', () => ({
  lookup: vi.fn(async (host: string) => {
    if (host.endsWith('.cloudfront.net')) return [{ address: '13.35.0.1', family: 4 }];
    throw new Error(`ENOTFOUND ${host}`);
  }),
}));
vi.mock('@/lib/mithrilAuth', () => ({ getCurrentSession: vi.fn(async () => ({ userId: 'user-1' })) }));
// The place-sheet route checks the project's owner (handoff open item); here the signed-in user owns it.
vi.mock('@/lib/projectAccess', () => ({ canWriteProject: vi.fn(async () => true) }));
// #1200: the place-sheet route reads the project's picture model; this project has no choice.
vi.mock('@/components/Mithril/services/firestore/pipelineSettings', () => ({ getPipelineSettings: vi.fn(async () => ({})) }));
vi.mock('@/lib/ai/logger', () => ({ logAICall: vi.fn(), generateCorrelationId: () => 'cid' }));
const glossary = vi.hoisted(() => ({ getIdConverter: vi.fn() }));
vi.mock('@/components/Mithril/services/firestore/idConverter', () => glossary);
vi.mock('@/components/Mithril/services/firestore/promptTranslationCache', () => ({
  getCachedPromptTranslation: vi.fn(async () => null),
  setCachedPromptTranslation: vi.fn(async () => undefined),
}));

import { POST as backgroundSet } from '@/app/api/rc3-background-set/route';
import { POST as promptTranslate } from '@/app/api/prompt-translate/route';
import { POST as bgAnalyze } from '@/app/api/generate_bg_sheet/analyze/route';
import { POST as planPrompts } from '@/app/api/generate_bg_sheet/plan-prompts/route';
import { POST as datasetEvaluate } from '@/app/api/datasets/evaluate/route';
import { POST as bboxDetect } from '@/app/api/manga/detect-character-bbox/route';
import { POST as thumbnail } from '@/app/api/thumbnail/generate/route';
import { POST as profile } from '@/app/api/generate_character_sheet/generate-profile/route';
import { POST as bgImage } from '@/app/api/generate_bg_sheet/generate-image/route';
import { POST as datasetRepair } from '@/app/api/datasets/repair/route';
import { POST as analyzeStoryboard } from '@/app/api/manga/analyze-storyboard/route';
import { POST as extractCharacters } from '@/app/api/manga/extract-characters/route';
import { POST as suggestPalette } from '@/app/api/manga/suggest-palette/route';
import { POST as mangaSplit } from '@/app/api/manga/split-start-end/route';
import { POST as nanoBanana } from '@/app/api/nano_banana/route';

const PNG_B64 = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==';
const CHAT = 'https://api.openai.com/v1/chat/completions';
const BOOK = 'http://mock-backend/api/v1/credits/record';

type Call = { url: string; body: unknown };
let calls: Call[] = [];
let chatAnswers: string[] = [];
/** When set, the chat endpoint answers this status (an error) instead of a reply. */
let chatStatus: number | null = null;

function chatReply(content: string) {
  return {
    id: 'chatcmpl-x',
    model: 'gpt-6.2-sol',
    choices: [{ message: { content, refusal: null }, finish_reason: 'stop' }],
    usage: { prompt_tokens: 300, completion_tokens: 80, total_tokens: 380, prompt_tokens_details: { cached_tokens: 0 }, completion_tokens_details: { reasoning_tokens: 20 } },
  };
}

beforeEach(() => {
  calls = [];
  chatAnswers = [];
  chatStatus = null;
  vi.stubEnv('OPENAI_API_KEY', 'sk-test-not-real');
  vi.stubEnv('GEMINI_API_KEY', 'g-test-not-real');
  vi.stubEnv('AI_DEFAULT_PROVIDER', 'auto');
  vi.stubEnv('IMAGE_DRAW_PROVIDER', 'auto');
  genai.generateContent.mockReset();
  glossary.getIdConverter.mockResolvedValue({ glossary: [{ name: 'Haneul', type: 'CHARACTER', variants: [{ id: 'C_HANEUL' }] }] });
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL, init?: RequestInit) => {
      const url = String(input);
      const raw = init?.body;
      const body = typeof raw === 'string' ? JSON.parse(raw) : raw;
      calls.push({ url, body });
      if (url === CHAT && chatStatus) {
        return new Response(JSON.stringify({ error: { code: 'server_error', message: 'busy' } }), { status: chatStatus });
      }
      if (url === CHAT) return new Response(JSON.stringify(chatReply(chatAnswers.shift() ?? '{}')), { status: 200, headers: { 'x-request-id': 'req_chat' } });
      if (url.startsWith('https://api.openai.com/v1/images/')) {
        return new Response(JSON.stringify({ data: [{ b64_json: PNG_B64 }], usage: { input_tokens: 50, output_tokens: 1000 } }), { status: 200 });
      }
      if (url === BOOK) return new Response('{}', { status: 200 });
      throw new Error(`unexpected fetch ${url}`);
    })
  );
  vi.spyOn(console, 'warn').mockImplementation(() => {});
  vi.spyOn(console, 'error').mockImplementation(() => {});
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

async function post(handler: (req: NextRequest) => Promise<Response>, body: unknown, headers: Record<string, string> = {}) {
  const res = await handler(new NextRequest('http://localhost/api/x', { method: 'POST', body: JSON.stringify(body), headers }));
  return { status: res.status, data: (await res.json()) as Record<string, unknown> };
}

const chatCalls = () => calls.filter((c) => c.url === CHAT).map((c) => c.body as Record<string, unknown>);
const bookings = () => calls.filter((c) => c.url === BOOK).map((c) => c.body as Record<string, unknown>);

describe('text routes on OpenAI', () => {
  it('rc3-background-set: strict schema to Sol, same {en, ko, mode} answer', async () => {
    chatAnswers.push(JSON.stringify({ en: 'A wooden pier, empty benches, morning fog.', ko: '나무 부두, 빈 벤치, 아침 안개.' }));
    const out = await post(backgroundSet, { projectId: 'p1', description: 'The pier where Haneul waited for the ferry.' });
    expect(out).toEqual({
      status: 200,
      data: { en: 'A wooden pier, empty benches, morning fog.', ko: '나무 부두, 빈 벤치, 아침 안개.', mode: 'set', promptVersion: '1.0.0' },
    });
    const [sent] = chatCalls();
    expect(sent.model).toBe('gpt-6.2-sol');
    expect(sent.reasoning_effort).toBe('low');
    expect(sent).not.toHaveProperty('temperature');
    expect(sent.response_format).toMatchObject({ type: 'json_schema', json_schema: { strict: true } });
    expect(genai.generateContent).not.toHaveBeenCalled();
  });

  it('prompt-translate KO→EN: one call, the answer restored around masked names', async () => {
    chatAnswers.push('__V0__ looks out over the calm sea');
    const out = await post(promptTranslate, { projectId: 'p1', text: '하늘이 잔잔한 바다를 바라본다', kind: 'image' });
    expect(out.status).toBe(200);
    expect(out.data.translated).toBe(true);
    expect(chatCalls()).toHaveLength(1);
    expect(chatCalls()[0].model).toBe('gpt-6.2-sol');
  });

  it('generate_bg_sheet/analyze: books the credit under openai and the model that answered', async () => {
    chatAnswers.push(JSON.stringify({ backgrounds: [{ name: 'Pier', description: 'A wooden pier.', category: 'exterior' }] }));
    const out = await post(bgAnalyze, { text: 'Haneul walked to the pier at dawn.' });
    expect(out.status).toBe(200);
    expect(out.data.promptProvenance).toMatchObject({ promptModel: 'gpt-6.2-sol' });
    expect(bookings()).toEqual([
      expect.objectContaining({ model: 'gpt-6.2-sol', provider_id: 'openai', input_tokens: 300, output_tokens: 80, job_type: 'bg_analyze' }),
    ]);
  });

  it('generate_bg_sheet/plan-prompts: a list answer comes back unwrapped, read by Terra with the picture', async () => {
    const nine = Array.from({ length: 9 }, (_, k) => `View ${k + 1}: stone wall, iron lamp, wet cobbles`);
    chatAnswers.push(JSON.stringify({ result: nine }));
    const out = await post(planPrompts, { imageBase64: PNG_B64, backgroundDesc: 'harbour street' });
    expect(out.status).toBe(200);
    expect(out.data.prompts).toEqual(nine);
    const [sent] = chatCalls();
    expect(sent.model).toBe('gpt-6.1-terra');
    const user = (sent.messages as { role: string; content: unknown }[]).find((m) => m.role === 'user');
    expect(user?.content).toEqual(expect.arrayContaining([{ type: 'image_url', image_url: { url: `data:image/jpeg;base64,${PNG_B64}` } }]));
  });

  it('datasets/evaluate: judge task, same {perCharacter} answer', async () => {
    const perCharacter = [{ name: 'Haneul', wantScore: 3, needScore: 2, issues: [] }];
    chatAnswers.push(JSON.stringify({ perCharacter }));
    const out = await post(datasetEvaluate, {
      sourceText: 'Haneul waits for a ferry that never comes.',
      adaptedScenes: [{ sceneTitle: 'Pier', narrativeBeat: 'waiting', charactersFeatured: ['Haneul'] }],
      characters: [{ name: 'Haneul', description: 'a ferry clerk', want: 'leave the island', need: 'forgive her brother' }],
    });
    expect(out).toEqual({ status: 200, data: { perCharacter } });
    expect(chatCalls()[0]).toMatchObject({ model: 'gpt-6.2-sol', reasoning_effort: 'low' });
  });

  it('manga/detect-character-bbox stays on Gemini under auto (pinned), with no OpenAI call', async () => {
    genai.generateContent.mockResolvedValue({ text: JSON.stringify({ found: true, bbox: { x: 0.1, y: 0.1, width: 0.5, height: 0.8 } }), usageMetadata: {} });
    const out = await post(bboxDetect, { image: PNG_B64, character_name: 'Haneul' });
    expect(out.status).toBe(200);
    expect(genai.generateContent).toHaveBeenCalledTimes(1);
    expect(chatCalls()).toHaveLength(0);
  });
});

describe('picture routes on OpenAI', () => {
  it('thumbnail/generate: thumbnail_image draws with gpt-image-2.6-sunburst, same {imageBase64} answer', async () => {
    const out = await post(thumbnail, { sceneTitle: 'Dawn', sceneContext: 'A ferry leaves the harbour.', aspectRatio: '16:9' });
    expect(out.status).toBe(200);
    expect(out.data.imageBase64).toBe(PNG_B64);
    expect(out.data.promptProvenance).toMatchObject({ promptModel: 'gpt-image-2.6-sunburst' });
    const draw = calls.find((c) => c.url === 'https://api.openai.com/v1/images/generations');
    expect(draw?.body).toMatchObject({ model: 'gpt-image-2.6-sunburst', size: '1376x768' });
    expect(genai.generateContent).not.toHaveBeenCalled();
  });

  it('generate-profile: books the picture under openai', async () => {
    const out = await post(profile, { prompt: 'Portrait of a ferry clerk with a red scarf' });
    expect(out).toEqual({ status: 200, data: { imageBase64: PNG_B64 } });
    expect(bookings()).toEqual([expect.objectContaining({ job_type: 'character_sheet_profile', provider_id: 'openai', cost_kind: 'image' })]);
  });

  it('bg generate-image: the text-to-video mark still sends place sheets to OpenAI', async () => {
    const out = await post(bgImage, { prompt: 'An empty harbour street at dawn', aspectRatio: '16:9' }, { 'X-Mithril-Flow': 'text_to_video' });
    expect(out.status).toBe(200);
    expect(out.data.imageBase64).toBe(PNG_B64);
    expect(out.data.promptProvenance).toMatchObject({ promptModel: 'gpt-image-2.6-sunburst' });
    const draw = calls.find((c) => c.url === 'https://api.openai.com/v1/images/generations');
    expect(String((draw?.body as { prompt: string }).prompt)).toContain('Do not include any of these:');
    expect(bookings()).toEqual([expect.objectContaining({ job_type: 'background', provider_id: 'openai' })]);
  });

  // 12-17 (real-output proof): a place that is part of another is drawn from the home's picture; the project is booked.
  it('generate_bg_sheet/generate-image: a part of a home is drawn from the home picture and booked on the project', async () => {
    const HOME = 'https://invented-cdn.cloudfront.net/mithril/p1/backgrounds/home/medium.webp';
    const realFetch = globalThis.fetch as unknown as ReturnType<typeof vi.fn<(input: string | URL, init?: RequestInit) => Promise<Response>>>;
    const inner = realFetch.getMockImplementation()!;
    realFetch.mockImplementation(async (input: string | URL, init?: RequestInit) => {
      if (String(input) === HOME) {
        calls.push({ url: HOME, body: null });
        return new Response(Buffer.from(PNG_B64, 'base64'), { status: 200, headers: { 'content-type': 'image/png' } });
      }
      return inner(input, init);
    });
    const out = await post(
      bgImage,
      { prompt: 'The entry of an invented studio', aspectRatio: '16:9', projectId: 'p1', homeReferenceUrl: HOME, homeName: 'the invented studio' },
      { 'X-Mithril-Flow': 'text_to_video' }
    );
    expect(out.status).toBe(200);
    expect(out.data.homeReference).toBe('used');
    const edit = calls.find((c) => c.url === 'https://api.openai.com/v1/images/edits');
    expect(edit).toBeDefined();
    const form = edit!.body as FormData;
    expect(form.getAll('image[]')).toHaveLength(1);
    expect(String(form.get('prompt'))).toContain('part of that same home');
    expect(String(form.get('prompt'))).toContain('the invented studio');
    expect(bookings()).toEqual([expect.objectContaining({ job_type: 'background', provider_id: 'openai', project_id: 'p1' })]);
  });

  it('generate_bg_sheet/generate-image: a place is told what it opens onto; a person in a name is left out', async () => {
    await post(
      bgImage,
      { prompt: 'An invented hallway', connectedPlaces: ['Kitchen', '', 7, 'Stairwell'] },
      { 'X-Mithril-Flow': 'text_to_video' }
    );
    const draw = calls.find((c) => c.url === 'https://api.openai.com/v1/images/generations');
    expect(String((draw?.body as { prompt: string }).prompt)).toContain('opens directly onto: Kitchen; Stairwell.');
  });

  it('generate_bg_sheet/generate-image: the picture of a connected place is matched where they meet, not copied as a home', async () => {
    const NEXT = 'https://invented-cdn.cloudfront.net/mithril/p1/backgrounds/kitchen/medium.webp';
    const realFetch = globalThis.fetch as unknown as ReturnType<typeof vi.fn<(input: string | URL, init?: RequestInit) => Promise<Response>>>;
    const inner = realFetch.getMockImplementation()!;
    realFetch.mockImplementation(async (input: string | URL, init?: RequestInit) =>
      String(input) === NEXT ? new Response(Buffer.from(PNG_B64, 'base64'), { status: 200, headers: { 'content-type': 'image/png' } }) : inner(input, init)
    );
    await post(
      bgImage,
      { prompt: 'An invented hallway', projectId: 'p1', homeReferenceUrl: NEXT, homeName: 'the invented kitchen', homeRelation: 'connected' },
      { 'X-Mithril-Flow': 'text_to_video' }
    );
    const prompt = String((calls.find((c) => c.url === 'https://api.openai.com/v1/images/edits')!.body as FormData).get('prompt'));
    expect(prompt).toContain('the invented kitchen, a different place');
    expect(prompt).not.toContain('part of that same home');
  });

  it('generate_bg_sheet/generate-image: a home picture from a host off the list is not fetched; the place is drawn without it', async () => {
    const out = await post(
      bgImage,
      { prompt: 'The entry of an invented studio', projectId: 'p1', homeReferenceUrl: 'https://evil.invalid/x.png', homeName: 'x' },
      { 'X-Mithril-Flow': 'text_to_video' }
    );
    expect(out.status).toBe(200);
    expect(out.data.homeReference).toBe('not_used');
    expect(calls.some((c) => c.url.startsWith('https://evil.invalid'))).toBe(false);
    expect(calls.some((c) => c.url === 'https://api.openai.com/v1/images/generations')).toBe(true);
  });
});

describe('review fixes (12-17)', () => {
  const geminiText = (text: string) => ({ text, usageMetadata: {}, candidates: [{ content: { parts: [{ text }] } }] });

  it('adult pages: analyze-storyboard with isNsfw stays on Gemini (nsfw_analysis), with no OpenAI call', async () => {
    genai.generateContent.mockResolvedValue(geminiText(JSON.stringify({ panels: [] })));
    await post(analyzeStoryboard, { image: PNG_B64, panels: [{ label: 'A', bbox: [0, 0, 1, 1] }], isNsfw: true });
    expect(genai.generateContent).toHaveBeenCalled();
    expect(chatCalls()).toHaveLength(0);
  });

  it('adult pages: extract-characters, suggest-palette and split-start-end honour isNsfw or the X-Mithril-Adult header', async () => {
    genai.generateContent.mockResolvedValue(geminiText(JSON.stringify({ roster: [], panel_assignments: [], palettes: [] })));
    await post(extractCharacters, { panels: [{ panel_id: 'p1', crop_image: PNG_B64, script_text: '' }], isNsfw: true });
    await post(
      suggestPalette,
      { characters: [{ id: 'C1', name: 'Haneul', description: 'a ferry clerk', reference_crop: PNG_B64 }] },
      { 'X-Mithril-Adult': '1' }
    );
    genai.generateContent.mockResolvedValue(geminiText('[]'));
    await post(mangaSplit, { scenes: [{ sceneTitle: 'Pier', clips: [{ imagePrompt: 'Haneul at the pier' }] }], isNsfw: true });
    expect(genai.generateContent).toHaveBeenCalledTimes(3);
    expect(chatCalls()).toHaveLength(0);
    // Without the mark the same route goes to OpenAI.
    chatAnswers.push(JSON.stringify({ result: [] }));
    await post(mangaSplit, { scenes: [{ sceneTitle: 'Pier', clips: [{ imagePrompt: 'Haneul at the pier' }] }] });
    expect(chatCalls()).toHaveLength(1);
  });

  it('adult pictures: nano_banana with isNsfw draws on Gemini, never the OpenAI images endpoint', async () => {
    genai.generateContent.mockResolvedValue({
      candidates: [{ content: { parts: [{ inlineData: { mimeType: 'image/png', data: PNG_B64 } }] } }],
      usageMetadata: {},
    });
    await post(nanoBanana, { prompt: 'A quiet bedroom at night', aspectRatio: '16:9', isNsfw: true });
    expect(genai.generateContent).toHaveBeenCalledTimes(1);
    expect(calls.some((c) => c.url.startsWith('https://api.openai.com/v1/images/'))).toBe(false);
  });

  it('an optional list stays a required list in the strict schema (bg analyze backgrounds)', async () => {
    chatAnswers.push(JSON.stringify({ backgrounds: [] }));
    const out = await post(bgAnalyze, { text: 'Haneul sat alone.' });
    expect(out.status).toBe(200);
    const schema = (chatCalls()[0].response_format as { json_schema: { schema: Record<string, unknown> } }).json_schema.schema;
    expect(schema.required).toContain('backgrounds');
    expect((schema.properties as Record<string, { type: unknown }>).backgrounds.type).toBe('array');
  });

  it('OpenAI 503 on a route with its own loop: no more attempts than on Gemini (3 inner x 3 outer)', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout'] });
    try {
      chatStatus = 503;
      const pending = post(mangaSplit, { scenes: [{ sceneTitle: 'Pier', clips: [{ imagePrompt: 'Haneul at the pier' }] }] });
      await vi.runAllTimersAsync();
      const out = await pending;
      expect(out.status).toBe(500);
      expect(chatCalls()).toHaveLength(9);
      expect(String(out.data.error)).toMatch(/overloaded/);
    } finally {
      vi.useRealTimers();
    }
  });

  it('datasets: a routing setting that cannot be followed answers JSON 500; the missing key names the provider', async () => {
    vi.stubEnv('JUDGE_PROVIDER', 'mistral');
    const bad = await post(datasetEvaluate, { sourceText: 'x', adaptedScenes: [], characters: [] });
    expect(bad.status).toBe(500);
    expect(String(bad.data.error)).toMatch(/JUDGE_PROVIDER/);
    vi.stubEnv('JUDGE_PROVIDER', '');
    vi.stubEnv('OPENAI_API_KEY', '');
    vi.stubEnv('AI_DEFAULT_PROVIDER', 'openai');
    const keyless = await post(datasetRepair, { sourceText: 'x', adaptedScenes: [], characters: [] });
    expect(keyless).toEqual({ status: 500, data: { error: 'OPENAI_API_KEY is not configured' } });
    const bg = await post(bgAnalyze, { text: 'x' });
    expect(bg.data.error).toBe('OPENAI_API_KEY is not configured');
  });
});

