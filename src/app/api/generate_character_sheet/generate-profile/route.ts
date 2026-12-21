import { GEMINI_IMAGE_PRO_MODEL } from "@/lib/ai/imageModels";
import { NextRequest, NextResponse } from "next/server";
import { normalizeGeminiError } from '@/lib/ai/gemini';
import { callImage, imageApiKey, imageKeyMissingMessage } from '@/lib/ai/imageRouter';
import { validateCharacterSheetOutput } from '@/lib/ai/validators/characterSheet';
import { AIOutputError } from '@/lib/ai/errors';
import { recordImageCredit } from '@/lib/ai/recordCredit';
import { appendStyleLock } from '@/lib/ai/styleLock';

// 12-17 (OpenAI migration): the picture task this route draws; src/lib/ai/routing.ts's switch picks its provider
// (auto: OpenAI gpt-image-2.6-sunburst when its key is set) and model.
const TASK = "character_sheet_image";

interface GenerateProfileRequest {
  prompt: string;
  styleReferenceBase64?: string;
  protagonistReferenceBase64?: string;
  protagonistName?: string;
  /** Hidden world/genre rules derived from the story; appended to the prompt, never shown in the UI. */
  styleLock?: string;
  customApiKey?: string;
}

interface Part {
  inlineData?: { data: string; mimeType: string };
  text?: string;
}

/**
 * Generate a character profile image (1:1 headshot)
 *
 * Features:
 * - Optional style reference image for consistent art style
 * - Optional protagonist reference for familial resemblance or style consistency
 */
export async function POST(request: NextRequest) {
  try {
    let body: GenerateProfileRequest;
    try {
      body = await request.json();
    } catch (parseError) {
      console.error("[generate-profile] Failed to parse request body:", parseError);
      return NextResponse.json(
        { error: "Invalid or empty request body" },
        { status: 400 }
      );
    }

    const {
      prompt,
      styleReferenceBase64,
      protagonistReferenceBase64,
      protagonistName,
      styleLock,
      customApiKey,
    } = body;

    if (!prompt || typeof prompt !== "string") {
      return NextResponse.json(
        { error: "Prompt is required and must be a string" },
        { status: 400 }
      );
    }

    const apiKey = imageApiKey(TASK, GEMINI_IMAGE_PRO_MODEL, customApiKey);
    if (!apiKey) {
      return NextResponse.json(
        { error: imageKeyMissingMessage(TASK, GEMINI_IMAGE_PRO_MODEL) },
        { status: 500 }
      );
    }

    const parts: Part[] = [];

    // Add style reference if provided (first image)
    if (styleReferenceBase64) {
      parts.push({
        inlineData: {
          data: styleReferenceBase64,
          mimeType: "image/png",
        },
      });
      parts.push({
        text: "Use the above image strictly as a Style Reference for face and hair details (stroke, shading, lighting, eye design). Do NOT copy the clothing or character design from the reference.",
      });
    }

    // Add protagonist reference if provided (for familial resemblance)
    if (protagonistReferenceBase64) {
      parts.push({
        inlineData: {
          data: protagonistReferenceBase64,
          mimeType: "image/png",
        },
      });
      const referenceInstruction = protagonistName
        ? `Character relationship context: Use the provided image of "${protagonistName}" as a visual reference for familial resemblance or style consistency where appropriate, but generate the distinct character described in the text prompt.`
        : "Use the provided character image as a reference for style consistency and familial resemblance where appropriate, but generate the distinct character described in the prompt.";
      parts.push({ text: referenceInstruction });
    }

    // Add the main prompt
    parts.push({ text: appendStyleLock(prompt, styleLock) });


    const { response, route, usage, attempts } = await callImage(TASK, {
      geminiApiKey: customApiKey,
      params: {
        model: GEMINI_IMAGE_PRO_MODEL,
        contents: { parts },
        config: {
          imageConfig: {
            aspectRatio: "1:1", // Square for profile/headshot
            imageSize: "1K", // 1K for faster generation
          },
        },
      },
      meta: { stage: 'character-generate-profile', routeKind: 'direct' },
    });

    // Extract image from response
    for (const candidate of response.candidates || []) {
      if (!candidate.content?.parts) continue;
      for (const part of candidate.content.parts) {
        if (part.inlineData && part.inlineData.data) {
          const imageBase64 = part.inlineData.data;
          try {
            validateCharacterSheetOutput({ imageBase64 });
          } catch (err) {
            if (err instanceof AIOutputError) {
              console.error('[generate-profile] validation failed:', err.rawOutput);
              return NextResponse.json(
                { error: 'validation_error', stage: err.stage, reason: err.reason, fieldErrors: err.fieldErrors },
                { status: 422 }
              );
            }
            throw err;
          }
          await recordImageCredit({ jobType: "character_sheet_profile", providerId: route.provider, usage, attempts });
          return NextResponse.json({ imageBase64 });
        }
      }
    }

    console.error("[generate-profile] No image in response");
    throw new Error("No profile image was generated by the model.");
  } catch (error: unknown) {
    console.error("Error in generate_character_sheet/generate-profile API:", error);
    return NextResponse.json(
      { error: normalizeGeminiError(error) },
      { status: 500 }
    );
  }
}