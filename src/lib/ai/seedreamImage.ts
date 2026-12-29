/**
 * Seedream 4.5 (BytePlus ModelArk) drawing for the frontend picture tools (#1200). Server only (`sharp`).
 * Mirrors `mithril-backend/app/providers/image/seedream.py`.
 *
 * The request is laid out as for OpenAI (`layoutRequest`). Seedream needs at least 3,686,400 pixels, so it draws large
 * and the picture is shrunk and cropped to our usual size, saved as PNG. One attempt, no retry.
 */
import sharp from 'sharp';

import { SEEDREAM_IMAGE_MODEL } from '@/lib/ai/imageModels';
import { layoutRequest, sizeFor, type GeminiShapedImageReply } from '@/lib/ai/openaiImage';

const API = 'https://ark.ap-southeast.bytepluses.com/api/v3/images/generations';
const MIN_PIXELS = 3_686_400;
const MAX_INPUT_PICTURES = 14;

/** The size asked of Seedream: the aspect ratio at the smallest size it accepts ("16:9" → 2560x1440). */
export function seedreamSizeFor(aspectRatio?: string): string {
  const match = /^(\d+(?:\.\d+)?):(\d+(?:\.\d+)?)$/.exec((aspectRatio || '').trim());
  const [w, h] = match && Number(match[1]) && Number(match[2]) ? [Number(match[1]), Number(match[2])] : [1, 1];
  const scale = Math.sqrt(MIN_PIXELS / (w * h));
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
  if (images.length > MAX_INPUT_PICTURES) {
    throw new Error(`Too many input pictures for Seedream (${images.length}, max ${MAX_INPUT_PICTURES})`);
  }
  const aspectRatio = params.config?.imageConfig?.aspectRatio;
  const reply = await fetch(API, {
    method: 'POST',
    headers: { Authorization: `Bearer ${key}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({
      model,
      prompt,
      size: seedreamSizeFor(aspectRatio),
      response_format: 'b64_json',
      watermark: false,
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
    modelVersion: model,
    requestId: reply.headers?.get?.('x-request-id') ?? null,
  };
}
