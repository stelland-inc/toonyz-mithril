/**
 * OpenAI drawing for the frontend picture tools (12-17). It began with the text-to-video flow's pictures (owner:
 * "ganti ke openAI khusus untuk generate image untuk keseluruhan step 1-7 hanya untuk alur text to video", #1163);
 * since the OpenAI migration every picture tool listed in `imageRouter.ts` (thumbnail, background, prop, character
 * sheet, location, final asset, keyframe) reaches it through the per-task switch in `routing.ts`. The text-to-video
 * mark (the X-Mithril-Flow header) still decides the place sheets of `generate_bg_sheet/generate-image`.
 *
 * The request is the Gemini one: the same texts and pictures in the same order, laid out for the Images API (one
 * prompt, an ordered list of pictures), and the reply is shaped like Gemini's so a route reads it unchanged.
 * Mirrors `mithril-backend/app/providers/image/openai.py`.
 *
 * - Every text part, in order, joined with blank lines; a picture is marked " [input image k]" after the text before
 *   it, so a label stays bound to its picture.
 * - With pictures it is /v1/images/edits, with none /v1/images/generations. One attempt, no retry.
 */

/** The OpenAI image model, as the backend's `OPENAI_IMAGE_MODEL`. */
export const OPENAI_IMAGE_MODEL = 'gpt-image-2.6-sunburst';

const API = 'https://api.openai.com/v1/images';
const LONG_SIDE = 1376;

/** 12-17 (#1163): the text-to-video flow's pages send this mark with each picture request. Since the migration the
 * other picture tools follow their own task switch (`imageRouter.ts`); the mark still decides the place sheets. */
export const TEXT_TO_VIDEO = 'text_to_video';
/** The request header that carries the mark (a header, so the request bodies stay as they were). */
export const FLOW_HEADER = 'X-Mithril-Flow';

/** #1163's rule: OpenAI for a text-to-video picture when IMAGE_DRAW_PROVIDER (or auto) says OpenAI. Kept for its
 *  callers and tests; the routes now use the per-task switch in `routing.ts`. */
export function drawsWithOpenAI(flow: unknown): boolean {
  return flow === TEXT_TO_VIDEO && drawProvider() === 'openai';
}

/** "openai" or "gemini" from IMAGE_DRAW_PROVIDER; auto = OpenAI when its key is set. Read on every call (server only). */
export function drawProvider(): 'openai' | 'gemini' {
  // "openai" or "gemini" when set; otherwise ("auto", the default) OpenAI whenever its key is set, so a server without
  // the key keeps drawing with Gemini (12-17, owner: rc4-redesign draws with OpenAI).
  const choice = (process.env.IMAGE_DRAW_PROVIDER || '').trim().toLowerCase();
  if (choice === 'openai' || choice === 'gemini') return choice;
  return process.env.OPENAI_API_KEY ? 'openai' : 'gemini';
}

interface InlinePart {
  text?: string;
  inlineData?: { data?: string; mimeType?: string };
}

/** The parts of a Gemini `contents` value, in order (a string, a part, a list of parts, a content or a list of them). */
export function flattenParts(contents: unknown): InlinePart[] {
  if (contents == null) return [];
  if (typeof contents === 'string') return [{ text: contents }];
  if (Array.isArray(contents)) return contents.flatMap((item) => flattenParts(item));
  const value = contents as { parts?: unknown; text?: unknown; inlineData?: unknown };
  if (Array.isArray(value.parts)) return flattenParts(value.parts);
  if (typeof value.text === 'string' || value.inlineData) return [value as InlinePart];
  return [];
}

/** The Images API prompt and pictures for a Gemini request (`systemInstruction` first, when there is one). */
export function layoutRequest(contents: unknown, systemInstruction?: unknown): {
  prompt: string;
  images: { data: string; mimeType: string }[];
} {
  const texts: string[] = [];
  const images: { data: string; mimeType: string }[] = [];
  for (const part of flattenParts(systemInstruction)) if (part.text) texts.push(part.text);
  for (const part of flattenParts(contents)) {
    if (typeof part.text === 'string') {
      texts.push(part.text);
    } else if (part.inlineData?.data) {
      images.push({ data: part.inlineData.data, mimeType: part.inlineData.mimeType || 'image/png' });
      const mark = `[input image ${images.length}]`;
      if (texts.length) texts[texts.length - 1] = `${texts[texts.length - 1]} ${mark}`;
      else texts.push(mark);
    }
  }
  return { prompt: texts.join('\n\n'), images };
}

/** The two sides of an aspect ratio ("16:9" → [16, 9]); a missing or malformed one is square. */
export function parseRatio(aspectRatio?: string): [number, number] {
  const match = /^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$/.exec((aspectRatio || '').trim());
  const [w, h] = match ? [Number(match[1]), Number(match[2])] : [1, 1];
  return w && h ? [w, h] : [1, 1];
}

