import { GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callImage, imageApiKey, imageKeyMissingMessage } from '@/lib/ai/imageRouter';
import { resolveImageRoute } from '@/lib/ai/routing';
import { validateImageOutput } from '@/lib/ai/validators/image';
import { AIOutputError } from '@/lib/ai/errors';
import { bgFromSketchV1 } from '@/lib/ai/prompts/bg-sheet';
import { buildPromptProvenance, type PromptProvenance } from "@/lib/ai/prompts/provenance";

// Single-sourced so the model in `params` and the model reported as resolved
// in provenance can't drift apart (#712).
const MODEL = GEMINI_IMAGE_PRO_MODEL;
// 12-17 (OpenAI migration): the picture task this route draws; src/lib/ai/routing.ts's switch picks its provider
// (auto: OpenAI gpt-image-2.6-sunburst when its key is set) and model.
const TASK = "background_image";
const STAGE = "bg-generate-from-sketch";

interface GenerateFromSketchRequest {
  sketchBase64: string;
  prompt: string;
  styleReferenceBase64?: string;
  customApiKey?: string;
}

interface Part {
  inlineData?: { data: string; mimeType: string };
  text?: string;
}

export async function POST(request: NextRequest) {
  try {
    let body: GenerateFromSketchRequest;
    try {
      body = await request.json();
    } catch {
      // Request was likely aborted or body is empty
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }
    const { sketchBase64, prompt, styleReferenceBase64, customApiKey } = body;

    if (!sketchBase64 || typeof sketchBase64 !== "string") {
      return NextResponse.json(
        { error: "sketchBase64 is required and must be a string" },
        { status: 400 }
      );
    }

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "prompt is required and must be a string" },
        { status: 400 }
      );
    }

    // Use custom API key if provided, otherwise fall back to environment variable
    const apiKey = imageApiKey(TASK, MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: imageKeyMissingMessage(TASK, MODEL) },
        { status: 500 }
      );
    }

    const parts: Part[] = [
      {
        inlineData: {
          data: sketchBase64,
          mimeType: "image/jpeg",
        },
      },
    ];

    let finalPrompt = prompt;
    let promptVersion: string | undefined;
    // Stays undefined when no style reference was supplied — that path passes
    // the caller's prompt straight through, so there is no authored template to
    // attribute the output to (#712).
    let provenance: PromptProvenance | undefined;

    if (styleReferenceBase64) {
      // Add style reference as second image
      parts.push({
        inlineData: {
          data: styleReferenceBase64,
          mimeType: "image/jpeg",
        },
      });

      // Strict prompt engineering for style transfer
      finalPrompt = bgFromSketchV1.render({ prompt });
      promptVersion = bgFromSketchV1.version;
      provenance = buildPromptProvenance(bgFromSketchV1, resolveImageRoute(TASK, MODEL).model, STAGE);
    }

    parts.push({ text: finalPrompt });

    const { response } = await callImage(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: MODEL,
        contents: {
          parts: parts,
        },
        config: {
          imageConfig: {
            aspectRatio: "16:9",
            imageSize: "1K",
          },
        },
      },
      meta: { stage: STAGE, routeKind: 'direct', promptVersion },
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
          return NextResponse.json({ imageBase64, promptProvenance: provenance });
        }
      }
    }

    throw new Error("Model executed but returned no image data.");
  } catch (error: unknown) {
    console.error(
      "Error in generate_bg_sheet/generate-from-sketch API:",
      error
    );
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}
