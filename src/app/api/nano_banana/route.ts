import type { Part } from "@google/genai";
import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callImage, imageApiKey, imageKeyMissingMessage } from '@/lib/ai/imageRouter';
import { isAdultRequest } from '@/lib/ai/routing';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';

const MODEL = "gemini-2.5-flash-image";
// 12-17 (OpenAI migration): the picture task this route draws; src/lib/ai/routing.ts's switch picks its provider
// (auto: OpenAI gpt-image-2.6-sunburst when its key is set) and model.
const TASK = "keyframe_image";

export interface ImageReference {
  base64: string;
  mimeType: string;
  /** What the image shows ("Character: ...", "Item: ...", "Background"); named to the model when present. */
  label?: string;
}

export interface ImageReferencesPayload {
  backgrounds: ImageReference[];
  characters: ImageReference[];
}

interface RequestBody {
  prompt: string;
  references?: ImageReferencesPayload;
  aspectRatio: string;
  customApiKey?: string;
  /** 12-17: true for an adult (NSFW) project; its pictures stay on Gemini (also the X-Mithril-Adult header). */
  isNsfw?: boolean;
}

/**
 * Generates an image with the `keyframe_image` task's provider: Gemini gemini-2.5-flash-image, or OpenAI when the
 * switch says so (12-17). There is no fallback model (IM-3) and no fallback provider: every error is reported.
 */
async function generateImage(
  prompt: string,
  references: ImageReferencesPayload | undefined,
  aspectRatio: string,
  customApiKey?: string,
  adult = false
): Promise<string> {
  // Use custom API key if provided, otherwise fall back to environment variable
  const apiKey = imageApiKey(TASK, MODEL, customApiKey, adult);
  if (!apiKey) {
    throw new Error(imageKeyMissingMessage(TASK, MODEL, adult));
  }
  const parts: Part[] = [];
  const backgrounds = references?.backgrounds || [];
  const characters = references?.characters || [];

  // 1. Add the main text prompt.
  parts.push({ text: prompt });

  // 2. Add all user-provided images. When they carry labels, each is introduced by a line naming it,
  // so the model knows which image is which character / item / background.
  const allRefs = [...backgrounds, ...characters];
  const named = allRefs.some((ref) => ref.label && ref.label.trim());
  if (named) {
    parts.push({
      text:
        "NAMED REFERENCE IMAGES - each image below is introduced by a line saying what it shows. " +
        "Draw every named character and item exactly as its reference image shows it (same face, hair, outfit, " +
        "colors and proportions); use background references for the setting.",
    });
  }
  allRefs.forEach((ref, index) => {
    if (named) parts.push({ text: `Reference image ${index + 1} - ${ref.label?.trim() || "reference"}:` });
    parts.push({ inlineData: { data: ref.base64, mimeType: ref.mimeType } });
  });

  if (parts.length <= 1 && !prompt.trim()) {
    throw new Error(
      "A text prompt or an image reference is required to generate an image."
    );
  }

  try {
    // The only attempt: gemini-2.5-flash-image (Nano Banana)
    // This model supports both text-to-image and image-to-image (editing).
    const { response, route } = await callImage(TASK, {
      geminiApiKey: customApiKey,
      adult,
      params: {
        model: MODEL,
        contents: {
          parts: parts,
        },
        config: {
          imageConfig: {
            aspectRatio: aspectRatio,
          },
        },
      },
      meta: { stage: 'nano-banana-primary', routeKind: 'direct' },
    });

    const candidate = response.candidates?.[0];

    if (candidate?.content?.parts) {
      for (const part of candidate.content.parts) {
        if (part.inlineData?.data) {
          return part.inlineData.data;
        }
      }
    }

    // Check for blocking reasons or text feedback
    if (response.promptFeedback?.blockReason) {
      throw new Error(`Request blocked: ${response.promptFeedback.blockReason}`);
    }
    if (response.text) {
      throw new Error(`Model returned text instead of image: ${response.text}`);
    }
    throw new Error(`No image returned from ${route.model}.`);
  } catch (error: unknown) {
    // Image-model audit IM-3: no fallback model. Imagen 3 is shut down (models.get: 404 on 2026-11-18),
    // so a refused or missing model is reported like any other error.
    throw new Error(normalizeGeminiError(error));
  }
}

export async function POST(request: NextRequest) {
  try {
    let body: RequestBody;
    try {
      body = await request.json();
    } catch {
      // Request was likely aborted or body is empty
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }
    const { prompt, references, aspectRatio, customApiKey } = body;

    if (
      !prompt &&
      !references?.backgrounds?.length &&
      !references?.characters?.length
    ) {
      return NextResponse.json(
        { error: "A prompt or reference images are required." },
        { status: 400 }
      );
    }

    const imageBase64 = await generateImage(
      prompt || "",
      references,
      aspectRatio || "16:9",
      customApiKey,
      isAdultRequest(request.headers, body)
    );

    try {
      validateImageOutput({ imageBase64 });
    } catch (err) {
      if (err instanceof AIOutputError) {
        console.error('[nano_banana] validation failed:', err.rawOutput);
        return NextResponse.json(
          { error: 'validation_error', stage: err.stage, reason: err.reason, fieldErrors: err.fieldErrors },
          { status: 422 }
        );
      }
      throw err;
    }

    return NextResponse.json({ imageBase64 });
  } catch (error: unknown) {
    console.error("NanoBanana API Error:", error);
    const message = error instanceof Error ? error.message : "Failed to generate image";
    return NextResponse.json(
      { error: message },
      { status: 500 }
    );
  }
}
