import type { Part } from "@google/genai";
import { NextRequest, NextResponse } from "next/server";
import { callGeminiImage, normalizeGeminiError } from '@/lib/ai/gemini';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';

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
}

/**
 * Generates an image using gemini-2.5-flash-image (it moves in a later phase, image-model audit IM-4).
 * There is no fallback model (IM-3): Imagen 3 is shut down, so every error is reported.
 */
async function generateImage(
  prompt: string,
  references: ImageReferencesPayload | undefined,
  aspectRatio: string,
  customApiKey?: string
): Promise<string> {
  // Use custom API key if provided, otherwise fall back to environment variable
  const apiKey = customApiKey || process.env.GEMINI_API_KEY;
  if (!apiKey) {
    throw new Error("GEMINI_API_KEY is not configured");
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
    const response = await callGeminiImage({
      apiKey,
      params: {
        model: "gemini-2.5-flash-image",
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
    throw new Error("No image returned from gemini-2.5-flash-image.");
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
      customApiKey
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