/** The picture size for a Gemini aspect ratio ("16:9" → 1376x768): the long side 1376, both sides multiples of 16. */
export function sizeFor(aspectRatio?: string): string {
  const [w, h] = parseRatio(aspectRatio);
  if (w === h) return '1024x1024';
  const short = Math.max(16, Math.round((LONG_SIDE * Math.min(w, h)) / Math.max(w, h) / 16) * 16);
  return w > h ? `${LONG_SIDE}x${short}` : `${short}x${LONG_SIDE}`;
}

function extension(mimeType: string): string {
  return mimeType === 'image/jpeg' ? 'jpg' : mimeType === 'image/webp' ? 'webp' : 'png';
}

/** The Images API `usage`: text and picture input tokens, and the output (picture) tokens. */
export interface OpenAIImageUsage {
  input_tokens?: number;
  output_tokens?: number;
  total_tokens?: number;
  input_tokens_details?: { text_tokens?: number; image_tokens?: number };
}

export interface GeminiShapedImageReply {
  candidates: { content: { parts: { inlineData: { data: string; mimeType: string } }[] }; finishReason: string }[];
  usageMetadata: { promptTokenCount?: number; candidatesTokenCount?: number };
  modelVersion: string;
  /** 12-17 (cost ledger): OpenAI's own usage and request id, for booking the picture at its real cost. */
  openaiUsage?: OpenAIImageUsage;
  /** Seedream: how many pictures were sent; 5.5 bills them by count. */
  inputImages?: number;
  requestId?: string | null;
}

/** One OpenAI picture for a Gemini-shaped request; the reply has Gemini's shape. Throws "OpenAI image <status> ..." on
 *  an error, so the routes' own checks (429, 503, quota) read it as before. */
export async function callOpenAIImage(
  params: {
    contents?: unknown;
    config?: { imageConfig?: { aspectRatio?: string }; systemInstruction?: unknown } & Record<string, unknown>;
  },
  // 12-17 (migration): the per-task switch may name another model through `<TASK>_MODEL`.
  model: string = OPENAI_IMAGE_MODEL
): Promise<GeminiShapedImageReply> {
  const key = process.env.OPENAI_API_KEY;
  if (!key) throw new Error('OPENAI_API_KEY is not set: OpenAI cannot draw the text-to-video picture.');
  const { prompt, images } = layoutRequest(params.contents, params.config?.systemInstruction);
  const fields: Record<string, string> = {
    model,
    prompt,
    n: '1',
    size: sizeFor(params.config?.imageConfig?.aspectRatio),
    quality: process.env.OPENAI_IMAGE_QUALITY || 'high',
    output_format: 'png',
  };
  let reply: Response;
  if (images.length) {
    const form = new FormData();
    for (const [name, value] of Object.entries(fields)) form.append(name, value);
    images.forEach((image, k) => {
      const bytes = Buffer.from(image.data, 'base64');
      form.append('image[]', new Blob([bytes], { type: image.mimeType }), `input_${k + 1}.${extension(image.mimeType)}`);
    });
    reply = await fetch(`${API}/edits`, { method: 'POST', headers: { Authorization: `Bearer ${key}` }, body: form });
  } else {
    reply = await fetch(`${API}/generations`, {
      method: 'POST',
      headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
      // JSON wants a number for n (a form field is text; the edits path above sends it as one)
      body: JSON.stringify({ ...fields, n: 1 }),
    });
  }
  const body = (await reply.json().catch(() => ({}))) as {
    data?: { b64_json?: string }[];
    usage?: OpenAIImageUsage;
    error?: { code?: string; type?: string; message?: string };
  };
  if (!reply.ok) {
    const code = body.error?.code || body.error?.type || String(reply.status);
    const quota = ['insufficient_quota', 'credit_balance_exhausted', 'billing_hard_limit_reached'].includes(code);
    throw new Error(
      `OpenAI image ${reply.status} ${code}: ${quota ? 'quota exceeded. ' : ''}${(body.error?.message || '').slice(0, 200)}`
    );
  }
  const data = body.data?.[0]?.b64_json;
  if (!data) throw new Error(`No image returned from ${model}`);
  return {
    candidates: [{ content: { parts: [{ inlineData: { data, mimeType: 'image/png' } }] }, finishReason: 'STOP' }],
    usageMetadata: { promptTokenCount: body.usage?.input_tokens, candidatesTokenCount: body.usage?.output_tokens },
    modelVersion: model,
    openaiUsage: body.usage,
    requestId: reply.headers?.get?.('x-request-id') ?? null,
  };
}
