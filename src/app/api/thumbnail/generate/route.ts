import { Part } from "@google/genai";
import { NextRequest, NextResponse } from "next/server";
import { callGeminiImage, normalizeGeminiError } from '@/lib/ai/gemini';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';

interface RequestBody {
  sceneContext: string;
  sceneTitle: string;
  referenceBase64?: string | null;
  referenceUrl?: string | null;
  aspectRatio: "16:9" | "9:16";
  customPrompt?: string;
  customApiKey?: string;
}

function buildPrompt(
  sceneTitle: string,
  sceneContext: string,
  hasReference: boolean,
  customPrompt?: string
): string {
  if (customPrompt?.trim()) {
    return `${customPrompt.trim()}
${hasReference
  ? "Use the reference image as the base. Keep the same character identity, outfit, environment, palette, and overall art style. Do not invent a different person or setting."
  : "Create a clear, story-specific thumbnail based on the provided scene context. Avoid generic stock-like imagery."}
Format: eye-catching YouTube/SNS thumbnail composition with one clear focal subject.
IMPORTANT: Do not include any text, letters, words, titles, captions, or typography anywhere in the image.`;
  }

  return `Create a polished webnovel/video thumbnail image.
Title: ${sceneTitle || "Untitled Scene"}
Context:
${sceneContext}

Composition requirements:
- Use one dominant focal subject, preferably the main character's face or upper body
- Emotionally intense, expressive pose or expression
- High contrast, vivid and saturated colors
- Dynamic framing that creates curiosity and urgency
- Clean enough to read at small sizes (YouTube thumbnail scale)
- Avoid clutter, extra characters, or irrelevant objects unless the context explicitly needs them
- Prefer cinematic crop, readable silhouette, and dramatic lighting

${hasReference
  ? "Reference handling: use the reference image as the visual anchor. Preserve the same character identity, costume, hairstyle, location, and style. Improve composition for thumbnail readability, but do not change the underlying subject into something unrelated."
  : "No reference image is available, so infer the scene carefully from the context and keep the result specific rather than generic."}
IMPORTANT: Do not include any text, letters, words, titles, captions, or typography anywhere in the image.
Format: image only, no overlaid text.`;
}

export async function POST(request: NextRequest) {
  try {
    let body: RequestBody;
    try {
      body = await request.json();
    } catch {
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const { sceneTitle, sceneContext, referenceBase64, referenceUrl, aspectRatio, customPrompt, customApiKey } = body;

    if (!sceneContext && !customPrompt) {
      return NextResponse.json(
        { error: "sceneContext or customPrompt is required" },
        { status: 400 }
      );
    }

    const apiKey = customApiKey || process.env.GEMINI_API_KEY;
    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const parts: Part[] = [];

    // Resolve reference image: prefer inline base64, fall back to fetching the URL
    let resolvedBase64 = referenceBase64 ?? null;
    let resolvedMimeType = resolvedBase64?.startsWith("/9j/") ? "image/jpeg" : "image/webp";
    if (!resolvedBase64 && referenceUrl) {
      try {
        const imgRes = await fetch(referenceUrl);
        if (imgRes.ok) {
          const buffer = await imgRes.arrayBuffer();
          resolvedBase64 = Buffer.from(buffer).toString("base64");
          resolvedMimeType = imgRes.headers.get("content-type") || resolvedMimeType;
        }
      } catch {
        // Non-fatal — proceed without reference
      }
    }

    parts.push({
      text: buildPrompt(sceneTitle, sceneContext, !!resolvedBase64, customPrompt),
    });

    if (resolvedBase64) {
      parts.push({
        inlineData: {
          data: resolvedBase64,
          mimeType: resolvedMimeType,
        },
      });
    }

    const response = await callGeminiImage({
      apiKey,
      params: {
        model: "gemini-2.5-flash-image",
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: aspectRatio || "16:9",
          },
        },
      },
      meta: { stage: 'thumbnail-generate', routeKind: 'direct' },
    });

    const candidate = response.candidates?.[0];
    if (candidate?.content?.parts) {
      for (const part of candidate.content.parts) {
        if (part.inlineData?.data) {
          const imageBase64 = part.inlineData.data;
          try {
            validateImageOutput({ imageBase64 });
          } catch (err) {
            if (err instanceof AIOutputError) {
              return NextResponse.json(
                { error: err.reason, stage: err.stage },
                { status: 422 }
              );
            }
            throw err;
          }
          return NextResponse.json({ imageBase64 });
        }
      }
    }

    if (response.promptFeedback?.blockReason) {
      return NextResponse.json(
        { error: `Request blocked: ${response.promptFeedback.blockReason}` },
        { status: 400 }
      );
    }

    if (response.text) {
      return NextResponse.json(
        { error: `Model returned text instead of image: ${response.text}` },
        { status: 500 }
      );
    }

    return NextResponse.json(
      { error: "No image returned from model" },
      { status: 500 }
    );
  } catch (error: unknown) {
    console.error("Thumbnail generate error:", error);
    return NextResponse.json({ error: normalizeGeminiError(error) }, { status: 500 });
  }
}
