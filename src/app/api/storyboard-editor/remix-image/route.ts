import { NextRequest, NextResponse } from "next/server";
import { callGeminiImage, normalizeGeminiError } from '@/lib/ai/gemini';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';
import { storyboardEditorRemixV1 } from '@/lib/ai/prompts/storyboard-editor';
import { buildPromptProvenance } from '@/lib/ai/prompts/provenance';

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = "gemini-2.5-flash-image";
const STAGE = "storyboard-editor-remix";

interface RemixImageRequest {
  originalImage: string; // Base64 of the original generated image
  remixPrompt: string; // Instructions for changes
  originalContext: string; // Original image prompt for context
  assetImages?: string[]; // Base64 character/background sheets for color consistency
  aspectRatio?: "1:1" | "16:9" | "9:16";
  customApiKey?: string;
}

export async function POST(request: NextRequest) {
  try {
    let body: RemixImageRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[storyboard-editor/remix-image] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const {
      originalImage,
      remixPrompt,
      originalContext,
      assetImages = [],
      aspectRatio = "16:9",
      customApiKey
    } = body;

    if (!originalImage || typeof originalImage !== "string") {
      return NextResponse.json(
        { error: "Original image is required" },
        { status: 400 }
      );
    }

    if (!remixPrompt || typeof remixPrompt !== "string") {
      return NextResponse.json(
        { error: "Remix prompt is required" },
        { status: 400 }
      );
    }

    // Use custom API key if provided, otherwise fall back to environment variable
    const apiKey = customApiKey || process.env.GEMINI_API_KEY;

    if (!apiKey) {
      return NextResponse.json(
        { error: "GEMINI_API_KEY is not configured" },
        { status: 500 }
      );
    }

    const systemMsg = storyboardEditorRemixV1.render({ remixPrompt, originalContext });

    const parts: Array<{ text: string } | { inlineData: { data: string; mimeType: string } }> = [];

    // Add asset context images
    assetImages.forEach(data => {
      parts.push({ inlineData: { data, mimeType: 'image/jpeg' } });
    });

    // Add original image
    parts.push({ inlineData: { data: originalImage, mimeType: 'image/jpeg' } });

    // Add instruction
    parts.push({ text: systemMsg });


    const response = await callGeminiImage({
      apiKey,
      params: {
        model: MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: aspectRatio,
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion: storyboardEditorRemixV1.version },
    });

    // Extract image from response
    for (const candidate of response.candidates || []) {
      if (!candidate.content?.parts) continue;
      for (const part of candidate.content.parts) {
        if (part.inlineData && part.inlineData.data) {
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
          return NextResponse.json({
            imageBase64,
            promptProvenance: buildPromptProvenance(storyboardEditorRemixV1, MODEL, STAGE),
          });
        }
      }
    }

    console.error("[storyboard-editor/remix-image] No image in response");
    throw new Error("Remix failed.");
  } catch (error: unknown) {
    console.error("Error in storyboard-editor/remix-image API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
