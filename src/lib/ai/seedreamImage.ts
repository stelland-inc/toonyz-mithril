/**
 * Seedream 4.5 and 5.5 (BytePlus ModelArk) drawing for the frontend picture tools (#1200). Server only (`sharp`).
 * Mirrors `mithril-backend/app/providers/image/seedream.py`.
 *
 * The request is laid out as for OpenAI (`layoutRequest`). 4.5 needs at least 3,686,400 pixels, so it draws large
 * and the picture is shrunk and cropped to our usual size, saved as PNG. 5.5 is asked at 2,359,296, inside
 * its cheapest price tier (up to 2,601,123). One attempt, no retry.
 */
import sharp from 'sharp';

import { SEEDREAM_5_5_IMAGE_MODEL, SEEDREAM_IMAGE_MODEL } from '@/lib/ai/imageModels';
import { layoutRequest, parseRatio, sizeFor, type GeminiShapedImageReply } from '@/lib/ai/openaiImage';

const API = 'https://ark.ap-southeast.bytepluses.com/api/v3/images/generations';

/** Per model: the pixels asked for, the most input pictures, and extra request fields. */
const SPECS: Record<string, { pixels: number; most: number; extra?: object }> = {
  [SEEDREAM_IMAGE_MODEL]: { pixels: 3_686_400, most: 14 },
  // its default background, "auto", can come back transparent
  [SEEDREAM_5_5_IMAGE_MODEL]: { pixels: 2_359_296, most: 10, extra: { background: 'opaque' } },
};
const specOf = (model: string) => SPECS[model] ?? SPECS[SEEDREAM_IMAGE_MODEL];

/** The size asked of Seedream: the aspect ratio at the model's pixel count ("16:9" → 2560x1440, or 2048x1152 for 5.5). */
export function seedreamSizeFor(aspectRatio?: string, model: string = SEEDREAM_IMAGE_MODEL): string {
  const [w, h] = parseRatio(aspectRatio);
  const scale = Math.sqrt(specOf(model).pixels / (w * h));
  // the small subtraction keeps a whole side whole against floating point
  return `${Math.ceil(w * scale - 1e-6)}x${Math.ceil(h * scale - 1e-6)}`;
}

/** One Seedream picture for a Gemini-shaped request; the reply has Gemini's shape. Throws "Seedream image <status> ..."
 *  on an error, so the routes' own checks (429, 503, quota) read it. */
export async function callSeedreamImage(
  params: {
    contents?: unknown;
    config?: { imageConfig?: { aspectRatio?: string }; systemInstruction?: unknown } & Record<string, unknown>;
  },
  model: string = SEEDREAM_IMAGE_MODEL
): Promise<GeminiShapedImageReply> {
  const key = process.env.ARK_API_KEY;
  if (!key) throw new Error('ARK_API_KEY is not set: Seedream cannot draw this picture.');
  const { prompt, images } = layoutRequest(params.contents, params.config?.systemInstruction);
  const { most, extra } = specOf(model);
  if (images.length > most) {
    throw new Error(`Too many input pictures for ${model} (${images.length}, max ${most})`);
  }
  const aspectRatio = params.config?.imageConfig?.aspectRatio;
  const reply = await fetch(API, {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model,
      prompt,
      size: seedreamSizeFor(aspectRatio, model),
      response_format: 'b64_json',
      watermark: false,
      ...extra,
      ...(images.length
        ? { image: images.map((image) => `data:${image.mimeType.toLowerCase()};base64,${image.data}`) }
        : {}),
    }),
  });
  const body = (await reply.json().catch(() => ({}))) as {
    data?: { b64_json?: string; error?: { code?: string; message?: string } }[];
    error?: { code?: string; message?: string };
  };
  // a refusal of the request, or of the one picture inside a 200 reply
  const error = body.error || body.data?.[0]?.error;
  if (!reply.ok || error) {
    const code = error?.code || String(reply.status);
    const hint = code.includes('SensitiveContentDetected') || code.includes('RiskDetection')
      ? 'content policy blocked the image. '
      : code.startsWith('QuotaExceeded') || code === 'AccountOverdueError' || code === 'SetLimitExceeded'
        ? 'quota exceeded. '
        : '';
    throw new Error(`Seedream image ${reply.status} ${code}: ${hint}${(error?.message || '').slice(0, 200)}`);
  }
  const data = body.data?.[0]?.b64_json;
  if (!data) throw new Error(`No image returned from ${model}`);
  const [width, height] = sizeFor(aspectRatio).split('x').map(Number);
  const png = await sharp(Buffer.from(data, 'base64')).resize(width, height, { fit: 'cover' }).png().toBuffer();
  return {
    candidates: [
      { content: { parts: [{ inlineData: { data: png.toString('base64'), mimeType: 'image/png' } }] }, finishReason: 'STOP' },
    ],
    usageMetadata: {},
    inputImages: images.length,
    modelVersion: model,
    requestId: reply.headers?.get?.('x-request-id') ?? null,
  };
}
